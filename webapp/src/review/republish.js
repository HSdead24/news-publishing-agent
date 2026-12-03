// 게시한 글이 홈페이지에 남아 있는지 확인하고, 승인본 그대로 다시 게시한다.
import { request } from '../api/client.js';
import { lockArticle, recordFor, sendingArticles, updateRecord } from './storage.js';

const hiddenStates = { trash: '휴지통', private: '비공개', draft: '임시글', pending: '검토 대기', future: '예약' };

export function missingNote(post) {
  return post.post_status ? `WordPress에서 ${hiddenStates[post.post_status] || post.post_status} 상태입니다.`
    : 'WordPress에서 삭제되었거나 찾을 수 없습니다.';
}

/** {기사 번호: {state, post_status, version, republishable}}. 요청이 실패하면 'unknown'(삭제로 보지 않는다). */
export async function checkPosts(ids) {
  const found = {};
  for (let start = 0; start < ids.length; start += 100) {
    const chunk = ids.slice(start, start + 100);
    try {
      const params = new URLSearchParams(chunk.map((id) => ['article_id', id]));
      Object.assign(found, (await request(`/post-status?${params}`)).statuses);
    } catch {
      for (const id of chunk) found[id] = { state: 'unknown' };
    }
  }
  return found;
}

/** 승인본이 서버나 이 브라우저에 있어야 다시 게시할 수 있다. */
export function canRepublish(id, { republishable, version }) {
  return !!republishable || recordFor(id).approved?.version === version;
}

export const noApprovedNote = '승인했던 브라우저에서 다시 게시할 수 있습니다.';

export function confirmRepublish(post) {
  const hidden = hiddenStates[post.post_status];
  return window.confirm(hidden ? `WordPress의 글이 ${hidden} 상태입니다. 승인본으로 덮어써서 다시 공개할까요?`
    : '승인했던 내용 그대로 홈페이지에 다시 게시할까요?');
}

/** 게시 결과를 돌려준다. 요청을 보내는 동안에는 sendingArticles에 들어 있어 화면에 '게시 중'으로 보인다. */
export async function republish(id, { republishable, version }) {
  if (sendingArticles.has(id)) throw new Error('이미 게시를 요청했습니다.');
  sendingArticles.add(id);
  try {
    return await lockArticle(id, async () => {
      const { approved } = recordFor(id);
      const local = approved?.version === version ? approved : null;
      if (!republishable && !local) throw new Error(`저장된 승인본이 없습니다. ${noApprovedNote}`);
      const path = `/articles/${encodeURIComponent(id)}`;
      const result = republishable ? await request(`${path}/republish`, { method: 'POST' })
        : await request(`${path}/publish`, { method: 'POST', data: local });
      if (recordFor(id).approved?.version === result.version) updateRecord(id, { result });
      return result;
    });
  } finally {
    sendingArticles.delete(id);
  }
}
