const { spawn } = require('node:child_process');

const env = { ...process.env };
// An Electron-based parent app may export this flag for its Node subprocesses.
delete env.ELECTRON_RUN_AS_NODE;

const child = spawn(require('electron'), [__dirname], { env, stdio: 'inherit' });
process.on('SIGINT', () => child.kill('SIGINT'));
process.on('SIGTERM', () => child.kill('SIGTERM'));
child.on('exit', (code) => { process.exitCode = code ?? 0; });
child.on('error', (error) => {
  console.error(error.message);
  process.exitCode = 1;
});
