const {
  app,
  BrowserWindow,
  Menu,
  dialog,
  ipcMain,
  nativeTheme,
  shell,
} = require('electron');
const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const path = require('node:path');

const DEV_MODE = process.argv.includes('--dev');
const FRONTEND_DEV_URL = 'http://127.0.0.1:5173';
const BACKEND_HEALTH_TIMEOUT_MS = 45000;
const SHUTDOWN_TIMEOUT_MS = 2500;

let mainWindow = null;
let backendProc = null;
let backendPort = 0;
let backendUrl = '';
let isQuitting = false;
let startingBackend = false;
let lastExitInfo = '';

// ---- Paths & logging ----

function resolveDataDir() {
  const explicit = (process.env.PROBELAB_DATA_DIR || process.env.DEEPLAB_DATA_DIR || '').trim();
  if (explicit) return path.resolve(explicit);
  return path.join(app.getPath('userData'), 'data');
}

const DATA_DIR = resolveDataDir();
const LOG_DIR = path.join(DATA_DIR, 'desktop-logs');
const LOG_FILE = path.join(LOG_DIR, 'probelab-desktop.log');
const RUNTIME_STATE_FILE = path.join(DATA_DIR, 'desktop-runtime.json');

function ensureDir(dir) {
  try {
    fs.mkdirSync(dir, { recursive: true });
  } catch {
    // ignore
  }
}

function appendLog(line) {
  const entry = `[${new Date().toISOString()}] ${line}\n`;
  try {
    ensureDir(LOG_DIR);
    fs.appendFileSync(LOG_FILE, entry, { encoding: 'utf8' });
  } catch {
    // ignore logging failure
  }
}

function readLogTail(maxLines = 40) {
  try {
    if (!fs.existsSync(LOG_FILE)) return '（暂无日志输出）';
    const raw = fs.readFileSync(LOG_FILE, 'utf8');
    const lines = raw.trim().split(/\r?\n/);
    return lines.slice(-maxLines).join('\n');
  } catch {
    return '（日志读取失败）';
  }
}

function writeRuntimeState(extra = {}) {
  try {
    ensureDir(DATA_DIR);
    const payload = {
      app_pid: process.pid,
      backend_pid: backendProc ? backendProc.pid : null,
      port: backendPort || null,
      url: backendUrl || null,
      data_dir: DATA_DIR,
      log_file: LOG_FILE,
      packaged: app.isPackaged,
      version: app.getVersion(),
      updated_at: new Date().toISOString(),
      ...extra,
    };
    fs.writeFileSync(RUNTIME_STATE_FILE, JSON.stringify(payload, null, 2) + '\n', 'utf8');
  } catch {
    // ignore
  }
}

function removeRuntimeState() {
  try {
    if (fs.existsSync(RUNTIME_STATE_FILE)) fs.unlinkSync(RUNTIME_STATE_FILE);
  } catch {
    // ignore
  }
}

function getIconPath() {
  const ext = process.platform === 'win32' ? 'icon.ico' : process.platform === 'darwin' ? 'icon.icns' : 'icon.png';
  const candidates = [
    path.join(__dirname, 'build', ext),
    ...(process.resourcesPath
      ? [
          path.join(process.resourcesPath, 'build', ext),
          path.join(process.resourcesPath, ext),
        ]
      : []),
  ];
  return candidates.find((p) => fs.existsSync(p));
}

// ---- Loopback port & health helpers ----

function findFreeLoopbackPort() {
  const override = Number(process.env.PROBELAB_PORT || process.env.DEEPLAB_PORT || 0);
  if (override >= 1 && override <= 65535) return Promise.resolve(override);
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const addr = srv.address();
      const port = typeof addr === 'object' && addr ? addr.port : 8765;
      srv.close((err) => (err ? reject(err) : resolve(port)));
    });
  });
}

function probeHealth(url, timeoutMs = 1500) {
  return new Promise((resolve) => {
    const req = http.get(`${url}/api/health`, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on('error', () => resolve(false));
    req.setTimeout(timeoutMs, () => {
      req.destroy();
      resolve(false);
    });
  });
}

function waitForBackend(url, proc, timeoutMs = BACKEND_HEALTH_TIMEOUT_MS, onProgress = null) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    const check = async () => {
      if (isQuitting) return reject(new Error('Application is quitting.'));
      if (proc && proc.exitCode !== null) {
        return reject(new Error(`后端进程提前退出（exit code ${proc.exitCode}）`));
      }
      if (typeof onProgress === 'function') {
        const elapsed = Date.now() - start;
        const pct = Math.min(82, Math.round(42 + 40 * (1 - Math.exp(-elapsed / 4500))));
        onProgress(pct, '正在启动本地引擎...');
      }
      const ok = await probeHealth(url, 1500);
      if (ok) return resolve();
      if (Date.now() - start > timeoutMs) {
        return reject(new Error(`等待本地后端引擎就绪超时（>${Math.round(timeoutMs / 1000)}s）`));
      }
      setTimeout(check, 280);
    };
    void check();
  });
}

// ---- Embedded backend resolution & lifecycle ----

function resolvePackagedBackend() {
  const binName = process.platform === 'win32' ? 'probelab-backend.exe' : 'probelab-backend';
  const backendBin = path.join(process.resourcesPath, 'backend-bin', binName);
  const frontendDist = path.join(process.resourcesPath, 'frontend-dist');
  return { backendBin, frontendDist };
}

function resolveDevBackend() {
  const repoRoot = path.resolve(__dirname, '..');
  const venvPy = process.platform === 'win32'
    ? path.join(repoRoot, 'backend', '.venv', 'Scripts', 'python.exe')
    : path.join(repoRoot, 'backend', '.venv', 'bin', 'python');
  const pythonBin = process.env.PROBELAB_PYTHON || process.env.DEEPLAB_PYTHON || venvPy;
  const frontendDist = path.join(repoRoot, 'frontend', 'dist');
  return { pythonBin, backendCwd: path.join(repoRoot, 'backend'), frontendDist };
}

function startBackendProcess(port) {
  lastExitInfo = '';
  const url = `http://127.0.0.1:${port}`;
  backendPort = port;
  backendUrl = url;

  const baseEnv = {
    ...process.env,
    PROBELAB_DATA_DIR: DATA_DIR,
    PYTHONUTF8: '1',
    PYTHONIOENCODING: 'utf-8',
  };

  let command = '';
  let args = [];
  let cwd = DATA_DIR;

  if (app.isPackaged) {
    const { backendBin, frontendDist } = resolvePackagedBackend();
    if (!fs.existsSync(backendBin)) {
      throw new Error(`未找到内嵌后端可执行文件：${backendBin}`);
    }
    command = backendBin;
    args = ['--port', String(port), '--data-dir', DATA_DIR, '--no-open'];
    cwd = path.dirname(backendBin);
    baseEnv.PROBELAB_FRONTEND_DIST = frontendDist;
  } else {
    const { pythonBin, backendCwd, frontendDist } = resolveDevBackend();
    if (!fs.existsSync(pythonBin) && !pythonBin.includes(path.sep)) {
      appendLog(`Using python from PATH: ${pythonBin}`);
    } else if (!fs.existsSync(pythonBin)) {
      throw new Error(`开发模式未找到 Python 环境：${pythonBin}`);
    }
    command = pythonBin;
    args = ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', String(port), '--log-level', 'warning'];
    cwd = backendCwd;
    if (fs.existsSync(frontendDist)) {
      baseEnv.PROBELAB_FRONTEND_DIST = frontendDist;
    }
  }

  appendLog(`Spawning backend: ${command} ${args.join(' ')} (cwd=${cwd})`);
  ensureDir(DATA_DIR);

  const proc = spawn(command, args, {
    cwd,
    env: baseEnv,
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  proc.stdout?.on('data', (chunk) => {
    const text = chunk.toString('utf8').trim();
    if (text) appendLog(`[backend:out] ${text}`);
  });
  proc.stderr?.on('data', (chunk) => {
    const text = chunk.toString('utf8').trim();
    if (text) appendLog(`[backend:err] ${text}`);
  });
  proc.on('error', (err) => {
    lastExitInfo = err.message;
    appendLog(`[backend:error] ${err.message}`);
  });
  proc.on('exit', (code, signal) => {
    const detail = `exit code=${code}, signal=${signal || 'none'}`;
    appendLog(`[backend:exit] ${detail}`);
    if (backendProc === proc) backendProc = null;
    if (!isQuitting) {
      lastExitInfo = detail;
    }
  });

  backendProc = proc;
  writeRuntimeState({ status: 'starting' });
  return { proc, url };
}

function stopBackendProcessTree() {
  const proc = backendProc;
  backendProc = null;
  if (!proc || proc.exitCode !== null || !proc.pid) {
    removeRuntimeState();
    return;
  }
  const pid = proc.pid;
  appendLog(`Stopping backend process tree (pid=${pid})...`);
  try {
    if (process.platform === 'win32') {
      spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], {
        windowsHide: true,
        stdio: 'ignore',
      });
    } else {
      try {
        process.kill(pid, 'SIGTERM');
      } catch {
        // already exited
      }
      const deadline = Date.now() + SHUTDOWN_TIMEOUT_MS;
      while (Date.now() < deadline && proc.exitCode === null) {
        try {
          process.kill(pid, 0);
        } catch {
          break;
        }
        Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 50);
      }
      if (proc.exitCode === null) {
        try {
          process.kill(pid, 'SIGKILL');
        } catch {
          // ignore
        }
      }
    }
  } catch (err) {
    appendLog(`Backend stop error: ${err instanceof Error ? err.message : String(err)}`);
  } finally {
    removeRuntimeState();
  }
}

// ---- Inline native loading & error diagnostic screens ----

function themeColors(darkOverride = undefined) {
  const dark = typeof darkOverride === 'boolean' ? darkOverride : nativeTheme.shouldUseDarkColors;
  return dark
    ? {
        dark: true,
        bg: '#111114',
        bgRgb: '17,17,20',
        card: '#19191f',
        border: '#2d2d35',
        text: '#f0f0f4',
        muted: '#8a8a95',
        accent: '#ededf2',
        accentFg: '#141418',
        track: '#26262e',
        fill: '#ededf2',
        dotRgb: '226,226,235',
      }
    : {
        dark: false,
        bg: '#ffffff',
        bgRgb: '255,255,255',
        card: '#f8f8fa',
        border: '#e4e4e9',
        text: '#141418',
        muted: '#767680',
        accent: '#18181b',
        accentFg: '#ffffff',
        track: '#e6e6eb',
        fill: '#18181b',
        dotRgb: '24,24,30',
      };
}

function escapeHtml(raw) {
  return String(raw || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function buildLoadingHtml(darkOverride = undefined) {
  const c = themeColors(darkOverride);
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>ProbeLab</title>
<style>
  html, body {
    margin: 0;
    width: 100%;
    height: 100%;
    overflow: hidden;
    background: ${c.bg};
    color: ${c.text};
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei UI", sans-serif;
    -webkit-font-smoothing: antialiased;
    user-select: none;
  }
  .shell {
    width: 100%;
    height: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    opacity: 1;
    transform: scale(1);
    transition: opacity 220ms ease, transform 220ms ease;
  }
  .shell.fade-out {
    opacity: 0;
    transform: scale(0.985);
  }
  .stage {
    position: relative;
    width: 340px;
    height: 290px;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  canvas#sphere {
    position: absolute;
    inset: 0;
    width: 340px;
    height: 290px;
    display: block;
  }
  .wordmark-scrim {
    position: relative;
    z-index: 2;
    padding: 12px 26px;
    border-radius: 999px;
    background: radial-gradient(ellipse at center, rgba(${c.bgRgb},0.82) 0%, rgba(${c.bgRgb},0.46) 54%, rgba(${c.bgRgb},0) 100%);
  }
  .wordmark {
    font-size: 36px;
    font-weight: 600;
    line-height: 1;
    letter-spacing: -0.035em;
    color: ${c.text};
  }
  .progress-wrap {
    margin-top: 26px;
    width: 280px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 12px;
  }
  .track {
    width: 280px;
    height: 2px;
    border-radius: 999px;
    background: ${c.track};
    overflow: hidden;
  }
  .fill {
    height: 100%;
    width: 18%;
    border-radius: 999px;
    background: ${c.fill};
    transition: width 360ms cubic-bezier(0.22, 1, 0.36, 1);
  }
  .status {
    font-size: 12px;
    line-height: 16px;
    min-height: 16px;
    color: ${c.muted};
    letter-spacing: 0.01em;
  }
</style>
</head>
<body>
  <div class="shell" id="splash-shell">
    <div class="stage">
      <canvas id="sphere" width="340" height="290"></canvas>
      <div class="wordmark-scrim">
        <div class="wordmark">ProbeLab</div>
      </div>
    </div>
    <div class="progress-wrap">
      <div class="track"><div class="fill" id="progress-fill"></div></div>
      <div class="status" id="progress-label">正在准备...</div>
    </div>
  </div>
  <script>
    (function () {
      const DOT_RGB = '${c.dotRgb}';
      const fillEl = document.getElementById('progress-fill');
      const labelEl = document.getElementById('progress-label');
      const shellEl = document.getElementById('splash-shell');
      let currentPct = 18;

      window.__probelabSplash = {
        setProgress(pct, label) {
          const next = Math.max(currentPct, Math.min(100, Number(pct) || 0));
          currentPct = next;
          if (fillEl) fillEl.style.width = next + '%';
          if (labelEl && typeof label === 'string' && label) labelEl.textContent = label;
        },
        finish() {
          currentPct = 100;
          if (fillEl) fillEl.style.width = '100%';
          if (labelEl) labelEl.textContent = '正在载入工作区...';
          if (shellEl) shellEl.classList.add('fade-out');
        }
      };

      const canvas = document.getElementById('sphere');
      const ctx = canvas && canvas.getContext('2d');
      if (!ctx) return;

      const W = 340;
      const H = 290;
      const dpr = Math.max(1, Math.min(2, window.devicePixelRatio || 1));
      canvas.width = Math.round(W * dpr);
      canvas.height = Math.round(H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      const N = 76;
      const R = 114;
      const FOV = 420;
      const golden = Math.PI * (3 - Math.sqrt(5));
      const pts = [];
      for (let i = 0; i < N; i++) {
        const y = 1 - (i + 0.5) * (2 / N);
        const rad = Math.sqrt(Math.max(0, 1 - y * y));
        const theta = golden * i;
        pts.push({
          x: Math.cos(theta) * rad,
          y,
          z: Math.sin(theta) * rad,
          sizeSeed: 0.85 + 0.3 * ((i * 37) % 11) / 10
        });
      }

      const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      const startTime = performance.now();

      function render(now) {
        const elapsed = Math.max(0, now - startTime);
        const intro = reduced ? 1 : Math.min(1, elapsed / 680);
        const ease = 1 - Math.pow(1 - intro, 3);
        const scaleIntro = 0.58 + 0.42 * ease;
        const breathe = reduced ? 1 : (1 + 0.014 * Math.sin(elapsed * 0.0014));
        const radius = R * scaleIntro * breathe;

        const yaw = reduced ? 0.55 : elapsed * 0.00038 + 0.55;
        const pitch = reduced ? 0.24 : 0.24 + 0.075 * Math.sin(elapsed * 0.00055);
        const cosY = Math.cos(yaw);
        const sinY = Math.sin(yaw);
        const cosP = Math.cos(pitch);
        const sinP = Math.sin(pitch);

        ctx.clearRect(0, 0, W, H);
        const projected = [];
        for (let i = 0; i < pts.length; i++) {
          const p = pts[i];
          const x1 = p.x * cosY - p.z * sinY;
          const z1 = p.x * sinY + p.z * cosY;
          const y2 = p.y * cosP - z1 * sinP;
          const z2 = p.y * sinP + z1 * cosP;

          const worldX = x1 * radius;
          const worldY = y2 * radius;
          const worldZ = z2 * radius;
          const persp = FOV / (FOV + worldZ);
          projected.push({
            sx: W * 0.5 + worldX * persp,
            sy: H * 0.5 + worldY * persp,
            z: worldZ,
            depth: (z2 + 1) * 0.5,
            persp,
            seed: p.sizeSeed
          });
        }

        projected.sort((a, b) => a.z - b.z);

        for (let i = 0; i < projected.length; i++) {
          const d = projected[i];
          const t = Math.max(0, Math.min(1, d.depth));
          const coreR = (1.35 + Math.pow(t, 1.35) * 2.55) * d.seed * d.persp;
          const alpha = (0.14 + Math.pow(t, 1.65) * 0.70) * ease;
          const softR = coreR * (1.28 + (1 - t) * 1.15);

          const grad = ctx.createRadialGradient(d.sx, d.sy, 0, d.sx, d.sy, softR);
          const coreStop = Math.min(0.75, 0.32 + t * 0.42);
          grad.addColorStop(0, 'rgba(' + DOT_RGB + ',' + alpha.toFixed(3) + ')');
          grad.addColorStop(coreStop, 'rgba(' + DOT_RGB + ',' + (alpha * (0.55 + t * 0.3)).toFixed(3) + ')');
          grad.addColorStop(1, 'rgba(' + DOT_RGB + ',0)');
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.arc(d.sx, d.sy, softR, 0, Math.PI * 2);
          ctx.fill();
        }

        if (!reduced) {
          requestAnimationFrame(render);
        }
      }

      render(startTime);
    })();
  </script>
</body>
</html>`;
}

function buildErrorHtml(message) {
  const c = themeColors();
  const tail = escapeHtml(readLogTail(28));
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>ProbeLab</title><style>
    html,body{margin:0;height:100%;background:${c.bg};color:${c.text};font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei UI",sans-serif;display:flex;align-items:center;justify-content:center;padding:24px;box-sizing:border-box}
    .card{width:100%;max-width:640px;background:${c.card};border:1px solid ${c.border};border-radius:12px;padding:24px;display:flex;flex-direction:column;gap:14px}
    h1{margin:0;font-size:16px;font-weight:600}
    p{margin:0;font-size:13px;line-height:1.55;color:${c.muted}}
    .meta{font-family:ui-monospace,Consolas,monospace;font-size:11.5px;color:${c.muted};word-break:break-all}
    pre{margin:0;padding:12px;border-radius:8px;background:${c.bg};border:1px solid ${c.border};font-family:ui-monospace,Consolas,monospace;font-size:11.5px;line-height:1.5;max-height:220px;overflow:auto;white-space:pre-wrap;word-break:break-word;color:${c.text}}
    .row{display:flex;gap:8px;justify-content:flex-end}
    button{height:32px;padding:0 14px;border-radius:7px;font-size:12.5px;font-weight:500;cursor:pointer;border:1px solid ${c.border};background:transparent;color:${c.text}}
    button.primary{background:${c.accent};color:${c.accentFg};border-color:transparent}
  </style></head><body><div class="card">
    <h1>本地科研引擎未能正常启动</h1>
    <p>${escapeHtml(message)}${lastExitInfo ? `（${escapeHtml(lastExitInfo)}）` : ''}</p>
    <div class="meta">日志路径：${escapeHtml(LOG_FILE)}</div>
    <pre>${tail}</pre>
    <div class="row">
      <button onclick="window.probelabDesktop && window.probelabDesktop.openLogDir()">打开日志目录</button>
      <button class="primary" onclick="window.probelabDesktop && window.probelabDesktop.retryBackend()">重新启动引擎</button>
    </div>
  </div></body></html>`;
}

// ---- Boot & window management ----

function setSplashProgress(pct, label) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  const safePct = Math.max(0, Math.min(100, Number(pct) || 0));
  const safeLabel = JSON.stringify(String(label || ''));
  void mainWindow.webContents.executeJavaScript(
    `window.__probelabSplash && window.__probelabSplash.setProgress(${safePct}, ${safeLabel});`,
    true,
  ).catch(() => {});
}

function finishSplashTransition() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  void mainWindow.webContents.executeJavaScript(
    'window.__probelabSplash && window.__probelabSplash.finish();',
    true,
  ).catch(() => {});
}

async function loadUrlIntoWindow(win, htmlOrUrl, isDataHtml = false) {
  if (!win || win.isDestroyed()) return;
  if (isDataHtml) {
    await win.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(htmlOrUrl)}`);
  } else {
    await win.loadURL(htmlOrUrl);
  }
}

async function bootBackendAndNavigate() {
  if (startingBackend) return;
  startingBackend = true;
  try {
    const splashShownAt = Date.now();
    await loadUrlIntoWindow(mainWindow, buildLoadingHtml(), true);
    setSplashProgress(18, '正在准备...');
    stopBackendProcessTree();
    const port = await findFreeLoopbackPort();
    setSplashProgress(42, '正在启动本地引擎...');
    const { proc, url } = startBackendProcess(port);
    await waitForBackend(url, proc, BACKEND_HEALTH_TIMEOUT_MS, (pct, label) => {
      setSplashProgress(pct, label);
    });
    writeRuntimeState({ status: 'ready' });
    appendLog(`Backend healthy at ${url}`);
    setSplashProgress(100, '正在载入工作区...');
    const elapsed = Date.now() - splashShownAt;
    const minWait = Math.max(0, 850 - elapsed);
    if (minWait > 0) {
      await new Promise((r) => setTimeout(r, minWait));
    }
    finishSplashTransition();
    await new Promise((r) => setTimeout(r, 220));
    const target = DEV_MODE ? FRONTEND_DEV_URL : url;
    await loadUrlIntoWindow(mainWindow, target, false);
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    appendLog(`Boot failed: ${msg}`);
    writeRuntimeState({ status: 'error', error: msg });
    await loadUrlIntoWindow(mainWindow, buildErrorHtml(msg), true);
  } finally {
    startingBackend = false;
  }
}

function buildAppMenu() {
  const isMac = process.platform === 'darwin';
  const template = [
    ...(isMac
      ? [{
          label: app.name,
          submenu: [
            { role: 'about', label: '关于 ProbeLab' },
            { type: 'separator' },
            { role: 'services', label: '服务' },
            { type: 'separator' },
            { role: 'hide', label: '隐藏 ProbeLab' },
            { role: 'hideOthers', label: '隐藏其他' },
            { role: 'unhide', label: '全部显示' },
            { type: 'separator' },
            { role: 'quit', label: '退出 ProbeLab' },
          ],
        }]
      : []),
    {
      label: '文件',
      submenu: [
        {
          label: '打开数据与日志目录',
          click: () => {
            ensureDir(DATA_DIR);
            void shell.openPath(DATA_DIR);
          },
        },
        { type: 'separator' },
        isMac ? { role: 'close', label: '关闭窗口' } : { role: 'quit', label: '退出' },
      ],
    },
    {
      label: '编辑',
      submenu: [
        { role: 'undo', label: '撤销' },
        { role: 'redo', label: '重做' },
        { type: 'separator' },
        { role: 'cut', label: '剪切' },
        { role: 'copy', label: '复制' },
        { role: 'paste', label: '粘贴' },
        { role: 'selectAll', label: '全选' },
      ],
    },
    {
      label: '视图',
      submenu: [
        { role: 'reload', label: '重新加载' },
        ...(!app.isPackaged ? [{ role: 'toggleDevTools', label: '开发者工具' }] : []),
        { type: 'separator' },
        { role: 'resetZoom', label: '实际大小' },
        { role: 'zoomIn', label: '放大' },
        { role: 'zoomOut', label: '缩小' },
        { type: 'separator' },
        { role: 'togglefullscreen', label: '切换全屏' },
      ],
    },
    {
      label: '窗口',
      submenu: [
        { role: 'minimize', label: '最小化' },
        { role: 'zoom', label: '缩放' },
        ...(isMac ? [{ type: 'separator' }, { role: 'front', label: '前置全部窗口' }] : []),
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function isAllowedAppUrl(targetUrl) {
  if (!targetUrl) return false;
  if (targetUrl.startsWith('data:text/html')) return true;
  if (DEV_MODE && targetUrl.startsWith(FRONTEND_DEV_URL)) return true;
  if (backendUrl && targetUrl.startsWith(backendUrl)) return true;
  return false;
}

function createMainWindow() {
  const c = themeColors();
  const win = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 960,
    minHeight: 640,
    title: 'ProbeLab',
    backgroundColor: c.bg,
    icon: getIconPath(),
    autoHideMenuBar: process.platform !== 'darwin',
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  win.on('page-title-updated', (event) => {
    event.preventDefault();
    win.setTitle('ProbeLab');
  });

  win.once('ready-to-show', () => {
    win.show();
  });

  // External http(s) links open in system browser; the ProbeLab app itself stays native
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('http://') || url.startsWith('https://')) {
      void shell.openExternal(url);
    }
    return { action: 'deny' };
  });

  win.webContents.on('will-navigate', (event, url) => {
    if (!isAllowedAppUrl(url)) {
      event.preventDefault();
      if (url.startsWith('http://') || url.startsWith('https://')) {
        void shell.openExternal(url);
      }
    }
  });

  win.on('closed', () => {
    if (mainWindow === win) mainWindow = null;
  });

  mainWindow = win;
  return win;
}

// ---- IPC handlers ----

ipcMain.handle('deeplab:pickDirectory', async () => {
  const win = mainWindow || BrowserWindow.getFocusedWindow();
  const res = await dialog.showOpenDialog(win, {
    properties: ['openDirectory', 'createDirectory'],
  });
  return res.canceled ? null : res.filePaths[0] || null;
});

ipcMain.on('deeplab:revealPath', (_, targetPath) => {
  if (typeof targetPath === 'string' && targetPath.trim()) {
    shell.showItemInFolder(targetPath);
  }
});

ipcMain.handle('probelab:getRuntimeInfo', () => ({
  platform: process.platform,
  arch: process.arch,
  appVersion: app.getVersion(),
  isPackaged: app.isPackaged,
  dataDir: DATA_DIR,
  logFile: LOG_FILE,
  backendUrl,
}));

ipcMain.handle('probelab:retryBackend', async () => {
  await bootBackendAndNavigate();
});

ipcMain.on('probelab:openLogDir', () => {
  ensureDir(LOG_DIR);
  void shell.openPath(LOG_DIR);
});

// ---- Single-instance lock & graceful lifecycle ----

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    appendLog(`ProbeLab Desktop v${app.getVersion()} starting (packaged=${app.isPackaged}, dataDir=${DATA_DIR})`);
    buildAppMenu();
    createMainWindow();
    await bootBackendAndNavigate();

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) {
        createMainWindow();
        if (backendUrl) {
          void loadUrlIntoWindow(mainWindow, DEV_MODE ? FRONTEND_DEV_URL : backendUrl, false);
        } else {
          void bootBackendAndNavigate();
        }
      }
    });
  });

  app.on('before-quit', () => {
    isQuitting = true;
    stopBackendProcessTree();
  });

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') {
      isQuitting = true;
      stopBackendProcessTree();
      app.quit();
    }
  });

  for (const sig of ['SIGINT', 'SIGTERM']) {
    process.on(sig, () => {
      isQuitting = true;
      stopBackendProcessTree();
      app.quit();
    });
  }
}
