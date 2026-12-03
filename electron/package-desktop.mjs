import { packager } from '@electron/packager';
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';
import { execFileSync } from 'node:child_process';

const directory = fileURLToPath(new URL('.', import.meta.url));
const output = join(directory, 'dist');
const downloads = fileURLToPath(new URL('../webapp/public/desktop/', import.meta.url));
const metadata = JSON.parse(await readFile(join(directory, 'package.json'), 'utf8'));
const targets = [
  { platform: 'win32', arch: 'x64', label: 'Windows (64비트)' },
  { platform: 'darwin', arch: 'arm64', label: 'macOS (Apple Silicon)' },
  { platform: 'darwin', arch: 'x64', label: 'macOS (Intel)' },
];
const selection = process.argv[2];
const selected = targets.filter(({ platform, arch }) => !selection || selection === `${platform}-${arch}`);
if (process.platform !== 'darwin' || !selected.length) {
  throw new Error('macOS에서 실행해 주세요. 대상: win32-x64, darwin-arm64, darwin-x64');
}

await mkdir(downloads, { recursive: true });
const manifest = join(downloads, 'manifest.json');
let files = [];
try {
  files = JSON.parse(await readFile(manifest, 'utf8'));
} catch (error) {
  if (error.code !== 'ENOENT') throw error;
}
for (const { platform, arch, label } of selected) {
  const [bundle] = await packager({
    dir: directory, out: output, overwrite: true, name: 'Sogang Editorial',
    platform, arch, electronVersion: metadata.devDependencies.electron,
    appBundleId: 'kr.ac.sogang.editorial',
    protocols: [{ name: 'Sogang Editorial', schemes: ['sogang-editorial'] }],
    ignore: [/^\/node_modules/, /^\/dist/, /^\/package-desktop\.mjs$/],
  });
  const item = platform === 'darwin' ? join(bundle, 'Sogang Editorial.app') : bundle;
  if (platform === 'darwin') execFileSync('codesign', ['--force', '--deep', '--sign', '-', item]);
  const filename = `sogang-editorial-${platform}-${arch}.zip`;
  const temporary = join(downloads, filename + '.tmp');
  execFileSync('ditto', ['-c', '-k', '--keepParent', item, temporary]);
  await rename(temporary, join(downloads, filename));
  files = [...files.filter((entry) => entry.filename !== filename), { filename, label }];
  await writeFile(manifest + '.tmp', JSON.stringify(files, null, 2));
  await rename(manifest + '.tmp', manifest);
}
