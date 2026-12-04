const REFRESH_MS = 30_000;
const updated = document.querySelector('#updated');
const mode = document.querySelector('#mode');
const connection = document.querySelector('#connection');
const countNodes = [...document.querySelectorAll('[data-count]')];
const newArticles = document.querySelector('#new-articles');
const koreanTime = new Intl.DateTimeFormat('en-US', {
  timeZone: 'Asia/Seoul',
  month: 'numeric',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
});
let refreshing = false;
let offline = false;

async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const result = await window.editorial.overview();
    if (!result.ok) throw new Error('집계 연결 실패');
    // 신규 기사는 건수 대신, 웹앱의 신규 기사 화면을 마지막으로 본 뒤 새로 발견한 기사가 있는지만 표시한다
    newArticles.textContent = result.hasNew ? 'NEW' : '—';
    newArticles.setAttribute('aria-label', result.hasNew ? '새 기사 있음' : '새 기사 없음');
    newArticles.classList.toggle('new-badge', result.hasNew);
    newArticles.classList.toggle('none', !result.hasNew);
    for (const node of countNodes) {
      const count = result.counts[node.dataset.count];
      node.textContent = `${count}건`;
      node.classList.toggle('has-failures', node.dataset.count === 'problem' && count > 0);
    }
    const time = new Date(result.updatedAt);
    updated.textContent = `마지막 갱신 ${koreanTime.format(time).replace(',', '')}`;
    updated.title = '한국 시각 (KST)';
    mode.hidden = result.mode !== 'sample';
    offline = false;
    connection.textContent = '';
  } catch {
    offline = true;
    connection.textContent = '서버 연결 끊김';
  } finally {
    refreshing = false;
  }
}

for (const link of document.querySelectorAll('[data-open]')) {
  link.addEventListener('click', async (event) => {
    event.preventDefault();
    try {
      if (await window.editorial.open(link.dataset.open)) {
        // 신규 기사 화면을 열면 웹앱이 확인 기록을 남기므로, 잠시 뒤 NEW 배지를 지운다
        if (link.dataset.open === 'news') window.setTimeout(refresh, 3000);
        return;
      }
    } catch {
      // 기본 브라우저가 열리지 않으면 아래 메시지를 표시한다.
    }
    connection.textContent = offline ? '서버 연결 끊김 · 브라우저 열기 실패' : '브라우저를 열 수 없습니다.';
  });
}

for (const button of document.querySelectorAll('[data-window]')) {
  button.addEventListener('click', () => window.editorial.windowAction(button.dataset.window));
}

refresh();
window.addEventListener('focus', refresh);
window.setInterval(refresh, REFRESH_MS);
