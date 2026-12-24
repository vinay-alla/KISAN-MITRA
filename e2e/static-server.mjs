// What GitHub Pages looks like: the published files only, compressed, and no API. `node e2e/static-server.mjs PORT [folder] [folder with key.pem and cert.pem: HTTP/2]`
// GitHub Pages and the Caddy server in deploy/ both speak HTTP/2; a browser only does over TLS.
import http from 'node:http';
import http2 from 'node:http2';
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';

const root = path.resolve(process.argv[3] || path.join(import.meta.dirname, '..'));
const PUBLISHED = /^(index\.html|manifest\.json|sw\.js|(css|js|assets)\/.+)$/;
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.avif': 'image/avif', '.woff2': 'font/woff2', '.svg': 'image/svg+xml' };

const answer = (req, res) => {
  const rel = path.posix.normalize(decodeURIComponent(new URL(req.url, 'http://x').pathname)).replace(/^\/+/, '') || 'index.html';
  const file = path.join(root, rel);
  if (!PUBLISHED.test(rel) || !fs.existsSync(file) || !fs.statSync(file).isFile()) { res.writeHead(404); res.end('Not found'); return; }
  const type = TYPES[path.extname(file)] || 'application/octet-stream';
  let body = fs.readFileSync(file);
  const headers = { 'content-type': type, 'cache-control': 'max-age=600' };
  if (/text|json|svg/.test(type) && /gzip/.test(req.headers['accept-encoding'] || '')) { body = zlib.gzipSync(body); headers['content-encoding'] = 'gzip'; }
  res.writeHead(200, { ...headers, 'content-length': body.length });
  res.end(req.method === 'HEAD' ? undefined : body);
};

const tls = process.argv[4];
const server = tls ? http2.createSecureServer({ key: fs.readFileSync(path.join(tls, 'key.pem')), cert: fs.readFileSync(path.join(tls, 'cert.pem')), allowHTTP1: true }, answer) : http.createServer(answer);
if ('keepAliveTimeout' in server) server.keepAliveTimeout = 120_000;      // Node hangs up after 5 seconds, which a slowed-down browser sees as a failed download
server.listen(Number(process.argv[2]), '127.0.0.1');
