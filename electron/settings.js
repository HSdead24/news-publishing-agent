// 데스크톱 앱 설정 화면: 번역·검증 서비스, API 키, 게시할 WordPress(앱 안의 시험용 / 다른 사이트).
// 서비스별 기본 모델은 common/config.py의 DEFAULT_MODELS와 같게 유지한다.
const PROVIDERS = [
  ['openai', 'OpenAI (ChatGPT)', 'gpt-6-luna'],
  ['anthropic', 'Anthropic (Claude)', 'claude-sonnet-5-5'],
  ['gemini', 'Google (Gemini)', 'gemini-3.8-flash'],
];
const form = document.querySelector('#form');
const status = document.querySelector('#status');
const checkResult = document.querySelector('#check-result');
const field = (name) => form.elements[name];
const NAMES = { openai: 'OpenAI', anthropic: 'Anthropic', gemini: 'Google' };
let storedSecrets = {};
let evaluation = null; // 앱에 들어 있는 평가 전용 키: { providers: ['openai', …], expires: '2027-01-03' }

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

/** 키 칸 안내: 본인 키 저장됨 / 평가용 키 사용 중 / 비어 있음 */
function showKeyHints() {
  for (const role of ['translate', 'proofread']) {
    const name = `${role}_api_key`;
    const provider = field(`${role}_provider`).value;
    field(name).placeholder = storedSecrets[name] ? '저장됨 · 바꾸려면 새로 입력'
      : evaluation?.providers.includes(provider) ? '평가용 키 사용 중 · 바꾸려면 본인 키 입력' : '';
  }
  field('wp_app_password').placeholder = storedSecrets.wp_app_password ? '저장됨 · 바꾸려면 새로 입력' : '';
}

function showEvaluation() {
  const note = document.querySelector('#evaluation');
  note.hidden = !evaluation;
  if (!evaluation) return;
  const services = evaluation.providers.map((key) => NAMES[key] || key).join('·');
  note.textContent = `이 앱에는 팀이 평가 전용으로 발급한 API 키(${services})가 들어 있어, 키를 입력하지 않아도 실제 모드로 번역할 수 있습니다.`
    + (evaluation.expires ? ` 평가용 키는 ${evaluation.expires}까지 쓸 수 있습니다.` : '')
    + ' 사용 한도를 넘었거나 실제 업무에 쓸 때는 아래 API 키 칸에 본인 키를 입력해 교체하세요.';
  document.querySelector('#intro-keys').textContent = '평가용 API 키가 들어 있어 바로 시작할 수 있습니다.';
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
  const { firstRun, values: saved, saved: stored, folder, evaluation: bundled } = await window.editorialDesktop.getSettings();
  storedSecrets = stored;
  evaluation = bundled;
  for (const role of ['translate', 'proofread']) {
    field(`${role}_provider`).innerHTML = PROVIDERS.map(([key, label]) => `<option value="${key}">${label}</option>`).join('');
  }
  for (const [name, value] of Object.entries(saved)) {
    if (name === 'mode') form.querySelector(`[name=mode][value=${value === 'sample' ? 'sample' : 'live'}]`).checked = true;
    else if (name === 'wp_target') form.querySelector(`[name=wp_target][value=${value === 'external' ? 'external' : 'builtin'}]`).checked = true;
    else if (field(name)) field(name).value = value;
  }
  document.querySelector('#intro').hidden = !firstRun;
  document.querySelector('#sample').hidden = !firstRun;
  document.querySelector('#save').textContent = firstRun ? '저장하고 시작' : '저장하고 다시 시작';
  document.querySelector('#folder').textContent = folder;
  showModelHints();
  showKeyHints();
  showEvaluation();
  showMode();
}

async function save(data) {
  if (field('save').disabled) return;
  for (const button of form.querySelectorAll('button')) button.disabled = true;
  report(status, '앱을 준비하는 중입니다. 첫 실행은 약 1분 정도 걸릴 수 있습니다.');
  try {
    const result = await window.editorialDesktop.saveSettings(data);
    if (!result.ok) throw new Error(result.message || '설정을 저장하지 못했습니다.');
  } catch (error) {
    report(status, error.message, true);
    for (const button of form.querySelectorAll('button')) button.disabled = false;
  }
}

form.addEventListener('change', () => {
  showModelHints();
  showKeyHints();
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
