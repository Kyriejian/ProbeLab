const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');

const IS_ELECTRON_MAIN = Boolean(process.versions && process.versions.electron);
const electron = IS_ELECTRON_MAIN ? require('electron') : null;
const app = electron ? electron.app : null;
const BrowserWindow = electron ? electron.BrowserWindow : null;
const Menu = electron ? electron.Menu : null;
const Tray = electron ? electron.Tray : null;
const dialog = electron ? electron.dialog : null;
const ipcMain = electron ? electron.ipcMain : null;
const nativeImage = electron ? electron.nativeImage : null;
const nativeTheme = electron ? electron.nativeTheme : null;
const shell = electron ? electron.shell : null;

const DEV_MODE = process.argv.includes('--dev');
const FRONTEND_DEV_URL = 'http://127.0.0.1:5173';
const BACKEND_HEALTH_TIMEOUT_MS = 45000;
const SHUTDOWN_TIMEOUT_MS = 2500;
const SHUTDOWN_HTTP_TIMEOUT_MS = 500;
const LOG_MAX_BYTES = 5 * 1024 * 1024;
const LOG_MAX_BACKUPS = 3; // Legacy export retained for backward-compatible R6 rotation contract
const LOG_RETENTION_BACKUPS = 7;
const CRASH_WINDOW_MS = 60 * 1000;
const CRASH_MAX_RETRIES = 3;
const CRASH_BACKOFF_BASE_MS = 1000;
const CRASH_LOG_TAIL_LINES = 80;
const REDACTED_TOKEN = '***REDACTED***';

let mainWindow = null;
let appTray = null;
let backendProc = null;
let backendPort = 0;
let backendUrl = '';
let isQuitting = false;
let quitCleanupDone = false;
let startingBackend = false;
let nativeSplashShown = false;
let lastExitInfo = '';
let backendCrashHistory = [];
let backendRestartTimer = null;
let lastCrashSummary = null;
let dataDirOverrideWarning = '';
const userPickedDirs = new Set();

// ---- Redaction, rotation & URL security helpers (pure / testable) ----

function redactSensitive(raw) {
  if (raw === null || raw === undefined) return '';
  let text = String(raw);
  if (!text) return '';

  // Authorization headers (Bearer, Basic, Token, Digest, ApiKey) — redact full credential, not just scheme
  text = text.replace(
    /(\bAuthorization\s*[:=]\s*(?:Bearer|Basic|Token|Digest|ApiKey)\s+)([^\s"'&,;)}\]]+)/gi,
    `$1${REDACTED_TOKEN}`,
  );

  // Standalone Bearer tokens in headers or logs
  text = text.replace(/\b(Bearer\s+)[^\s"'&,;)}\]]+/gi, `$1${REDACTED_TOKEN}`);

  // URL Basic-Auth credentials (scheme://user:pass@host)
  text = text.replace(
    /(\b[a-z][a-z0-9+.-]*:\/\/)([^/\s:@?#]+):([^/\s@?#]+)@/gi,
    `$1${REDACTED_TOKEN}:${REDACTED_TOKEN}@`,
  );

  // Common provider API key / token prefixes
  text = text.replace(/\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{8,}\b/g, `sk-${REDACTED_TOKEN}`);
  text = text.replace(/\bAIza[0-9A-Za-z_-]{20,}\b/g, REDACTED_TOKEN);
  text = text.replace(/\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{20,}\b/g, REDACTED_TOKEN);
  text = text.replace(/\bgithub_pat_[A-Za-z0-9_]{20,}\b/g, REDACTED_TOKEN);
  text = text.replace(/\bxox[baprs]-[A-Za-z0-9-]{10,}\b/g, REDACTED_TOKEN);
  text = text.replace(/\bAKIA[0-9A-Z]{16}\b/g, REDACTED_TOKEN);
  text = text.replace(/\bpplx-[A-Za-z0-9_-]{16,}\b/g, REDACTED_TOKEN);
  text = text.replace(/\bhf_[A-Za-z0-9]{20,}\b/g, REDACTED_TOKEN);

  // Sensitive query parameters in URLs
  text = text.replace(
    /([?&](?:api[_-]?key|access[_-]?token|auth[_-]?token|refresh[_-]?token|id[_-]?token|token|secret|password|client[_-]?secret|authorization|x-api-key|key)=)([^&#\s"']+)/gi,
    `$1${REDACTED_TOKEN}`,
  );

  // Header or key/value assignments containing secret fields
  text = text.replace(
    /(["']?(?:x-api-key|api[_-]?key|access[_-]?token|auth[_-]?token|refresh[_-]?token|client[_-]?secret|password|secret)["']?\s*[:=]\s*["']?)([^"'\s,;}\]&#]+)/gi,
    (match, prefix, value) => {
      if (value === REDACTED_TOKEN || value.startsWith('sk-' + REDACTED_TOKEN) || value === 'Bearer') {
        return match;
      }
      return `${prefix}${REDACTED_TOKEN}`;
    },
  );

  return text;
}

function stripWinLongPathPrefix(rawPath) {
  return String(rawPath)
    .replace(/^\\\\\?\\UNC\\/i, '\\\\')
    .replace(/^\\\\\?\\([A-Za-z]:)/, '$1');
}

function formatSafeLogPath(rawPath, options = {}) {
  if (!rawPath || typeof rawPath !== 'string') return '';
  const dataDir = options.dataDir !== undefined ? options.dataDir : DATA_DIR;
  const homeDir = options.homeDir !== undefined ? options.homeDir : os.homedir();
  const isWin = (options.platform || process.platform) === 'win32';
  const norm = (s) => (isWin ? s.toLowerCase() : s);
  const resolved = path.resolve(isWin ? stripWinLongPathPrefix(rawPath) : rawPath);

  if (dataDir) {
    const resolvedData = path.resolve(isWin ? stripWinLongPathPrefix(dataDir) : dataDir);
    if (norm(resolved) === norm(resolvedData)) return '<DATA_DIR>';
    if (isPathWithinDir(resolved, resolvedData, { platform: options.platform })) {
      return path.join('<DATA_DIR>', path.relative(resolvedData, resolved));
    }
  }
  if (homeDir) {
    const resolvedHome = path.resolve(isWin ? stripWinLongPathPrefix(homeDir) : homeDir);
    if (norm(resolved) === norm(resolvedHome)) return '<USER_HOME>';
    if (isPathWithinDir(resolved, resolvedHome, { platform: options.platform })) {
      return path.join('<USER_HOME>', path.relative(resolvedHome, resolved));
    }
  }
  return resolved;
}

function isUncOrDevicePath(rawPath) {
  if (typeof rawPath !== 'string') return true;
  const trimmed = rawPath.trim();
  if (!trimmed || trimmed.includes('\0')) return true;
  return /^\\\\/.test(trimmed) || /^\/\//.test(trimmed);
}

function isPathWithinDir(targetPath, baseDir, options = {}) {
  if (!targetPath || !baseDir || typeof targetPath !== 'string' || typeof baseDir !== 'string') {
    return false;
  }
  const isWin = (options.platform || process.platform) === 'win32';
  const cleanBase = isWin ? stripWinLongPathPrefix(baseDir) : baseDir;
  const cleanTarget = isWin ? stripWinLongPathPrefix(targetPath) : targetPath;
  const resolvedBase = path.resolve(cleanBase);
  const resolvedTarget = path.resolve(cleanTarget);
  const cmpBase = isWin ? resolvedBase.toLowerCase() : resolvedBase;
  const cmpTarget = isWin ? resolvedTarget.toLowerCase() : resolvedTarget;
  const rel = path.relative(cmpBase, cmpTarget);
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
}

function isAllowedRevealPath(targetPath, options = {}) {
  if (typeof targetPath !== 'string') return false;
  const trimmed = targetPath.trim();
  if (!trimmed || trimmed.includes('\0') || isUncOrDevicePath(trimmed)) return false;

  const resolved = path.resolve(trimmed);
  const allowedDirs = Array.isArray(options.allowedDirs)
    ? options.allowedDirs.filter((d) => typeof d === 'string' && d.trim())
    : [DATA_DIR, os.tmpdir(), ...userPickedDirs].filter((d) => typeof d === 'string' && d.trim());

  const withinAllowed = allowedDirs.some((dir) => isPathWithinDir(resolved, dir, options));
  if (!withinAllowed) return false;

  const checkExists = options.checkExists !== undefined ? Boolean(options.checkExists) : true;
  if (checkExists) {
    try {
      if (!fs.existsSync(resolved)) return false;
    } catch {
      return false;
    }
  }
  return true;
}

function isAllowedIpcSender(event, options = {}) {
  const senderUrl = (event && event.senderFrame && typeof event.senderFrame.url === 'string')
    ? event.senderFrame.url.trim()
    : '';
  if (!senderUrl) return false;
  if (isAllowedAppUrl(senderUrl, options)) return true;
  if (options.allowErrorPage) {
    if (senderUrl === 'about:blank' || senderUrl.startsWith('data:text/html')) {
      return true;
    }
  }
  return false;
}

function rotateLogIfNeeded(logFile, maxBytes = LOG_MAX_BYTES, maxBackups = LOG_RETENTION_BACKUPS) {
  try {
    if (!logFile || !fs.existsSync(logFile)) return false;
    const stat = fs.statSync(logFile);
    if (stat.size < maxBytes) return false;

    const keep = Math.max(1, Math.floor(maxBackups));
    const oldest = `${logFile}.${keep}`;
    if (fs.existsSync(oldest)) {
      fs.unlinkSync(oldest);
    }
    for (let i = keep - 1; i >= 1; i -= 1) {
      const src = `${logFile}.${i}`;
      const dst = `${logFile}.${i + 1}`;
      if (fs.existsSync(src)) {
        fs.renameSync(src, dst);
      }
    }
    fs.renameSync(logFile, `${logFile}.1`);
    return true;
  } catch {
    return false;
  }
}

function isSafeExternalUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== 'string') return false;
  try {
    const parsed = new URL(rawUrl.trim());
    return parsed.protocol === 'http:' || parsed.protocol === 'https:';
  } catch {
    return false;
  }
}

function extractOrigin(rawUrl) {
  if (!rawUrl || typeof rawUrl !== 'string') return null;
  try {
    const parsed = new URL(rawUrl.trim());
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
    return parsed.origin;
  } catch {
    return null;
  }
}

function isAllowedAppUrl(targetUrl, options = {}) {
  if (!targetUrl || typeof targetUrl !== 'string') return false;
  const effectiveBackendUrl = options.backendUrl !== undefined ? options.backendUrl : backendUrl;
  const effectiveDevMode = options.devMode !== undefined ? Boolean(options.devMode) : DEV_MODE;
  const effectiveDevUrl = options.frontendDevUrl !== undefined ? options.frontendDevUrl : FRONTEND_DEV_URL;

  let parsed;
  try {
    parsed = new URL(targetUrl.trim());
  } catch {
    return false;
  }

  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return false;
  }

  const allowedOrigins = new Set();
  const backendOrigin = extractOrigin(effectiveBackendUrl);
  if (backendOrigin) allowedOrigins.add(backendOrigin);
  if (effectiveDevMode) {
    const devOrigin = extractOrigin(effectiveDevUrl);
    if (devOrigin) allowedOrigins.add(devOrigin);
  }
  return allowedOrigins.has(parsed.origin);
}

function buildTargetUrlWithSplashFlag(baseUrl, splashShown) {
  try {
    const parsed = new URL(String(baseUrl || '').trim());
    if (splashShown) {
      parsed.searchParams.set('native_splash', '1');
    }
    return parsed.toString();
  } catch {
    return String(baseUrl || '');
  }
}

// ---- Crash recovery & snapshot helpers (pure / testable) ----

function evaluateCrashRecovery(historyTimestamps, nowMs = Date.now(), options = {}) {
  const windowMs = Math.max(1, Number(options.windowMs ?? CRASH_WINDOW_MS));
  const maxRetries = Math.max(0, Math.floor(Number(options.maxRetries ?? CRASH_MAX_RETRIES)));
  const baseDelayMs = Math.max(0, Number(options.baseDelayMs ?? CRASH_BACKOFF_BASE_MS));
  const recent = (Array.isArray(historyTimestamps) ? historyTimestamps : [])
    .filter((ts) => typeof ts === 'number' && Number.isFinite(ts) && ts >= nowMs - windowMs && ts <= nowMs);
  const previousCount = recent.length;

  if (previousCount >= maxRetries) {
    return {
      shouldRestart: false,
      retryAttempt: previousCount,
      maxRetries,
      delayMs: 0,
      nextHistory: recent,
      exhausted: true,
    };
  }

  const retryAttempt = previousCount + 1;
  const delayMs = baseDelayMs * Math.pow(2, previousCount);
  return {
    shouldRestart: true,
    retryAttempt,
    maxRetries,
    delayMs,
    nextHistory: [...recent, nowMs],
    exhausted: false,
  };
}

function readLogTailLines(logFile = LOG_FILE, maxLines = CRASH_LOG_TAIL_LINES) {
  const limit = Math.max(1, Math.floor(Number(maxLines) || CRASH_LOG_TAIL_LINES));
  try {
    if (!logFile || !fs.existsSync(logFile)) return [];
    const raw = fs.readFileSync(logFile, 'utf8');
    if (!raw.trim()) return [];
    const lines = raw.trimEnd().split(/\r?\n/);
    return lines.slice(-limit).map((line) => redactSensitive(line));
  } catch {
    return [];
  }
}

function writeCrashSnapshot(summary, options = {}) {
  const logDir = options.logDir !== undefined ? options.logDir : LOG_DIR;
  if (!logDir) return null;
  const logFile = options.logFile !== undefined ? options.logFile : LOG_FILE;
  const maxTailLines = Math.max(1, Math.floor(Number(options.maxTailLines ?? CRASH_LOG_TAIL_LINES)));
  const nowDate = options.now instanceof Date ? options.now : new Date();
  const timestamp = summary && summary.timestamp ? String(summary.timestamp) : nowDate.toISOString();
  const safeStamp = timestamp.replace(/[:.]/g, '-');
  const tailLines = Array.isArray(summary && summary.logTailLines)
    ? summary.logTailLines.slice(-maxTailLines).map((line) => redactSensitive(line))
    : readLogTailLines(logFile, maxTailLines);

  const safeDataDir = options.dataDir !== undefined ? options.dataDir : DATA_DIR;
  const safeHomeDir = options.homeDir !== undefined ? options.homeDir : os.homedir();
  const safeLogFile = formatSafeLogPath(logFile, {
    dataDir: safeDataDir,
    homeDir: safeHomeDir,
    platform: options.platform,
  });

  const payload = {
    schema: 'probelab.crash_snapshot.v1',
    timestamp,
    source: (summary && summary.source) ? String(summary.source) : 'backend',
    exit_code: (summary && summary.code !== undefined) ? summary.code : null,
    signal: (summary && summary.signal) ? String(summary.signal) : null,
    retry_count: Number((summary && summary.retryAttempt) ?? 0),
    max_retries: Number((summary && summary.maxRetries) ?? CRASH_MAX_RETRIES),
    window_ms: Number((summary && summary.windowMs) ?? CRASH_WINDOW_MS),
    exhausted: Boolean(summary && summary.exhausted),
    reason: redactSensitive((summary && summary.reason) || ''),
    platform: options.platform || process.platform,
    arch: process.arch,
    app_version: (options.appVersion !== undefined)
      ? options.appVersion
      : (app && typeof app.getVersion === 'function' ? app.getVersion() : null),
    log_file: safeLogFile,
    log_tail_line_count: tailLines.length,
    log_tail: redactSensitive(tailLines.join('\n')),
  };

  try {
    ensureDir(logDir);
    const snapshotName = `crash-snapshot-${safeStamp}.json`;
    const snapshotPath = path.join(logDir, snapshotName);
    fs.writeFileSync(snapshotPath, JSON.stringify(payload, null, 2) + '\n', { encoding: 'utf8' });
    return snapshotPath;
  } catch {
    return null;
  }
}

function clearBackendRestartTimer() {
  if (backendRestartTimer !== null) {
    clearTimeout(backendRestartTimer);
    backendRestartTimer = null;
  }
}

function validateDataDirPath(rawPath, options = {}) {
  if (typeof rawPath !== 'string') {
    return { ok: false, path: '', reason: 'data-dir 必须为字符串路径' };
  }
  const trimmed = rawPath.trim();
  if (!trimmed) {
    return { ok: false, path: '', reason: 'data-dir 不能为空字符串' };
  }
  if (/[\0\r\n]/.test(trimmed)) {
    return { ok: false, path: '', reason: 'data-dir 含非法控制字符或 NUL 字节' };
  }
  if (isUncOrDevicePath(trimmed)) {
    return { ok: false, path: '', reason: 'data-dir 不允许使用 UNC 或设备路径' };
  }
  const platform = options.platform || process.platform;
  if (platform === 'win32' && /^[A-Za-z]:(?![\\/])/.test(trimmed)) {
    return { ok: false, path: '', reason: 'data-dir 不允许使用盘符相对路径' };
  }
  const segments = trimmed.split(/[\\/]+/);
  if (segments.includes('..')) {
    return { ok: false, path: '', reason: 'data-dir 不允许包含路径穿越片段 (..)' };
  }
  const cwd = options.cwd || process.cwd();
  const normalized = path.resolve(cwd, trimmed);
  if (!normalized || normalized.includes('\0') || !path.isAbsolute(normalized)) {
    return { ok: false, path: '', reason: 'data-dir 无法规范化为绝对路径' };
  }
  return { ok: true, path: normalized, reason: '' };
}

function extractDataDirFromArgv(argv = []) {
  const list = Array.isArray(argv) ? argv : [];
  let found = false;
  let raw = '';
  let missingValue = false;

  for (let i = 0; i < list.length; i += 1) {
    const arg = list[i];
    if (typeof arg !== 'string') continue;
    if (arg === '--data-dir') {
      found = true;
      const next = list[i + 1];
      if (typeof next !== 'string' || !next.trim() || next.startsWith('--')) {
        raw = '';
        missingValue = true;
      } else {
        raw = next;
        missingValue = false;
        i += 1;
      }
      continue;
    }
    if (arg.startsWith('--data-dir=')) {
      found = true;
      raw = arg.slice('--data-dir='.length);
      missingValue = !raw.trim();
    }
  }

  return { found, raw, missingValue };
}

// ---- Paths & logging ----

function resolveDataDir(options = {}) {
  const argv = Array.isArray(options.argv) ? options.argv : process.argv;
  const env = options.env || process.env;
  const appObj = options.app !== undefined ? options.app : app;
  const cwd = options.cwd || process.cwd();
  const platform = options.platform || process.platform;
  const onWarning = typeof options.onWarning === 'function' ? options.onWarning : null;
  let warning = '';

  const parsedArg = extractDataDirFromArgv(argv);
  if (parsedArg.found) {
    if (parsedArg.missingValue) {
      warning = '已忽略无效的 --data-dir 启动参数：缺少目录路径或为空';
    } else {
      const checked = validateDataDirPath(parsedArg.raw, { cwd, platform });
      if (checked.ok) {
        if (options.recordWarning !== false && options.argv === undefined) {
          dataDirOverrideWarning = '';
        }
        return checked.path;
      }
      warning = `已忽略无效的 --data-dir 启动参数：${checked.reason}`;
    }
  }

  const explicitEnv = (env.PROBELAB_DATA_DIR || env.DEEPLAB_DATA_DIR || '').trim();
  if (explicitEnv) {
    const checkedEnv = validateDataDirPath(explicitEnv, { cwd, platform });
    if (checkedEnv.ok) {
      if (warning && onWarning) onWarning(warning);
      if (options.recordWarning !== false && options.argv === undefined) {
        dataDirOverrideWarning = warning;
      }
      return checkedEnv.path;
    }
    warning = warning
      ? `${warning}；同时已忽略无效的 PROBELAB_DATA_DIR：${checkedEnv.reason}`
      : `已忽略无效的 PROBELAB_DATA_DIR：${checkedEnv.reason}`;
  }

  if (warning && onWarning) onWarning(warning);
  if (options.recordWarning !== false && options.argv === undefined) {
    dataDirOverrideWarning = warning;
  }

  if (appObj && typeof appObj.getPath === 'function') {
    return path.join(appObj.getPath('userData'), 'data');
  }
  return path.join(cwd, 'data');
}

const DATA_DIR = IS_ELECTRON_MAIN ? resolveDataDir() : '';
const LOG_DIR = DATA_DIR ? path.join(DATA_DIR, 'desktop-logs') : '';
const LOG_FILE = LOG_DIR ? path.join(LOG_DIR, 'probelab-desktop.log') : '';
const RUNTIME_STATE_FILE = DATA_DIR ? path.join(DATA_DIR, 'desktop-runtime.json') : '';

function ensureDir(dir) {
  if (!dir) return;
  try {
    fs.mkdirSync(dir, { recursive: true });
  } catch {
    // ignore
  }
}

function appendLog(line) {
  if (!LOG_FILE) return;
  const safeLine = redactSensitive(line);
  const entry = `[${new Date().toISOString()}] ${safeLine}\n`;
  try {
    ensureDir(LOG_DIR);
    rotateLogIfNeeded(LOG_FILE, LOG_MAX_BYTES, LOG_RETENTION_BACKUPS);
    fs.appendFileSync(LOG_FILE, entry, { encoding: 'utf8' });
  } catch {
    // ignore logging failure
  }
}

function readLogTail(maxLines = 40, logFile = LOG_FILE) {
  try {
    if (!logFile || !fs.existsSync(logFile)) return '（暂无日志输出）';
    const lines = readLogTailLines(logFile, maxLines);
    if (!lines.length) return '（暂无日志输出）';
    return redactSensitive(lines.join('\n'));
  } catch {
    return '（日志读取失败）';
  }
}

function writeRuntimeState(extra = {}) {
  if (!RUNTIME_STATE_FILE || !app) return;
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
      native_splash_shown: nativeSplashShown,
      updated_at: new Date().toISOString(),
      ...extra,
    };
    fs.writeFileSync(RUNTIME_STATE_FILE, JSON.stringify(payload, null, 2) + '\n', 'utf8');
  } catch {
    // ignore
  }
}

function removeRuntimeState() {
  if (!RUNTIME_STATE_FILE) return;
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

function notifyRenderer(channel, payload) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  try {
    if (!mainWindow.webContents.isDestroyed()) {
      mainWindow.webContents.send(channel, payload);
    }
  } catch {
    // ignore IPC send failure when renderer is gone
  }
}

function processBackendUnexpectedExit(detail, code, signal, deps = {}) {
  const nowMs = typeof deps.nowMs === 'number' ? deps.nowMs : Date.now();
  const timestamp = typeof deps.timestamp === 'string' ? deps.timestamp : new Date(nowMs).toISOString();
  const safeDetail = redactSensitive(detail);
  const history = Array.isArray(deps.history) ? deps.history : backendCrashHistory;
  const windowMs = deps.windowMs ?? CRASH_WINDOW_MS;
  const maxRetries = deps.maxRetries ?? CRASH_MAX_RETRIES;
  const baseDelayMs = deps.baseDelayMs ?? CRASH_BACKOFF_BASE_MS;
  const logDir = deps.logDir !== undefined ? deps.logDir : LOG_DIR;
  const logFile = deps.logFile !== undefined ? deps.logFile : LOG_FILE;
  const logTailLines = readLogTailLines(logFile, deps.maxTailLines ?? CRASH_LOG_TAIL_LINES);
  const logTail = redactSensitive(logTailLines.join('\n'));

  const decision = evaluateCrashRecovery(history, nowMs, { windowMs, maxRetries, baseDelayMs });
  if (deps.history === undefined) {
    backendCrashHistory = decision.nextHistory;
  }

  const baseSummary = {
    source: 'backend',
    detail: safeDetail,
    reason: safeDetail,
    code: code === undefined ? null : code,
    signal: signal || null,
    retryAttempt: decision.retryAttempt,
    maxRetries: decision.maxRetries,
    windowMs,
    willAutoRetry: decision.shouldRestart,
    exhausted: decision.exhausted,
    retryDelayMs: decision.delayMs,
    logFile,
    logTailLines,
    logTail,
    timestamp,
    snapshotFile: null,
  };

  if (decision.exhausted) {
    baseSummary.snapshotFile = writeCrashSnapshot(baseSummary, {
      logDir,
      logFile,
      dataDir: deps.dataDir,
      homeDir: deps.homeDir,
      platform: deps.platform,
      appVersion: deps.appVersion,
      maxTailLines: deps.maxTailLines ?? CRASH_LOG_TAIL_LINES,
      now: new Date(nowMs),
    });
  }

  const payload = {
    source: baseSummary.source,
    detail: baseSummary.detail,
    reason: baseSummary.reason,
    code: baseSummary.code,
    signal: baseSummary.signal,
    retryAttempt: baseSummary.retryAttempt,
    maxRetries: baseSummary.maxRetries,
    willAutoRetry: baseSummary.willAutoRetry,
    exhausted: baseSummary.exhausted,
    retryDelayMs: baseSummary.retryDelayMs,
    snapshotFile: baseSummary.snapshotFile,
    logFile: baseSummary.logFile,
    logTailLineCount: logTailLines.length,
    logTail: baseSummary.logTail,
    timestamp: baseSummary.timestamp,
  };

  if (deps.history === undefined) {
    lastCrashSummary = payload;
  }

  const writeStateFn = deps.writeRuntimeStateFn || writeRuntimeState;
  const notifyFn = deps.notifyFn || notifyRenderer;
  const showErrorFn = deps.showErrorFn || ((msg, summary) => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      void loadUrlIntoWindow(mainWindow, buildErrorHtml(msg, summary), true).catch(() => {});
    }
  });
  const logFn = deps.logFn || appendLog;
  const scheduleFn = deps.scheduleFn || ((fn, delayMs) => {
    clearBackendRestartTimer();
    backendRestartTimer = setTimeout(() => {
      backendRestartTimer = null;
      fn();
    }, delayMs);
    return backendRestartTimer;
  });
  const restartFn = deps.restartFn || (() => {
    if (!isQuitting && !startingBackend) {
      void bootBackendAndNavigate();
    }
  });

  if (decision.shouldRestart) {
    const delaySec = Math.max(1, Math.round(decision.delayMs / 1000));
    logFn(
      `[backend:recovery] Unexpected exit (${safeDetail}); scheduling auto-restart ${decision.retryAttempt}/${decision.maxRetries} in ${decision.delayMs}ms.`,
    );
    writeStateFn({ status: 'backend_restarting', error: safeDetail, crash: payload });
    notifyFn('probelab:backendCrashed', payload);
    showErrorFn(
      `本地科研引擎运行期间意外退出（${safeDetail}）。系统将在 ${delaySec} 秒后自动尝试第 ${decision.retryAttempt}/${decision.maxRetries} 次恢复；也可点击下方按钮立即重启或查看日志。`,
      payload,
    );
    scheduleFn(restartFn, decision.delayMs);
  } else {
    const snapshotHint = baseSummary.snapshotFile
      ? `崩溃快照已保存至 ${path.basename(baseSummary.snapshotFile)}。`
      : '未能写入崩溃快照文件，请查看本地日志。';
    logFn(
      `[backend:recovery] Auto-restart halted after ${decision.retryAttempt}/${decision.maxRetries} attempts in ${Math.round(windowMs / 1000)}s window. snapshot=${formatSafeLogPath(baseSummary.snapshotFile || '')}`,
    );
    writeStateFn({ status: 'backend_crashed', error: safeDetail, crash: payload });
    notifyFn('probelab:backendCrashed', payload);
    showErrorFn(
      `本地科研引擎在 ${Math.round(windowMs / 1000)} 秒内多次意外退出（已达自动恢复上限 ${decision.retryAttempt}/${decision.maxRetries} 次）。已停止自动重启，${snapshotHint}请打开日志目录排查后点击“重新启动引擎”。`,
      payload,
    );
  }

  return {
    decision,
    payload,
    nextHistory: decision.nextHistory,
  };
}

function handleUnexpectedBackendExit(detail, code, signal) {
  return processBackendUnexpectedExit(detail, code, signal);
}

function startBackendProcess(port) {
  clearBackendRestartTimer();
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

  appendLog(`Spawning backend: ${formatSafeLogPath(command)} (cwd=${formatSafeLogPath(cwd)})`);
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
    lastExitInfo = redactSensitive(err.message);
    appendLog(`[backend:error] ${err.message}`);
  });
  proc.on('exit', (code, signal) => {
    const detail = `exit code=${code}, signal=${signal || 'none'}`;
    appendLog(`[backend:exit] ${detail}`);
    const isActiveBackend = backendProc === proc;
    if (isActiveBackend) backendProc = null;
    if (!isQuitting && isActiveBackend) {
      lastExitInfo = detail;
      if (!startingBackend) {
        handleUnexpectedBackendExit(detail, code, signal);
      }
    }
  });

  backendProc = proc;
  writeRuntimeState({ status: 'starting' });
  return { proc, url };
}

function isProcessAlive(pid) {
  if (!pid || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

function isLoopbackUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== 'string') return false;
  try {
    const parsed = new URL(rawUrl.trim());
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return false;
    const host = parsed.hostname.toLowerCase();
    return host === '127.0.0.1' || host === 'localhost' || host === '::1' || host === '[::1]';
  } catch {
    return false;
  }
}

function sendLoopbackShutdownSignal(shutdownUrl, timeoutMs = SHUTDOWN_HTTP_TIMEOUT_MS) {
  if (!isLoopbackUrl(shutdownUrl)) return Promise.resolve(false);
  return new Promise((resolve) => {
    let settled = false;
    const finish = (ok) => {
      if (settled) return;
      settled = true;
      resolve(Boolean(ok));
    };
    let req;
    try {
      const parsed = new URL(shutdownUrl.trim());
      req = http.request(
        {
          protocol: parsed.protocol,
          hostname: parsed.hostname,
          port: parsed.port || undefined,
          path: `${parsed.pathname}${parsed.search}`,
          method: 'POST',
          headers: { 'Content-Length': '0' },
          timeout: Math.max(50, Number(timeoutMs) || SHUTDOWN_HTTP_TIMEOUT_MS),
        },
        (res) => {
          res.resume();
          finish(res.statusCode >= 200 && res.statusCode < 300);
        },
      );
      req.on('error', () => finish(false));
      req.on('timeout', () => {
        req.destroy();
        finish(false);
      });
      req.end();
    } catch {
      if (req) {
        try { req.destroy(); } catch { /* ignore */ }
      }
      finish(false);
    }
  });
}

function cleanupProcHandles(proc) {
  if (!proc) return;
  for (const stream of [proc.stdin, proc.stdout, proc.stderr]) {
    if (!stream) continue;
    if (typeof stream.removeAllListeners === 'function') {
      try { stream.removeAllListeners(); } catch { /* ignore */ }
    }
    if (typeof stream.destroy === 'function') {
      try {
        if (!stream.destroyed) stream.destroy();
      } catch {
        // ignore
      }
    }
  }
  if (typeof proc.unref === 'function') {
    try { proc.unref(); } catch { /* ignore */ }
  }
}

function waitForProcExit(proc, pid, timeoutMs, pollMs, isAliveFn) {
  return new Promise((resolve) => {
    if (proc.exitCode !== null || proc.signalCode != null || !isAliveFn(pid)) {
      resolve(true);
      return;
    }
    let settled = false;
    let pollTimer = null;
    let timeoutTimer = null;
    const cleanup = () => {
      if (pollTimer) clearInterval(pollTimer);
      if (timeoutTimer) clearTimeout(timeoutTimer);
      if (typeof proc.removeListener === 'function') {
        proc.removeListener('exit', onExit);
      }
    };
    const finish = (exited) => {
      if (settled) return;
      settled = true;
      cleanup();
      resolve(exited);
    };
    const onExit = () => finish(true);
    if (typeof proc.once === 'function') {
      proc.once('exit', onExit);
    }
    pollTimer = setInterval(() => {
      if (proc.exitCode !== null || proc.signalCode != null || !isAliveFn(pid)) {
        finish(true);
      }
    }, pollMs);
    timeoutTimer = setTimeout(() => {
      finish(proc.exitCode !== null || proc.signalCode != null || !isAliveFn(pid));
    }, Math.max(0, timeoutMs));
  });
}

function stopProcessTreeGracefully(proc, options = {}) {
  const rawGrace = options.graceTimeoutMs !== undefined
    ? options.graceTimeoutMs
    : (options.timeoutMs !== undefined ? options.timeoutMs : SHUTDOWN_TIMEOUT_MS);
  const graceTimeoutMs = Math.max(0, Number(rawGrace));
  const pollMs = Math.max(5, Number(options.pollMs ?? 50));
  const platform = options.platform || process.platform;
  const killFn = options.killFn || ((pid, sig) => process.kill(pid, sig));
  const spawnFn = options.spawnFn || spawn;
  const spawnSyncFn = options.spawnSyncFn || spawnSync;
  const isAliveFn = options.isAliveFn || isProcessAlive;
  const httpTimeoutMs = Math.max(50, Math.min(SHUTDOWN_HTTP_TIMEOUT_MS, Number(options.shutdownHttpTimeoutMs ?? graceTimeoutMs) || SHUTDOWN_HTTP_TIMEOUT_MS));

  if (!proc || proc.exitCode !== null || proc.signalCode != null || !proc.pid) {
    cleanupProcHandles(proc);
    return Promise.resolve({ stopped: true, forced: false });
  }
  const pid = proc.pid;
  const hasExited = () => proc.exitCode !== null || proc.signalCode != null;

  const tryHttpShutdown = async () => {
    if (typeof options.requestShutdownFn === 'function') {
      try {
        return Boolean(await options.requestShutdownFn(pid, httpTimeoutMs));
      } catch {
        return false;
      }
    }
    if (options.shutdownUrl && isLoopbackUrl(options.shutdownUrl)) {
      return sendLoopbackShutdownSignal(options.shutdownUrl, httpTimeoutMs);
    }
    return false;
  };

  const forceKillWindows = () => new Promise((resolve) => {
    const tryNodeKill = () => {
      try {
        killFn(pid, 'SIGKILL');
      } catch {
        // ignore if already exited or unavailable
      }
      try {
        return !isAliveFn(pid);
      } catch {
        return false;
      }
    };
    try {
      const killer = spawnFn('taskkill', ['/PID', String(pid), '/T', '/F'], {
        windowsHide: true,
        stdio: 'ignore',
      });
      let settled = false;
      const finish = (stopped) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        if (killer && typeof killer.unref === 'function') {
          try { killer.unref(); } catch { /* ignore */ }
        }
        resolve(Boolean(stopped));
      };
      const timer = setTimeout(() => {
        finish(tryNodeKill());
      }, Math.max(250, graceTimeoutMs));
      if (killer && typeof killer.once === 'function') {
        killer.once('exit', (code) => {
          if (code === 0) {
            finish(true);
            return;
          }
          let alive = false;
          try {
            alive = Boolean(isAliveFn(pid));
          } catch {
            alive = true;
          }
          if (!alive) {
            finish(true);
            return;
          }
          finish(tryNodeKill());
        });
        killer.once('error', () => {
          try {
            spawnSyncFn('taskkill', ['/PID', String(pid), '/T', '/F'], {
              windowsHide: true,
              stdio: 'ignore',
            });
          } catch {
            // ignore
          }
          finish(tryNodeKill());
        });
      } else {
        finish(tryNodeKill());
      }
    } catch {
      resolve(tryNodeKill());
    }
  });

  return (async () => {
    const httpAccepted = await tryHttpShutdown();
    if (httpAccepted) {
      const exitedAfterHttp = await waitForProcExit(proc, pid, graceTimeoutMs, pollMs, isAliveFn);
      if (exitedAfterHttp || hasExited()) {
        cleanupProcHandles(proc);
        return { stopped: true, forced: false };
      }
    }

    if (platform === 'win32') {
      if (!httpAccepted && !hasExited()) {
        let softExitCode = null;
        let softFailed = false;
        let procExitedDuringSoft = false;
        const onSoftProcExit = () => { procExitedDuringSoft = true; };
        if (typeof proc.once === 'function') {
          proc.once('exit', onSoftProcExit);
        }

        await new Promise((resolve) => {
          let settled = false;
          const finishSoft = () => {
            if (settled) return;
            settled = true;
            clearTimeout(softTimer);
            if (softKiller && typeof softKiller.unref === 'function') {
              try { softKiller.unref(); } catch { /* ignore */ }
            }
            resolve();
          };
          let softKiller = null;
          const softTimer = setTimeout(finishSoft, Math.max(50, graceTimeoutMs));
          try {
            softKiller = spawnFn('taskkill', ['/PID', String(pid), '/T'], {
              windowsHide: true,
              stdio: 'ignore',
            });
            if (softKiller && typeof softKiller.once === 'function') {
              softKiller.once('exit', (code) => {
                softExitCode = code;
                if (code !== 0) softFailed = true;
                finishSoft();
              });
              softKiller.once('error', () => {
                softFailed = true;
                finishSoft();
              });
            } else {
              softFailed = true;
              finishSoft();
            }
          } catch {
            softFailed = true;
            finishSoft();
          }
        });

        if (typeof proc.removeListener === 'function') {
          proc.removeListener('exit', onSoftProcExit);
        }

        if (procExitedDuringSoft || hasExited()) {
          cleanupProcHandles(proc);
          return { stopped: true, forced: false };
        }
        // Only wait out the grace window when soft taskkill succeeded
        if (!softFailed && softExitCode === 0) {
          const exitedSoftly = await waitForProcExit(proc, pid, graceTimeoutMs, pollMs, isAliveFn);
          if (exitedSoftly || hasExited()) {
            cleanupProcHandles(proc);
            return { stopped: true, forced: false };
          }
        }
      }

      if (hasExited()) {
        cleanupProcHandles(proc);
        return { stopped: true, forced: false };
      }
      const stopped = await forceKillWindows();
      cleanupProcHandles(proc);
      return { stopped, forced: true };
    }

    // POSIX: SIGTERM -> bounded wait -> SIGKILL
    if (!httpAccepted) {
      try {
        killFn(pid, 'SIGTERM');
      } catch {
        cleanupProcHandles(proc);
        return { stopped: true, forced: false };
      }
      const exitedGracefully = await waitForProcExit(proc, pid, graceTimeoutMs, pollMs, isAliveFn);
      if (exitedGracefully || hasExited()) {
        cleanupProcHandles(proc);
        return { stopped: true, forced: false };
      }
    }

    if (!hasExited()) {
      try {
        killFn(pid, 'SIGKILL');
      } catch {
        // already exited
      }
    }
    cleanupProcHandles(proc);
    return { stopped: true, forced: true };
  })();
}

async function stopBackendProcessTree() {
  clearBackendRestartTimer();
  const proc = backendProc;
  backendProc = null;
  if (!proc || proc.exitCode !== null || !proc.pid) {
    cleanupProcHandles(proc);
    removeRuntimeState();
    return;
  }
  const pid = proc.pid;
  appendLog(`Stopping backend process tree (pid=${pid}, graceTimeoutMs=${SHUTDOWN_TIMEOUT_MS})...`);
  try {
    const shutdownUrl = process.env.PROBELAB_BACKEND_SHUTDOWN_URL && isLoopbackUrl(process.env.PROBELAB_BACKEND_SHUTDOWN_URL)
      ? process.env.PROBELAB_BACKEND_SHUTDOWN_URL
      : '';
    const result = await stopProcessTreeGracefully(proc, {
      graceTimeoutMs: SHUTDOWN_TIMEOUT_MS,
      shutdownUrl,
    });
    if (result.forced) {
      appendLog(`Backend process (pid=${pid}) required forced termination.`);
    }
  } catch (err) {
    appendLog(`Backend stop error: ${err instanceof Error ? err.message : String(err)}`);
  } finally {
    removeRuntimeState();
  }
}

// ---- Inline native loading & error diagnostic screens ----

function themeColors(darkOverride = undefined) {
  const dark = typeof darkOverride === 'boolean'
    ? darkOverride
    : Boolean(nativeTheme && nativeTheme.shouldUseDarkColors);
  return dark
    ? {
        dark: true,
        bg: '#111114',
        bgRgb: '17,17,20',
        card: '#19191f',
        border: '#2d2d35',
        text: '#f0f0f4',
        muted: '#9a9aa4',
        accent: '#ededf2',
        accentFg: '#141418',
        track: '#26262e',
        fill: '#ededf2',
        dotRgb: '226,226,235',
      }
    : {
        dark: false,
        bg: '#faf8f2',
        bgRgb: '250,248,242',
        card: '#f3efe6',
        border: '#e7e2d5',
        text: '#1f1e1b',
        muted: '#6c6960',
        accent: '#1f1e1b',
        accentFg: '#faf8f2',
        track: '#e8e3d6',
        fill: '#1f1e1b',
        dotRgb: '31,30,27',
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

function buildErrorHtml(message, crashSummary = lastCrashSummary, darkOverride = undefined) {
  const c = themeColors(darkOverride);
  const tailRaw = (crashSummary && typeof crashSummary.logTail === 'string' && crashSummary.logTail.trim())
    ? crashSummary.logTail
    : readLogTail(CRASH_LOG_TAIL_LINES);
  const tail = escapeHtml(redactSensitive(tailRaw));
  const safeMsg = escapeHtml(redactSensitive(message));
  const safeExit = lastExitInfo ? `（${escapeHtml(redactSensitive(lastExitInfo))}）` : '';
  const snapshotLine = crashSummary && crashSummary.snapshotFile
    ? `<div class="meta">崩溃快照：${escapeHtml(crashSummary.snapshotFile)}</div>`
    : '';
  const retryLine = crashSummary && typeof crashSummary.retryAttempt === 'number'
    ? `<div class="meta">恢复统计：${crashSummary.retryAttempt}/${crashSummary.maxRetries ?? CRASH_MAX_RETRIES} 次（退出码 ${escapeHtml(String(crashSummary.code ?? '未知'))}，信号 ${escapeHtml(String(crashSummary.signal ?? 'none'))}）</div>`
    : '';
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
    <h1>本地科研引擎未能正常运行</h1>
    <p>${safeMsg}${safeExit}</p>
    ${retryLine}
    ${snapshotLine}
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
    nativeSplashShown = true;
    setSplashProgress(18, '正在准备...');
    await stopBackendProcessTree();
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
    const baseTarget = DEV_MODE ? FRONTEND_DEV_URL : url;
    const target = buildTargetUrlWithSplashFlag(baseTarget, nativeSplashShown);
    await loadUrlIntoWindow(mainWindow, target, false);
  } catch (err) {
    const msg = redactSensitive(err instanceof Error ? err.message : String(err));
    appendLog(`Boot failed: ${msg}`);
    writeRuntimeState({ status: 'error', error: msg });
    await loadUrlIntoWindow(mainWindow, buildErrorHtml(msg), true);
  } finally {
    startingBackend = false;
  }
}

function isHeadlessEnvironment(env = process.env, argv = process.argv, platform = process.platform) {
  const args = Array.isArray(argv) ? argv : [];
  if (args.includes('--headless')) return true;
  if (env && (env.PROBELAB_NO_TRAY === '1' || env.PROBELAB_HEADLESS === '1' || env.CI === 'true')) {
    return true;
  }
  if (platform === 'linux' && !(env && (env.DISPLAY || env.WAYLAND_DISPLAY))) {
    return true;
  }
  return false;
}

function buildTrayMenuTemplate(actions = {}) {
  return [
    {
      label: '显示 / 恢复主窗口',
      click: typeof actions.showWindow === 'function' ? actions.showWindow : () => {},
    },
    {
      label: '打开数据与日志目录',
      click: typeof actions.openDataDir === 'function' ? actions.openDataDir : () => {},
    },
    {
      label: '重启本地科研引擎',
      click: typeof actions.restartBackend === 'function' ? actions.restartBackend : () => {},
    },
    { type: 'separator' },
    {
      label: '安全退出',
      click: typeof actions.quit === 'function' ? actions.quit : () => {},
    },
  ];
}

function createSystemTray(options = {}) {
  const env = options.env || process.env;
  const argv = options.argv !== undefined ? options.argv : process.argv;
  const platform = options.platform || process.platform;
  const logFn = typeof options.logger === 'function' ? options.logger : appendLog;

  if (isHeadlessEnvironment(env, argv, platform)) {
    logFn('[tray] Skipped system tray initialization in headless/CI environment.');
    return null;
  }

  const TrayClass = options.TrayClass !== undefined ? options.TrayClass : Tray;
  const MenuClass = options.MenuClass !== undefined ? options.MenuClass : Menu;
  const nativeImageLib = options.nativeImageLib !== undefined ? options.nativeImageLib : nativeImage;
  if (typeof TrayClass !== 'function' || !MenuClass || typeof MenuClass.buildFromTemplate !== 'function') {
    logFn('[tray] Tray API unavailable; continuing without system tray.');
    return null;
  }

  const iconPath = options.iconPath !== undefined ? options.iconPath : getIconPath();
  if (!iconPath || !fs.existsSync(iconPath)) {
    logFn('[tray] Tray icon not found; continuing without system tray.');
    return null;
  }

  let trayImage = iconPath;
  if (nativeImageLib && typeof nativeImageLib.createFromPath === 'function') {
    try {
      const loaded = nativeImageLib.createFromPath(iconPath);
      if (!loaded || (typeof loaded.isEmpty === 'function' && loaded.isEmpty())) {
        logFn('[tray] Tray icon image is empty; continuing without system tray.');
        return null;
      }
      trayImage = loaded;
    } catch (err) {
      logFn(`[tray] Failed to load tray icon: ${err instanceof Error ? err.message : String(err)}`);
      return null;
    }
  }

  try {
    const tray = new TrayClass(trayImage);
    const actions = options.actions || {};
    if (typeof tray.setToolTip === 'function') {
      tray.setToolTip('ProbeLab');
    }
    if (typeof tray.setContextMenu === 'function') {
      const menu = MenuClass.buildFromTemplate(buildTrayMenuTemplate(actions));
      tray.setContextMenu(menu);
    }
    if (typeof tray.on === 'function' && typeof actions.showWindow === 'function') {
      tray.on('double-click', actions.showWindow);
    }
    return tray;
  } catch (err) {
    logFn(`[tray] System tray initialization degraded: ${err instanceof Error ? err.message : String(err)}`);
    return null;
  }
}

function destroySystemTray(trayRef = appTray) {
  if (!trayRef) return false;
  let destroyed = false;
  try {
    const alreadyDestroyed = typeof trayRef.isDestroyed === 'function' && trayRef.isDestroyed();
    if (!alreadyDestroyed && typeof trayRef.destroy === 'function') {
      trayRef.destroy();
      destroyed = true;
    }
  } catch {
    destroyed = false;
  } finally {
    if (trayRef === appTray) {
      appTray = null;
    }
  }
  return destroyed;
}

function showOrCreateMainWindow() {
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    if (typeof mainWindow.show === 'function') mainWindow.show();
    if (typeof mainWindow.focus === 'function') mainWindow.focus();
    return;
  }
  createMainWindow();
  if (backendUrl) {
    const baseTarget = DEV_MODE ? FRONTEND_DEV_URL : backendUrl;
    void loadUrlIntoWindow(mainWindow, buildTargetUrlWithSplashFlag(baseTarget, nativeSplashShown), false);
  } else {
    void bootBackendAndNavigate();
  }
}

function triggerManualBackendRestart() {
  clearBackendRestartTimer();
  backendCrashHistory = [];
  return bootBackendAndNavigate();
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
    if (isSafeExternalUrl(url)) {
      void shell.openExternal(url);
    }
    return { action: 'deny' };
  });

  win.webContents.on('will-navigate', (event, url) => {
    if (!isAllowedAppUrl(url)) {
      event.preventDefault();
      if (isSafeExternalUrl(url)) {
        void shell.openExternal(url);
      } else {
        appendLog(`[nav:blocked] ${url}`);
      }
    }
  });

  win.webContents.on('render-process-gone', (_event, details) => {
    const reason = (details && details.reason) ? String(details.reason) : 'unknown';
    const exitCode = (details && details.exitCode !== undefined) ? details.exitCode : 'unknown';
    const timestamp = new Date().toISOString();
    appendLog(`[renderer:gone] reason=${reason}, exitCode=${exitCode}`);
    const crashPayload = { source: 'renderer', reason, exitCode, logFile: LOG_FILE, timestamp };
    writeRuntimeState({ status: 'renderer_gone', error: `renderer ${reason}`, crash: crashPayload });
    if (!isQuitting && reason !== 'clean-exit' && !win.isDestroyed()) {
      void loadUrlIntoWindow(
        win,
        buildErrorHtml(`界面渲染进程异常终止（${reason}, exitCode=${exitCode}）。可点击下方按钮恢复工作区。`),
        true,
      ).catch(() => {});
    }
  });

  win.on('closed', () => {
    if (mainWindow === win) mainWindow = null;
  });

  mainWindow = win;
  return win;
}

// ---- Electron IPC & single-instance lifecycle ----

function registerIpcHandlers() {
  ipcMain.handle('deeplab:pickDirectory', async (event) => {
    if (!isAllowedIpcSender(event)) {
      appendLog('[ipc:blocked] deeplab:pickDirectory from unauthorized sender');
      throw new Error('Unauthorized IPC sender');
    }
    const win = mainWindow || BrowserWindow.getFocusedWindow();
    const res = await dialog.showOpenDialog(win, {
      properties: ['openDirectory', 'createDirectory'],
    });
    if (res.canceled || !res.filePaths[0]) return null;
    const picked = path.resolve(res.filePaths[0]);
    userPickedDirs.add(picked);
    return picked;
  });

  ipcMain.on('deeplab:revealPath', (event, targetPath) => {
    if (!isAllowedIpcSender(event)) {
      appendLog('[ipc:blocked] deeplab:revealPath from unauthorized sender');
      return;
    }
    if (!isAllowedRevealPath(targetPath)) {
      appendLog('[ipc:blocked] deeplab:revealPath rejected disallowed target path');
      return;
    }
    shell.showItemInFolder(path.resolve(targetPath.trim()));
  });

  ipcMain.handle('probelab:getRuntimeInfo', (event) => {
    if (!isAllowedIpcSender(event)) {
      appendLog('[ipc:blocked] probelab:getRuntimeInfo from unauthorized sender');
      throw new Error('Unauthorized IPC sender');
    }
    return {
      platform: process.platform,
      arch: process.arch,
      appVersion: app.getVersion(),
      isPackaged: app.isPackaged,
      dataDir: DATA_DIR,
      logFile: LOG_FILE,
      logDir: LOG_DIR,
      backendUrl,
      nativeSplashShown,
      trayActive: Boolean(appTray),
      dataDirOverrideWarning: dataDirOverrideWarning || null,
      lastCrash: lastCrashSummary,
    };
  });

  ipcMain.handle('probelab:getSplashState', (event) => {
    if (!isAllowedIpcSender(event)) {
      appendLog('[ipc:blocked] probelab:getSplashState from unauthorized sender');
      throw new Error('Unauthorized IPC sender');
    }
    return {
      nativeSplashShown,
    };
  });

  ipcMain.handle('probelab:retryBackend', async (event) => {
    if (!isAllowedIpcSender(event, { allowErrorPage: true })) {
      appendLog('[ipc:blocked] probelab:retryBackend from unauthorized sender');
      throw new Error('Unauthorized IPC sender');
    }
    await triggerManualBackendRestart();
  });

  ipcMain.on('probelab:openLogDir', (event) => {
    if (!isAllowedIpcSender(event, { allowErrorPage: true })) {
      appendLog('[ipc:blocked] probelab:openLogDir from unauthorized sender');
      return;
    }
    ensureDir(LOG_DIR);
    void shell.openPath(LOG_DIR);
  });
}

function bootstrapElectronApp() {
  registerIpcHandlers();

  const gotLock = app.requestSingleInstanceLock();
  if (!gotLock) {
    app.quit();
    return;
  }

  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    appendLog(`ProbeLab Desktop v${app.getVersion()} starting (packaged=${app.isPackaged}, dataDir=${formatSafeLogPath(DATA_DIR)})`);
    if (dataDirOverrideWarning) {
      appendLog(`[config:warn] ${dataDirOverrideWarning}`);
    }
    buildAppMenu();
    createMainWindow();
    appTray = createSystemTray({
      actions: {
        showWindow: () => showOrCreateMainWindow(),
        openDataDir: () => {
          ensureDir(LOG_DIR || DATA_DIR);
          void shell.openPath(DATA_DIR);
        },
        restartBackend: () => {
          showOrCreateMainWindow();
          void triggerManualBackendRestart();
        },
        quit: () => {
          isQuitting = true;
          clearBackendRestartTimer();
          app.quit();
        },
      },
    });
    await bootBackendAndNavigate();

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) {
        showOrCreateMainWindow();
      }
    });
  });

  app.on('before-quit', (event) => {
    isQuitting = true;
    clearBackendRestartTimer();
    if (quitCleanupDone || !backendProc) {
      destroySystemTray();
      removeRuntimeState();
      return;
    }
    event.preventDefault();
    void stopBackendProcessTree().finally(() => {
      destroySystemTray();
      quitCleanupDone = true;
      app.quit();
    });
  });

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') {
      isQuitting = true;
      clearBackendRestartTimer();
      app.quit();
    }
  });

  for (const sig of ['SIGINT', 'SIGTERM']) {
    process.on(sig, () => {
      isQuitting = true;
      clearBackendRestartTimer();
      void stopBackendProcessTree().finally(() => {
        destroySystemTray();
        quitCleanupDone = true;
        app.quit();
      });
    });
  }
}

if (IS_ELECTRON_MAIN && require.main === module) {
  bootstrapElectronApp();
}

module.exports = {
  LOG_MAX_BYTES,
  LOG_MAX_BACKUPS,
  LOG_RETENTION_BACKUPS,
  SHUTDOWN_TIMEOUT_MS,
  CRASH_WINDOW_MS,
  CRASH_MAX_RETRIES,
  CRASH_BACKOFF_BASE_MS,
  CRASH_LOG_TAIL_LINES,
  REDACTED_TOKEN,
  redactSensitive,
  rotateLogIfNeeded,
  isSafeExternalUrl,
  isAllowedAppUrl,
  isUncOrDevicePath,
  isPathWithinDir,
  isAllowedRevealPath,
  isAllowedIpcSender,
  formatSafeLogPath,
  buildTargetUrlWithSplashFlag,
  evaluateCrashRecovery,
  readLogTailLines,
  writeCrashSnapshot,
  processBackendUnexpectedExit,
  validateDataDirPath,
  extractDataDirFromArgv,
  resolveDataDir,
  isLoopbackUrl,
  sendLoopbackShutdownSignal,
  stopProcessTreeGracefully,
  themeColors,
  buildLoadingHtml,
  buildErrorHtml,
  isHeadlessEnvironment,
  buildTrayMenuTemplate,
  createSystemTray,
  destroySystemTray,
};
