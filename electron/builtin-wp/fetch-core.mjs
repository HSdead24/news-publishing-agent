// 앱에 넣을 WordPress 본체를 정해 둔 버전으로 받아 electron/dist/wordpress-core에 푼다. 이미 같은 버전이 있으면 건너뛴다.
//   node electron/builtin-wp/fetch-core.mjs      (package-app이 자동으로 부른다)
// 버전을 올릴 때는 WORDPRESS_VERSION만 바꾼다. 받은 파일은 wordpress.org가 공개한 SHA-1로 확인한다.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

export const WORDPRESS_VERSION = '7.1.5';

export async function fetchCore(electronDir = fileURLToPath(new URL('..', import.meta.url))) {
  const target = join(electronDir, 'dist', 'wordpress-core');
  const marker = join(target, '.editorial-version');
  if (existsSync(marker) && readFileSync(marker, 'utf8').trim() === WORDPRESS_VERSION) return target;

  const url = `https://downloads.wordpress.org/release/wordpress-${WORDPRESS_VERSION}.zip`;
  console.log(`WordPress ${WORDPRESS_VERSION} 받는 중: ${url}`);
  const [zip, sha1] = await Promise.all([
    fetch(url).then((response) => {
      if (!response.ok) throw new Error(`WordPress를 받지 못했습니다 (${response.status})`);
      return response.arrayBuffer();
    }),
    fetch(`${url}.sha1`).then((response) => {
      if (!response.ok) throw new Error(`WordPress 확인값을 받지 못했습니다 (${response.status})`);
      return response.text();
    }),
  ]);
  const actual = createHash('sha1').update(Buffer.from(zip)).digest('hex');
  if (actual !== sha1.trim()) throw new Error('받은 WordPress 파일이 공개된 확인값과 다릅니다. 다시 시도해 주세요.');

  const work = join(electronDir, 'dist', 'wordpress-download');
  rmSync(work, { recursive: true, force: true });
  mkdirSync(work, { recursive: true });
  const file = join(work, 'wordpress.zip');
  writeFileSync(file, Buffer.from(zip));
  execFileSync('tar', ['-xf', file, '-C', work]); // macOS·Windows 10 이상의 tar는 zip을 풀 수 있다
  rmSync(target, { recursive: true, force: true });
  renameSync(join(work, 'wordpress'), target);
  rmSync(work, { recursive: true, force: true });
  writeFileSync(marker, `${WORDPRESS_VERSION}\n`);
  return target;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  console.log(`완료: ${await fetchCore()}`);
}
