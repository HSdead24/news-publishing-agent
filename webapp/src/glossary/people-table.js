import { request } from '../api/client.js';
import { escapeHtml as e, httpUrl, koreanTime, messageOf, report } from '../ui.js';

function nameCells(person) {
  const source = httpUrl(person.source_url);
  return `<td>${e(person.ko)}</td><td>${e(person.en)}</td><td>${e(person.title)}</td>
    <td>${source ? `<a href="${e(source)}" target="_blank" rel="noopener noreferrer">출처 보기 ↗</a>` : '—'}</td>`;
}

function nameTable(rows, compare = false) {
  if (!rows.length) return '<p class="muted">표시할 항목이 없습니다.</p>';
  return `<div class="table-scroll"><table>
    <thead><tr>${compare ? '<th scope="col">구분</th>' : ''}
      <th scope="col">한글명</th><th scope="col">영문명</th>
      <th scope="col">구분용 직함</th><th scope="col">출처</th></tr></thead>
    <tbody>${rows.map((person) => `<tr>${compare ? `<th scope="row">${e(person.version)}</th>` : ''}
      ${nameCells(person)}</tr>`).join('')}</tbody>
    </table></div>`;
}

export async function peopleTable(container, signal) {
  container.innerHTML = `
    <h2>인명 표기표</h2>
    <div id="people-current" class="muted">현재 인명 표기표를 불러오는 중입니다.</div>
    <form id="upload-people" class="inline-form">
      <label>인명 표기표 (.xlsx)<input type="file" name="file" accept=".xlsx" required aria-describedby="people-format"></label>
      <button type="submit">인명 변경 내역 미리보기</button>
    </form>
    <p id="people-format" class="muted">첫 번째 시트의 첫 행에 한글명, 영문명, 구분용 직함, 출처 URL을 순서대로 입력해 주세요.</p>
    <p id="people-status" class="feedback" role="status"></p>
    <div id="people-preview"></div>`;

  const current = container.querySelector('#people-current');
  const form = container.querySelector('#upload-people');
  const fileInput = form.elements.file;
  const button = form.querySelector('button');
  const status = container.querySelector('#people-status');
  const preview = container.querySelector('#people-preview');

  function showCurrent(table) {
    current.classList.remove('error');
    current.innerHTML = `<p><strong>${e(table.source_file || '기본 인명 표기표')}</strong> · ${table.entries}명
      ${table.applied_at ? ` · ${e(koreanTime(table.applied_at))}` : ''}</p>
      <details><summary>현재 인명 목록 보기</summary>${nameTable(table.items)}</details>`;
  }

  function showPreview(data) {
    const changed = data.changed.flatMap(({ before, after }) => [
      { ...before, version: '이전' }, { ...after, version: '적용 후' },
    ]);
    preview.innerHTML = `<div class="glossary-diff">
      <h3>${e(data.filename)} · ${data.entries}명</h3>
      <p>적용하면 현재 인명 표기표 전체가 이 파일의 목록으로 교체됩니다.</p>
      ${[['추가', data.added], ['변경', changed, true], ['삭제', data.removed]].map(([label, rows, compare]) =>
        `<details ${rows.length ? 'open' : ''}><summary>${label} ${compare ? rows.length / 2 : rows.length}건</summary>
          ${nameTable(rows, compare)}</details>`).join('')}
      <button type="button">인명 표기표 적용</button></div>`;
    const apply = preview.querySelector('button');
    apply.onclick = async () => {
      apply.disabled = true;
      button.disabled = true;
      fileInput.disabled = true;
      try {
        const table = await request('/people/apply', { method: 'POST', data: { upload_id: data.upload_id } });
        if (signal.aborted) return;
        showCurrent(table);
        preview.replaceChildren();
        form.reset();
        report(status, `인명 표기표 ${table.entries}명을 적용했습니다.`);
      } catch (error) {
        if (!signal.aborted) report(status, messageOf(error), true);
      } finally {
        apply.disabled = false;
        button.disabled = false;
        fileInput.disabled = false;
      }
    };
  }

  fileInput.onchange = () => {
    preview.replaceChildren();
    report(status, '');
  };
  form.onsubmit = async (event) => {
    event.preventDefault();
    const file = fileInput.files[0];
    if (!file?.size || !/\.xlsx$/i.test(file.name)) {
      report(status, '비어 있지 않은 .xlsx 파일을 선택해 주세요.', true);
      return;
    }
    const data = new FormData(form);
    button.disabled = true;
    fileInput.disabled = true;
    preview.replaceChildren();
    report(status, '인명 변경 내역을 불러오는 중입니다.');
    try {
      const result = await request('/people/preview', { method: 'POST', data });
      if (signal.aborted) return;
      showPreview(result);
      report(status, '변경 내역을 확인한 뒤 적용해 주세요.');
    } catch (error) {
      if (!signal.aborted) report(status, messageOf(error), true);
    } finally {
      button.disabled = false;
      fileInput.disabled = false;
    }
  };

  try {
    const table = await request('/people');
    if (!signal.aborted) showCurrent(table);
  } catch (error) {
    if (!signal.aborted) report(current, messageOf(error), true);
  }
}
