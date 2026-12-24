import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import './helpers/env.js';

const { DICT } = await import('./helpers/dict.js');
const { store } = await import('../js/store.js');

const ROOT = path.resolve(import.meta.dirname, '..', 'js');
const sources = [];
(function walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full);
    else if (full.endsWith('.js') && !/i18n\.js$/.test(full)) sources.push(full);
  }
})(ROOT);

// Every string passed straight to t(), tf(), toast() (which translates), label() or placeholder().
const CALL = /\b(?:t|tf|toast|label|placeholder)\(\s*(['"`])((?:\\.|(?!\1).)+?)\1/g;
const PLAIN = /[A-Za-z]{3}/;

test('every literal interface string has a Hindi and a Marathi translation', () => {
  const missing = [];
  for (const file of sources) {
    const text = fs.readFileSync(file, 'utf8');
    for (const match of text.matchAll(CALL)) {
      const key = match[2].replace(/\\'/g, "'");
      if (match[1] === '`' && key.includes('${')) continue; // built at run time; those call sites use tf()
      if (!PLAIN.test(key)) continue;
      const entry = DICT[key];
      if (!entry || !entry.hi || !entry.mr) missing.push(`${path.relative(ROOT, file)}: ${key}`);
    }
  }
  assert.deepEqual(missing, [], `${missing.length} strings have no translation:\n${missing.join('\n')}`);
});

// Messages that reach the reader without a t() around them where they are written: both sides of a choice inside toast(), the sign-in
// form's errors, errors a page shows as they are, and the labels of fields and checks.
test('messages, field labels and choices have a translation too', () => {
  const found = [];
  const quoted = "'((?:\\\\.|[^'\\\\])+)'";
  for (const file of sources.filter((f) => f.includes(`${path.sep}pages${path.sep}`))) {
    const text = fs.readFileSync(file, 'utf8');
    const add = (/** @type {string} */ key) => { if (PLAIN.test(key)) found.push([path.relative(ROOT, file), key.replace(/\\'/g, "'")]); };
    for (const [, key] of text.matchAll(new RegExp(`\\b(?:showError|verifyRow)\\(${quoted}`, 'g'))) add(key);
    for (const [, key] of text.matchAll(new RegExp(`\\bkey: '\\w+', label: ${quoted}`, 'g'))) add(key);
    for (const [, args] of text.matchAll(/\btoast\(([^`\n]*?)(?:, \{|\);)/g)) for (const [, key] of args.matchAll(new RegExp(`(?:\\?|:|\\|\\|)\\s*${quoted}`, 'g'))) add(key);
    for (const [, args] of text.matchAll(/reject\(new Error\(([^\n]*)/g)) for (const [, key] of args.matchAll(new RegExp(quoted, 'g'))) add(key);
  }
  assert.ok(found.length > 30, `only ${found.length} messages found`);
  assert.deepEqual(found.filter(([, key]) => !DICT[key]?.hi || !DICT[key]?.ta).map((entry) => entry.join(': ')), []);
});

test('translations keep the placeholders and markup tags of the English text', () => {
  const holes = (text) => (text.match(/\{\w+\}/g) || []).sort().join();
  const tags = (text) => (text.match(/<\/?[a-z]+/gi) || []).sort().join();
  const problems = [];
  for (const [key, entry] of Object.entries(DICT)) {
    for (const lang of ['hi', 'mr']) {
      if (!entry[lang]) continue;
      if (holes(entry[lang]) !== holes(key)) problems.push(`${lang} placeholders: ${key}`);
      if (tags(entry[lang]) !== tags(key)) problems.push(`${lang} markup: ${key}`);
    }
  }
  assert.deepEqual(problems, []);
});

test('toast() translates its message, and leaves already-translated text alone', async () => {
  const { toast } = await import('../js/ui.js');
  const root = { children: [], appendChild(el) { this.children.push(el); }, get firstElementChild() { return this.children[0]; } };
  const realDocument = globalThis.document;
  const fake = { id: '', className: '', style: {}, setAttribute() {}, remove() {} };
  globalThis.document = { getElementById: () => root, createElement: () => ({ ...fake }) };
  try {
    store.set({ language: 'हिंदी' });
    toast('Profile updated');
    assert.match(root.children.at(-1).innerHTML, new RegExp(DICT['Profile updated'].hi));
    toast('कुछ और');
    assert.match(root.children.at(-1).innerHTML, /कुछ और/);
  } finally {
    store.set({ language: 'English' });
    globalThis.document = realDocument;
  }
});

test('no page template contains English text between tags outside t()', () => {
  const TEXT = />([^<>`{}$]*?[A-Za-z]{3}[^<>`{}$]*?)</g;
  const allowed = (text) => /^[\s\d.,%₹/·—-]*(qtl|km|kg|day)?[\s\d.,%₹/·—-]*$/i.test(text) || /^\s*&times;\s*$/.test(text) || text.includes('\\');
  const offenders = [];
  for (const file of sources) {
    if (!file.includes(`${path.sep}pages${path.sep}`) && !file.endsWith('app.js')) continue;
    // sentences passed to t()/tf() are translated, even when they carry <b> tags; code like `a > b < c` is not markup
    const text = fs.readFileSync(file, 'utf8').replace(/\btf?\(\s*'(?:\\.|[^'\\])*'/g, "t('')");
    for (const match of text.matchAll(TEXT)) {
      const inner = match[1].trim();
      if (/\w\.\w|\w\(/.test(inner)) continue;
      if (inner && !allowed(inner) && /^[A-Za-z(🌾]/.test(inner)) offenders.push(`${path.relative(ROOT, file)}: ${inner}`);
    }
  }
  assert.deepEqual([...new Set(offenders)], []);
});

test('no page template has a bare English label right after an interpolation (such as an icon)', () => {
  const AFTER = /\}([A-Za-z][A-Za-z ,.&;'’!?—-]{2,60})</g;
  const offenders = [];
  for (const file of sources) {
    if (!file.includes(`${path.sep}pages${path.sep}`) && !file.endsWith('app.js')) continue;
    const text = fs.readFileSync(file, 'utf8');
    for (const match of text.matchAll(AFTER)) {
      if (/^(else|catch|finally)\b/.test(match[1])) continue;
      offenders.push(`${path.relative(ROOT, file)}: ${match[1]}`);
    }
  }
  assert.deepEqual([...new Set(offenders)], []);
});

test('no page writes a unit in English next to a number it shows', () => {
  const RAW_UNIT = /\$\{(?:[^{}]|\{[^{}]*\})*\}(?:<[^>]*>)?\s?\/?(qtl|km|kg|quintals?)\b|>\/(qtl|km|kg|day)\b/gi;
  const offenders = [];
  for (const file of sources.filter((f) => f.includes(`${path.sep}pages${path.sep}`))) {
    for (const [index, line] of fs.readFileSync(file, 'utf8').split('\n').entries()) {
      if (/^\s*(["'`]).*\1,$/.test(line)) continue;       // the English version of a built-in assistant reply
      for (const match of line.matchAll(RAW_UNIT)) offenders.push(`${path.relative(ROOT, file)}:${index + 1}: ${match[0].slice(-60)}`);
    }
  }
  assert.deepEqual(offenders, []);
});

test('dates and times follow the language: no page formats them for English readers only', () => {
  const offenders = sources.filter((f) => !f.endsWith('i18n.js') && /toLocale(Date|Time)?String\('en-IN', \{ (day|month|hour|year)/.test(fs.readFileSync(f, 'utf8')));
  assert.deepEqual(offenders.map((f) => path.relative(ROOT, f)), []);
});
