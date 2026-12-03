const entities = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

export function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (character) => entities[character]);
}

export function httpUrl(value) {
  if (!value) return '';
  try {
    const url = new URL(value);
    return ['https:', 'http:'].includes(url.protocol) ? url.href : '';
  } catch {
    return '';
  }
}

export const boards = {
  news: '서강 뉴스',
  people: '서강 피플',
  research: '연구 성과',
};

export function koreanDate(date = new Date()) {
  return new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Seoul' }).format(date);
}

export function koreanTime(value) {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat('ko-KR', {
    dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Seoul',
  }).format(date);
}

export function report(node, message, error = false) {
  node.textContent = message;
  node.classList.toggle('error', error);
}

export function messageOf(error) {
  return error instanceof Error ? error.message : String(error);
}

export let confirmNavigation;

export function setNavigationGuard(guard) {
  confirmNavigation = guard;
}
