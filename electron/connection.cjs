const { createServer } = require('node:http');
const { readFileSync, writeFileSync, renameSync } = require('node:fs');
const { timingSafeEqual } = require('node:crypto');
const path = require('node:path');

const SCHEME = 'sogang-editorial';
const PORT = 42731;
const TOKEN = /^[a-f0-9]{64}$/;

function parseLink(value) {
  try {
    const link = new URL(value);
    if (link.protocol !== SCHEME + ':' || link.username || link.password || link.port ||
        !['', '/'].includes(link.pathname) || link.hash) return null;
    if (link.hostname === 'open' && !link.search) return { action: 'open' };
    const token = link.searchParams.get('token');
    if (link.hostname === 'pair' && TOKEN.test(token || '') && [...link.searchParams].length === 1) {
      return { action: 'pair', token };
    }
  } catch {
    // Command-line arguments can include paths and runtime flags.
  }
  return null;
}

function connectDesktop({ directory, origin, status, stop }) {
  const file = path.join(directory, 'editorial-pairing.json');
  let token;
  try {
    const saved = JSON.parse(readFileSync(file, 'utf8'));
    if (saved.origin === origin && TOKEN.test(saved.token)) token = saved.token;
  } catch (error) {
    if (error.code !== 'ENOENT' && !(error instanceof SyntaxError)) throw error;
  }

  function matches(candidate) {
    return !!token && TOKEN.test(candidate || '') &&
      timingSafeEqual(Buffer.from(candidate), Buffer.from(token));
  }

  const server = createServer((request, response) => {
    if (request.headers.host !== `127.0.0.1:${PORT}` || request.headers.origin !== origin) {
      response.writeHead(403).end();
      return;
    }
    const headers = {
      'Access-Control-Allow-Origin': origin,
      'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
      'Access-Control-Allow-Headers': 'Authorization',
      'Access-Control-Allow-Private-Network': 'true',
      'Cache-Control': 'no-store',
      'Content-Type': 'application/json',
      Vary: 'Origin',
    };
    if (request.method === 'OPTIONS' && ['/status', '/stop'].includes(request.url)) {
      response.writeHead(204, headers).end();
      return;
    }
    const auth = request.headers.authorization || '';
    if (!auth.startsWith('Bearer ') || !matches(auth.slice(7))) {
      response.writeHead(401, headers).end('{}');
      return;
    }
    if (request.method === 'GET' && request.url === '/status') {
      response.writeHead(200, headers).end(JSON.stringify({ running: status() }));
    } else if (request.method === 'POST' && request.url === '/stop') {
      response.once('finish', stop);
      response.writeHead(200, headers).end('{}');
    } else {
      response.writeHead(404, headers).end('{}');
    }
  });

  server.on('error', (error) => console.error('플로팅 창 연결:', error.message));
  server.listen(PORT, '127.0.0.1');

  return {
    matches,
    pair(candidate) {
      const temporary = file + '.tmp';
      writeFileSync(temporary, JSON.stringify({ origin, token: candidate }), { mode: 0o600 });
      renameSync(temporary, file);
      token = candidate;
    },
    close: () => server.close(),
  };
}

module.exports = { SCHEME, parseLink, connectDesktop };
