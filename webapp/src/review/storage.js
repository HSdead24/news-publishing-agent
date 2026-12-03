import { currentMode } from '../api/client.js';

function key(id) {
  return `sogang:editorial:${currentMode()}:${id}`;
}

export function recordFor(id) {
  const saved = localStorage.getItem(key(id));
  return saved ? JSON.parse(saved) : {};
}

export function updateRecord(id, updates) {
  const record = { ...recordFor(id), ...updates };
  try {
    localStorage.setItem(key(id), JSON.stringify(record));
  } catch {
    throw new Error('브라우저에 저장할 수 없습니다. 저장 공간과 브라우저 설정을 확인해 주세요.');
  }
  return record;
}

export function lockArticle(id, callback) {
  if (!navigator.locks) return Promise.reject(new Error('게시하려면 최신 Chrome 또는 Web Locks를 지원하는 브라우저에서 열어 주세요.'));
  return navigator.locks.request(key(id), callback);
}
