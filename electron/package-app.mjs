// 서버를 품은 데스크톱 앱을 만든다: 웹앱 빌드 → 서버 실행 파일(PyInstaller) → Electron 앱 → zip
//   macOS(Apple Silicon):  npm --prefix electron run package-app            (Mac에서)
//   Windows(64비트):        npm --prefix electron run package-app            (Windows에서, 보통 GitHub Actions)
// 서버 실행 파일은 빌드하는 OS용으로만 만들어지므로, 대상 OS에서 실행해야 한다.
// 결과: electron/dist/app/sogang-editorial-<platform>-<arch>.zip
// Python은 저장소의 .venv를 쓴다. 다른 Python을 쓰려면 PYTHON 환경변수에 경로를 넣는다 (requirements-desktop.txt 설치 필요).
import { packager } from '@electron/packager';
import { execFileSync } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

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

console.log('\n[1/4] 웹앱 빌드');
run(npm, ['--prefix', 'webapp', 'run', 'build'], { shell: windows });
rmSync(staging, { recursive: true, force: true });
mkdirSync(staging, { recursive: true });
// public/desktop의 플로팅 창 전용 설치 파일(수백 MB)은 이 앱에 필요 없으므로 뺀다
cpSync(join(repository, 'webapp', 'dist'), join(staging, 'webapp'), {
  recursive: true, filter: (source) => !source.includes(`${join('dist', 'desktop')}`),
});

console.log('\n[2/4] 서버 실행 파일 빌드 (PyInstaller)');
run(python, ['-m', 'PyInstaller', join('desktop', 'server.spec'), '--noconfirm',
  '--distpath', join('desktop', 'dist'), '--workpath', join('desktop', 'build')]);
const server = join(repository, 'desktop', 'dist', 'server');
if (!existsSync(join(server, windows ? 'sogang-server.exe' : 'sogang-server'))) throw new Error('서버 실행 파일이 만들어지지 않았습니다.');

console.log('\n[3/4] Electron 앱 만들기');
const [bundle] = await packager({
  dir: directory, out: output, overwrite: true, name: 'Sogang Editorial',
  platform: process.platform, arch: process.arch, electronVersion: metadata.devDependencies.electron,
  appBundleId: 'kr.ac.sogang.editorial.app',
  appCopyright: 'Sogang University',
  extraResource: [join(staging, 'webapp')], // → resources/webapp
  ignore: [/^\/node_modules/, /^\/dist/, /^\/package-(desktop|app)\.mjs$/],
});

// 서버는 직접 복사한다. packager로 넣으면 macOS Python 프레임워크의 상대 링크가 빌드 폴더를 가리키는 절대 링크로 바뀌어 깨진다.
const resources = windows ? join(bundle, 'resources') : join(bundle, 'Sogang Editorial.app', 'Contents', 'Resources');
cpSync(server, join(resources, 'server'), { recursive: true, verbatimSymlinks: true });

console.log('\n[4/4] 압축');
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
