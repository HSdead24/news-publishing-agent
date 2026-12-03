import { request } from '../api/client.js';
import { canRepublish, checkPosts, confirmRepublish, missingNote, noApprovedNote, republish } from '../review/republish.js';
import { publishState, recordFor } from '../review/storage.js';
import { boards, escapeHtml as e, httpUrl, koreanTime, messageOf, report } from '../ui.js';

const REFRESH_MS = 3000;
const states = {
  queued: ['번역 대기', 'amber'], running: ['번역 중', 'amber'],
  translate_failed: ['번역 실패', 'red'], interrupted: ['번역 중단', 'red'],
  review: ['승인 대기', 'blue'], publishing: ['게시 중', 'amber'], publish_failed: ['게시 실패', 'red'],
  publish_unknown: ['게시 결과 확인 필요', 'amber'], published: ['게시 완료', 'green'],
  missing: ['홈페이지에 없음', 'red'],
};
// [주소의 stage 값, 버튼 글자, 해당 상태, 비었을 때 안내]
const groups = [
  ['', '전체', Object.keys(states), ''],
  ['translating', '번역 중', ['queued', 'running'], '번역 중인 기사가 없습니다.'],
  ['review', '승인 대기', ['review', 'publishing'], '승인 대기 중인 기사가 없습니다.'],
  ['published', '게시 완료', ['published'], '확인할 게시 완료 기사가 없습니다.'],
  ['problem', '실패·확인 필요', ['translate_failed', 'interrupted', 'publish_failed', 'publish_unknown', 'missing'], '실패했거나 확인이 필요한 기사가 없습니다.'],
];
let lastHash = '#/progress';

/** 기사에서 돌아올 때 보던 단계와 정렬을 그대로 보여 주기 위한 주소 */
export function progressHash() {
  return lastHash;
}

// 승인·확인 항목은 브라우저에도 저장되므로, 서버에 아직 없는 내용은 브라우저 기록으로 보탠다.
// 게시 상태는 list.js와 같은 기준(publishState)을 쓴다.
function withLocalRecord(item, posts) {
  const record = recordFor(item.article_id);
  const busy = ['queued', 'running'].includes(item.state);
  const state = busy ? item.state
    : publishState(item.article_id, { publishing: item.state === 'publishing', publish: item.publish }) ?? item.state;
  const shown = {
    ...item,
    state,
    message: state === item.state ? item.message : state === 'publishing' ? null : record.result?.error,
    confirm_count: record.edited?.items.length ?? item.confirm_count,
  };
  // 게시 완료 기사는 WordPress 확인 결과를 보탠다
  const post = state === 'published' ? posts.get(item.article_id) : undefined;
  if (post?.state === 'missing') {
    const note = canRepublish(item.article_id, post) ? '' : ` ${noApprovedNote}`;
    return { ...shown, state: 'missing', post, message: `${missingNote(post)}${note}` };
  }
  return post?.state === 'unknown' ? { ...shown, message: '홈페이지 확인 불가' } : shown;
}

function actions(item) {
  const open = (label) => `<a class="text-action" href="#/articles/${e(item.article_id)}?from=progress">${label} <span aria-hidden="true">→</span></a>`;
  if (['queued', 'running', 'publishing'].includes(item.state)) return open('진행 보기');
  if (item.state === 'review') return open('검토하기');
  if (['translate_failed', 'interrupted'].includes(item.state)) {
    return `<button type="button" class="secondary" data-action="retry">다시 시도</button>${open('기사 열기')}`;
  }
  const acknowledge = item.publish_id == null ? ''
    : '<button type="button" class="secondary" data-action="acknowledge">확인 완료</button>';
  if (item.state === 'missing') {
    return `${canRepublish(item.article_id, item.post)
      ? '<button type="button" class="secondary" data-action="republish">다시 게시</button>' : ''}${open('기사 열기')}${acknowledge}`;
  }
  if (item.state !== 'published') return open('상세에서 확인');
  const url = httpUrl(item.post_url);
  return `${url ? `<a class="text-action" href="${e(url)}" target="_blank" rel="noopener noreferrer">게시글 보기 ↗</a>` : open('기사 열기')}
    ${acknowledge}`;
}

function renderRows(items) {
  return items.map((item) => {
    const [label, color] = states[item.state] || states.review;
    const failed = color === 'red' || item.state === 'publish_unknown';
    return `<tr data-id="${e(item.article_id)}">
      <td class="article-title"><a href="#/articles/${e(item.article_id)}?from=progress">${e(item.title_ko)}</a>
        ${item.message ? `<small class="row-note${failed ? ' error' : ''}">${e(item.message)}</small>` : ''}</td>
      <td>${e(boards[item.board] || item.board || '—')}</td><td>${e(item.published_date || '—')}</td>
      <td>${e(koreanTime(item.started_at))}</td>
      <td><span class="pill ${color}">${label}</span></td>
      <td>${item.confirm_count > 0 && item.state !== 'published' ? `<span class="pill amber">${e(item.confirm_count)}건</span>` : '—'}</td>
      <td><div class="row-actions">${actions(item)}</div></td>
    </tr>`;
  }).join('');
}

export async function progressList(container, signal, query) {
  container.innerHTML = `
    <div class="page-heading"><div><h1>현재 진행상황</h1>
      <p>번역을 시작한 기사의 상태를 날짜 제한 없이 보여 줍니다. 게시한 기사는 확인한 뒤 <strong>확인 완료</strong>를 누르면 목록에서 빠집니다.</p></div></div>
    <section class="panel table-panel" aria-labelledby="progress-heading">
      <div class="section-heading"><h2 id="progress-heading">진행 중인 기사 <span id="progress-count" aria-live="polite"></span></h2>
        <div class="result-controls"><div><label for="progress-order">정렬</label><select id="progress-order">
          <option value="started">번역 시작순</option><option value="published">원문 게시일순</option></select></div></div>
      </div>
      <div class="progress-summary" role="group" aria-label="단계별 보기" hidden>
        ${groups.map(([key, label]) => `<button type="button" data-stage="${key}" aria-pressed="false">${label} <strong></strong></button>`).join('')}
      </div>
      <p class="feedback" id="progress-status" role="status">진행상황을 불러오는 중입니다.</p>
      <div class="table-scroll" hidden><table>
        <thead><tr><th scope="col">국문 제목</th><th scope="col">게시판</th><th scope="col">게시일</th><th scope="col">번역 시작</th>
          <th scope="col">상태</th><th scope="col">확인 필요</th><th scope="col">작업</th></tr></thead>
        <tbody></tbody>
      </table></div>
    </section>`;

  const count = container.querySelector('#progress-count');
  const order = container.querySelector('#progress-order');
  const summary = container.querySelector('.progress-summary');
  const status = container.querySelector('#progress-status');
  const table = container.querySelector('.table-scroll');
  const tbody = table.querySelector('tbody');
  let articles;
  let shown;
  let timer;
  let latest = 0;
  let notice = '';
  const posts = new Map(); // WordPress 확인 결과
  const checkedPosts = new Set(); // 자동 갱신 때마다 WordPress에 묻지 않는다
  const view = () => articles.map((item) => withLocalRecord(item, posts));
  let stage = groups.some(([key]) => key === query.get('stage')) ? query.get('stage') : '';

  function show() {
    if (signal.aborted || !articles) return;
    const all = view();
    const [, , keys, emptyText] = groups.find(([key]) => key === stage);
    const items = all.filter((item) => keys.includes(item.state));
    const started = (item) => Date.parse(item.started_at) || 0;
    items.sort(order.value === 'published'
      ? (a, b) => (b.published_date || '').localeCompare(a.published_date || '') || started(b) - started(a)
      : (a, b) => started(b) - started(a));
    count.textContent = `${items.length}건`;
    summary.hidden = false;
    for (const button of summary.children) {
      const [, , states] = groups.find(([key]) => key === button.dataset.stage);
      button.querySelector('strong').textContent = all.filter((item) => states.includes(item.state)).length;
      button.setAttribute('aria-pressed', String(button.dataset.stage === stage));
    }
    table.hidden = !items.length;
    // 바뀐 것이 없으면 다시 그리지 않는다 (자동 갱신 때 화면이 튀지 않게)
    const markup = renderRows(items);
    if (markup !== shown) {
      const focused = tbody.contains(document.activeElement) ? document.activeElement : null;
      const id = focused?.closest('tr')?.dataset.id;
      const action = focused?.dataset.action;
      tbody.innerHTML = shown = markup;
      if (id && action) tbody.querySelector(`tr[data-id="${CSS.escape(id)}"] [data-action="${action}"]`)?.focus();
    }
    if (notice) report(status, notice, true);
    else if (!items.length && all.length) report(status, emptyText);
    else if (!items.length) status.innerHTML = '진행 중인 기사가 없습니다. <a href="#/">기사 검색</a>에서 번역할 기사를 선택해 주세요.';
    else report(status, '');
    if (!items.length) status.classList.remove('error');
  }

  async function load() {
    clearTimeout(timer);
    const sequence = ++latest;
    try {
      const response = await request('/progress');
      if (signal.aborted || sequence !== latest) return;
      articles = response.articles;
      show();
    } catch (error) {
      if (signal.aborted || sequence !== latest) return;
      report(status, messageOf(error), true);
    }
    checkPublished();
    // 번역 중이거나 게시 중인 기사가 있을 때만 자동으로 갱신한다
    if (articles && view().some((item) => ['queued', 'running', 'publishing'].includes(item.state))) {
      timer = setTimeout(load, REFRESH_MS);
    }
  }

  // 목록을 먼저 보여 주고, 게시 완료 기사가 홈페이지에 남아 있는지는 뒤에 확인한다. (같은 게시 기록은 한 번만)
  async function checkPublished() {
    if (!articles) return;
    const key = (item) => `${item.article_id}:${item.publish_id}`;
    const targets = articles.filter((item) => item.state === 'published' && !checkedPosts.has(key(item)));
    if (!targets.length) return;
    targets.forEach((item) => checkedPosts.add(key(item)));
    const found = await checkPosts(targets.map((item) => item.article_id));
    if (signal.aborted) return;
    for (const [id, post] of Object.entries(found)) posts.set(id, post);
    show();
  }

  tbody.onclick = async (event) => {
    const button = event.target.closest('button[data-action]');
    if (!button) return;
    const id = button.closest('tr').dataset.id;
    const item = articles.find((entry) => entry.article_id === id);
    if (!item) return;
    const post = posts.get(id);
    if (button.dataset.action === 'republish' && (!post || !confirmRepublish(post))) return;
    button.disabled = true;
    notice = '';
    try {
      if (button.dataset.action === 'republish') {
        const pending = republish(id, post);
        show(); // '게시 중'으로 표시
        const result = await pending;
        posts.delete(id);
        if (result.status !== 'success') notice = `${item.title_ko}: ${result.error}`;
      } else if (button.dataset.action === 'retry') {
        await request(`/articles/${encodeURIComponent(id)}/translate`, { method: 'POST' });
      } else {
        await request(`/progress/${encodeURIComponent(id)}/acknowledge`, { method: 'POST', data: { publish_id: item.publish_id } });
      }
    } catch (error) {
      notice = `${item.title_ko}: ${messageOf(error)}`;
    }
    if (signal.aborted) return;
    shown = undefined;
    await load();
  };

  function remember() {
    const settings = new URLSearchParams();
    if (stage) settings.set('stage', stage);
    if (order.value === 'published') settings.set('order', 'published');
    lastHash = settings.size ? `#/progress?${settings}` : '#/progress';
  }
  function update() {
    remember();
    history.replaceState(null, '', lastHash);
    show();
  }

  order.value = query.get('order') === 'published' ? 'published' : 'started';
  remember();
  order.onchange = update;
  summary.onclick = (event) => {
    const button = event.target.closest('button[data-stage]');
    if (!button) return;
    stage = button.dataset.stage === stage ? '' : button.dataset.stage; // 다시 누르면 전체
    update();
  };
  window.addEventListener('focus', load, { signal });
  signal.addEventListener('abort', () => clearTimeout(timer), { once: true });
  await load();
}
