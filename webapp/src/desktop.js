const STORAGE_KEY = 'sogang:desktop-connection';
const ADDRESS = 'http://127.0.0.1:42731';
const SCHEME = 'sogang-editorial';

// 데스크톱 앱 안에서는 플로팅 창이 앱에 들어 있으므로 설치·연결 없이 바로 켜고 끈다.
function embeddedControls(toggle, desktop) {
  const badge = toggle.querySelector('[data-desktop-badge]');
  let open = false;
  const show = () => {
    badge.textContent = open ? '켜짐' : '꺼짐';
    toggle.setAttribute('aria-checked', String(open));
    toggle.disabled = false;
  };
  const refresh = async () => {
    open = await desktop.panelOpen().catch(() => false);
    show();
  };
  toggle.onclick = async () => {
    toggle.disabled = true;
    open = await desktop.togglePanel().catch(() => open);
    show();
  };
  desktop.onPanelChange?.((value) => {
    open = value;
    show();
  });
  window.addEventListener('focus', refresh);
  window.setInterval(refresh, 2500);
  void refresh();
  return (target) => {
    const note = document.createElement('p');
    note.textContent = '이 앱에는 플로팅 창이 들어 있어 따로 설치하지 않아도 됩니다. 상단의 플로팅 창 버튼이나 메뉴의 보기 → 플로팅 창 켜기/끄기로 켜고 끕니다.';
    target.append(note);
  };
}

export function desktopControls(toggle, notice) {
  if (globalThis.editorialDesktop) return embeddedControls(toggle, globalThis.editorialDesktop);
  const panel = document.createElement('div');
  panel.className = 'desktop-setup';
  panel.innerHTML = `
    <p role="status" data-desktop-message></p>
    <div data-desktop-setup>
      <h3>초기 설정</h3>
      <ol>
        <li>이 컴퓨터용 앱을 내려받아 압축을 풀고 한 번 실행하세요.
          <ul class="desktop-downloads"></ul>
          <p class="muted" data-desktop-download-note></p>
        </li>
        <li><button type="button" data-desktop-pair>연결 확인</button>을 누른 뒤 앱의 연결 요청을 승인하세요.</li>
      </ol>
    </div>
    <button type="button" class="secondary" data-desktop-repair hidden>다시 연결</button>`;

  const query = (selector) => panel.querySelector(selector);
  const badge = toggle.querySelector('[data-desktop-badge]');
  const message = query('[data-desktop-message]');
  const setup = query('[data-desktop-setup]');
  const pairButton = query('[data-desktop-pair]');
  const repair = query('[data-desktop-repair]');
  let token = localStorage.getItem(STORAGE_KEY);
  let busy = false;
  let running = false;
  let disconnected = false;
  let revision = 0;

  function showNotice(text, showGuideLink = false) {
    notice.querySelector('span').textContent = text;
    notice.querySelector('a').hidden = !showGuideLink;
    notice.hidden = !text;
  }

  function show() {
    setup.hidden = !!token;
    repair.hidden = !token;
    badge.textContent = busy ? '연결 확인 중' : running ? '켜짐' : '꺼짐';
    toggle.setAttribute('aria-checked', String(running));
    toggle.disabled = busy;
    repair.disabled = pairButton.disabled = busy;
  }

  async function request(action, key, method = 'GET') {
    try {
      const response = await fetch(`${ADDRESS}/${action}`, {
        method, headers: { Authorization: `Bearer ${key}` }, signal: AbortSignal.timeout(1800),
      });
      if (response.ok) return await response.json();
      if (response.status === 401) return { disconnected: true };
    } catch {
      // The loopback server is absent while the app is closed.
    }
    return null;
  }

  async function refresh() {
    if (!token || busy) return;
    const started = revision;
    const result = await request('status', token);
    if (busy || started !== revision) return;
    running = result?.running === true;
    if (result?.disconnected) {
      message.textContent = '앱을 다시 연결해 주세요.';
      showNotice('플로팅 창 연결 정보를 확인할 수 없습니다.', true);
    } else if (disconnected) {
      showNotice('');
    }
    disconnected = !!result?.disconnected;
    show();
  }

  function launch(url) {
    const link = document.createElement('a');
    link.href = url;
    link.click();
  }

  async function waitFor(key, target, pairing = false) {
    const until = Date.now() + (target ? 45_000 : 8_000);
    while (Date.now() < until) {
      const result = await request('status', key);
      if (target ? result?.running === true : !result) return;
      if (result?.disconnected && !pairing) throw new Error('플로팅 창을 다시 연결해 주세요.');
      await new Promise((resolve) => setTimeout(resolve, 650));
    }
    throw new Error(target ? '실행을 확인할 수 없습니다. 앱 설치와 브라우저의 앱 열기 권한을 확인해 주세요.'
      : '종료를 확인할 수 없습니다. 플로팅 창의 ×를 눌러 주세요.');
  }

  async function change(action) {
    if (busy) return;
    const opening = action === 'pair' || !running;
    showNotice('');
    busy = true;
    revision++;
    message.textContent = '플로팅 창 상태를 확인하는 중입니다.';
    show();

    try {
      if (action === 'pair' || !token || disconnected) {
        const proposed = [...crypto.getRandomValues(new Uint8Array(32))]
          .map((byte) => byte.toString(16).padStart(2, '0')).join('');
        launch(`${SCHEME}://pair?token=${proposed}`);
        await waitFor(proposed, true, true);
        localStorage.setItem(STORAGE_KEY, proposed);
        token = proposed;
        running = true;
        disconnected = false;
        message.textContent = '플로팅 창이 연결되었습니다.';
      } else if (running) {
        const result = await request('stop', token, 'POST');
        if (!result || result.disconnected) throw new Error('앱에 종료 요청을 전송하지 못했습니다.');
        await waitFor(token, false);
        running = false;
        message.textContent = '플로팅 창을 껐습니다.';
      } else {
        launch(`${SCHEME}://open`);
        await waitFor(token, true);
        running = true;
        message.textContent = '플로팅 창을 켰습니다.';
      }
    } catch (error) {
      message.textContent = error.message;
      if (action === 'toggle') showNotice(error.message, opening);
    } finally {
      busy = false;
      show();
    }
  }

  pairButton.onclick = repair.onclick = () => change('pair');
  toggle.onclick = () => change('toggle');
  window.addEventListener('focus', refresh);
  window.setInterval(refresh, 2500);

  const downloadNote = query('[data-desktop-download-note]');
  fetch(`${import.meta.env.BASE_URL}desktop/manifest.json`, { cache: 'no-store' })
    .then((response) => response.json())
    .then((files) => {
      if (!files.length) throw new Error('empty');
      for (const { filename, label } of files) {
        const row = document.createElement('li');
        const link = document.createElement('a');
        link.href = `${import.meta.env.BASE_URL}desktop/${encodeURIComponent(filename)}`;
        link.download = filename;
        link.textContent = `${label} 다운로드`;
        row.append(link);
        query('.desktop-downloads').append(row);
      }
    })
    .catch(() => { downloadNote.textContent = '설치 파일이 아직 제공되지 않았습니다. 담당자에게 설치 파일을 요청해 주세요.'; });
  show();
  void refresh();
  return (target) => target.append(panel);
}
