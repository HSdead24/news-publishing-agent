// 데스크톱 앱 안에서는 앱이 띄운 내장 서버 주소를 쓴다 (electron/app-preload.cjs)
const base = (globalThis.editorialDesktop?.apiUrl || import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');
let mode;

export function currentMode() {
  return mode;
}

export async function request(path, { method = 'GET', data, scenario } = {}) {
  const headers = {};
  let body = data;
  if (data !== undefined && !(data instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(data);
  }
  if (mode === 'sample' && scenario) headers['X-Sample-Scenario'] = scenario;

  let response;
  try {
    response = await fetch(base + path, { method, headers, body, cache: 'no-store' });
  } catch {
    throw new Error('API 서버에 연결할 수 없습니다. 서버가 실행 중인지 확인해 주세요.');
  }

  const payload = await response.json().catch(() => null);
  const responseMode = response.headers.get('X-GY-Mode') || payload?.mode;
  if (mode && responseMode && mode !== responseMode) {
    throw new Error('API 실행 모드가 변경되었습니다. 화면을 새로고침해 주세요.');
  }
  if (!response.ok || !payload) {
    const error = new Error(payload?.error?.message || `API 응답을 확인해 주세요 (HTTP ${response.status}).`);
    error.status = response.status;
    throw error;
  }
  if (path === '/health') {
    if (!['sample', 'live'].includes(payload.mode)) throw new Error('API 실행 모드를 확인할 수 없습니다.');
    mode = payload.mode;
  }
  return payload;
}
