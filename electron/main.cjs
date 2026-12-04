const { app, BrowserWindow, dialog, ipcMain, screen, shell } = require('electron');
const path = require('node:path');
const { SCHEME, parseLink, connectDesktop } = require('./connection.cjs');
const embedded = require('./embedded.cjs');

// 앱 안에 서버가 들어 있으면(데스크톱 앱) 서버·메인 창·플로팅 창을 함께 띄운다.
// 아니면 예전처럼 따로 켠 API 서버와 브라우저 웹앱에 붙는 플로팅 창만 띄운다.
const EMBEDDED = embedded.isEmbedded();
if (EMBEDDED) embedded.prepare();

const WINDOW_WIDTH = 360;
const WINDOW_HEIGHT = 306;
const ARTICLE_LIMIT = 200;
// 진행상황 단계별 상태. 웹앱 현재 진행상황(webapp/src/progress/progress.js의 groups)과 같게 유지한다.
// missing(홈페이지에서 사라진 게시 글)은 서버 /progress가 WordPress를 확인해 정한다.
const STAGES = {
  translating: ['queued', 'running'],
  review: ['review', 'publishing'],
  published: ['published'],
  problem: ['translate_failed', 'interrupted', 'publish_failed', 'publish_unknown', 'missing'],
};

function baseUrl(option, fallback) {
  const url = new URL(process.env[option] || fallback);
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) {
    throw new Error(`${option}에 HTTP 또는 HTTPS 주소를 입력해 주세요.`);
  }
  url.pathname = url.pathname.replace(/\/?$/, '/');
  url.search = '';
  url.hash = '';
  return url;
}

let api = EMBEDDED ? null : baseUrl('EDITORIAL_API_URL', 'http://127.0.0.1:8000');
const website = baseUrl('EDITORIAL_WEB_URL', 'http://127.0.0.1:5173');
const routes = new Map([
  ['home', '#/'],
  ['news', '#/watch'],
  ...Object.keys(STAGES).map((stage) => [stage, `#/progress?stage=${stage}`]),
]);
let desktopApp;

let panel;
let panelReady = false;
let desktop;
let pairing = false;

async function requestPage(route) {
  if (!api) throw new Error('서버가 아직 시작되지 않았습니다.');
  const response = await fetch(new URL(route, api), {
    cache: 'no-store',
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) throw new Error('API 응답을 확인할 수 없습니다.');
  return { data: await response.json(), mode: response.headers.get('X-GY-Mode') };
}

async function overview() {
  try {
    const [progress, found] = await Promise.all([
      requestPage('progress'),
      requestPage(`watch/new?today=true&limit=${ARTICLE_LIMIT}`),
    ]);
    if (progress.mode !== found.mode || !['live', 'sample'].includes(progress.mode)) {
      throw new Error('서버 실행 모드를 확인할 수 없습니다.');
    }
    const { articles } = progress.data;
    if (!Array.isArray(articles) || typeof found.data.has_unseen !== 'boolean') {
      throw new Error('서버 집계 형식을 확인할 수 없습니다.');
    }
    const counts = Object.fromEntries(Object.entries(STAGES).map(
      ([stage, states]) => [stage, articles.filter((item) => states.includes(item?.state)).length],
    ));
    return {
      ok: true,
      hasNew: found.data.has_unseen,
      counts,
      mode: progress.mode,
      updatedAt: new Date().toISOString(),
    };
  } catch {
    return { ok: false };
  }
}

function createPanel() {
  if (panel) {
    if (panel.isMinimized()) panel.restore();
    panel.focus();
    return;
  }
  const area = screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workArea;
  panel = new BrowserWindow({
    title: '서강 기사 편집실',
    width: WINDOW_WIDTH,
    height: WINDOW_HEIGHT,
    minWidth: 290,
    minHeight: 286,
    x: area.x + Math.max(0, area.width - WINDOW_WIDTH - 18),
    y: area.y + 18,
    alwaysOnTop: true,
    frame: false,
    resizable: true,
    show: false,
    backgroundColor: '#ffffff',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  panel.once('ready-to-show', () => {
    panel.show();
    panelReady = true;
    desktopApp?.panelChanged();
  });
  panel.on('closed', () => {
    panel = undefined;
    panelReady = false;
    desktopApp?.panelChanged();
  });
  panel.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  panel.webContents.on('will-navigate', (event) => event.preventDefault());
  panel.loadFile(path.join(__dirname, 'index.html'));
}

ipcMain.handle('editorial:overview', (event) => {
  if (event.sender === panel?.webContents) return overview();
  return { ok: false };
});

ipcMain.handle('editorial:open', async (event, destination) => {
  const route = routes.get(destination);
  if (event.sender !== panel?.webContents || !route) return false;
  if (EMBEDDED) return desktopApp.navigate(route); // 앱의 메인 창에서 연다
  try {
    await shell.openExternal(new URL(route, website).href);
    return true;
  } catch {
    return false;
  }
});

ipcMain.on('editorial:window', (event, action) => {
  if (event.sender !== panel?.webContents) return;
  if (action === 'minimize') panel.minimize();
  if (action === 'close') panel.close();
});

async function handleLink(command) {
  if (command?.action !== 'pair' || desktop.matches(command.token)) {
    createPanel();
    return;
  }
  if (pairing) return;
  pairing = true;
  try {
    const { response } = await dialog.showMessageBox({
      type: 'question', title: '서강 기사 편집실',
      message: '웹앱에 이 플로팅 창을 연결할까요?',
      detail: `${website.origin}에서 플로팅 창을 켜고 끌 수 있습니다.`,
      buttons: ['취소', '연결'], defaultId: 0, cancelId: 0,
    });
    if (response === 1) {
      desktop.pair(command.token);
      createPanel();
    } else if (!panel) app.quit();
  } catch {
    dialog.showErrorBox('플로팅 창 연결 오류', '연결 정보를 저장할 수 없습니다. 앱을 다시 열고 연결해 주세요.');
    if (!panel) app.quit();
  } finally {
    pairing = false;
  }
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else if (EMBEDDED) {
  desktopApp = require('./desktop-app.cjs').start({
    setApi: (url) => {
      api = url ? new URL(url) : null;
    },
    panel: { open: createPanel, close: () => panel?.close(), isOpen: () => !!panel },
  });
} else {
  let initialLink = process.argv.map(parseLink).find(Boolean);
  function acceptLink(command) {
    if (desktop) void handleLink(command);
    else initialLink = command || initialLink;
  }
  app.on('open-url', (event, url) => {
    event.preventDefault();
    const command = parseLink(url);
    if (command) acceptLink(command);
  });
  app.on('second-instance', (_event, args) => acceptLink(args.map(parseLink).find(Boolean)));
  app.whenReady().then(() => {
    if (app.isPackaged) app.setAsDefaultProtocolClient(SCHEME);
    desktop = connectDesktop({
      directory: app.getPath('userData'), origin: website.origin,
      status: () => panelReady, stop: () => app.quit(),
    });
    void handleLink(initialLink);
  });
  app.on('will-quit', () => desktop?.close());
  app.on('window-all-closed', () => app.quit());
}
