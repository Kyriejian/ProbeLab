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
  if (app.isPackaged) {
    const ext = process.platform === 'win32' ? 'icon.ico' : process.platform === 'darwin' ? 'icon.icns' : 'icon.png';
    const bundled = path.join(__dirname, 'build', ext);
    if (fs.existsSync(bundled)) return bundled;
    return undefined;
  }
  const devExt = process.platform === 'win32' ? 'icon.ico' : process.platform === 'darwin' ? 'icon.icns' : 'icon.png';
  const devIcon = path.join(__dirname, 'build', devExt);
  return fs.existsSync(devIcon) ? devIcon : undefined;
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

function waitForBackend(url, proc, timeoutMs = BACKEND_HEALTH_TIMEOUT_MS) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    const check = async () => {
      if (isQuitting) return reject(new Error('Application is quitting.'));
      if (proc && proc.exitCode !== null) {
        return reject(new Error(`后端进程提前退出（exit code ${proc.exitCode}）`));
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

function themeColors() {
  const dark = nativeTheme.shouldUseDarkColors;
  return dark
    ? { bg: '#1a1a1e', card: '#232327', border: '#333339', text: '#ededf1', muted: '#8b8b94', accent: '#ededf1', accentFg: '#18181b' }
    : { bg: '#f4f4f6', card: '#ffffff', border: '#e3e3e8', text: '#1c1c21', muted: '#767680', accent: '#18181b', accentFg: '#ffffff' };
}

function escapeHtml(raw) {
  return String(raw || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function buildLoadingHtml() {
  const c = themeColors();
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>
    html,body{margin:0;height:100%;background:${c.bg};color:${c.text};font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei UI",sans-serif;display:flex;align-items:center;justify-content:center;user-select:none}
    .wrap{display:flex;flex-direction:column;align-items:center;gap:14px}
    .ring{width:22px;height:22px;border:2px solid ${c.border};border-top-color:${c.text};border-radius:50%;animation:s .75s linear infinite}
    .title{font-size:15px;font-weight:600;letter-spacing:-0.01em}
    .sub{font-size:12.5px;color:${c.muted}}
    @keyframes s{to{transform:rotate(360deg)}}
  </style></head><body><div class="wrap"><div class="ring"></div><div class="title">ProbeLab</div><div class="sub">正在启动本地科研引擎…</div></div></body></html>`;
}

function buildErrorHtml(message) {
  const c = themeColors();
  const tail = escapeHtml(readLogTail(28));
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>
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
    await loadUrlIntoWindow(mainWindow, buildLoadingHtml(), true);
    stopBackendProcessTree();
    const port = await findFreeLoopbackPort();
    const { proc, url } = startBackendProcess(port);
    await waitForBackend(url, proc, BACKEND_HEALTH_TIMEOUT_MS);
    writeRuntimeState({ status: 'ready' });
    appendLog(`Backend healthy at ${url}`);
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
    title: 'ProbeLab · 科研智能工作台',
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
