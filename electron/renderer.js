const REFRESH_MS = 30_000;
const updated = document.querySelector('#updated');
const mode = document.querySelector('#mode');
const connection = document.querySelector('#connection');
const countNodes = [...document.querySelectorAll('[data-count]')];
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
    for (const node of countNodes) {
      const count = result.counts[node.dataset.count];
      node.textContent = `${count}건`;
      node.classList.toggle('has-failures', node.dataset.count === 'publish_failed' && count > 0);
      node.classList.toggle('has-new-articles', node.dataset.count === 'new_articles' && Number.parseInt(count, 10) > 0);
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
      if (await window.editorial.open(link.dataset.open)) return;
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
