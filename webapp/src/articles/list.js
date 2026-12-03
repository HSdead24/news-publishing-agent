import { currentMode, request } from '../api/client.js';
import { recordFor } from '../review/storage.js';
import { boards, escapeHtml as e, koreanDate, report, messageOf } from '../ui.js';

const sampleDraftStatuses = new Map();
let previousSearch;

const statuses = {
  collected: ['수집 완료', 'neutral'], detail_fetched: ['본문 수집 완료', 'neutral'],
  translated: ['1차 번역 완료', 'amber'], proofread: ['검토 대기', 'blue'],
  approved: ['승인 완료', 'blue'], published: ['게시 완료', 'green'],
  publish_failed: ['게시 실패', 'red'], publish_unknown: ['게시 결과 확인 필요', 'amber'],
};

function updateDisplay(article) {
  const record = recordFor(article.article_id);
  const result = record.result;
  let articleStatus = article.status;
  if (currentMode() === 'sample' && ['collected', 'detail_fetched'].includes(articleStatus)) {
    articleStatus = sampleDraftStatuses.get(article.article_id)
      ?? (article.confirm_count == null ? articleStatus : 'proofread');
  }
  const status = result?.status === 'success' ? 'published'
    : result?.status === 'failed' ? 'publish_failed'
      : result?.status === 'unknown' ? 'publish_unknown'
        : record.approved ? 'approved'
          : articleStatus;
  return {
    ...article,
    status,
    confirm_count: record.edited?.items.length ?? article.confirm_count,
  };
}

function renderRows(items) {
  return items.map((item) => {
    const [label, color] = statuses[item.status] || statuses.collected;
    const action = item.status === 'collected' || item.status === 'detail_fetched' ? '기사 열기' : '검토하기';
    return `<tr>
      <td class="article-title"><a href="#/articles/${e(item.article_id)}">${e(item.title_ko)}</a></td>
      <td>${e(boards[item.board] || item.board || '—')}</td><td>${e(item.published_date || '—')}</td>
      <td><span class="pill ${color}">${label}</span></td>
      <td>${item.confirm_count > 0 ? `<span class="pill amber">${e(item.confirm_count)}건</span>` : '—'}</td>
      <td><a class="text-action" href="#/articles/${e(item.article_id)}">${action} <span aria-hidden="true">→</span></a></td>
    </tr>`;
  }).join('');
}

function searchDefaults() {
  if (previousSearch) return previousSearch;
  if (currentMode() === 'sample') return { from: '2026-12-01', to: '2026-12-02', boards: Object.keys(boards) };
  return { from: koreanDate(new Date(Date.now() - 6 * 86_400_000)), to: koreanDate(), boards: Object.keys(boards) };
}

function dateLength(from, to) {
  return (Date.parse(to) - Date.parse(from)) / 86_400_000 + 1;
}

export async function articleList(container, kind, signal, query) {
  const search = kind === 'search';
  const filters = searchDefaults();
  const title = search ? '기사 검색' : '신규 기사';
  const description = search ? '국문 기사를 찾아 영문 번역을 시작합니다.'
    : '<a href="https://www.sogang.ac.kr/ko/story/media-center" target="_blank" rel="noopener noreferrer">국문 기사</a>' +
      '<span id="watch-interval">를 10분마다 확인합니다.</span> 한국 시각 기준 오늘 발견한 기사 중 번역을 시작하지 않은 기사를 표시합니다.';

  container.innerHTML = `
    <div class="page-heading"><div><h1>${title}</h1><p>${description}</p></div></div>
    ${search ? `<form id="search-form" class="panel filters" aria-label="기사 검색 조건">
      <fieldset><legend>원문 게시일 <small>KST</small></legend>
        <div class="dates"><label><span>시작일</span><input type="date" name="from" value="${e(filters.from)}" required></label>
          <span aria-hidden="true">–</span>
          <label><span>종료일</span><input type="date" name="to" value="${e(filters.to)}" required></label></div>
      </fieldset>
      <fieldset><legend>게시판</legend><div class="board-options">
        ${Object.entries(boards).map(([key, label]) => `<label><input type="checkbox" name="board" value="${key}" ${filters.boards.includes(key) ? 'checked' : ''}>${label}</label>`).join('')}
      </div></fieldset>
      <button type="submit">기사 검색</button>
    </form>` : ''}
    <section class="panel table-panel" aria-labelledby="result-heading">
      <div class="section-heading"><h2 id="result-heading">${search ? '검색 결과' : '기사 목록'} <span id="result-count" aria-live="polite"></span></h2>
        ${search ? `<div class="result-controls">
          <div><label for="status-filter">처리 상태</label><select id="status-filter"><option value="">전체</option>
            ${Object.entries(statuses).map(([key, [label]]) => `<option value="${key}">${label}</option>`).join('')}
          </select></div>
          <div><label for="date-order">정렬</label><select id="date-order"><option value="newest">최신순</option><option value="oldest">오래된순</option></select></div>
        </div>` : ''}
      </div>
      <p id="list-status" class="feedback" role="status"></p>
      <div class="table-scroll" hidden><table>
        <thead><tr><th scope="col">국문 제목</th><th scope="col">게시판</th><th scope="col">게시일</th>
          <th scope="col">처리 상태</th><th scope="col">확인 필요</th><th scope="col">작업</th></tr></thead>
        <tbody></tbody>
      </table></div>
    </section>`;

  const status = container.querySelector('#list-status');
  const count = container.querySelector('#result-count');
  const table = container.querySelector('.table-scroll');
  const form = container.querySelector('form');
  const statusFilter = container.querySelector('#status-filter');
  const dateOrder = container.querySelector('#date-order');
  let articles;

  function show() {
    if (signal.aborted || !articles) return;
    let items = articles.map(updateDisplay);
    if (search) {
      const selectedStatus = statusFilter.value;
      if (selectedStatus) items = items.filter((item) => item.status === selectedStatus);
      const direction = dateOrder.value === 'oldest' ? 1 : -1;
      items.sort((a, b) => direction * ((a.published_date || '').localeCompare(b.published_date || '')
        || (Date.parse(a.published_at) - Date.parse(b.published_at) || 0)));
    }
    count.textContent = `${items.length}건`;
    table.hidden = !items.length;
    table.querySelector('tbody').innerHTML = renderRows(items);
    const empty = search && articles.length ? '선택한 처리 상태에 해당하는 기사가 없습니다.' : '표시할 기사가 없습니다.';
    report(status, items.length ? '' : empty);
  }

  async function load(path) {
    const button = form?.querySelector('button');
    if (button) button.disabled = true;
    articles = undefined;
    table.hidden = true;
    count.textContent = '';
    report(status, '기사 목록을 불러오는 중입니다.');
    try {
      ({ articles } = await request(path));
      show();
    } catch (error) {
      if (!signal.aborted) report(status, messageOf(error), true);
    } finally {
      if (button) button.disabled = false;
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
    form.requestSubmit();
  } else {
    await Promise.all([load('/watch/new?today=true'), request('/watch/status').then((watch) => {
      if (signal.aborted) return;
      const interval = container.querySelector('#watch-interval');
      const seconds = watch.interval_sec;
      const cadence = seconds % 60 === 0 ? `${seconds / 60}분` : `${seconds}초`;
      interval.textContent = watch.enabled ? `를 ${cadence}마다 확인합니다.` : '의 정기 감시가 꺼져 있습니다.';
    }).catch(() => {
      if (!signal.aborted) container.querySelector('#watch-interval').textContent = '의 정기 감시 설정을 확인할 수 없습니다.';
    })]);
  }
}

export function rememberDraft(draft) {
  if (currentMode() === 'sample') {
    sampleDraftStatuses.set(draft.article_id, draft.proofread === 'failed' ? 'translated' : 'proofread');
  }
}
