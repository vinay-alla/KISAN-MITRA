// The service worker's cache is named after the contents of the app's files, so a deploy can never leave someone on old scripts.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import vm from 'node:vm';

import { contentVersion, currentVersion, writeVersion } from '../scripts/build_sw.mjs';

const ROOT = path.resolve(import.meta.dirname, '..');
const source = fs.readFileSync(path.join(ROOT, 'sw.js'), 'utf8');

function project() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'km-sw-'));
  fs.mkdirSync(path.join(dir, 'js'));
  fs.mkdirSync(path.join(dir, 'css'));
  fs.mkdirSync(path.join(dir, 'assets'));
  fs.writeFileSync(path.join(dir, 'sw.js'), source);
  fs.writeFileSync(path.join(dir, 'index.html'), '<p>app</p>\n');
  fs.writeFileSync(path.join(dir, 'manifest.json'), '{}\n');
  fs.writeFileSync(path.join(dir, 'js', 'app.js'), 'export const a = 1;\n');
  fs.writeFileSync(path.join(dir, 'assets', 'photo.jpg'), Buffer.from([0xff, 0xd8, 0x0d, 0x0a, 1]));
  return dir;
}

test('sw.js carries the version of the files as they are now (if this fails: npm run build:sw)', () => {
  assert.equal(currentVersion(ROOT), contentVersion(ROOT));
});

test('changing any published file changes the version, and nothing else does', () => {
  const dir = project();
  const before = contentVersion(dir);
  assert.match(before, /^[0-9a-f]{12}$/);
  assert.equal(contentVersion(dir), before);

  fs.writeFileSync(path.join(dir, 'README.md'), 'not part of the app');
  assert.equal(contentVersion(dir), before);

  fs.writeFileSync(path.join(dir, 'js', 'app.js'), 'export const a = 2;\n');
  const script = contentVersion(dir);
  assert.notEqual(script, before);
  fs.writeFileSync(path.join(dir, 'assets', 'photo.jpg'), Buffer.from([1, 2, 3]));
  assert.notEqual(contentVersion(dir), script);
});

test('the version does not depend on how a checkout writes line endings, but a change to sw.js itself counts', () => {
  const dir = project();
  const before = contentVersion(dir);
  fs.writeFileSync(path.join(dir, 'js', 'app.js'), 'export const a = 1;\r\n');
  assert.equal(contentVersion(dir), before);
  writeVersion(dir);
  assert.equal(currentVersion(dir), before);
  assert.equal(contentVersion(dir), before, 'writing the version must not change it');
  fs.appendFileSync(path.join(dir, 'sw.js'), '\n// new behaviour\n');
  assert.notEqual(contentVersion(dir), before);
});

/* ---- the worker itself, through two deploys ---- */

function browser() {
  const stores = new Map();
  const caches = {
    async open(name) {
      if (!stores.has(name)) stores.set(name, new Map());
      const store = stores.get(name);
      return {
        async addAll(requests) {
          const got = await Promise.all(requests.map(async (r) => [r.url || r, await net.fetch(r)]));
          for (const [, res] of got) if (!res.ok) throw new TypeError('a file could not be fetched');
          for (const [url, res] of got) store.set(url, res);
        },
        async put(req, res) { store.set(req.url, res); },
      };
    },
    async keys() { return [...stores.keys()]; },
    async delete(name) { return stores.delete(name); },
    async match(req, { cacheName } = {}) {
      for (const [name, s] of stores) if ((!cacheName || name === cacheName) && s.has(req.url)) return s.get(req.url);
      return undefined;
    },
  };
  const net = { version: 'one', broken: false, modes: new Set(),
    fetch: async (r) => { net.modes.add(r.cache); const res = { ok: !net.broken, body: net.version, clone: () => res }; return res; } };
  return { stores, caches, net };
}

function start(b, version) {
  const handlers = {};
  const scope = 'https://example.test/app/';
  class Request { constructor(url, init = {}) { this.url = new URL(url, scope).href; this.cache = init.cache || 'default'; this.method = 'GET'; } }
  const self = { addEventListener: (type, fn) => { handlers[type] = fn; }, skipWaiting() {}, clients: { claim() {} },
    location: { origin: 'https://example.test' }, registration: { scope } };
  vm.runInNewContext(source.replace(/const VERSION = '[^']*'/, `const VERSION = '${version}'`), { self, URL, Request, caches: b.caches, fetch: b.net.fetch });
  const fire = async (type, event = {}) => { let done; handlers[type]({ ...event, waitUntil: (p) => { done = p; } }); await done; };
  const get = async (url) => { let answer; handlers.fetch({ request: new Request(url), respondWith: (p) => { answer = p; } }); return (await answer).body; };
  return { fire, get };
}

test('after a deploy the new scripts are used and the old cache is gone', async () => {
  const b = browser();
  const first = start(b, 'aaaaaaaaaaaa');
  await first.fire('install');
  await first.fire('activate');
  assert.equal(await first.get('./js/app.js'), 'one');

  b.net.version = 'two';
  const second = start(b, 'bbbbbbbbbbbb');
  await second.fire('install');
  await second.fire('activate');
  assert.equal(await second.get('./js/app.js'), 'two');
  assert.deepEqual([...b.stores.keys()], ['kisan-mitra-bbbbbbbbbbbb']);
});

test('the server is asked about every file, whatever the browser cache still holds, and sends only what changed', async () => {
  const b = browser();
  await start(b, 'aaaaaaaaaaaa').fire('install');
  assert.deepEqual([...b.net.modes], ['no-cache']);         // the fetch standard: always revalidate, never answer from the cache unasked
});

const HINDI = './js/lang/hi.js';
const kept = (b) => [...[...b.stores.values()][0].keys()].filter((url) => /\/js\/lang\//.test(url)).map((url) => url.replace('https://example.test/app/', './'));

test('a first install keeps no language; the page then names the one it fetched, and nothing else can be added that way', async () => {
  const b = browser();
  const worker = start(b, 'aaaaaaaaaaaa');
  await worker.fire('install');
  assert.deepEqual(kept(b), []);
  await worker.fire('message', { data: { keep: ['https://example.test/app/js/lang/hi.js', 'https://evil.test/x.js', 'https://example.test/app/api/me'] } });
  assert.deepEqual(kept(b), [HINDI]);
  assert.ok(![...b.stores.get('kisan-mitra-aaaaaaaaaaaa').keys()].some((url) => /evil|\/api\//.test(url)));
  await worker.fire('message', { data: 'nonsense' });
});

test('a new version brings the language the phone had, so the app still opens offline in it', async () => {
  const b = browser();
  const first = start(b, 'aaaaaaaaaaaa');
  await first.fire('install');
  await first.fire('message', { data: { keep: ['https://example.test/app/js/lang/hi.js'] } });
  b.net.version = 'two';
  const second = start(b, 'bbbbbbbbbbbb');
  await second.fire('install');
  await second.fire('activate');
  assert.deepEqual(kept(b), [HINDI]);
  b.net.broken = true;
  assert.equal(await second.get(HINDI), 'two');
});

test('a failed install is reported as failed, so the working version stays', async () => {
  const b = browser();
  const first = start(b, 'aaaaaaaaaaaa');
  await first.fire('install');
  b.net.broken = true;
  await assert.rejects(start(b, 'bbbbbbbbbbbb').fire('install'));
  assert.equal(await first.get('./js/app.js'), 'one');
});
