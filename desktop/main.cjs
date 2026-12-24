const { app, BrowserWindow, dialog, ipcMain, shell } = require('electron');
const { spawn } = require('node:child_process');
const path = require('node:path');
const http = require('node:http');

const BACKEND_PORT = Number(process.env.PROBELAB_PORT || process.env.DEEPLAB_PORT || 8765);
const DEV_MODE = process.argv.includes('--dev');
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`;
const FRONTEND_DEV_URL = 'http://127.0.0.1:5173';

let backendProc = null;
let mainWindow = null;

function waitForBackend(timeoutMs = 20000) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    const ping = () => {
      const req = http.get(`${BACKEND_URL}/api/health`, (res) => {
        res.resume();
        if (res.statusCode === 200) return resolve();
        retry();
      });
      req.on('error', retry);
      req.setTimeout(1500, () => {
        req.destroy();
        retry();
      });
    };
    const retry = () => {
      if (Date.now() - start > timeoutMs) {
        return reject(new Error('Backend did not become healthy in time.'));
      }
      setTimeout(ping, 400);
    };
    ping();
  });
}

function startBackend() {
  const repoRoot = path.resolve(__dirname, '..');
  const venvPy = process.platform === 'win32'
    ? path.join(repoRoot, 'backend', '.venv', 'Scripts', 'python.exe')
    : path.join(repoRoot, 'backend', '.venv', 'bin', 'python');
  const pythonBin = process.env.DEEPLAB_PYTHON || venvPy;

  backendProc = spawn(
    pythonBin,
    ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', String(BACKEND_PORT)],
    {
      cwd: path.join(repoRoot, 'backend'),
      env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
      windowsHide: true,
      stdio: 'ignore',
    },
  );
  backendProc.on('exit', () => {
    backendProc = null;
  });
}

async function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1024,
    minHeight: 680,
    title: 'ProbeLab · 科研智能工作台',
    backgroundColor: '#ffffff',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('http://') || url.startsWith('https://')) {
      shell.openExternal(url);
    }
    return { action: 'deny' };
  });

  const targetUrl = DEV_MODE ? FRONTEND_DEV_URL : BACKEND_URL;
  await mainWindow.loadURL(targetUrl);
}

ipcMain.handle('deeplab:pickDirectory', async () => {
  const res = await dialog.showOpenDialog(mainWindow, {
    properties: ['openDirectory', 'createDirectory'],
  });
  return res.canceled ? null : res.filePaths[0] || null;
});

ipcMain.on('deeplab:revealPath', (_, targetPath) => {
  if (typeof targetPath === 'string' && targetPath.trim()) {
    shell.showItemInFolder(targetPath);
  }
});

app.whenReady().then(async () => {
  try {
    await waitForBackend(1200);
  } catch {
    startBackend();
    await waitForBackend(25000);
  }
  await createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (backendProc) {
    try {
      backendProc.kill();
    } catch (_) {}
  }
  if (process.platform !== 'darwin') app.quit();
});
