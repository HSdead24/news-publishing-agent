// 앱 안의 시험용 WordPress 실행기. WordPress Playground CLI를 이 PC에서만(127.0.0.1) 접속되게 띄운다.
// Playground는 접속 주소를 정하는 옵션이 없어 모든 네트워크에서 접속을 받는다. 그러면 같은 네트워크의 다른 PC가
// 들어올 수 있고 Windows 방화벽 경고도 뜨므로, 서버를 열 때 주소를 127.0.0.1로 고정한다.
//   사용: <node 또는 ELECTRON_RUN_AS_NODE=1 electron> runner.mjs <wp-playground.js 경로> server [옵션…]
import net from 'node:net';
import { pathToFileURL } from 'node:url';

const LOCAL = '127.0.0.1';
const listen = net.Server.prototype.listen;
net.Server.prototype.listen = function patchedListen(...args) {
  const [first, second] = args;
  if (typeof first === 'number' || (typeof first === 'string' && /^\d+$/.test(first))) {
    if (typeof second !== 'string') args.splice(1, 0, LOCAL);
  } else if (first && typeof first === 'object' && !('path' in first) && !first.host) {
    args[0] = { ...first, host: LOCAL };
  }
  return listen.apply(this, args);
};

const [cli, ...rest] = process.argv.slice(2);
if (!cli) {
  console.error('사용: runner.mjs <wp-playground.js> server [옵션…]');
  process.exit(2);
}
// Playground CLI가 자기 파일로 실행된 것처럼 인자를 맞춘다
process.argv = [process.argv[0], cli, ...rest];
await import(pathToFileURL(cli).href);
