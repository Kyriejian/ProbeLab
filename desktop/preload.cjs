const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('deeplabDesktop', {
  pickDirectory: () => ipcRenderer.invoke('deeplab:pickDirectory'),
  revealPath: (targetPath) => ipcRenderer.send('deeplab:revealPath', targetPath),
});
