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

/** 이 창에서 게시 요청을 보내고 응답을 기다리는 기사 */
export const sendingArticles = new Set();

const publishStates = { success: 'published', failed: 'publish_failed', unknown: 'publish_unknown' };

/**
 * 게시 상태: 'publishing' | 'published' | 'publish_failed' | 'publish_unknown' | null(게시 시도 없음)
 * 브라우저는 요청을 보내기 전에 '결과 확인 필요'를 임시로 적어 두므로, 서버에 같거나 더 새 버전의 결과가 있으면 서버를 따른다.
 */
export function publishState(id, { publishing, publish } = {}) {
  if (publishing || sendingArticles.has(id)) return 'publishing';
  const local = recordFor(id).result;
  const result = publish && !(local && local.version > publish.version) ? publish : local;
  return publishStates[result?.status] ?? null;
}

export function lockArticle(id, callback) {
  if (!navigator.locks) return Promise.reject(new Error('게시하려면 최신 Chrome 또는 Web Locks를 지원하는 브라우저에서 열어 주세요.'));
  return navigator.locks.request(key(id), callback);
}
