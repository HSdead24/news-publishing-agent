import { request } from '../api/client.js';
import { escapeHtml as e, koreanDate, koreanTime, messageOf, report } from '../ui.js';
import { confirmTerm, listConfirmedTerms } from './confirmed-terms.js';
import { peopleTable } from './people-table.js';

function changesMarkup(title, items, columns) {
  if (!items?.length) return `<p class="muted">${title} 0건</p>`;
  return `<details open><summary>${title} ${items.length}건</summary>
    <div class="table-scroll"><table><thead><tr>${columns.map(([, label]) => `<th scope="col">${label}</th>`).join('')}</tr></thead>
    <tbody>${items.map((item) => `<tr>${columns.map(([key]) => `<td>${e(Array.isArray(item[key]) ? item[key].join(', ') : item[key])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
  </details>`;
}

export async function glossary(container, health, signal) {
  container.innerHTML = `
    <div class="page-heading"><div><h1>용어 관리</h1><p>직제기구표와 담당자가 확정한 영문명을 관리합니다.</p></div></div>
    <section class="panel settings-card"><h2>확인된 명칭</h2>
      <p class="muted">확정한 영문명을 이후 기사 번역에 사용합니다.</p>
      <form id="add-term" class="inline-form">
        <label>한글명<input name="ko" maxlength="80" required></label>
        <label>영문명<input name="en" maxlength="200" required></label>
        <button type="submit">저장</button>
      </form>
      <div class="terms-toolbar">
        <button id="preview-terms" type="button" class="secondary" aria-expanded="false" aria-controls="confirmed-terms">미리보기</button>
        <button id="download-terms" type="button" class="secondary">내보내기</button>
      </div>
      <p id="terms-status" class="feedback" role="status"></p><div id="confirmed-terms" hidden></div>
    </section>
    <section class="panel settings-card"><h2>부서명 용어표</h2>
      <h3>현재 적용 중인 파일</h3>
      <div id="current-glossary" class="muted">현재 용어표를 확인하는 중입니다.</div>
      <form id="upload-glossary" class="inline-form">
        <label>직제기구표 (.xlsx)<input type="file" name="file" accept=".xlsx" required></label>
        <button type="submit">변경 내역 미리보기</button>
      </form>
      <p id="glossary-status" class="feedback" role="status"></p>
      <div id="glossary-preview"></div>
      <div id="glossary-history"></div>
    </section>
    <section id="people-table" class="panel settings-card"></section>`;
  const upload = container.querySelector('#upload-glossary');
  const current = container.querySelector('#current-glossary');
  const preview = container.querySelector('#glossary-preview');
  const history = container.querySelector('#glossary-history');
  const status = container.querySelector('#glossary-status');
  const termsStatus = container.querySelector('#terms-status');
  const termsList = container.querySelector('#confirmed-terms');
  const download = container.querySelector('#download-terms');
  const addTerm = container.querySelector('#add-term');
  const previewTerms = container.querySelector('#preview-terms');
  let glossaryBusy = false;
  let termsBusy = false;

  function showVersion(version) {
    current.innerHTML = `<p><strong>${e(version.source_file || '원본 파일 정보 없음')}</strong>
      <span> · ${e(version.entries)}개 용어</span> · <span>${e(koreanTime(version.generated_at))}</span></p>`;
    if (version.ambiguous?.length) {
      current.innerHTML += changesMarkup('현재 영문명 후보가 여러 개인 항목', version.ambiguous,
        [['ko', '한글명'], ['en', '기본 후보'], ['alternatives', '다른 후보']]);
    }
  }

  async function glossaryAction(button, action) {
    if (glossaryBusy) return;
    glossaryBusy = true;
    button.disabled = true;
    try {
      await action();
    } catch (error) {
      if (!signal.aborted) report(status, messageOf(error), true);
    } finally {
      glossaryBusy = false;
      button.disabled = false;
    }
  }

  async function syncVersions({ changedVersion } = {}) {
    const results = await Promise.allSettled([request('/glossary'), request('/glossary/history')]);
    if (signal.aborted) return;
    const [version, versions] = results;
    if (version.status === 'fulfilled') showVersion(changedVersion || version.value);
    else report(current, messageOf(version.reason) || health.glossary?.error, true);
    if (versions.status === 'rejected') {
      report(history, messageOf(versions.reason), true);
      return;
    }
    history.innerHTML = `<h3>갱신 이력</h3>${versions.value.history.length ? `<ul class="history-list">
      ${versions.value.history.map((entry) => `<li><div><strong>${e(entry.source_file || entry.history_id)}</strong>
        <small>${e(koreanTime(entry.generated_at))} · ${e(entry.entries)}개 용어</small></div>
        <button type="button" class="secondary" data-history-id="${e(entry.history_id)}">되돌리기</button></li>`).join('')}
      </ul>` : '<p class="muted">보관된 이력이 없습니다.</p>'}`;
    for (const button of history.querySelectorAll('button')) {
      button.onclick = () => {
        if (glossaryBusy || !window.confirm('이 버전의 부서명 용어표로 되돌릴까요?')) return;
        glossaryAction(button, async () => {
          const result = await request('/glossary/rollback', {
            method: 'POST', data: { history_id: button.dataset.historyId },
          });
          preview.replaceChildren();
          await syncVersions({ changedVersion: health.mode === 'sample' ? result : undefined });
          report(status, `${result.source_file || '이전 용어표'} 버전으로 되돌렸습니다.`);
        });
      };
    }
  }

  function showPreview(data) {
    preview.innerHTML = `<div class="glossary-diff">
      <h3>${e(data.filename)} <span class="muted">· ${e(data.entries)}개 용어</span></h3>
      ${(data.warnings || []).map((warning) => `<p class="notice">${e(warning)}</p>`).join('')}
      ${changesMarkup('추가', data.added, [['ko', '한글명'], ['en', '영문명']])}
      ${changesMarkup('변경', data.changed, [['ko', '한글명'], ['old_en', '기존 영문명'], ['new_en', '새 영문명']])}
      ${changesMarkup('삭제', data.removed, [['ko', '한글명'], ['en', '영문명']])}
      ${changesMarkup('영문명 후보가 여러 개인 항목', data.ambiguous, [['ko', '한글명'], ['en', '기본 후보'], ['alternatives', '다른 후보']])}
      ${changesMarkup('한·영 이름을 짝지을 수 없는 셀', data.unpaired_cells, [['cell', '셀'], ['text', '내용']])}
      <button type="button">이 파일 적용</button></div>`;
    const button = preview.querySelector('button');
    button.onclick = () => glossaryAction(button, async () => {
      const result = await request('/glossary/apply', {
        method: 'POST', data: { upload_id: data.upload_id, filename: data.filename },
      });
      preview.replaceChildren();
      upload.reset();
      await syncVersions({ changedVersion: health.mode === 'sample' ? result : undefined });
      report(status, `${result.source_file || data.filename} 적용을 완료했습니다.`);
    });
  }

  upload.elements.file.onchange = () => preview.replaceChildren();
  upload.onsubmit = (event) => {
    event.preventDefault();
    const data = new FormData(upload);
    const file = upload.elements.file.files[0];
    if (!file?.size || !/\.xlsx$/i.test(file.name)) {
      report(status, '비어 있지 않은 .xlsx 파일을 선택해 주세요.', true);
      return;
    }
    glossaryAction(upload.querySelector('button'), async () => {
      preview.replaceChildren();
      report(status, '변경 내역을 불러오는 중입니다.');
      const result = await request('/glossary/preview', { method: 'POST', data });
      if (signal.aborted) return;
      if (upload.elements.file.files[0] !== file) {
        report(status, '새로 선택한 파일의 변경 내역을 확인해 주세요.');
        return;
      }
      showPreview(result);
      report(status, '변경 내역을 확인한 뒤 적용해 주세요.');
    });
  };

  async function termAction(button, action) {
    if (termsBusy) return;
    termsBusy = true;
    button.disabled = download.disabled = true;
    try {
      await action();
    } catch (error) {
      if (!signal.aborted) report(termsStatus, messageOf(error), true);
    } finally {
      button.disabled = download.disabled = false;
      termsBusy = false;
    }
  }

  async function saveTerm(data, afterSave) {
    if (!data.term_ko || !data.en) {
      report(termsStatus, '한글명과 영문명을 입력해 주세요.', true);
      return;
    }
    const confirmed = await confirmTerm(data, signal);
    if (!confirmed || signal.aborted) return;
    afterSave?.();
    report(termsStatus, confirmed.kept ? '기존 영문명을 유지했습니다.' : '영문명을 저장했습니다.');
    await syncTerms();
  }

  addTerm.onsubmit = (event) => {
    event.preventDefault();
    termAction(addTerm.querySelector('button'), () => saveTerm({
      term_ko: addTerm.elements.ko.value.trim(), en: addTerm.elements.en.value.trim(),
    }, () => addTerm.reset()));
  };

  previewTerms.onclick = () => termAction(previewTerms, async () => {
    termsList.hidden = !termsList.hidden;
    previewTerms.setAttribute('aria-expanded', String(!termsList.hidden));
    previewTerms.textContent = termsList.hidden ? '미리보기' : '미리보기 닫기';
    await syncTerms();
  });

  async function syncTerms() {
    if (termsList.hidden || signal.aborted) return;
    termsList.textContent = '확인된 명칭을 불러오는 중입니다.';
    const terms = await listConfirmedTerms().catch((error) => {
      if (!signal.aborted) termsList.textContent = messageOf(error);
      return null;
    });
    if (!terms || signal.aborted) return;

    termsList.innerHTML = terms.length ? `<div class="table-scroll"><table aria-label="확인된 명칭 목록">
      <thead><tr><th scope="col">한글명</th><th scope="col">영문명</th>
        <th scope="col">갱신일</th><th scope="col">관리</th></tr></thead>
      <tbody>${terms.map((term) => `<tr>
        <th scope="row">${e(term.term_ko)}</th>
        <td><span class="term-value">${e(term.en)}</span>
          <form class="term-edit-form" hidden>
            <label>영문명<input name="en" value="${e(term.en)}" maxlength="200" required></label>
            <button type="submit" class="secondary">저장</button>
            <button type="button" class="secondary term-cancel">취소</button>
          </form></td>
        <td>${e(koreanTime(term.updated_at))}</td>
        <td><div class="term-actions">
          <button type="button" class="secondary edit-term">수정</button>
          <button type="button" class="secondary delete-term">삭제</button>
        </div></td></tr>`).join('')}</tbody></table></div>`
      : '<p class="muted">확정한 명칭이 없습니다.</p>';

    [...termsList.querySelectorAll('tbody tr')].forEach((row, index) => {
      const term = terms[index];
      const form = row.querySelector('form');
      const value = row.querySelector('.term-value');
      const edit = row.querySelector('.edit-term');
      const remove = row.querySelector('.delete-term');

      function setEditing(active) {
        value.hidden = active;
        form.hidden = !active;
        edit.disabled = active;
        if (active) form.elements.en.focus();
        else {
          form.reset();
          edit.focus();
        }
      }

      edit.onclick = () => { if (!termsBusy) setEditing(true); };
      form.querySelector('.term-cancel').onclick = () => { if (!termsBusy) setEditing(false); };
      form.onsubmit = (event) => {
        event.preventDefault();
        termAction(form.querySelector('[type="submit"]'), () => saveTerm({
          term_ko: term.term_ko, en: form.elements.en.value.trim(),
          article_id: term.article_id, note: term.note,
        }));
      };
      remove.onclick = () => {
        if (termsBusy || !window.confirm(`${term.term_ko}의 확인된 명칭을 삭제할까요?`)) return;
        termAction(remove, async () => {
          await request(`/confirmed-terms?${new URLSearchParams({ term_ko: term.term_ko })}`, { method: 'DELETE' });
          if (!signal.aborted) report(termsStatus, '확인된 명칭을 삭제했습니다.');
          await syncTerms();
        });
      };
    });
  }

  download.onclick = async () => {
    if (termsBusy) return;
    termsBusy = true;
    download.disabled = true;
    try {
      const terms = await listConfirmedTerms();
      if (signal.aborted) return;
      if (!terms.length) {
        report(termsStatus, '다운로드할 확인된 명칭이 없습니다.');
        return;
      }
      const { default: writeExcelFile } = await import('write-excel-file/browser');
      if (signal.aborted) return;
      const rows = [
        ['한글명', '영문명', '갱신일 (KST)'].map((value) => ({ value, fontWeight: 'bold' })),
        ...terms.map((term) => [term.term_ko, term.en, koreanTime(term.updated_at)]
          .map((value) => ({ type: String, value }))),
      ];
      await writeExcelFile(rows, {
        sheet: '확인된 명칭', columns: [{ width: 32 }, { width: 58 }, { width: 26 }],
      }).toFile(`확인된-명칭-${koreanDate()}.xlsx`);
      if (!signal.aborted) report(termsStatus, `확인된 명칭 ${terms.length}건을 Excel 파일로 내보냈습니다.`);
    } catch (error) {
      if (!signal.aborted) report(termsStatus, messageOf(error), true);
    } finally {
      termsBusy = false;
      download.disabled = false;
    }
  };

  await Promise.all([syncVersions(), peopleTable(container.querySelector('#people-table'), signal)]);
}
