// 앱 안의 시험용 WordPress(WordPress Playground)를 켜고 끈다.
// 평가·시연하는 사람이 WordPress 주소·계정·비밀번호를 찾지 않아도 되도록, 앱이 이 PC 안에서 WordPress를 띄우고
// 게시 전용 계정(news-agent)의 애플리케이션 비밀번호를 시작할 때마다 새로 받아 서버에 넘긴다(디스크에 남기지 않음).
// Electron 없이 node로도 쓸 수 있게 경로는 인자로 받는다 (builtin-wp/smoke.cjs가 이 방식으로 점검한다).
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { createServer } = require('node:net');

const USER = 'news-agent';
const PREFERRED_PORT = 18640;
const START_TIMEOUT_MS = 240_000; // 처음 실행은 WordPress 파일 복사와 설치까지 해서 오래 걸린다

let child;
let running; // { url, user, password }
let outputTail = [];

/**
 * 실행에 필요한 파일 위치.
 * - 설치된 앱: <resources>/wordpress/{runner.mjs, blueprint.json, runtime/, core/, mu-plugins/}
 * - 개발 중: electron/builtin-wp, electron/node_modules, 저장소의 wordpress/mu-plugins.
 *   WordPress 본체는 package-app이 받아 둔 electron/dist/wordpress-core가 있으면 쓰고, 없으면 처음 실행 때 내려받는다.
 */
function locate({ bundle, electronDir }) {
  if (bundle) {
    return {
      runner: path.join(bundle, 'runner.mjs'),
      blueprint: path.join(bundle, 'blueprint.json'),
      cli: path.join(bundle, 'runtime', 'node_modules', '@wp-playground', 'cli', 'wp-playground.js'),
      core: path.join(bundle, 'core'),
      muPlugins: path.join(bundle, 'mu-plugins'),
    };
  }
  const core = path.join(electronDir, 'dist', 'wordpress-core');
  return {
    runner: path.join(electronDir, 'builtin-wp', 'runner.mjs'),
    blueprint: path.join(electronDir, 'builtin-wp', 'blueprint.json'),
    cli: path.join(electronDir, 'node_modules', '@wp-playground', 'cli', 'wp-playground.js'),
    core: fs.existsSync(path.join(core, 'wp-load.php')) ? core : null,
    muPlugins: path.join(electronDir, '..', 'wordpress', 'mu-plugins'),
  };
}

function portFree(port) {
  return new Promise((resolve) => {
    const probe = createServer();
    probe.once('error', () => resolve(false));
    probe.listen(port, '127.0.0.1', () => probe.close(() => resolve(true)));
  });
}

function anyFreePort() {
  return new Promise((resolve, reject) => {
    const probe = createServer();
    probe.once('error', reject);
    probe.listen(0, '127.0.0.1', () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });
}

/** 게시한 글의 사진 주소에 포트가 들어가므로, 처음 정한 포트를 계속 쓴다. */
async function choosePort(root) {
  const stateFile = path.join(root, 'state.json');
  let state = {};
  try {
    state = JSON.parse(fs.readFileSync(stateFile, 'utf8'));
  } catch {
    // 처음 실행
  }
  if (state.port) {
    if (await portFree(state.port)) return state.port;
    const error = new Error(`시험용 WordPress가 쓰는 포트(${state.port})를 다른 프로그램이 쓰고 있습니다. `
      + '그 프로그램을 끄거나 컴퓨터를 다시 시작한 뒤 다시 시도해 주세요.');
    error.code = 'WP_PORT_IN_USE';
    throw error;
  }
  const port = (await portFree(PREFERRED_PORT)) ? PREFERRED_PORT : await anyFreePort();
  fs.writeFileSync(stateFile, JSON.stringify({ port }, null, 2));
  return port;
}

function prepareSite(site, files) {
  if (files.core && !fs.existsSync(path.join(site, 'wp-load.php'))) {
    fs.cpSync(files.core, site, { recursive: true }); // 처음 실행: 앱에 넣어 둔 WordPress 본체를 사용자 폴더로 복사
  }
  // 글 화면에서 본문 사진이 대표 이미지로 한 번 더 보이지 않게 하는 보조 플러그인 (시험용 Docker WordPress와 같은 것)
  const target = path.join(site, 'wp-content', 'mu-plugins');
  if (fs.existsSync(files.muPlugins)) {
    fs.mkdirSync(target, { recursive: true });
    for (const name of fs.readdirSync(files.muPlugins).filter((file) => file.endsWith('.php'))) {
      fs.copyFileSync(path.join(files.muPlugins, name), path.join(target, name));
    }
  }
}

function remember(chunk) {
  outputTail = [...outputTail, ...String(chunk).split(/\r?\n/).filter(Boolean)].slice(-30);
}

function failure(message) {
  const detail = outputTail.slice(-6).join('\n');
  return new Error(`${message}\n로그 폴더의 wordpress-console.log를 확인해 주세요.${detail ? `\n\n${detail}` : ''}`);
}

async function waitUntilReady(process_, url, passwordFile) {
  const until = Date.now() + START_TIMEOUT_MS;
  while (Date.now() < until) {
    if (process_.exitCode !== null || process_.signalCode) {
      throw failure(`시험용 WordPress가 시작되지 않았습니다 (종료 코드 ${process_.exitCode ?? process_.signalCode}).`);
    }
    if (fs.existsSync(passwordFile)) {
      try {
        const response = await fetch(`${url}/wp-json/`, { signal: AbortSignal.timeout(5000), cache: 'no-store' });
        if (response.ok) return;
      } catch {
        // 아직 켜지는 중
      }
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw failure('시험용 WordPress가 제시간에 시작되지 않았습니다. 앱을 다시 실행해 주세요.');
}

/**
 * 시험용 WordPress를 켠다. 이미 켜져 있으면 그대로 쓴다.
 * @param {{ root: string, logs: string, files: ReturnType<typeof locate>, execPath: string }} options
 *   root: 사이트 파일·데이터를 둘 폴더, execPath: node 또는 Electron 실행 파일 (ELECTRON_RUN_AS_NODE로 node처럼 실행)
 * @returns {Promise<{ url: string, user: string, password: string }>}
 */
async function start({ root, logs, files, execPath }) {
  if (running && child && child.exitCode === null && !child.signalCode) return running;
  await stop();
  for (const required of [files.runner, files.blueprint, files.cli]) {
    if (!fs.existsSync(required)) throw new Error(`시험용 WordPress 파일이 없습니다: ${required}`);
  }
  const site = path.join(root, 'site');
  const secret = path.join(root, 'private');
  for (const folder of [root, site, secret, logs]) fs.mkdirSync(folder, { recursive: true });
  const port = await choosePort(root);
  const url = `http://127.0.0.1:${port}`;
  prepareSite(site, files);
  const passwordFile = path.join(secret, 'app-password');
  fs.rmSync(passwordFile, { force: true });

  const args = [
    files.runner, files.cli, 'server',
    `--port=${port}`, `--site-url=${url}`, '--php=8.3', // 작업 스레드 수는 기본값(최대 6) — 줄이면 파일 잠금으로 멈출 수 있다
    `--blueprint=${files.blueprint}`,
    // 경로에 드라이브 문자(C:)가 있어도 되도록 "호스트 경로" "가상 경로"를 따로 넘긴다
    '--mount-dir-before-install', site, '/wordpress',
    '--mount-dir', secret, '/editorial-private',
  ];
  if (files.core) args.push('--wordpress-install-mode=install-from-existing-files-if-needed');

  const consoleLog = fs.createWriteStream(path.join(logs, 'wordpress-console.log'), { flags: 'w' });
  outputTail = [];
  const env = { ...process.env, ELECTRON_RUN_AS_NODE: '1' };
  const process_ = spawn(execPath, args, { cwd: root, env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  child = process_;
  const spawnFailed = new Promise((_, reject) => process_.once('error', (error) => reject(new Error(`시험용 WordPress를 실행할 수 없습니다: ${error.message}`))));
  for (const stream of [process_.stdout, process_.stderr]) {
    stream.on('data', (chunk) => {
      consoleLog.write(chunk);
      remember(chunk);
    });
  }
  process_.once('exit', () => {
    consoleLog.end();
    if (child === process_) running = undefined;
  });
  try {
    await Promise.race([waitUntilReady(process_, url, passwordFile), spawnFailed]);
  } catch (error) {
    await stop();
    throw error;
  }
  const password = fs.readFileSync(passwordFile, 'utf8').trim();
  fs.rmSync(passwordFile, { force: true }); // 비밀번호는 메모리에만 둔다
  running = { url, user: USER, password };
  return running;
}

function stop() {
  const process_ = child;
  child = undefined;
  running = undefined;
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

/** 켜져 있으면 사이트 주소, 아니면 빈 문자열 */
const siteUrl = () => (running ? running.url : '');

module.exports = { USER, locate, start, stop, siteUrl };
