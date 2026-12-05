// 서버를 품은 데스크톱 앱을 만든다: 웹앱 빌드 → 서버 실행 파일(PyInstaller) → 시험용 WordPress → Electron 앱 → zip
//   macOS(Apple Silicon):  npm --prefix electron run package-app            (Mac에서)
//   Windows(64비트):        npm --prefix electron run package-app            (Windows에서, 보통 GitHub Actions)
// 서버 실행 파일은 빌드하는 OS용으로만 만들어지므로, 대상 OS에서 실행해야 한다.
// 결과: electron/dist/app/sogang-editorial-<platform>-<arch>.zip
// Python은 저장소의 .venv를 쓴다. 다른 Python을 쓰려면 PYTHON 환경변수에 경로를 넣는다 (requirements-desktop.txt 설치 필요).
// 평가판: EDITORIAL_EVAL_OPENAI_KEY / EDITORIAL_EVAL_ANTHROPIC_KEY(와 선택 EDITORIAL_EVAL_EXPIRES)가 있으면 평가 전용 키를
//   resources/evaluation.json으로 넣는다. 키 값은 출력하지 않는다. Windows 평가판은 GitHub Actions가 버전 태그 빌드에서만 넣는다.
import { packager } from '@electron/packager';
import { execFileSync } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { fetchCore, WORDPRESS_VERSION } from './builtin-wp/fetch-core.mjs';

const directory = fileURLToPath(new URL('.', import.meta.url));
const repository = join(directory, '..');
const output = join(directory, 'dist', 'app');
const staging = join(output, 'staging');
const metadata = JSON.parse(readFileSync(join(directory, 'package.json'), 'utf8'));
const windows = process.platform === 'win32';

// 지금은 macOS Apple Silicon과 Windows 64비트만 만든다. (Intel Mac은 필요가 확인되면 Intel용 Python으로 추가)
const SUPPORTED = ['darwin-arm64', 'win32-x64'];
const target = `${process.platform}-${process.arch}`;
if (!SUPPORTED.includes(target)) {
  throw new Error(`이 컴퓨터(${target})용 앱은 만들 수 없습니다. 지원: ${SUPPORTED.join(', ')}`);
}

const run = (command, args, options = {}) => execFileSync(command, args, { stdio: 'inherit', cwd: repository, ...options });
const npm = windows ? 'npm.cmd' : 'npm';
const python = process.env.PYTHON || join(repository, '.venv', windows ? 'Scripts/python.exe' : 'bin/python');

console.log('\n[1/5] 웹앱 빌드');
run(npm, ['--prefix', 'webapp', 'run', 'build'], { shell: windows });
rmSync(staging, { recursive: true, force: true });
mkdirSync(staging, { recursive: true });
// public/desktop의 플로팅 창 전용 설치 파일(수백 MB)은 이 앱에 필요 없으므로 뺀다
cpSync(join(repository, 'webapp', 'dist'), join(staging, 'webapp'), {
  recursive: true, filter: (source) => !source.includes(`${join('dist', 'desktop')}`),
});

console.log('\n[2/5] 서버 실행 파일 빌드 (PyInstaller)');
run(python, ['-m', 'PyInstaller', join('desktop', 'server.spec'), '--noconfirm',
  '--distpath', join('desktop', 'dist'), '--workpath', join('desktop', 'build')]);
const server = join(repository, 'desktop', 'dist', 'server');
if (!existsSync(join(server, windows ? 'sogang-server.exe' : 'sogang-server'))) throw new Error('서버 실행 파일이 만들어지지 않았습니다.');

console.log('\n[3/5] 시험용 WordPress 준비 (WordPress Playground + WordPress 본체)');
const wordpress = join(staging, 'wordpress');
mkdirSync(wordpress, { recursive: true });
// Playground가 쓰는 패키지만 골라 넣는다. PHP는 8.3 하나만 쓰므로 다른 버전(각 50~70MB)은 뺀다.
const modules = join(directory, 'node_modules');
let tree;
try {
  tree = execFileSync(npm, ['ls', '--omit=dev', '--parseable', '--all'], { cwd: directory, encoding: 'utf8', shell: windows, stdio: ['ignore', 'pipe', 'ignore'] });
} catch (error) {
  tree = error.stdout || ''; // 선택 의존성 경고 등으로 종료 코드가 0이 아니어도 목록은 나온다
}
const listed = tree
  .split(/\r?\n/).map((line) => line.trim()).filter((line) => line.startsWith(modules + sep));
const packages = [...new Set(listed.map((line) => relative(modules, line)).filter((name) => !name.includes(`${sep}node_modules${sep}`)))];
const unusedPhp = /^@php-wasm[\\/]node-\d+-\d+$/;
let copied = 0;
for (const name of packages) {
  if (unusedPhp.test(name) && name !== join('@php-wasm', 'node-8-3')) continue;
  cpSync(join(modules, name), join(wordpress, 'runtime', 'node_modules', name), { recursive: true, verbatimSymlinks: true });
  copied += 1;
}
if (!existsSync(join(wordpress, 'runtime', 'node_modules', '@wp-playground', 'cli', 'wp-playground.js'))) {
  throw new Error('WordPress Playground가 없습니다. npm --prefix electron install을 먼저 실행해 주세요.');
}
cpSync(await fetchCore(directory), join(wordpress, 'core'), { recursive: true });
rmSync(join(wordpress, 'core', '.editorial-version'), { force: true });
for (const file of ['runner.mjs', 'blueprint.json']) cpSync(join(directory, 'builtin-wp', file), join(wordpress, file));
cpSync(join(repository, 'wordpress', 'mu-plugins'), join(wordpress, 'mu-plugins'), { recursive: true });
const playground = JSON.parse(readFileSync(join(modules, '@wp-playground', 'cli', 'package.json'), 'utf8'));
writeFileSync(join(wordpress, 'NOTICE.txt'), [
  '서강 기사 편집실의 시험용 WordPress에 들어 있는 공개 소프트웨어',
  '',
  `- WordPress ${WORDPRESS_VERSION} (GPL-2.0-or-later): core/license.txt, 소스 https://wordpress.org/download/releases/`,
  `- WordPress Playground CLI ${playground.version} 및 PHP-WASM (GPL-2.0-or-later): 소스 https://github.com/WordPress/wordpress-playground`,
  '- 그 밖의 패키지: runtime/node_modules 아래 각 패키지의 라이선스 파일',
  '',
].join('\n'));
console.log(`패키지 ${copied}개, WordPress ${WORDPRESS_VERSION}`);

// 평가 전용 API 키 (있을 때만). 파일을 열어도 키가 바로 보이지 않게 base64로 적지만, 암호화는 아니다.
const evaluationKeys = Object.fromEntries([['openai', 'EDITORIAL_EVAL_OPENAI_KEY'], ['anthropic', 'EDITORIAL_EVAL_ANTHROPIC_KEY']]
  .map(([provider, name]) => [provider, (process.env[name] || '').trim()])
  .filter(([, key]) => key)
  .map(([provider, key]) => [provider, Buffer.from(key, 'utf8').toString('base64')]));
const evaluation = Object.keys(evaluationKeys).length ? join(staging, 'evaluation.json') : null;
if (evaluation) {
  writeFileSync(evaluation, JSON.stringify({ expires: (process.env.EDITORIAL_EVAL_EXPIRES || '').trim(), keys: evaluationKeys }));
  console.log(`평가용 API 키 포함: ${Object.keys(evaluationKeys).join(', ')}`);
} else {
  console.log('평가용 API 키 없음 (담당자가 설정에서 입력)');
}

console.log('\n[4/5] Electron 앱 만들기');
const [bundle] = await packager({
  dir: directory, out: output, overwrite: true, name: 'Sogang Editorial',
  platform: process.platform, arch: process.arch, electronVersion: metadata.devDependencies.electron,
  appBundleId: 'kr.ac.sogang.editorial.app',
  appCopyright: 'Sogang University',
  extraResource: [join(staging, 'webapp')], // → resources/webapp
  ignore: [/^\/node_modules/, /^\/dist/, /^\/builtin-wp/, /^\/package-(desktop|app)\.mjs$/],
});

// 서버는 직접 복사한다. packager로 넣으면 macOS Python 프레임워크의 상대 링크가 빌드 폴더를 가리키는 절대 링크로 바뀌어 깨진다.
const resources = windows ? join(bundle, 'resources') : join(bundle, 'Sogang Editorial.app', 'Contents', 'Resources');
cpSync(server, join(resources, 'server'), { recursive: true, verbatimSymlinks: true });
cpSync(wordpress, join(resources, 'wordpress'), { recursive: true, verbatimSymlinks: true });
if (evaluation) cpSync(evaluation, join(resources, 'evaluation.json'));

console.log('\n[5/5] 압축');
const filename = `sogang-editorial-${target}.zip`;
const zip = join(output, filename);
rmSync(zip, { force: true });
if (windows) {
  // Windows 10 이상에 기본으로 있는 tar로 zip을 만든다
  run('tar', ['-a', '-c', '-f', zip, '-C', output, bundle.split(/[\\/]/).pop()]);
} else {
  const app = join(bundle, 'Sogang Editorial.app');
  // 인증서 없이 임시 서명한다 (Apple Silicon은 서명이 없는 앱을 실행하지 않음). 처음 열 때 보안 경고는 남는다.
  run('codesign', ['--force', '--deep', '--sign', '-', app]);
  run('ditto', ['-c', '-k', '--keepParent', app, zip]);
}
rmSync(staging, { recursive: true, force: true });
console.log(`\n완료: ${zip}`);
