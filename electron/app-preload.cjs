// 데스크톱 앱의 메인 창(웹앱·시작 화면)과 설정 창에 주는 기능.
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('editorialDesktop', {
  // 내장 서버 주소. 웹앱(webapp/src/api/client.js)이 이 주소로 API를 부른다.
  apiUrl: ipcRenderer.sendSync('desktop:api-url'),
  togglePanel: () => ipcRenderer.invoke('desktop:panel-toggle'),
  panelOpen: () => ipcRenderer.invoke('desktop:panel-state'),
  onPanelChange: (callback) => ipcRenderer.on('desktop:panel-changed', (_event, open) => callback(open === true)),
  openSettings: () => ipcRenderer.send('desktop:open-settings'),
  openLogs: () => ipcRenderer.send('desktop:open-logs'),
  retry: () => ipcRenderer.send('desktop:retry'),
  getSettings: () => ipcRenderer.invoke('desktop:settings-get'),
  saveSettings: (values) => ipcRenderer.invoke('desktop:settings-save', values),
  checkWordPress: (values) => ipcRenderer.invoke('desktop:wp-check', values),
});
