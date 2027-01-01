const { contextBridge, ipcRenderer } = require('electron');

function subscribe(channel, callback) {
  if (typeof callback !== 'function') return () => {};
  const handler = (_event, payload) => callback(payload);
  ipcRenderer.on(channel, handler);
  return () => {
    ipcRenderer.removeListener(channel, handler);
  };
}

const desktopBridge = Object.freeze({
  pickDirectory: () => ipcRenderer.invoke('deeplab:pickDirectory'),
  revealPath: (targetPath) => ipcRenderer.send('deeplab:revealPath', targetPath),
  getRuntimeInfo: () => ipcRenderer.invoke('probelab:getRuntimeInfo'),
  getSplashState: () => ipcRenderer.invoke('probelab:getSplashState'),
  retryBackend: () => ipcRenderer.invoke('probelab:retryBackend'),
  openLogDir: () => ipcRenderer.send('probelab:openLogDir'),
  onBackendCrashed: (callback) => subscribe('probelab:backendCrashed', callback),
  onRendererGone: (callback) => subscribe('probelab:rendererGone', callback),
});

// Expose canonical ProbeLab bridge and preserve backward-compatible DeepLab alias
contextBridge.exposeInMainWorld('probelabDesktop', desktopBridge);
contextBridge.exposeInMainWorld('deeplabDesktop', desktopBridge);
