import { currentMode, request } from '../api/client.js';
import { rememberDraft } from '../articles/list.js';
import { progressHash } from '../progress/progress.js';
import { confirmTerm } from '../glossary/confirmed-terms.js';
import { escapeHtml as e, httpUrl, messageOf, report, setNavigationGuard } from '../ui.js';
import { cleanHtml, linkPhotos, markStructure, photoStructure } from './html.js';
import { canRepublish, checkPosts, confirmRepublish, missingNote, noApprovedNote, republish } from './republish.js';
import { lockArticle, recordFor, sendingArticles, updateRecord } from './storage.js';

const steps = ['collect', 'translate', 'proofread', 'assemble'];
const stepLabels = ['원문 수집', '번역', '교정', '초안 작성'];
const stages = {
  validate: '승인본 검사', connect: 'WordPress 연결', media_upload: '사진 업로드',
  category: '게시판 확인', find_post: '기존 게시물 확인', create_post: '글 저장',
};
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// 본문 서식 도구 막대. 많이 쓰는 편집기(Google Docs, Word)의 아이콘과 순서를 따른다.
const mod = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl';
const icon = (shapes) => `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false" fill="none"
  stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${shapes}</svg>`;
const linkShape = '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>';
const toolGroups = [
  [
    ['undo', '실행 취소', `${mod}+Z`, icon('<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>')],
    ['redo', '다시 실행', mod === '⌘' ? '⌘+Shift+Z' : 'Ctrl+Y', icon('<path d="m15 14 5-5-5-5"/><path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/>')],
  ],
  [
    ['bold', '굵게', `${mod}+B`, '<span class="glyph bold">B</span>', true],
    ['italic', '기울임', `${mod}+I`, '<span class="glyph italic">I</span>', true],
    ['underline', '밑줄', `${mod}+U`, '<span class="glyph underline">U</span>', true],
  ],
  [['heading', '소제목', '다시 누르면 문단', '<span class="glyph heading">H</span>', true]],
  [
    ['insertUnorderedList', '글머리 목록', '', icon('<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4" cy="6" r="1" fill="currentColor"/><circle cx="4" cy="12" r="1" fill="currentColor"/><circle cx="4" cy="18" r="1" fill="currentColor"/>'), true],
    ['insertOrderedList', '번호 목록', '', icon('<path d="M10 6h10M10 12h10M10 18h10"/><path d="M4 4.5 5 4v4" stroke-width="1.6"/><path d="M3.5 11a1.2 1.2 0 0 1 2.3.5c0 .8-2.3 1.7-2.3 2.5h2.4" stroke-width="1.6"/><path d="M3.6 16.4h2l-1.1 1.3a1.1 1.1 0 1 1-1 1.7" stroke-width="1.6"/>'), true],
  ],
  [
    ['link', '링크', '글자를 선택한 뒤', icon(linkShape)],
    ['unlink', '링크 해제', '', icon(`${linkShape}<path d="M3 3l18 18"/>`)],
  ],
];

function toolbarMarkup() {
  const button = ([command, name, hint, glyph, toggle]) => `<button type="button" data-command="${command}"
    aria-label="${name}" title="${hint ? `${name} (${hint})` : name}" ${toggle ? 'aria-pressed="false"' : ''}>${glyph}</button>`;
  return `<div class="editor-toolbar" role="toolbar" aria-label="본문 서식" aria-controls="draft-body">
    ${toolGroups.map((group) => group.map(button).join('')).join('<span class="tool-sep" aria-hidden="true"></span>')}</div>`;
}

function articlePath(id) {
  return `/articles/${encodeURIComponent(id)}`;
}

function scenarios(kind) {
  if (currentMode() !== 'sample') return '';
  return kind === 'translate'
    ? '<label class="sample-control"><span>샘플 번역 응답</span><select><option value="">정상</option><option value="fail">번역 실패</option></select></label>'
    : '<label class="sample-control"><span>샘플 게시 응답</span><select><option value="">성공</option><option value="photo_only_fail">사진 업로드 후 실패</option><option value="unknown">결과 불명</option></select></label>';
}

async function latestResult(path) {
  try {
    return await request(`${path}/publish-result`);
  } catch (error) {
    if (error.status !== 404) throw error;
    return null;
  }
}

async function getDraft(path) {
  try {
    return await request(`${path}/draft`);
  } catch (error) {
    if (error.status !== 404) throw error;
    return null;
  }
}

function publishResultMarkup(result, approved, anchor = '#preview') {
  if (!result) return '';
  const version = `승인본 v${e(result.version)}`;
  const url = httpUrl(result.post_url);
  if (result.status === 'success') {
    return `<div class="result success" role="status"><strong>게시 완료 · ${version}</strong>
      ${url ? `<a href="${e(url)}" target="_blank" rel="noopener noreferrer">게시된 기사 보기 ↗</a>` : ''}</div>`;
  }
  const retry = approved?.version === result.version;
  const stage = stages[result.failed_stage] || result.failed_stage;
  return `<div class="result ${result.status === 'failed' ? 'failure' : 'uncertain'}" role="status">
    <strong>${result.status === 'failed' ? '게시 실패' : '게시 결과 확인 필요'} · ${version}</strong>
    ${stage ? `<span>처리 단계 · ${e(stage)}</span>` : ''}
    <span>${e(result.error)}</span>
    ${retry ? `<a class="text-action result-retry" href="${anchor}">게시 재시도</a>` : ''}</div>`;
}

function canApprove(title, body, items) {
  return title.textContent.trim() && body.textContent.trim() && !items.length
    && !title.querySelector('mark[data-confirm-id]') && !body.querySelector('mark[data-confirm-id]');
}

export async function review(container, id, signal, fromProgress = false) {
  const path = articlePath(id);
  const [initialDraft, detailResponse] = await Promise.all([
    getDraft(path),
    request(path).catch((error) => {
      if (error.status !== 404) throw error;
      return null;
    }),
  ]);
  if (signal.aborted) return;
  if (!initialDraft && !detailResponse) throw new Error('기사나 초안을 찾을 수 없습니다.');

  let draft = initialDraft;
  let detail = detailResponse;

  // 게시 중에 다시 들어온 경우: 끝날 때까지 기다린 뒤 결과를 보여 준다 (임시 값을 '확인 필요'로 보이지 않게)
  const publishing = () => sendingArticles.has(id) || !!detail?.publishing;
  if (publishing()) {
    container.innerHTML = `<a class="back-link" href="${fromProgress ? e(progressHash()) : '#/'}">← ${fromProgress ? '현재 진행상황' : '기사 검색'}</a>
      <section class="panel progress-panel"><h1>게시 중입니다</h1>
      <p class="feedback" role="status">WordPress에 올리고 있습니다. 끝나면 결과가 표시됩니다. 다른 화면으로 가도 게시는 계속됩니다.</p></section>`;
    while (publishing()) {
      await wait(1000);
      if (signal.aborted) return;
      detail = await request(path).catch(() => detail);
      if (signal.aborted) return;
    }
  }
  let displayedResult = detail?.last_publish;
  let post; // 게시한 글이 홈페이지에 남아 있는지 확인한 결과
  let edit;
  let busy = false;
  let cleanupEditor;

  const saved = recordFor(id);
  // A page closed during publishing can check the recorded version before retrying it.
  if ((saved.result?.status === 'unknown' || !saved.result) && saved.approved) {
    try {
      const actual = await latestResult(path);
      if (actual?.version === saved.approved.version && recordFor(id).approved?.version === actual.version) {
        updateRecord(id, { result: actual });
      }
    } catch {
      // The local approval and retry remain available when the status request is unavailable.
    }
  }
  if (signal.aborted) return;

  function shell(content) {
    if (signal.aborted) return;
    cleanupEditor?.();
    container.innerHTML = `<a class="back-link" href="${fromProgress ? e(progressHash()) : '#/'}">← ${fromProgress ? '현재 진행상황' : '기사 검색'}</a>
      <div class="page-heading"><div><h1>${e(draft?.title_ko || detail?.title_ko)}</h1>
      <p>${draft ? '영문 초안 검토' : '국문 원문에서 영문 초안을 만듭니다.'}</p></div>
      ${httpUrl(detail?.url) ? `<a class="button secondary" href="${e(httpUrl(detail.url))}" target="_blank" rel="noopener noreferrer">원문 보기 ↗</a>` : ''}</div>
      ${content}`;
  }

  async function translate({ redo = false, job, scenario } = {}) {
    if (busy) return;
    busy = true;
    const oldDraft = draft;
    shell(`<section class="panel progress-panel"><h2>${redo ? '교정 다시' : '영문 초안 작성'}</h2>
      <ol class="steps">${stepLabels.map((label) => `<li>${label}</li>`).join('')}</ol>
      <p id="work-status" class="feedback" role="status">번역 작업을 요청하는 중입니다.</p></section>`);

    const status = container.querySelector('#work-status');
    const progress = [...container.querySelectorAll('.steps li')];
    try {
      job ??= await request(`${path}/translate${redo ? '?redo_proofread=true' : ''}`, { method: 'POST', scenario });
      while (['queued', 'running'].includes(job.status)) {
        if (signal.aborted) return;
        const index = steps.indexOf(job.step);
        progress.forEach((step, position) => {
          if (position === index) step.setAttribute('aria-current', 'step');
          else step.removeAttribute('aria-current');
          step.classList.toggle('done', position < index);
        });
        report(status, job.message);
        await wait(1200);
        if (signal.aborted) return;
        job = await request(`/jobs/${encodeURIComponent(job.job_id)}`);
      }
      if (job.status !== 'succeeded') throw new Error(job.error?.message || '번역 작업이 완료되지 않았습니다.');
      const nextDraft = await getDraft(path);
      if (!nextDraft) throw new Error('작업은 완료되었지만 초안을 불러오지 못했습니다.');
      rememberDraft(nextDraft);
      if (redo && nextDraft.proofread === 'failed') {
        throw new Error(nextDraft.notices?.join(' ') || '교정에 실패했습니다. 기존 편집본을 다시 확인해 주세요.');
      }
      if (redo) updateRecord(id, { edited: null });
      draft = nextDraft;
      if (!signal.aborted) editor();
    } catch (error) {
      if (!signal.aborted) {
        draft = oldDraft;
        if (draft) editor(messageOf(error));
        else start(messageOf(error));
      }
    } finally {
      busy = false;
    }
  }

  function start(error) {
    shell(`<section class="panel progress-panel"><h2>번역 시작</h2>
      <p>국문 기사와 사진을 수집하고 번역·교정합니다. 사진이 많은 기사는 수집에 시간이 걸릴 수 있습니다.</p>
      ${error ? `<p class="error" role="alert">${e(error)}</p>` : ''}
      ${scenarios('translate')} <button id="start-translation">번역 시작</button></section>`);
    container.querySelector('#start-translation').onclick = () =>
      translate({ scenario: container.querySelector('.sample-control select')?.value });
  }

  function editor(error) {
    if (signal.aborted) return;
    rememberDraft(draft);
    const originalTitle = cleanHtml(draft.title_en);
    const originalBody = cleanHtml(draft.body_en);
    // official_en은 내용이 아니라 안내용이라 빼고 비교한다 (용어표를 바꿔도 저장한 편집이 사라지지 않게)
    const base = JSON.stringify([draft.updated_at, originalTitle.innerHTML, originalBody.innerHTML,
      draft.confirm_items.map(({ official_en: _, ...item }) => item)]);
    const current = recordFor(id);
    edit = current.edited?.base === base ? current.edited : {
      base, title: originalTitle.innerHTML, body: originalBody.innerHTML, items: draft.confirm_items,
    };

    shell(`
      ${draft.notices?.length || draft.proofread === 'failed' ? `<div class="notice" role="status">
        ${(draft.notices?.length ? draft.notices : ['교정에 실패해 1차 번역만 표시합니다.']).map((notice) => `<p>${e(notice)}</p>`).join('')}
        ${draft.proofread === 'failed' ? '<button type="button" class="secondary" id="redo">교정 다시</button>' : ''}</div>` : ''}
      <div class="review-grid">
        <section class="panel document" aria-labelledby="original-label">
          <h2 id="original-label">국문 원문</h2>
          <h3>${e(draft.title_ko)}</h3><div class="article-content" id="original-body"></div>
        </section>
        <section class="panel document" aria-labelledby="draft-label">
          <h2 id="draft-label">영문 초안</h2>
          <div class="edit-field"><label id="english-title">영문 제목</label>
            <div role="textbox" aria-labelledby="english-title" contenteditable="true" lang="en" id="draft-title"></div></div>
          <div class="edit-field"><label id="english-body">영문 본문</label>
            ${toolbarMarkup()}
            <div role="textbox" aria-labelledby="english-body" aria-multiline="true" contenteditable="true" lang="en" id="draft-body" class="article-content"></div></div>
        </section>
      </div>
      <section class="panel confirmations" aria-labelledby="confirmation-heading">
        <h2 id="confirmation-heading">명칭 확인</h2><div id="confirm-items"></div>
      </section>
      ${publishResultMarkup(current.result || displayedResult, current.approved)}
      <div class="actions"><p id="edit-status" class="feedback" role="status"></p>
        ${scenarios('publish')}
        <button class="secondary" id="save-draft">편집 저장</button>
        <button class="secondary" id="show-preview">미리보기</button>
        <button id="editor-publish">승인 및 게시</button></div>`);

    const title = container.querySelector('#draft-title');
    const body = container.querySelector('#draft-body');
    const feedback = container.querySelector('#edit-status');
    const confirmation = container.querySelector('#confirm-items');
    const original = cleanHtml(draft.body_ko);
    linkPhotos(original);
    container.querySelector('#original-body').append(...original.childNodes);
    title.append(...cleanHtml(edit.title).childNodes);
    body.append(...cleanHtml(edit.body).childNodes);
    if (error) report(feedback, error, true);

    function snapshot(items = edit.items) {
      const cleanedTitle = cleanHtml(title.innerHTML);
      const cleanedBody = cleanHtml(body.innerHTML);
      if (photoStructure(cleanedBody) !== photoStructure(originalBody)) {
        throw new Error('사진·사진 링크·캡션 구조가 바뀌었습니다. 실행 취소 후 다시 저장해 주세요.');
      }
      const ids = new Set(items.map((item) => item.id));
      const extraMark = [cleanedTitle, cleanedBody].some((part) =>
        [...part.querySelectorAll('mark[data-confirm-id]')].some((mark) => !ids.has(mark.dataset.confirmId)));
      if (extraMark || markStructure(cleanedTitle, cleanedBody, items) !== markStructure(originalTitle, originalBody, items)) {
        throw new Error('명칭 확인 표시가 바뀌었습니다. 편집을 되돌린 뒤 명칭 확인에서 확정해 주세요.');
      }
      return { base, title: cleanedTitle.innerHTML, body: cleanedBody.innerHTML, items };
    }

    function save() {
      const next = snapshot();
      updateRecord(id, { edited: next });
      edit = next;
      return next;
    }

    function beforeUnload(event) {
      event.preventDefault();
      event.returnValue = '';
    }
    function setDirty() {
      window.addEventListener('beforeunload', beforeUnload);
      setNavigationGuard(() => window.confirm('저장하지 않은 편집 내용이 있습니다. 현재 화면을 나갈까요?'));
      report(feedback, '저장하지 않은 변경 사항이 있습니다.');
    }

    const snapRetry = container.querySelector('.result-retry');
    cleanupEditor = () => {
      window.removeEventListener('beforeunload', beforeUnload);
      setNavigationGuard(undefined);
    };
    signal.addEventListener('abort', cleanupEditor, { once: true });

    for (const field of [title, body]) {
      field.addEventListener('input', setDirty);
      field.addEventListener('drop', (event) => event.preventDefault());
      field.addEventListener('paste', (event) => {
        event.preventDefault();
        let text = event.clipboardData?.getData('text/plain') || '';
        if (field === title) text = text.replace(/[\r\n]+/g, ' ');
        document.execCommand('insertText', false, text);
      });
    }
    title.addEventListener('beforeinput', (event) => {
      if (['insertParagraph', 'insertLineBreak'].includes(event.inputType)) event.preventDefault();
    });

    const officialName = (item) => draft.confirm_items.find((entry) => entry.id === item.id)?.official_en;
    const isLocated = (item) => [originalTitle, originalBody].some((part) =>
      [...part.querySelectorAll('mark[data-confirm-id]')].some((mark) => mark.dataset.confirmId === item.id));

    function showItems() {
      confirmation.innerHTML = edit.items.length ? edit.items.map((item) => {
        const source = httpUrl(item.source_url);
        const marks = [
          ...title.querySelectorAll('mark[data-confirm-id]'), ...body.querySelectorAll('mark[data-confirm-id]'),
        ].filter((mark) => mark.dataset.confirmId === item.id);
        const official = officialName(item);
        const located = isLocated(item);
        // 본문에 위치 표시가 없는 직제기구표 이름은 입력값이 쓰일 곳이 없어 입력칸을 두지 않는다
        const needsInput = located || !official;
        const notes = [
          !located && `본문에 표시된 위치가 없습니다. ${official ? `공식 영문명(${e(official)})` : '다른 영문명'}을 쓰려면 위 본문을 직접 고친 뒤 확정해 주세요.`,
          official && '직제기구표에 있는 이름이라 이 기사에만 적용합니다. 공식 명칭이 바뀌었다면 <a href="#/glossary">용어 관리</a>에서 갱신해 주세요.',
        ].filter(Boolean);
        return `<form data-confirm-id="${e(item.id)}" class="confirm-form">
          <div><strong>${e(item.term_ko)}</strong><p>${e(item.label)}</p>
          ${source ? `<a href="${e(source)}" target="_blank" rel="noopener noreferrer">출처 보기 ↗</a>` : ''}</div>
          <div class="confirm-controls">${needsInput ? `<label>확정 영문명<input name="en" required maxlength="300"
            value="${e(marks[0]?.textContent || item.candidates?.[0] || '')}"></label>
          ${item.candidates?.length ? `<div class="candidates">${item.candidates.map((candidate) =>
            `<button type="button" class="chip" data-candidate="${e(candidate)}">${e(candidate)}</button>`).join('')}</div>` : ''}` : ''}
          ${notes.map((note) => `<p class="confirm-note">${note}</p>`).join('')}
          </div>
          ${located ? '<button type="button" class="secondary locate">위치 보기</button>' : ''}
          ${official ? '<button type="submit">확정</button>'
            : '<button type="submit" class="secondary" value="article">이 기사만 확정</button><button type="submit" value="save">저장하고 확정</button>'}</form>`;
      }).join('') : '<p class="muted">확인할 명칭이 없습니다.</p>';
      const publishButton = container.querySelector('#editor-publish');
      if (publishButton) {
        publishButton.disabled = edit.items.length > 0;
        publishButton.title = edit.items.length ? '명칭 확인을 모두 완료하면 게시할 수 있습니다.' : '';
      }

      for (const form of confirmation.querySelectorAll('form')) {
        const idToResolve = form.dataset.confirmId;
        const input = form.elements.en;
        const marks = () => [...container.querySelectorAll('#draft-title mark, #draft-body mark')]
          .filter((mark) => mark.dataset.confirmId === idToResolve);
        form.querySelector('.locate')?.addEventListener('click', () => {
          const first = marks()[0];
          if (!first) return;
          first.scrollIntoView({ block: 'center' });
          const range = document.createRange();
          range.selectNodeContents(first);
          window.getSelection()?.removeAllRanges();
          window.getSelection()?.addRange(range);
        });
        for (const candidate of form.querySelectorAll('[data-candidate]')) {
          candidate.onclick = () => { input.value = candidate.dataset.candidate; input.focus(); };
        }
        form.onsubmit = async (event) => {
          event.preventDefault();
          const item = edit.items.find((entry) => entry.id === idToResolve);
          const en = input?.value.trim() ?? '';
          if (busy || !item) return;
          // Enter로 보내면 첫 버튼(이 기사만)이 눌린다. 저장은 '저장하고 확정'을 눌렀을 때만 한다.
          const save = event.submitter?.value === 'save';
          if (input && !en) {
            report(feedback, '확정 영문명을 입력해 주세요.', true);
            return;
          }
          busy = true;
          const buttons = [...form.querySelectorAll('[type="submit"]')];
          buttons.forEach((button) => { button.disabled = true; });
          try {
            snapshot();
            const confirmed = save ? await confirmTerm({ term_ko: item.term_ko, en, article_id: id }, signal) : { en };
            if (!confirmed || signal.aborted) return;
            const previousTitle = title.innerHTML;
            const previousBody = body.innerHTML;
            for (const mark of marks()) mark.replaceWith(document.createTextNode(confirmed.en));
            try {
              const next = snapshot(edit.items.filter((entry) => entry.id !== idToResolve));
              updateRecord(id, { edited: next });
              edit = next;
            } catch (error) {
              title.innerHTML = previousTitle;
              body.innerHTML = previousBody;
              throw error;
            }
            cleanupEditor();
            showItems();
            report(feedback, !save ? `${item.term_ko} 항목을 이 기사에서 확정했습니다.`
              : confirmed.kept ? `${item.term_ko}의 기존 영문명을 적용했습니다.` : `${item.term_ko}의 영문명을 저장했습니다.`);
          } catch (error) {
            if (!signal.aborted) report(feedback, messageOf(error), true);
          } finally {
            busy = false;
            buttons.forEach((button) => { button.disabled = false; });
          }
        };
      }
    }

    showItems();
    decorateResult();
    container.querySelector('#redo')?.addEventListener('click', () => {
      if (busy) return;
      if (current.edited || title.innerHTML !== originalTitle.innerHTML || body.innerHTML !== originalBody.innerHTML) {
        if (!window.confirm('교정에 성공하면 새 초안으로 대체됩니다. 교정을 다시 진행할까요?')) return;
      }
      translate({ redo: true });
    });
    container.querySelector('#save-draft').onclick = () => {
      if (busy) return;
      try {
        save();
        cleanupEditor();
        report(feedback, '편집 내용을 저장했습니다.');
      } catch (error) {
        report(feedback, messageOf(error), true);
      }
    };
    function openPreview(event) {
      event?.preventDefault();
      if (busy) return;
      try {
        save();
        preview();
      } catch (error) {
        report(feedback, messageOf(error), true);
      }
    }
    container.querySelector('#show-preview').onclick = openPreview;
    if (snapRetry) snapRetry.onclick = openPreview;

    // 편집 화면에서 바로 승인·게시한다 (미리보기를 거치지 않음). 같은 내용이 게시에 실패했으면 같은 승인본으로 재시도한다.
    container.querySelector('#editor-publish').onclick = () => {
      if (busy) return;
      try {
        save();
      } catch (error) {
        report(feedback, messageOf(error), true);
        return;
      }
      cleanupEditor();
      const savedTitle = cleanHtml(edit.title);
      const savedBody = cleanHtml(edit.body);
      if (!canApprove(savedTitle, savedBody, edit.items)) {
        report(feedback, '제목과 본문을 작성하고 남은 명칭 확인을 완료해 주세요.', true);
        return;
      }
      const latest = recordFor(id);
      const same = latest.approved?.title === savedTitle.textContent.trim() && latest.approved?.body === savedBody.innerHTML;
      const retry = same && ['failed', 'unknown'].includes(latest.result?.status) && latest.result.version === latest.approved.version;
      if (same && !retry) {
        report(feedback, '이미 승인한 내용과 같습니다. 내용을 고친 뒤 다시 게시해 주세요.', true);
        return;
      }
      const question = retry ? `같은 승인본(v${latest.approved.version})으로 게시를 다시 시도할까요?`
        : '편집한 내용을 승인하고 WordPress에 게시할까요?\n게시될 모습을 먼저 보려면 [취소]를 누른 뒤 [미리보기]를 눌러 주세요.';
      if (!window.confirm(question)) return;
      approveAndPublish(retry, {
        feedback, scenario: container.querySelector('.sample-control select')?.value,
        approvedVersion: latest.approved?.version, done: (notice) => editor(notice),
      });
    };

    setupToolbar(container.querySelector('.editor-toolbar'), body, feedback);
  }

  // 본문 서식 도구. 사진·캡션(figure)의 구조는 저장할 때 검사하지만, 소제목·목록·링크는 처음부터 사진에 적용하지 않는다.
  function setupToolbar(toolbar, body, feedback) {
    const listeners = new AbortController();
    signal.addEventListener('abort', () => listeners.abort(), { once: true });
    const blockCommands = ['heading', 'insertUnorderedList', 'insertOrderedList', 'link'];
    document.execCommand('defaultParagraphSeparator', false, 'p');

    const bodyRange = () => {
      const selection = window.getSelection();
      const range = selection?.rangeCount ? selection.getRangeAt(0) : null;
      return range && body.contains(range.commonAncestorContainer) ? range : null;
    };
    const elementOf = (node) => (node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement);
    const touchesPhoto = (range) => !!elementOf(range.commonAncestorContainer)?.closest('figure')
      || [...body.querySelectorAll('figure')].some((figure) => range.intersectsNode(figure));
    const inHeading = (range) => {
      const heading = elementOf(range.startContainer)?.closest('h1, h2, h3, h4, h5, h6');
      return !!heading && body.contains(heading);
    };

    function update() {
      if (!toolbar.isConnected) {
        listeners.abort();
        return;
      }
      const range = bodyRange();
      for (const button of toolbar.querySelectorAll('[aria-pressed]')) {
        const command = button.dataset.command;
        const on = !!range && (command === 'heading' ? inHeading(range) : document.queryCommandState(command));
        button.setAttribute('aria-pressed', String(on));
      }
    }
    document.addEventListener('selectionchange', update, { signal: listeners.signal });

    // 버튼을 눌러도 본문의 선택 영역이 사라지지 않게 한다
    toolbar.addEventListener('mousedown', (event) => {
      if (event.target.closest('button')) event.preventDefault();
    });
    toolbar.addEventListener('click', (event) => {
      const button = event.target.closest('button[data-command]');
      if (!button || busy) return;
      const command = button.dataset.command;
      const range = bodyRange();
      if (!range && !['undo', 'redo'].includes(command)) {
        body.focus();
        report(feedback, '서식을 적용할 본문 위치를 먼저 선택해 주세요.', true);
        return;
      }
      if (range && blockCommands.includes(command) && touchesPhoto(range)) {
        report(feedback, '사진과 캡션에는 소제목·목록·링크를 적용할 수 없습니다.', true);
        return;
      }
      body.focus();
      if (command === 'heading') {
        document.execCommand('formatBlock', false, inHeading(range) ? 'p' : 'h2');
      } else if (command === 'link') {
        const answer = window.prompt('연결할 주소를 입력해 주세요. (http:// 또는 https://)', 'https://');
        if (answer === null) return;
        const url = httpUrl(answer.trim());
        if (!url) {
          report(feedback, '주소는 http:// 또는 https://로 시작해야 합니다.', true);
          return;
        }
        if (range.collapsed) document.execCommand('insertHTML', false, `<a href="${e(url)}">${e(url)}</a>`);
        else document.execCommand('createLink', false, url);
      } else {
        document.execCommand(command);
      }
      update();
    });
  }

  // 승인본을 만들어(재시도면 저장된 승인본 그대로) WordPress에 게시한다. 편집 화면과 미리보기 화면이 함께 쓴다.
  // 끝나면 done(notice)로 화면을 다시 그린다. 결과가 남지 않은 오류는 화면을 그대로 두고 오류만 보여 준다.
  async function approveAndPublish(retry, { feedback, scenario, approvedVersion, done }) {
    if (busy) return;
    busy = true;
    const controls = [...container.querySelectorAll('.actions button, .editor-toolbar button')];
    const disabled = controls.map((button) => button.disabled);
    const editable = [...container.querySelectorAll('[contenteditable=true]')];
    controls.forEach((button) => { button.disabled = true; });
    editable.forEach((field) => { field.contentEditable = 'false'; });
    report(feedback, '게시 요청을 처리하는 중입니다.');
    let received;
    try {
      await lockArticle(id, async () => {
        if (signal.aborted) return;
        await request('/health');
        if (signal.aborted) return;
        const latest = recordFor(id);
        if (latest.approved?.version !== approvedVersion ||
            (retry && latest.result?.status === 'success')) {
          throw new Error('다른 창에서 게시 상태가 바뀌었습니다. 현재 결과를 확인해 주세요.');
        }

        let approved = latest.approved;
        if (!retry) {
          const approvedTitle = cleanHtml(edit.title);
          if (!canApprove(approvedTitle, cleanHtml(edit.body), edit.items)) throw new Error('미해결 명칭 확인 항목을 모두 처리해 주세요.');
          const server = await latestResult(path);
          if (signal.aborted) return;
          approved = {
            article_id: id,
            version: Math.max(latest.approved?.version || 0, server?.version || 0) + 1,
            title: approvedTitle.textContent.trim(),
            body: edit.body,
            photos: draft.photos,
          };
        }

        if (!approved) throw new Error('저장된 승인본이 없습니다.');
        const pending = { version: approved.version, status: 'unknown',
          error: '게시 결과가 아직 확인되지 않았습니다.' };
        updateRecord(id, { approved, result: pending });
        sendingArticles.add(id);
        try {
          received = await request(`${path}/publish`, { method: 'POST', data: approved, scenario });
          if (received.version !== approved.version || received.article_id !== id) {
            throw new Error('게시 응답에서 승인본을 확인할 수 없습니다.');
          }
        } catch (error) {
          pending.error = messageOf(error);
          updateRecord(id, { result: pending });
          throw error;
        } finally {
          sendingArticles.delete(id);
        }
        updateRecord(id, { result: received });
      });
      if (!signal.aborted) done();
    } catch (error) {
      if (!signal.aborted) {
        if (recordFor(id).result?.status === 'unknown' || received) done(messageOf(error));
        else {
          report(feedback, messageOf(error), true);
          controls.forEach((button, index) => { button.disabled = disabled[index]; });
          editable.forEach((field) => { field.contentEditable = 'true'; });
        }
      }
    } finally {
      busy = false;
    }
  }

  function preview(notice = '') {
    const current = recordFor(id);
    const decision = current.result || displayedResult;
    const title = cleanHtml(edit.title);
    const body = cleanHtml(edit.body);
    const eligible = canApprove(title, body, edit.items);
    const alreadyApproved = current.approved?.title === title.textContent.trim() && current.approved?.body === body.innerHTML;
    const retryable = current.approved && current.result && ['failed', 'unknown'].includes(current.result.status)
      && current.result.version === current.approved.version;

    shell(`<article class="panel preview">
      <div class="preview-heading"><span>게시 미리보기</span><h2 lang="en" id="preview-title"></h2></div>
      <div id="preview-body" lang="en" class="article-content"></div></article>
      ${!eligible ? '<p class="notice">제목과 본문을 작성하고 남은 명칭 확인을 완료해 주세요.</p>' : ''}
      <div id="preview-result">${publishResultMarkup(decision, null)}</div>
      <div class="actions"><p class="feedback" id="publish-feedback" role="status">${e(notice)}</p>
        ${scenarios('publish')}
        <button class="secondary" id="back-to-editor">편집으로 돌아가기</button>
        ${retryable ? `<button class="secondary" id="retry-publish">게시 재시도 · v${e(current.approved.version)}</button>` : ''}
        <button id="approve-publish" ${!eligible || alreadyApproved ? 'disabled' : ''}>승인 및 게시</button></div>`);
    const feedback = container.querySelector('#publish-feedback');
    container.querySelector('#preview-title').append(...title.childNodes);
    container.querySelector('#preview-body').append(...body.childNodes);
    const visibleBody = container.querySelector('#preview-body');
    linkPhotos(visibleBody);

    decorateResult();

    const send = (retry) => approveAndPublish(retry, {
      feedback, scenario: container.querySelector('.sample-control select')?.value,
      approvedVersion: current.approved?.version, done: (message) => preview(message),
    });

    container.querySelector('#back-to-editor').onclick = () => editor();
    container.querySelector('#approve-publish').onclick = () => send(false);
    container.querySelector('#retry-publish')?.addEventListener('click', () => send(true));
  }

  // 게시 결과 상자에 '홈페이지에 없음'·[다시 게시]를 덧붙인다. 화면을 다시 그릴 때마다 부른다.
  function decorateResult() {
    const box = container.querySelector('.result');
    if (!box || box.querySelector('.republish, .post-note')) return;
    const shown = recordFor(id).result || displayedResult;
    if (!shown) return;
    const note = (text) => box.insertAdjacentHTML('beforeend', `<span class="post-note">${e(text)}</span>`);
    let target;
    if (shown.status === 'success') {
      if (post?.state === 'unknown') note('홈페이지 게시 상태를 확인하지 못했습니다.');
      if (post?.state !== 'missing' || post.version !== shown.version) return;
      box.classList.replace('success', 'failure');
      box.querySelector('strong').textContent = `홈페이지에 없음 · 승인본 v${shown.version}`;
      box.querySelector('a')?.remove();
      note(missingNote(post));
      if (!canRepublish(id, post)) {
        note(noApprovedNote);
        return;
      }
      target = post;
    } else {
      // 이 브라우저에 승인본이 없으면 '게시 재시도' 대신 서버의 승인본으로 다시 게시한다
      if (!detail?.republishable || recordFor(id).approved?.version === shown.version) return;
      target = { republishable: true, version: shown.version };
    }
    box.insertAdjacentHTML('beforeend', '<button type="button" class="secondary republish">다시 게시</button>');
    const button = box.querySelector('.republish');
    button.onclick = async () => {
      if (busy || !confirmRepublish(target)) return;
      busy = true;
      button.disabled = true;
      button.textContent = '게시 중…';
      try {
        const result = await republish(id, target);
        detail = await request(path).catch(() => detail);
        displayedResult = result;
        post = undefined;
        if (!signal.aborted && box.isConnected) box.outerHTML = publishResultMarkup(result, null);
      } catch (error) {
        if (!signal.aborted) {
          button.disabled = false;
          button.textContent = '다시 게시';
          box.querySelector('.post-error')?.remove();
          box.insertAdjacentHTML('beforeend', `<span class="post-error error">${e(messageOf(error))}</span>`);
        }
      } finally {
        busy = false;
      }
    };
  }

  if (detail?.publish?.status === 'success') {
    checkPosts([id]).then((found) => {
      if (signal.aborted) return;
      post = found[id];
      decorateResult();
    });
  }

  if (['queued', 'running'].includes(detail?.translate_job?.status)) translate({ job: detail.translate_job });
  else if (draft) editor();
  else start(detail?.translate_job?.status === 'failed' ? detail.translate_job.error?.message : null);
}
