import './style.css';
import { desktopControls } from './desktop.js';
import { request } from './api/client.js';
import { articleList } from './articles/list.js';
import { review } from './review/review.js';
import { glossary } from './glossary/glossary.js';
import { progressList } from './progress/progress.js';
import { showGuide } from './guide.js';
import { confirmNavigation, escapeHtml as e, messageOf } from './ui.js';

const app = document.querySelector('#app');
let health;
let activeView;
let loadError;
let activeHash;

function route() {
  if (activeHash !== undefined && activeHash !== location.hash && confirmNavigation && !confirmNavigation()) {
    history.replaceState(null, '', activeHash || location.pathname + location.search);
    return;
  }
  // 플로팅 창의 '검토 대기' 주소. 날짜 제한 없이 승인 대기 기사를 보여 준다.
  if (location.hash === '#/review') history.replaceState(null, '', '#/progress?stage=review');
  activeHash = location.hash;
  activeView?.abort();
  activeView = new AbortController();
  const { signal } = activeView;
  const [path, query] = location.hash.slice(1).split('?');
  const article = /^\/articles\/([\w-]+)$/.exec(path);
  const glossaryPage = path === '/glossary';
  const watchPage = path === '/watch';
  const guidePage = path === '/guide';
  const progressPage = path === '/progress';
  const fromProgress = !!article && new URLSearchParams(query).get('from') === 'progress';

  app.querySelectorAll('nav a').forEach((link) => {
    const selected = link.hash === '#/progress' ? progressPage || fromProgress
      : link.hash === '#/' ? !glossaryPage && !guidePage && !progressPage && !fromProgress
        : link.hash === location.hash;
    if (selected) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  const guideButton = app.querySelector('.guide-button');
  if (guidePage) guideButton.setAttribute('aria-current', 'page');
  else guideButton.removeAttribute('aria-current');

  const workspace = document.querySelector('#workspace');
  if (guidePage) {
    showGuide(workspace);
    mountDesktopSetup(workspace.querySelector('[data-guide-desktop]'));
    if (new URLSearchParams(query).get('section') === 'desktop') {
      workspace.querySelector('#guide-desktop-title').focus();
    }
    return;
  }
  if (loadError) {
    workspace.innerHTML = `<section class="panel connection"><h1>API 연결 확인</h1>
      <p class="error" role="alert">${e(loadError)}</p><button id="reconnect">다시 연결</button></section>`;
    workspace.querySelector('#reconnect').onclick = connect;
    return;
  }
  if (!health) {
    workspace.innerHTML = '<p class="connection" role="status">API 연결을 확인하는 중입니다.</p>';
    return;
  }

  const view = article ? review(workspace, article[1], signal, fromProgress)
    : glossaryPage ? glossary(workspace, health, signal)
      : progressPage ? progressList(workspace, signal, new URLSearchParams(query))
        : articleList(workspace, watchPage ? 'watch' : 'search', signal, new URLSearchParams(query));

  Promise.resolve(view).catch((error) => {
    if (signal.aborted) return;
    workspace.innerHTML = `<section class="panel connection"><h1>요청을 완료하지 못했습니다</h1>
      <p class="error" role="alert">${e(messageOf(error))}</p><a href="#/">기사 목록</a></section>`;
  });
}

async function connect() {
  health = undefined;
  loadError = undefined;
  route();
  try {
    health = await request('/health');
    const banner = app.querySelector('#sample-banner');
    banner.hidden = health.mode !== 'sample';
    const badge = app.querySelector('#connection-mode');
    badge.textContent = health.mode === 'sample' ? '샘플 API 연결' : '실제 API 연결';
    badge.classList.add('connected');
  } catch (error) {
    loadError = messageOf(error);
  }
  route();
}

app.innerHTML = `
  <header class="topbar">
    <div class="topbar-inner">
      <a href="#/" class="brand"><span class="brand-icon" aria-hidden="true">S</span>
        <span>기사 편집실<small>서강대학교</small></span></a>
      <nav aria-label="주 메뉴">
        <a href="#/">기사 검색</a><a href="#/progress">현재 진행상황</a>
        <a href="#/glossary">용어 관리</a>
      </nav>
      <div class="topbar-tools">
        <a class="button secondary guide-button" href="#/guide">사용 설명서</a>
        <button id="desktop-toggle" class="secondary desktop-toggle" type="button" role="switch"
          aria-label="플로팅 창" aria-checked="false" aria-describedby="desktop-notice" disabled>
          플로팅 창 <span data-desktop-badge></span>
        </button>
        <span class="connection-mode" id="connection-mode">연결 확인 중</span></div>
    </div>
  </header>
  <p class="page-width desktop-notice" id="desktop-notice" role="status" hidden>
    <span></span> <a href="#/guide?section=desktop" hidden>플로팅 창 설정 안내</a>
  </p>
  <div id="sample-banner" class="sample-banner" hidden><div class="page-width">
    <strong>샘플 모드</strong><span>샘플 데이터로 동작을 확인합니다. 실제 수집·번역·게시는 실행되지 않습니다.</span>
  </div></div>
  <main id="workspace" tabindex="-1" class="page-width"></main>
`;

window.addEventListener('hashchange', route);
document.querySelector('.skip').addEventListener('click', (event) => {
  event.preventDefault();
  document.querySelector('#workspace').focus();
});
const mountDesktopSetup = desktopControls(document.querySelector('#desktop-toggle'), document.querySelector('#desktop-notice'));
connect();
