import { currentMode, request } from '../api/client.js';
import { canRepublish, checkPosts, confirmRepublish, missingNote, noApprovedNote, republish } from '../review/republish.js';
import { publishState, recordFor } from '../review/storage.js';
import { boards, escapeHtml as e, koreanDate, report, messageOf } from '../ui.js';

const sampleDraftStatuses = new Map();
let previousSearch;
// '기사 검색' 버튼으로 받은 마지막 결과. 다른 화면에 갔다 와도 서강대 홈페이지를 다시 조회하지 않고 이 목록을 쓴다.
let previousResult;

const statuses = {
  collected: ['수집 완료', 'neutral'], detail_fetched: ['본문 수집 완료', 'neutral'],
  translating: ['번역 중', 'amber'], translate_failed: ['번역 실패', 'red'],
  translated: ['1차 번역 완료', 'amber'], proofread: ['검토 대기', 'blue'],
  approved: ['승인 완료', 'blue'], publishing: ['게시 중', 'amber'], published: ['게시 완료', 'green'],
  publish_failed: ['게시 실패', 'red'], publish_unknown: ['게시 결과 확인 필요', 'amber'],
  missing: ['홈페이지에 없음', 'red'],
};

// 번역·게시를 이미 했거나 번역 중인 기사는 다시 선택할 수 없다 (중복 실행 방지)
const selectableStatuses = ['collected', 'detail_fetched', 'translate_failed'];

function updateDisplay(article) {
  const record = recordFor(article.article_id);
  let articleStatus = article.status;
  if (currentMode() === 'sample' && ['collected', 'detail_fetched'].includes(articleStatus)) {
    articleStatus = sampleDraftStatuses.get(article.article_id)
      ?? (article.confirm_count == null ? articleStatus : 'proofread');
  }
  if (['collected', 'detail_fetched'].includes(articleStatus)) {
    if (['queued', 'running'].includes(article.translate_state)) articleStatus = 'translating';
    else if (article.translate_state === 'failed') articleStatus = 'translate_failed';
  }
  const status = publishState(article.article_id, article)
    ?? (record.approved ? 'approved' : articleStatus);
  return {
    ...article,
    status,
    confirm_count: record.edited?.items.length ?? article.confirm_count,
  };
}

// 게시 완료로 보이는 기사에 WordPress 확인 결과를 보탠다.
function withPost(item, posts) {
  const post = item.status === 'published' ? posts.get(item.article_id) : undefined;
  if (post?.state === 'missing') return { ...item, status: 'missing', post };
  return post?.state === 'unknown' ? { ...item, post } : item;
}

function renderRows(items, selected, sending) {
  return items.map((item) => {
    const [label, color] = statuses[item.status] || statuses.collected;
    const selectable = selectableStatuses.includes(item.status);
    const action = selectable ? '기사 열기' : ['translating', 'publishing'].includes(item.status) ? '진행 보기' : '검토하기';
    const reason = item.status === 'translate_failed' ? item.translate_error : '';
    const note = item.status === 'missing'
      ? `${missingNote(item.post)}${canRepublish(item.article_id, item.post) ? '' : ` ${noApprovedNote}`}`
      : item.post?.state === 'unknown' ? '홈페이지 확인 불가' : '';
    return `<tr>
      <td class="select-cell"><input type="checkbox" value="${e(item.article_id)}" aria-label="${e(item.title_ko)} 선택"
        ${selected.has(item.article_id) ? 'checked' : ''} ${selectable && !sending ? '' : 'disabled'}></td>
      <td class="article-title"><a href="#/articles/${e(item.article_id)}">${e(item.title_ko)}</a></td>
      <td>${e(boards[item.board] || item.board || '—')}</td><td>${e(item.published_date || '—')}</td>
      <td><span class="pill ${color}" ${reason ? `title="${e(reason)}"` : ''}>${label}</span>
        ${note ? `<small class="row-note">${e(note)}</small>` : ''}</td>
      <td>${item.confirm_count > 0 ? `<span class="pill amber">${e(item.confirm_count)}건</span>` : '—'}</td>
      <td><div class="row-actions">${item.status === 'missing' && canRepublish(item.article_id, item.post)
        ? `<button type="button" class="secondary" data-republish="${e(item.article_id)}">다시 게시</button>` : ''}
        <a class="text-action" href="#/articles/${e(item.article_id)}">${action} <span aria-hidden="true">→</span></a></div></td>
    </tr>`;
  }).join('');
}

function searchDefaults() {
  if (previousSearch) return previousSearch;
  if (currentMode() === 'sample') return { from: '2026-12-01', to: '2026-12-02', boards: Object.keys(boards) };
  const today = koreanDate();
  return { from: today, to: today, boards: Object.keys(boards) };
}

// 기사 한 건의 상세(GET /articles/{id})를 목록 항목과 같은 모양의 상태로 바꾼다 (api/backend.py의 translate_state와 같은 규칙)
function listState(detail, previous) {
  const job = detail.translate_job;
  let translate = { translate_state: null, translate_error: null };
  if (['queued', 'running'].includes(job?.status)) translate = { translate_state: job.status, translate_error: null };
  else if (['collected', 'detail_fetched'].includes(detail.status)) {
    if (job?.status === 'failed') translate = { translate_state: 'failed', translate_error: job.message };
    // 서버를 다시 켜 작업 기록이 사라져도, 검색 때 받은 실패 안내는 그대로 보여 준다
    else if (previous.translate_state === 'failed') translate = { translate_state: 'failed', translate_error: previous.translate_error };
  }
  return { status: detail.status, confirm_count: detail.confirm_count, publishing: detail.publishing, publish: detail.publish, ...translate };
}

function dateLength(from, to) {
  return (Date.parse(to) - Date.parse(from)) / 86_400_000 + 1;
}

export async function articleList(container, kind, signal, query) {
  const search = kind === 'search';
  const filters = searchDefaults();
  // '#/watch'(플로팅 창의 '신규 기사')는 기사 검색 화면에서 오늘 새로 발견한 기사만 보여 준다.
  const description = search ? '국문 기사를 찾아 영문 번역을 시작합니다.'
    : '<a href="https://www.sogang.ac.kr/ko/story/media-center" target="_blank" rel="noopener noreferrer">국문 기사</a>' +
      '<span id="watch-interval">를 10분마다 확인합니다.</span>';

  container.innerHTML = `
    <div class="page-heading"><div><h1>기사 검색</h1><p>${description}</p></div></div>
    ${search ? '' : `<div class="notice watch-notice"><span>한국 시각 기준 <strong>오늘 새로 발견한 기사</strong> 중 번역을 시작하지 않은 기사만 보고 있습니다.</span>
      <a href="#/">전체 검색으로 돌아가기</a></div>`}
    ${search ? `<form id="search-form" class="panel filters" aria-label="기사 검색 조건">
      <fieldset><legend>원문 게시일 <small>KST</small></legend>
        <div class="dates"><label><span>시작일</span><input type="date" name="from" value="${e(filters.from)}" required></label>
          <span aria-hidden="true">–</span>
          <label><span>종료일</span><input type="date" name="to" value="${e(filters.to)}" required></label>
          <button type="button" class="secondary today-button">오늘</button></div>
      </fieldset>
      <fieldset><legend>게시판</legend><div class="board-options">
        ${Object.entries(boards).map(([key, label]) => `<label><input type="checkbox" name="board" value="${key}" ${filters.boards.includes(key) ? 'checked' : ''}>${label}</label>`).join('')}
      </div></fieldset>
      <button type="submit">기사 검색</button>
    </form>` : ''}
    <section class="panel table-panel" aria-labelledby="result-heading">
      <div class="section-heading"><h2 id="result-heading">${search ? '검색 결과' : '오늘 새로 발견한 기사'} <span id="result-count" aria-live="polite"></span></h2>
        ${search ? `<div class="result-controls">
          <div><label for="status-filter">처리 상태</label><select id="status-filter"><option value="">전체</option>
            ${Object.entries(statuses).map(([key, [label]]) => `<option value="${key}">${label}</option>`).join('')}
          </select></div>
          <div><label for="date-order">정렬</label><select id="date-order"><option value="newest">최신순</option><option value="oldest">오래된순</option></select></div>
        </div>` : ''}
      </div>
      <p id="list-status" class="feedback" role="status"></p>
      <div class="table-scroll" hidden><table>
        <thead><tr><th scope="col" class="select-cell"><input type="checkbox" class="select-all" aria-label="번역할 수 있는 기사 전체 선택"></th>
          <th scope="col">국문 제목</th><th scope="col">게시판</th><th scope="col">게시일</th>
          <th scope="col">처리 상태</th><th scope="col">확인 필요</th><th scope="col">작업</th></tr></thead>
        <tbody></tbody>
      </table></div>
      <div class="bulk-actions" hidden>
        <p class="feedback bulk-status" role="status"></p>
        <button type="button" class="bulk-translate" disabled>번역하기</button>
      </div>
    </section>`;

  const status = container.querySelector('#list-status');
  const count = container.querySelector('#result-count');
  const table = container.querySelector('.table-scroll');
  const form = container.querySelector('form');
  const statusFilter = container.querySelector('#status-filter');
  const dateOrder = container.querySelector('#date-order');
  const selectAll = container.querySelector('.select-all');
  const tbody = table.querySelector('tbody');
  const bulk = container.querySelector('.bulk-actions');
  const bulkStatus = container.querySelector('.bulk-status');
  const bulkButton = container.querySelector('.bulk-translate');
  const selected = new Set();
  let articles;
  let sending = false;
  let publishTimer;
  const posts = new Map(); // WordPress 확인 결과
  const checkedPosts = new Set();

  function updateSelection() {
    const boxes = [...tbody.querySelectorAll('input[type=checkbox]')]
      .filter((box) => selectableStatuses.includes(box.closest('tr').dataset.status));
    const checked = boxes.filter((box) => box.checked).length;
    selectAll.checked = boxes.length > 0 && checked === boxes.length;
    selectAll.indeterminate = checked > 0 && checked < boxes.length;
    selectAll.disabled = sending || !boxes.length;
    bulkButton.disabled = sending || !selected.size;
    bulkButton.textContent = selected.size ? `번역하기 (${selected.size}건)` : '번역하기';
  }

  function show() {
    if (signal.aborted || !articles) return;
    let items = articles.map((article) => withPost(updateDisplay(article), posts));
    if (search) {
      const selectedStatus = statusFilter.value;
      if (selectedStatus) items = items.filter((item) => item.status === selectedStatus);
      const direction = dateOrder.value === 'oldest' ? 1 : -1;
      items.sort((a, b) => direction * ((a.published_date || '').localeCompare(b.published_date || '')
        || (Date.parse(a.published_at) - Date.parse(b.published_at) || 0)));
    }
    // 필터를 바꿔 화면에서 사라졌거나 선택할 수 없게 된 기사는 선택을 해제한다
    const visible = new Set(items.filter((item) => selectableStatuses.includes(item.status)).map((item) => item.article_id));
    for (const id of selected) if (!visible.has(id)) selected.delete(id);
    count.textContent = `${items.length}건`;
    table.hidden = !items.length;
    tbody.innerHTML = renderRows(items, selected, sending);
    [...tbody.rows].forEach((row, index) => { row.dataset.status = items[index].status; });
    bulk.hidden = !items.length && !bulkStatus.textContent;
    updateSelection();
    const empty = !search ? '오늘 새로 발견한 기사가 없습니다.'
      : articles.length ? '선택한 처리 상태에 해당하는 기사가 없습니다.' : '표시할 기사가 없습니다.';
    report(status, items.length ? '' : empty);
    watchPublishing();
    checkPublished();
  }

  // 목록을 먼저 보여 주고, 게시 완료 기사가 홈페이지에 남아 있는지는 뒤에 한 번만 확인한다.
  async function checkPublished() {
    const ids = articles.map(updateDisplay)
      .filter((item) => item.status === 'published' && !checkedPosts.has(item.article_id)).map((item) => item.article_id);
    if (!ids.length) return;
    ids.forEach((id) => checkedPosts.add(id));
    const found = await checkPosts(ids);
    if (signal.aborted) return;
    for (const [id, post] of Object.entries(found)) posts.set(id, post);
    if (Object.values(found).some((post) => post.state !== 'published')) show();
  }

  tbody.onclick = async (event) => {
    const button = event.target.closest('button[data-republish]');
    if (!button) return;
    const id = button.dataset.republish;
    const post = posts.get(id);
    const article = articles?.find((item) => item.article_id === id);
    if (!post || !article || !confirmRepublish(post)) return;
    report(bulkStatus, '');
    const pending = republish(id, post);
    show(); // '게시 중'으로 표시
    try {
      const result = await pending;
      posts.delete(id);
      article.publish = { version: result.version, status: result.status };
      if (result.status === 'success') article.status = 'published';
      else report(bulkStatus, `${article.title_ko}: ${result.error}`, true);
    } catch (error) {
      report(bulkStatus, `${article.title_ko}: ${messageOf(error)}`, true);
    }
    show();
  };

  // 게시 중인 기사만 서버(내 서버)에 다시 물어 갱신한다. 서강대 홈페이지는 다시 검색하지 않는다.
  function watchPublishing() {
    clearTimeout(publishTimer);
    const ids = articles.map(updateDisplay).filter((item) => item.status === 'publishing').map((item) => item.article_id);
    if (!ids.length) return;
    publishTimer = setTimeout(async () => {
      await Promise.all(ids.map(async (id) => {
        try {
          const detail = await request(`/articles/${encodeURIComponent(id)}`);
          const article = articles?.find((item) => item.article_id === id);
          if (article) Object.assign(article, { status: detail.status, publishing: detail.publishing, publish: detail.publish });
        } catch {
          // 다음 차례에 다시 확인한다.
        }
      }));
      show();
    }, 2000);
  }
  signal.addEventListener('abort', () => clearTimeout(publishTimer), { once: true });

  tbody.onchange = (event) => {
    const box = event.target;
    if (box.checked) selected.add(box.value);
    else selected.delete(box.value);
    updateSelection();
  };
  selectAll.onchange = () => {
    for (const box of tbody.querySelectorAll('input[type=checkbox]:not(:disabled)')) {
      box.checked = selectAll.checked;
      if (box.checked) selected.add(box.value);
      else selected.delete(box.value);
    }
    updateSelection();
  };

  // 화면을 옮겨도 확인한 요청은 끝까지 보낸다. 번역 자체는 서버가 계속 진행한다.
  bulkButton.onclick = async () => {
    const targets = [...selected];
    if (sending || !targets.length) return;
    if (!window.confirm(`선택한 ${targets.length}건의 번역을 시작합니다.\n번역 API 비용이 발생하며, 건수가 많으면 사용 한도에 걸릴 수 있습니다. 계속할까요?`)) return;
    const titles = new Map(articles.map((article) => [article.article_id, article.title_ko]));
    const failures = [];
    sending = true;
    report(bulkStatus, `${targets.length}건의 번역을 요청하는 중입니다.`);
    show();
    for (const id of targets) {
      try {
        const job = await request(`/articles/${encodeURIComponent(id)}/translate`, { method: 'POST' });
        const article = articles?.find((item) => item.article_id === id);
        if (article) Object.assign(article, { translate_state: job.status === 'running' ? 'running' : 'queued', translate_error: null });
      } catch (error) {
        failures.push(`${titles.get(id)}: ${messageOf(error)}`);
      }
    }
    sending = false;
    selected.clear();
    report(bulkStatus, failures.length
      ? `번역 요청 성공 ${targets.length - failures.length}건 · 실패 ${failures.length}건\n${failures.join('\n')}`
      : `${targets.length}건의 번역을 요청했습니다.`, failures.length > 0);
    if (failures.length < targets.length) {
      bulkStatus.insertAdjacentHTML('beforeend', ' <a href="#/progress">현재 진행상황 보기</a>');
    }
    show();
  };

  // 기억해 둔 목록의 처리 상태만 내 서버에 물어 갱신한다. 서강대 홈페이지는 다시 조회하지 않는다.
  async function refreshStates(list) {
    const queue = [...list];
    const worker = async () => {
      while (queue.length && !signal.aborted) {
        const article = queue.shift();
        try {
          const detail = await request(`/articles/${encodeURIComponent(article.article_id)}`);
          Object.assign(article, listState(detail, article));
        } catch {
          // 확인하지 못한 기사는 기억해 둔 상태를 그대로 보여 준다.
        }
      }
    };
    await Promise.all(Array.from({ length: Math.min(6, queue.length) }, worker));
    if (!signal.aborted && articles === list) show();
  }

  async function load(path) {
    const buttons = [...(form?.querySelectorAll('button') ?? [])];
    buttons.forEach((button) => { button.disabled = true; });
    articles = undefined;
    selected.clear();
    posts.clear();
    checkedPosts.clear();
    bulk.hidden = true;
    if (!sending) report(bulkStatus, '');
    table.hidden = true;
    count.textContent = '';
    report(status, '기사 목록을 불러오는 중입니다.');
    try {
      ({ articles } = await request(path));
      if (search) previousResult = { path, articles };
      show();
    } catch (error) {
      if (!signal.aborted) report(status, messageOf(error), true);
    } finally {
      buttons.forEach((button) => { button.disabled = false; });
    }
  }

  if (search) {
    const requestedStatus = query.get('status');
    statusFilter.value = Object.hasOwn(statuses, requestedStatus) ? requestedStatus : '';
    dateOrder.value = query.get('order') === 'oldest' ? 'oldest' : 'newest';
    function updateResults() {
      const settings = new URLSearchParams();
      if (statusFilter.value) settings.set('status', statusFilter.value);
      if (dateOrder.value === 'oldest') settings.set('order', 'oldest');
      history.replaceState(null, '', settings.size ? `#/?${settings}` : '#/');
      show();
    }
    container.querySelector('.today-button').onclick = () => {
      form.elements.from.value = form.elements.to.value = koreanDate();
      form.requestSubmit();
    };
    statusFilter.onchange = updateResults;
    dateOrder.onchange = updateResults;
    form.onsubmit = (event) => {
      event.preventDefault();
      const data = new FormData(form);
      const from = data.get('from');
      const to = data.get('to');
      const selected = data.getAll('board');
      if (dateLength(from, to) < 1 || dateLength(from, to) > 31) {
        report(status, '원문 게시일은 시작일과 종료일을 포함해 1~31일로 지정해 주세요.', true);
        return;
      }
      if (!selected.length) {
        report(status, '게시판을 하나 이상 선택해 주세요.', true);
        return;
      }
      previousSearch = { from, to, boards: selected };
      load(`/articles?${new URLSearchParams(data)}`);
    };
    if (previousResult) {
      // 다른 화면에서 돌아왔을 때: 마지막 검색 결과를 바로 보여 주고 처리 상태만 갱신한다
      articles = previousResult.articles;
      show();
      refreshStates(articles);
    } else {
      form.requestSubmit();
    }
  } else {
    // 플로팅 창의 건수와 같도록 같은 조건·상한(200)으로 가져온다 (electron/main.cjs의 ARTICLE_LIMIT)
    await Promise.all([load('/watch/new?today=true&limit=200'), request('/watch/status').then((watch) => {
      if (signal.aborted) return;
      const interval = container.querySelector('#watch-interval');
      const seconds = watch.interval_sec;
      const cadence = seconds % 60 === 0 ? `${seconds / 60}분` : `${seconds}초`;
      interval.textContent = watch.enabled ? `를 ${cadence}마다 확인합니다.` : '의 정기 감시가 꺼져 있습니다.';
    }).catch(() => {
      if (!signal.aborted) container.querySelector('#watch-interval').textContent = '의 정기 감시 설정을 확인할 수 없습니다.';
    })]);
    // 목록을 보여 줬으면 확인한 것으로 기록한다 → 플로팅 창의 신규 기사가 '없음'으로 바뀐다
    if (articles && !signal.aborted) request('/watch/seen', { method: 'POST' }).catch(() => {});
  }
}

export function rememberDraft(draft) {
  if (currentMode() === 'sample') {
    sampleDraftStatuses.set(draft.article_id, draft.proofread === 'failed' ? 'translated' : 'proofread');
  }
}
