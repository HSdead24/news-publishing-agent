const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('editorial', {
  overview: () => ipcRenderer.invoke('editorial:overview'),
  open: (destination) => ipcRenderer.invoke('editorial:open', destination),
  windowAction: (action) => ipcRenderer.send('editorial:window', action),
});
