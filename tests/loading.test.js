// What a first visit has to download before it can show anything: the code every screen needs, one language, one page.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import './helpers/env.js';
import { FIRST_SCREEN, preloadBlock, staticGraph } from '../scripts/build_sw.mjs';

const ROOT = path.resolve(import.meta.dirname, '..');
const read = (f) => fs.readFileSync(path.join(ROOT, f), 'utf8');
const { DICT } = await import('./helpers/dict.js');

test('the first screen needs no language file, no legal text and no other page', () => {
  const graph = staticGraph(ROOT, FIRST_SCREEN);
  assert.deepEqual(graph.filter((f) => f.startsWith('js/lang/')), []);
  assert.deepEqual(graph.filter((f) => /^js\/pages\/(admin|market|assistant|contracts|logistics|lots|chats|earnings)\.js$/.test(f)), []);
});

test('the scripts of the first screen stay under 130 KB compressed, and a language under 50 KB', () => {
  const size = (f) => zlib.gzipSync(fs.readFileSync(path.join(ROOT, f))).length;
  const total = staticGraph(ROOT, FIRST_SCREEN).reduce((sum, f) => sum + size(f), 0);
  assert.ok(total < 130 * 1024, `${Math.round(total / 1024)} KB`);
  for (const code of ['hi', 'mr', 'bn', 'te', 'ta']) assert.ok(size(`js/lang/${code}.js`) < 50 * 1024, `${code}: ${Math.round(size(`js/lang/${code}.js`) / 1024)} KB`);
});

test('index.html asks for the first screen\'s scripts at once instead of finding them one import at a time (if this fails: npm run build:sw)', () => {
  assert.ok(read('index.html').includes(preloadBlock(ROOT)));
});

test('a language is fetched when it is chosen, and the text is English until then', async () => {
  const i18n = await import('../js/i18n.js?fresh');          // a copy that has loaded nothing yet
  const { store } = await import('../js/store.js');
  store.set({ language: 'हिंदी' });
  assert.equal(i18n.languageReady(), false);
  assert.equal(i18n.t('Home'), 'Home');
  await i18n.loadLanguage();
  assert.equal(i18n.languageReady(), true);
  assert.equal(i18n.t('Home'), DICT.Home.hi);
  assert.equal(i18n.languageReady('ta'), false, 'only the one that was asked for');
  store.set({ language: 'English' });
  await i18n.chooseLanguage('தமிழ்');
  assert.equal(store.get().language, 'தமிழ்');
  assert.equal(i18n.t('Home'), DICT.Home.ta);
  for (const word of ['constructor', 'toString', '__proto__']) assert.equal(i18n.t(word), word, 'words a person typed are not looked up on an object');
  store.set({ language: 'English' });
});

test('every page is fetched when it is opened, and every route says which', async () => {
  const pages = await import('../js/pages.js?fresh');
  const { ROUTES, loadPage, pageReady } = pages;
  assert.equal(pageReady('/market'), false);
  await loadPage('/market');
  assert.equal(pageReady('/market'), true);
  assert.equal(pageReady('/market/tomato'), true);
  assert.equal(pageReady('/assistant'), false);
  await Promise.all([...Object.keys(ROUTES), '/lots/LOT-1', '/market/x', '/chats/1', '/contracts/1', '/admin/overview'].map(loadPage));
  for (const p of Object.keys(ROUTES)) assert.equal(pageReady(p), true, p);
  assert.equal(pageReady('/no-such-page'), true, 'an unknown address needs nothing: it goes to the home page');
});
