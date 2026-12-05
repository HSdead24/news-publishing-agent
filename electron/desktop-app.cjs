// 서버를 품은 데스크톱 앱의 창·메뉴: 시작 화면 → 메인 창(웹앱) + 플로팅 창, 설정 창.
const { app, BrowserWindow, Menu, dialog, ipcMain, shell } = require('electron');
const { once } = require('node:events');
const path = require('node:path');
const embedded = require('./embedded.cjs');

const webPreferences = {
  preload: path.join(__dirname, 'app-preload.cjs'),
  contextIsolation: true,
  nodeIntegration: false,
  sandbox: true,
};

/**
 * @param {{ setApi: (url: string | null) => void,
 *           panel: { open: () => void, close: () => void, isOpen: () => boolean } }} hooks
 */
function start({ setApi, panel }) {
  let main;
  let settingsWindow;
  let starting = false;
  let quitting = false;

  const fromMain = (event) => !!main && event.sender === main.webContents;
  const fromSettings = (event) => !!settingsWindow && event.sender === settingsWindow.webContents;

  function openExternal(url) {
    try {
      const target = new URL(url);
      if (['http:', 'https:', 'mailto:'].includes(target.protocol)) void shell.openExternal(target.href);
    } catch {
      // 잘못된 주소는 열지 않는다
    }
  }

  function createMain() {
    main = new BrowserWindow({
      title: '서강 기사 편집실', width: 1280, height: 860, minWidth: 900, minHeight: 600,
      show: false, backgroundColor: '#ffffff', webPreferences,
    });
    main.once('ready-to-show', () => main.show());
    main.on('close', (event) => {
      if (quitting || starting || !embedded.apiUrl()) return;
      event.preventDefault();
      main.hide();
      if (!panel.isOpen()) panel.open();
    });
    main.on('closed', () => {
      main = undefined;
      if (!settingsWindow) app.quit();
    });
    // 게시글·원문 링크는 앱 안이 아니라 기본 브라우저로 연다
    main.webContents.setWindowOpenHandler(({ url }) => {
      openExternal(url);
      return { action: 'deny' };
    });
    main.webContents.on('will-navigate', (event, url) => {
      if (url.startsWith(`${embedded.WEB_ORIGIN}/`) || url.startsWith('file:')) return;
      event.preventDefault();
      openExternal(url);
    });
  }

  function showMain() {
    if (!main) return;
    if (main.isMinimized()) main.restore();
    main.show();
    main.focus();
  }

  async function showStatus(state, message, previousSettings) {
    if (!main) createMain();
    await main.loadFile(path.join(__dirname, 'startup.html'), { query: { state, message } });
    if (quitting) return;
    showMain();
    if (previousSettings && settingsWindow === previousSettings) {
      const closed = once(previousSettings, 'closed');
      settingsWindow = undefined;
      previousSettings.close();
      await closed;
    }
  }

  async function launch(previousSettings) {
    if (starting || quitting) return;
    starting = true;
    panel.close();
    setApi(null);
    try {
      const settings = embedded.loadSettings();
      const builtin = embedded.usesBuiltinWordPress(settings);
      const serverMessage = '서버를 시작하는 중입니다. 처음 실행할 때는 1분 정도 걸릴 수 있습니다.';
      await showStatus('loading', builtin
        ? '시험용 WordPress를 준비하는 중입니다. 처음 실행할 때는 1분 정도 걸릴 수 있습니다.'
        : serverMessage, previousSettings);
      if (quitting) return;
      let site = null;
      if (builtin) {
        site = await embedded.startWordPress();
        if (quitting) return;
        await showStatus('loading', serverMessage);
      } else {
        await embedded.stopWordPress();
      }
      if (quitting) return;
      const { apiUrl } = await embedded.startServer(settings, site);
      if (quitting) return;
      setApi(apiUrl);
      if (!main) createMain();
      await main.loadURL(`${embedded.WEB_ORIGIN}/`);
      panel.open();
    } catch (error) {
      if (!quitting) await showStatus('error', error.message, previousSettings);
    } finally {
      starting = false;
    }
  }

  function openSettings() {
    if (settingsWindow) {
      settingsWindow.focus();
      return;
    }
    settingsWindow = new BrowserWindow({
      title: '설정 · 서강 기사 편집실', width: 640, height: 820, minWidth: 520, minHeight: 560,
      show: false, backgroundColor: '#ffffff', autoHideMenuBar: true, webPreferences,
    });
    settingsWindow.once('ready-to-show', () => settingsWindow.show());
    settingsWindow.webContents.setWindowOpenHandler(({ url }) => {
      openExternal(url);
      return { action: 'deny' };
    });
    settingsWindow.webContents.on('will-navigate', (event) => event.preventDefault());
    settingsWindow.on('closed', () => {
      settingsWindow = undefined;
      if (!main) app.quit(); // 처음 설정을 저장하지 않고 닫으면 종료
    });
    void settingsWindow.loadFile(path.join(__dirname, 'settings.html'));
  }

  function navigate(hash) {
    if (!main || !embedded.apiUrl()) return false;
    void main.webContents.executeJavaScript(`location.hash = ${JSON.stringify(hash)}`);
    showMain();
    return true;
  }

  function togglePanel() {
    if (!embedded.apiUrl()) return false;
    if (panel.isOpen()) panel.close();
    else panel.open();
    return panel.isOpen();
  }

  function openTestWordPress() {
    const url = embedded.wordpressUrl();
    if (url) {
      openExternal(url);
      return;
    }
    void dialog.showMessageBox({
      type: 'info', message: '시험용 WordPress가 꺼져 있습니다.',
      detail: '설정에서 실제 모드와 \'앱 안의 시험용 WordPress\'를 고르면 앱이 켤 때 함께 켭니다.',
    });
  }

  function buildMenu() {
    const mac = process.platform === 'darwin';
    const settingsItem = { label: '설정…', accelerator: 'CmdOrCtrl+,', click: openSettings };
    const template = [
      mac ? {
        label: app.name,
        submenu: [
          { role: 'about', label: '서강 기사 편집실 정보' }, { type: 'separator' }, settingsItem, { type: 'separator' },
          { role: 'hide', label: '가리기' }, { role: 'hideOthers', label: '기타 가리기' }, { role: 'unhide', label: '모두 보기' },
          { type: 'separator' }, { role: 'quit', label: '종료' },
        ],
      } : { label: '파일', submenu: [settingsItem, { type: 'separator' }, { role: 'quit', label: '종료' }] },
      {
        label: '편집',
        submenu: [
          { role: 'undo', label: '실행 취소' }, { role: 'redo', label: '다시 실행' }, { type: 'separator' },
          { role: 'cut', label: '잘라내기' }, { role: 'copy', label: '복사' }, { role: 'paste', label: '붙여넣기' },
          { role: 'selectAll', label: '모두 선택' },
        ],
      },
      {
        label: '보기',
        submenu: [
          { label: '플로팅 창 켜기/끄기', accelerator: 'CmdOrCtrl+Shift+F', click: togglePanel },
          { type: 'separator' },
          { role: 'reload', label: '새로고침' }, { role: 'resetZoom', label: '실제 크기' },
          { role: 'zoomIn', label: '확대' }, { role: 'zoomOut', label: '축소' }, { type: 'separator' },
          { role: 'togglefullscreen', label: '전체 화면' },
          ...(app.isPackaged ? [] : [{ role: 'toggleDevTools', label: '개발자 도구' }]),
        ],
      },
      {
        label: '도움말',
        submenu: [
          { label: '사용 설명서', click: () => navigate('#/guide') },
          { label: '시험용 WordPress 열기', click: openTestWordPress },
          { type: 'separator' },
          { label: '데이터 폴더 열기', click: () => shell.openPath(embedded.folders().root) },
          { label: '로그 폴더 열기', click: () => shell.openPath(embedded.folders().logs) },
        ],
      },
    ];
    Menu.setApplicationMenu(Menu.buildFromTemplate(template));
  }

  // --- 창과 주고받는 요청 ------------------------------------------------
  ipcMain.on('desktop:api-url', (event) => {
    event.returnValue = fromMain(event) ? embedded.apiUrl() : '';
  });
  ipcMain.handle('desktop:panel-toggle', (event) => (fromMain(event) ? togglePanel() : false));
  ipcMain.handle('desktop:panel-state', (event) => (fromMain(event) ? panel.isOpen() : false));
  ipcMain.on('desktop:open-settings', (event) => {
    if (fromMain(event)) openSettings();
  });
  ipcMain.on('desktop:open-logs', (event) => {
    if (fromMain(event) || fromSettings(event)) void shell.openPath(embedded.folders().logs);
  });
  ipcMain.on('desktop:retry', (event) => {
    if (fromMain(event)) void launch();
  });
  ipcMain.handle('desktop:settings-get', (event) => (fromSettings(event) ? embedded.publicSettings() : null));
  ipcMain.handle('desktop:wp-check', async (event, values) => {
    if (!fromSettings(event)) return { ok: false, message: '' };
    try {
      return await embedded.checkWordPress(values);
    } catch (error) {
      return { ok: false, message: error.message };
    }
  });
  ipcMain.handle('desktop:settings-save', (event, values) => {
    if (!fromSettings(event)) return { ok: false, message: '' };
    if (starting || quitting) return { ok: false, message: '앱이 준비된 뒤 다시 시도해 주세요.' };
    try {
      embedded.saveSettings(values);
    } catch (error) {
      return { ok: false, message: error.message };
    }
    void launch(settingsWindow);
    return { ok: true };
  });

  function focusApp() {
    if (quitting) return;
    if (settingsWindow) settingsWindow.focus();
    else showMain();
  }

  app.on('second-instance', focusApp);
  app.on('activate', focusApp);
  app.on('before-quit', (event) => {
    if (quitting) return;
    event.preventDefault();
    quitting = true;
    panel.close();
    void Promise.allSettled([embedded.stopServer(), embedded.stopWordPress()]).finally(() => app.quit());
  });

  app.whenReady().then(() => {
    embedded.serveWebapp();
    buildMenu();
    let configured = false;
    try {
      configured = !!embedded.loadSettings();
    } catch {
      // 설정 파일이 손상되었으면 설정 화면에서 다시 저장받는다
    }
    if (configured) void launch();
    else openSettings(); // 처음 실행: 설정부터
  });

  // 숨은 메인 창을 다시 열어 두 창이 모두 사라지는 상황을 막는다.
  function panelChanged() {
    if (!main || main.isDestroyed()) return;
    const open = panel.isOpen();
    main.webContents.send('desktop:panel-changed', open);
    if (!open && !starting && !quitting && !main.isVisible()) showMain();
  }

  return { navigate, panelChanged };
}

module.exports = { start };
