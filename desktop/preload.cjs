const { contextBridge, ipcRenderer } = require('electron');

const desktopBridge = Object.freeze({
  pickDirectory: () => ipcRenderer.invoke('deeplab:pickDirectory'),
  revealPath: (targetPath) => ipcRenderer.send('deeplab:revealPath', targetPath),
  getRuntimeInfo: () => ipcRenderer.invoke('probelab:getRuntimeInfo'),
  retryBackend: () => ipcRenderer.invoke('probelab:retryBackend'),
  openLogDir: () => ipcRenderer.send('probelab:openLogDir'),
});

// Preserve backward-compatibility with existing frontend window.deeplabDesktop calls
contextBridge.exposeInMainWorld('deeplabDesktop', desktopBridge);
contextBridge.exposeInMainWorld('probelabDesktop', desktopBridge);
