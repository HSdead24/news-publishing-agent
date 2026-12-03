import { currentMode, request } from '../api/client.js';
import { escapeHtml as e } from '../ui.js';

export async function listConfirmedTerms() {
  const { terms } = await request('/confirmed-terms');
  return terms;
}

function chooseEnglishName(current, proposed, signal) {
  if (signal.aborted) return Promise.resolve('');
  const dialog = document.createElement('dialog');
  dialog.className = 'term-dialog';
  dialog.setAttribute('aria-labelledby', 'term-conflict-title');
  dialog.innerHTML = `<form method="dialog">
    <h2 id="term-conflict-title">이미 확인된 명칭입니다</h2>
    <p><strong>${e(current.term_ko)}</strong>에 적용할 영문명을 선택해 주세요.</p>
    <dl><dt>기존 영문명</dt><dd>${e(current.en)}</dd>
      <dt>새 영문명</dt><dd>${e(proposed)}</dd></dl>
    <div class="dialog-actions">
      <button class="secondary" value="keep" autofocus>기존 영문명 유지</button>
      <button value="replace">새 영문명으로 대체</button>
    </div>
  </form>`;
  document.body.append(dialog);

  return new Promise((resolve) => {
    const cancel = () => dialog.close();
    dialog.addEventListener('close', () => {
      signal.removeEventListener('abort', cancel);
      dialog.remove();
      resolve(dialog.returnValue);
    }, { once: true });
    signal.addEventListener('abort', cancel, { once: true });
    dialog.showModal();
  });
}

export async function confirmTerm(data, signal) {
  const term_ko = data.term_ko.trim();
  const proposed = data.en.trim();

  async function confirm() {
    if (signal.aborted) return null;
    const terms = await listConfirmedTerms();
    const current = terms.find((term) => term.term_ko === term_ko);
    if (current) {
      const choice = await chooseEnglishName(current, proposed, signal);
      if (signal.aborted || !choice) return null;
      if (choice === 'keep') return { en: current.en, kept: true };
      if (current.en === proposed) return { en: current.en, kept: false };
    }

    if (signal.aborted) return null;
    const saved = await request('/confirmed-terms', {
      method: 'POST', data: { ...data, term_ko, en: proposed },
    });
    return { en: saved.en, kept: false };
  }

  if (!navigator.locks) return confirm();
  return navigator.locks.request(`sogang:confirmed-terms:${currentMode()}`, { signal }, confirm);
}
