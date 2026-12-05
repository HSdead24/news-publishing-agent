// 시험용 WordPress 점검: 켜지는지, 게시 계정으로 로그인해 게시 권한이 있는지, 이 PC 밖에서는 접속되지 않는지.
//   개발 중:    node electron/builtin-wp/smoke.cjs <작업 폴더>
//   만든 앱:    ELECTRON_RUN_AS_NODE=1 <앱의 Electron 실행 파일> electron/builtin-wp/smoke.cjs <작업 폴더> <앱의 resources/wordpress>
const os = require('node:os');
const path = require('node:path');
const { connect } = require('node:net');
const wordpress = require('../wordpress.cjs');

async function reachable(host, port) {
  return new Promise((resolve) => {
    const socket = connect({ host, port, timeout: 3000 });
    socket.once('connect', () => { socket.destroy(); resolve(true); });
    socket.once('error', () => resolve(false));
    socket.once('timeout', () => { socket.destroy(); resolve(false); });
  });
}

async function main() {
  const [work, bundle] = process.argv.slice(2);
  if (!work) throw new Error('작업 폴더를 지정해 주세요.');
  const files = wordpress.locate({ bundle: bundle && path.resolve(bundle), electronDir: path.join(__dirname, '..') });
  const started = Date.now();
  const site = await wordpress.start({
    root: path.resolve(work, 'wordpress'), logs: path.resolve(work, 'logs'), files, execPath: process.execPath,
  });
  console.log(`시작: ${site.url} (${Math.round((Date.now() - started) / 1000)}초, 본체 ${files.core ? '앱에 포함' : '내려받기'})`);
  try {
    const token = Buffer.from(`${site.user}:${site.password}`).toString('base64');
    const response = await fetch(`${site.url}/wp-json/wp/v2/users/me?context=edit`, { headers: { Authorization: `Basic ${token}` } });
    if (!response.ok) throw new Error(`게시 계정 로그인 실패 (${response.status})`);
    const me = await response.json();
    const missing = ['edit_posts', 'publish_posts', 'upload_files'].filter((name) => !me.capabilities?.[name]);
    if (missing.length) throw new Error(`게시 권한 없음: ${missing.join(', ')}`);
    console.log(`게시 계정: ${me.slug} (${me.roles.join(', ')})`);
    const port = Number(new URL(site.url).port);
    const outside = Object.values(os.networkInterfaces()).flat().find((item) => item && item.family === 'IPv4' && !item.internal);
    if (outside) {
      if (await reachable(outside.address, port)) throw new Error(`이 PC 밖(${outside.address})에서도 접속됩니다`);
      console.log(`외부 주소(${outside.address})에서는 접속되지 않음`);
    }
  } finally {
    await wordpress.stop();
  }
  console.log('점검 통과');
}

main().catch((error) => {
  console.error(`점검 실패: ${error.message}`);
  process.exit(1);
});
