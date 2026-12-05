// 서버를 품은 데스크톱 앱: 설정 저장, 내장 서버 실행·종료, 웹앱 제공.
// 앱 안에 server/(PyInstaller로 묶은 API 서버)가 있으면 이 방식으로 동작한다.
// 개발 중에는 EDITORIAL_DEV_SERVER=1로 저장소의 .venv Python과 webapp/dist를 대신 쓴다.
const { app, net, protocol, safeStorage } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { createServer } = require('node:net');
const { pathToFileURL } = require('node:url');
const wordpress = require('./wordpress.cjs');

const WEB_SCHEME = 'editorial';
const WEB_ORIGIN = `${WEB_SCHEME}://app`; // 포트가 바뀌어도 웹앱의 브라우저 저장 내용이 유지되도록 고정 주소에서 띄운다
const REPOSITORY = path.join(__dirname, '..');
const WINDOWS = process.platform === 'win32';
const START_TIMEOUT_MS = 90_000; // 처음 실행할 때는 OS의 보안 검사로 오래 걸릴 수 있다

// 설정 화면의 항목 → 서버 환경변수 (common/config.py와 같은 이름)
const ENV_NAMES = {
  mode: 'API_MODE',
  translate_provider: 'TRANSLATE_PROVIDER',
  translate_api_key: 'TRANSLATE_API_KEY',
  translate_model: 'TRANSLATE_MODEL',
  proofread_provider: 'PROOFREAD_PROVIDER',
  proofread_api_key: 'PROOFREAD_API_KEY',
  proofread_model: 'PROOFREAD_MODEL',
  wp_base_url: 'WP_BASE_URL',
  wp_user: 'WP_USER',
  wp_app_password: 'WP_APP_PASSWORD',
};
const SECRET_FIELDS = ['translate_api_key', 'proofread_api_key', 'wp_app_password'];
const PROVIDERS = ['openai', 'anthropic', 'gemini'];
// 게시할 WordPress: builtin = 앱 안의 시험용 WordPress(평가·시연용, 입력할 것 없음), external = 주소·계정을 입력한 다른 사이트
const WP_TARGETS = ['builtin', 'external'];
// 서비스를 비웠을 때의 기본 조합 (common/config.py의 Settings와 같게 유지)
const DEFAULTS = { mode: 'live', translate_provider: 'openai', proofread_provider: 'anthropic', wp_target: 'builtin', wp_base_url: '' };

let child;
let port;
let outputTail = [];

function isEmbedded() {
  if (app.isPackaged) return fs.existsSync(path.join(process.resourcesPath, 'server'));
  return process.env.EDITORIAL_DEV_SERVER === '1';
}

/** app.whenReady() 전에 부른다. */
function prepare() {
  // 플로팅 창 전용 앱과 섞이지 않도록 저장 위치를 고정한다. (시험용으로 EDITORIAL_USER_DATA를 쓸 수 있다)
  app.setName('서강 기사 편집실');
  app.setPath('userData', process.env.EDITORIAL_USER_DATA || path.join(app.getPath('appData'), 'Sogang Editorial'));
  protocol.registerSchemesAsPrivileged([{
    scheme: WEB_SCHEME,
    privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true },
  }]);
}

const folders = () => {
  const root = app.getPath('userData');
  return {
    root, data: path.join(root, 'data'), logs: path.join(root, 'logs'), glossary: path.join(root, 'glossary'),
    wordpress: path.join(root, 'wordpress'),
  };
};

function webappDir() {
  return app.isPackaged ? path.join(process.resourcesPath, 'webapp') : path.join(REPOSITORY, 'webapp', 'dist');
}

function serverCommand() {
  if (app.isPackaged) {
    const directory = path.join(process.resourcesPath, 'server');
    return { command: path.join(directory, WINDOWS ? 'sogang-server.exe' : 'sogang-server'), args: [], cwd: directory };
  }
  const python = process.env.EDITORIAL_PYTHON
    || path.join(REPOSITORY, '.venv', WINDOWS ? 'Scripts/python.exe' : 'bin/python');
  return { command: python, args: ['-m', 'desktop.server'], cwd: REPOSITORY };
}

/** editorial://app/… 요청에 빌드된 웹앱 파일을 돌려준다. app.whenReady() 뒤에 부른다. */
function serveWebapp() {
  const root = path.resolve(webappDir());
  protocol.handle(WEB_SCHEME, (request) => {
    const url = new URL(request.url);
    const relative = decodeURIComponent(url.pathname).replace(/^\/+/, '') || 'index.html';
    const file = path.resolve(root, relative);
    if (url.host !== 'app' || !file.startsWith(root + path.sep) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
      return new Response('Not found', { status: 404 });
    }
    return net.fetch(pathToFileURL(file).toString());
  });
}

// --- 평가 전용 API 키 -------------------------------------------------------------
// 평가판 빌드(Windows, 버전 태그)에는 팀이 평가용으로 발급한 키가 resources/evaluation.json으로 들어 있다(package-app.mjs).
// 담당자가 본인 키를 넣지 않은 단계는, 고른 서비스의 평가용 키가 있으면 그것을 쓴다. 평가용 키는 설정 파일에 복사하지 않는다.
// 개발 중 시험: EDITORIAL_EVAL_FILE에 같은 형식의 파일 경로를 넣는다.
const EVALUATION_LABELS = { openai: 'OpenAI', anthropic: 'Claude', gemini: 'Gemini' }; // 서버 오류 문구의 서비스 이름

function evaluationKeys() {
  const file = app.isPackaged ? path.join(process.resourcesPath, 'evaluation.json') : process.env.EDITORIAL_EVAL_FILE;
  if (!file || !fs.existsSync(file)) return null;
  try {
    const data = JSON.parse(fs.readFileSync(file, 'utf8'));
    const keys = {};
    for (const provider of PROVIDERS) {
      const encoded = data.keys?.[provider];
      if (encoded) keys[provider] = Buffer.from(String(encoded), 'base64').toString('utf8').trim();
    }
    return Object.keys(keys).length ? { keys, expires: String(data.expires || '') } : null;
  } catch {
    return null;
  }
}

/** 단계별로 실제로 쓸 키와, 평가용 키를 쓰는 단계 */
function effectiveKeys(values) {
  const evaluation = evaluationKeys();
  const keys = {};
  const usingEvaluation = [];
  for (const role of ['translate', 'proofread']) {
    const own = values?.[`${role}_api_key`] || '';
    const fallback = evaluation?.keys[values?.[`${role}_provider`]] || '';
    keys[role] = own || fallback;
    if (!own && fallback) usingEvaluation.push(role);
  }
  return { keys, usingEvaluation, evaluation };
}

// --- 설정 ------------------------------------------------------------------
const settingsFile = () => path.join(app.getPath('userData'), 'settings.json');

function readStored() {
  try {
    return JSON.parse(fs.readFileSync(settingsFile(), 'utf8'));
  } catch (error) {
    if (error.code === 'ENOENT') return null;
    throw new Error('설정 파일을 읽을 수 없습니다. 설정을 다시 저장해 주세요.');
  }
}

function decrypt(value) {
  if (!value) return '';
  try {
    return safeStorage.decryptString(Buffer.from(value, 'base64'));
  } catch {
    return ''; // 다른 계정·PC에서 옮겨 온 설정은 풀 수 없다 → 다시 입력받는다
  }
}

/** 저장된 설정 (비밀 값 포함). 처음 실행이면 null */
function loadSettings() {
  const stored = readStored();
  if (!stored) return null;
  const values = { ...DEFAULTS, ...stored.values };
  for (const field of SECRET_FIELDS) values[field] = decrypt(stored.secrets?.[field]);
  // 게시 대상을 고르기 전에 저장한 설정: WordPress 계정을 입력해 두었으면 그 사이트를 계속 쓴다
  if (!stored.values?.wp_target) values.wp_target = stored.values?.wp_user || stored.secrets?.wp_app_password ? 'external' : 'builtin';
  return values;
}

/** 설정 화면에 보여 줄 값. 비밀 값은 보내지 않고 저장 여부만 알린다. */
function publicSettings() {
  const values = loadSettings();
  const shown = { ...DEFAULTS, ...(values || {}) };
  const saved = Object.fromEntries(SECRET_FIELDS.map((field) => [field, !!shown[field]]));
  for (const field of SECRET_FIELDS) shown[field] = '';
  const { evaluation } = effectiveKeys({ ...DEFAULTS, ...(values || {}) });
  return {
    firstRun: !values, values: shown, saved, folder: folders().root,
    // 평가용 키가 들어 있으면 어느 서비스 키인지와 사용 기간만 알린다 (키 값은 보내지 않는다)
    evaluation: evaluation ? { providers: Object.keys(evaluation.keys), expires: evaluation.expires } : null,
  };
}

function clean(input) {
  const value = (field) => String(input?.[field] ?? '').trim();
  const out = Object.fromEntries(Object.keys(ENV_NAMES).map((field) => [field, value(field)]));
  out.wp_target = value('wp_target') || DEFAULTS.wp_target;
  if (!['live', 'sample'].includes(out.mode)) throw new Error('실행 모드를 골라 주세요.');
  if (!WP_TARGETS.includes(out.wp_target)) throw new Error('게시할 WordPress를 골라 주세요.');
  for (const field of ['translate_provider', 'proofread_provider']) {
    if (!PROVIDERS.includes(out[field])) throw new Error('번역·검증 서비스를 목록에서 골라 주세요.');
  }
  if (out.wp_base_url) {
    let url;
    try {
      url = new URL(out.wp_base_url);
    } catch {
      throw new Error('WordPress 주소를 http:// 또는 https://로 시작하게 입력해 주세요.');
    }
    if (!['http:', 'https:'].includes(url.protocol)) throw new Error('WordPress 주소를 http:// 또는 https://로 시작하게 입력해 주세요.');
    out.wp_base_url = out.wp_base_url.replace(/\/+$/, '');
  }
  return out;
}

/** 비밀 값을 비워 두면 이전에 저장한 값을 그대로 쓴다. */
function withSavedSecrets(input) {
  const values = clean(input);
  const previous = loadSettings() || {};
  for (const field of SECRET_FIELDS) values[field] ||= previous[field] || '';
  return values;
}

function saveSettings(input) {
  const values = withSavedSecrets(input);
  if (!safeStorage.isEncryptionAvailable()) throw new Error('이 컴퓨터의 암호 저장소를 쓸 수 없어 API 키를 저장할 수 없습니다.');
  const secrets = Object.fromEntries(SECRET_FIELDS.map((field) => [field,
    values[field] ? safeStorage.encryptString(values[field]).toString('base64') : '']));
  const plain = Object.fromEntries(Object.entries(values).filter(([field]) => !SECRET_FIELDS.includes(field)));
  fs.mkdirSync(path.dirname(settingsFile()), { recursive: true });
  const temporary = settingsFile() + '.tmp';
  fs.writeFileSync(temporary, JSON.stringify({ version: 1, values: plain, secrets }, null, 2), { mode: 0o600 });
  fs.renameSync(temporary, settingsFile());
  return values;
}

/** 게시용 계정으로 WordPress에 로그인해 필요한 권한이 있는지 확인한다 (publisher/client.py의 check와 같은 기준). */
async function checkWordPress(input) {
  const values = withSavedSecrets(input);
  if (values.wp_target === 'builtin') {
    return { ok: true, message: '시험용 WordPress는 저장하고 시작하면 앱이 자동으로 켜고 연결합니다.' };
  }
  if (!values.wp_base_url || !values.wp_user || !values.wp_app_password) {
    return { ok: false, message: 'WordPress 주소, 계정, 애플리케이션 비밀번호를 모두 입력해 주세요.' };
  }
  const url = new URL('wp-json/wp/v2/users/me?context=edit', values.wp_base_url + '/');
  const token = Buffer.from(`${values.wp_user}:${values.wp_app_password.replace(/\s+/g, '')}`).toString('base64');
  let response;
  try {
    response = await fetch(url, { headers: { Authorization: `Basic ${token}` }, signal: AbortSignal.timeout(15_000) });
  } catch {
    return { ok: false, message: 'WordPress에 연결할 수 없습니다. 주소와 WordPress 실행 여부를 확인해 주세요.' };
  }
  if (response.status === 401 || response.status === 403) {
    return { ok: false, message: '계정 이름이나 애플리케이션 비밀번호가 맞지 않습니다.' };
  }
  if (!response.ok) return { ok: false, message: `WordPress 응답 오류(${response.status})입니다. 주소를 확인해 주세요.` };
  const me = await response.json().catch(() => ({}));
  const missing = ['edit_posts', 'publish_posts', 'upload_files'].filter((capability) => !me.capabilities?.[capability]);
  if (missing.length) return { ok: false, message: `이 계정에는 게시에 필요한 권한이 없습니다: ${missing.join(', ')}` };
  return { ok: true, message: `연결 성공: ${me.name || values.wp_user} (${(me.roles || []).join(', ') || '역할 정보 없음'})` };
}

// --- 내장 서버 --------------------------------------------------------------
function freePort() {
  return new Promise((resolve, reject) => {
    const probe = createServer();
    probe.once('error', reject);
    probe.listen(0, '127.0.0.1', () => {
      const { port: found } = probe.address();
      probe.close(() => resolve(found));
    });
  });
}

function serverEnv(values, site) {
  const { data, logs, glossary } = folders();
  const env = { ...process.env };
  delete env.ELECTRON_RUN_AS_NODE;
  for (const [field, name] of Object.entries(ENV_NAMES)) env[name] = values[field] ?? '';
  const { keys, usingEvaluation } = effectiveKeys(values);
  env.TRANSLATE_API_KEY = keys.translate;
  env.PROOFREAD_API_KEY = keys.proofread;
  // 평가용 키로 부르는 서비스 이름 → 한도 초과·키 오류 때 '본인 키로 교체' 안내 (translation/base.py)
  env.EDITORIAL_EVAL_KEYS = [...new Set(usingEvaluation.map((role) => EVALUATION_LABELS[values[`${role}_provider`]]))].join(',');
  if (site) Object.assign(env, { WP_BASE_URL: site.url, WP_USER: site.user, WP_APP_PASSWORD: site.password });
  return Object.assign(env, {
    API_HOST: '127.0.0.1', API_PORT: String(port), API_CORS_ORIGINS: WEB_ORIGIN, WATCH_ENABLED: 'true',
    DATA_DIR: data, LOG_DIR: logs, GLOSSARY_DIR: glossary, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8',
    EDITORIAL_DESKTOP: '1', // 안내 문구를 .env 대신 설정 화면 기준으로
  });
}

function remember(chunk) {
  outputTail = [...outputTail, ...String(chunk).split(/\r?\n/).filter(Boolean)].slice(-40);
}

function explain(code) {
  const text = outputTail.join('\n');
  const config = text.match(/설정 오류: (.+)/);
  if (config) return config[1];
  if (/address already in use|error while attempting to bind|10048/i.test(text)) return 'PORT_IN_USE';
  return `서버가 시작되지 않았습니다 (종료 코드 ${code ?? '없음'}). 로그 폴더의 server-console.log를 확인해 주세요.`;
}

async function waitForHealth(process_) {
  const until = Date.now() + START_TIMEOUT_MS;
  while (Date.now() < until) {
    if (process_.exitCode !== null || process_.signalCode) throw new Error(explain(process_.exitCode));
    try {
      const response = await fetch(`http://127.0.0.1:${port}/health`, { signal: AbortSignal.timeout(2000), cache: 'no-store' });
      if (response.ok) return await response.json();
    } catch {
      // 아직 켜지는 중
    }
    await new Promise((resolve) => setTimeout(resolve, 300));
  }
  throw new Error('서버가 제시간에 시작되지 않았습니다. 앱을 다시 실행해 주세요.');
}

/**
 * @param {object} values 저장된 설정
 * @param {{ url: string, user: string, password: string } | null} site 앱 안의 시험용 WordPress (쓰지 않으면 null)
 */
async function startServer(values, site = null, retried = false) {
  await stopServer();
  port ||= await freePort();
  const { logs } = folders();
  fs.mkdirSync(logs, { recursive: true });
  const consoleLog = fs.createWriteStream(path.join(logs, 'server-console.log'), { flags: 'w' });
  const { command, args, cwd } = serverCommand();
  outputTail = [];
  const process_ = spawn(command, args, { cwd, env: serverEnv(values, site), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  child = process_;
  const failed = new Promise((_, reject) => process_.once('error', (error) => reject(new Error(`서버를 실행할 수 없습니다: ${error.message}`))));
  for (const stream of [process_.stdout, process_.stderr]) {
    stream.on('data', (chunk) => {
      consoleLog.write(chunk);
      remember(chunk);
    });
  }
  process_.once('exit', () => consoleLog.end());
  try {
    const health = await Promise.race([waitForHealth(process_), failed]);
    return { apiUrl: `http://127.0.0.1:${port}/`, health };
  } catch (error) {
    await stopServer();
    if (error.message === 'PORT_IN_USE' && !retried) {
      port = await freePort(); // 다른 프로그램이 같은 포트를 쓰기 시작했다 → 새 포트로 한 번 더
      return startServer(values, site, true);
    }
    throw error;
  }
}

function stopServer() {
  const process_ = child;
  child = undefined;
  if (!process_ || process_.exitCode !== null || process_.signalCode) return Promise.resolve();
  return new Promise((resolve) => {
    const force = setTimeout(() => process_.kill('SIGKILL'), 5000);
    process_.once('exit', () => {
      clearTimeout(force);
      resolve();
    });
    process_.kill();
  });
}

const apiUrl = () => (child && port ? `http://127.0.0.1:${port}/` : '');

// --- 앱 안의 시험용 WordPress -------------------------------------------------
/** 실제 모드에서 '앱 안의 시험용 WordPress'를 고르면 켠다. 샘플 모드는 게시하지 않으므로 켜지 않는다. */
const usesBuiltinWordPress = (values) => values?.mode === 'live' && values?.wp_target === 'builtin';

function startWordPress() {
  const { wordpress: root, logs } = folders();
  const files = wordpress.locate({
    bundle: app.isPackaged ? path.join(process.resourcesPath, 'wordpress') : undefined,
    electronDir: __dirname,
  });
  return wordpress.start({ root, logs, files, execPath: process.execPath });
}

module.exports = {
  WEB_ORIGIN, isEmbedded, prepare, serveWebapp, folders,
  loadSettings, publicSettings, saveSettings, checkWordPress,
  startServer, stopServer, apiUrl,
  usesBuiltinWordPress, startWordPress, stopWordPress: wordpress.stop, wordpressUrl: wordpress.siteUrl,
};
