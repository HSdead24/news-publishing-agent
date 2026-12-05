// 데스크톱 앱 설정 화면: 번역·검증 서비스, API 키, 게시할 WordPress(앱 안의 시험용 / 다른 사이트).
// 서비스별 기본 모델은 common/config.py의 DEFAULT_MODELS와 같게 유지한다.
const PROVIDERS = [
  ['openai', 'OpenAI (ChatGPT)', 'gpt-6-luna'],
  ['anthropic', 'Anthropic (Claude)', 'claude-sonnet-5-5'],
  ['gemini', 'Google (Gemini)', 'gemini-3.8-flash'],
];
const SECRETS = ['translate_api_key', 'proofread_api_key', 'wp_app_password'];
const form = document.querySelector('#form');
const status = document.querySelector('#status');
const checkResult = document.querySelector('#check-result');
const field = (name) => form.elements[name];

function values() {
  const data = Object.fromEntries(new FormData(form));
  data.mode = form.querySelector('[name=mode]:checked')?.value || 'live';
  data.wp_target = form.querySelector('[name=wp_target]:checked')?.value || 'builtin';
  return data;
}

function showModelHints() {
  for (const role of ['translate', 'proofread']) {
    const provider = PROVIDERS.find(([key]) => key === field(`${role}_provider`).value);
    field(`${role}_model`).placeholder = provider ? `기본: ${provider[2]}` : '';
  }
}

function showMode() {
  const { mode, wp_target: target } = values();
  const sample = mode === 'sample';
  document.querySelector('#wp-external').hidden = target !== 'external';
  for (const fieldset of form.querySelectorAll('fieldset')) {
    if (fieldset.querySelector('[name=mode]')) continue;
    fieldset.classList.toggle('muted', sample);
  }
}

function report(element, text, error = false) {
  element.textContent = text;
  element.classList.toggle('error', error);
  element.classList.toggle('ok', !error && !!text);
}

async function load() {
  const { firstRun, values: saved, saved: stored, folder } = await window.editorialDesktop.getSettings();
  for (const role of ['translate', 'proofread']) {
    field(`${role}_provider`).innerHTML = PROVIDERS.map(([key, label]) => `<option value="${key}">${label}</option>`).join('');
  }
  for (const [name, value] of Object.entries(saved)) {
    if (name === 'mode') form.querySelector(`[name=mode][value=${value === 'sample' ? 'sample' : 'live'}]`).checked = true;
    else if (name === 'wp_target') form.querySelector(`[name=wp_target][value=${value === 'external' ? 'external' : 'builtin'}]`).checked = true;
    else if (field(name)) field(name).value = value;
  }
  for (const name of SECRETS) field(name).placeholder = stored[name] ? '저장됨 · 바꾸려면 새로 입력' : '';
  document.querySelector('#intro').hidden = !firstRun;
  document.querySelector('#sample').hidden = !firstRun;
  document.querySelector('#save').textContent = firstRun ? '저장하고 시작' : '저장하고 다시 시작';
  document.querySelector('#folder').textContent = folder;
  showModelHints();
  showMode();
}

async function save(data) {
  for (const button of form.querySelectorAll('button')) button.disabled = true;
  report(status, '저장하는 중입니다.');
  const result = await window.editorialDesktop.saveSettings(data);
  if (!result.ok) {
    report(status, result.message, true);
    for (const button of form.querySelectorAll('button')) button.disabled = false;
  }
}

form.addEventListener('change', () => {
  showModelHints();
  showMode();
});
form.addEventListener('submit', (event) => {
  event.preventDefault();
  void save(values());
});
document.querySelector('#sample').onclick = () => save({ ...values(), mode: 'sample' });
document.querySelector('#check').onclick = async (event) => {
  event.target.disabled = true;
  report(checkResult, '확인하는 중입니다.');
  const result = await window.editorialDesktop.checkWordPress(values());
  report(checkResult, result.message, !result.ok);
  event.target.disabled = false;
};

void load();
