// Lot sizes and a few labels were printed in English whatever language the person chose.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import './helpers/env.js';

const { DICT } = await import('./helpers/dict.js');
const { t, tf } = await import('../js/i18n.js');
const { store } = await import('../js/store.js');

const PAGES = path.resolve(import.meta.dirname, '..', 'js', 'pages');
const files = fs.readdirSync(PAGES).filter((f) => f.endsWith('.js')).map((f) => [f, fs.readFileSync(path.join(PAGES, f), 'utf8')]);
const LANGUAGES = { hi: 'हिंदी', mr: 'मराठी', bn: 'বাংলা', te: 'తెలుగు', ta: 'தமிழ்' };

test('the unit "Quintals" has a translation in every language', () => {
  for (const [code, name] of Object.entries(LANGUAGES)) {
    assert.ok(DICT.Quintals?.[code], `no ${code} translation of Quintals`);
    store.set({ language: name });
    assert.notEqual(t('Quintals'), 'Quintals', code);
  }
  store.set({ language: 'English' });
  assert.equal(t('Quintals'), 'Quintals');
});

test('no page prints a lot, bid, order or member unit without translating it', () => {
  const offenders = [];
  for (const [file, text] of files) {
    // ${x.unit} on its own; ${t(x.unit)} and ${esc(t(x.unit))} are fine
    for (const m of text.matchAll(/\$\{(?!esc\(t\(|t\()([^}]*?\b(?!commodity\b)\w+\.unit)\}/g)) offenders.push(`${file}: \${${m[1]}}`);
  }
  assert.deepEqual(offenders, []);
});

const SENTENCES = {
  'Harvest {date}': { date: '3 Jun' },
  'Harvest: {date}': { date: '3 Jun' },
  'Quantity ({unit})': { unit: 'x' },
  'Quantity Required ({unit})': { unit: 'x' },
  'Enter a quantity between 1 and {max} {unit}.': { max: 5, unit: 'x' },
  "Bid submitted on {name}'s lot": { name: 'Asha' },
  'Offer sent to {name}': { name: 'Asha' },
  'Pooled {date}': { date: '3 Jun' },
  'Joined {name}': { name: 'Asha FPO' },
  'This number is registered as a {role}. Choose "{role}" above to log in.': { role: 'Farmer' },
};

test('the sentences that used to be hard-coded have all five translations and keep their placeholders', () => {
  const holes = (s) => (s.match(/\{\w+\}/g) || []).sort().join();
  for (const key of Object.keys(SENTENCES)) {
    for (const code of Object.keys(LANGUAGES)) {
      const text = DICT[key]?.[code];
      assert.ok(text, `${code}: ${key}`);
      assert.equal(holes(text), holes(key), `${code} placeholders: ${key}`);
    }
  }
  store.set({ language: 'हिंदी' });
  for (const [key, params] of Object.entries(SENTENCES)) assert.match(tf(key, params), /[ऀ-ॿ]/, key);
  store.set({ language: 'English' });
});

test('those sentences are no longer written out in English in the pages', () => {
  const OLD = ['Quantity Required (', 'Enter a quantity between 1 and', 'Bid submitted on', 'Offer sent to ${', 'Joined ${', 'registered as a ${',
    '· Harvest ${', ' Harvest ${', 'Harvest: ${', '· Pooled ${', 'Quantity (${'];
  const offenders = [];
  const escapeRe = (x) => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  // a phrase is fine as the key of t() or tf(): that is where it is translated
  for (const [file, text] of files) for (const s of OLD) if (new RegExp(`(?<!\\btf?\\(['"\`])${escapeRe(s)}`).test(text)) offenders.push(`${file}: ${s}`);
  assert.deepEqual(offenders, []);
});

test('a moment is written in the reader’s language, and something that is not a date is left out', async () => {
  const { localDate } = await import('../js/i18n.js');
  const { store } = await import('../js/store.js');
  const at = new Date(2026, 11, 23, 11, 7);
  const said = {};
  for (const language of ['English', 'हिंदी', 'मराठी', 'বাংলা', 'తెలుగు', 'தமிழ்']) {
    store.set({ language });
    said[language] = localDate(at);
    assert.match(said[language], /23/);
    assert.match(said[language], /11:07/);
    if (language !== 'English') assert.doesNotMatch(said[language], /[A-Za-z]/, language);
  }
  assert.match(said.English, /Dec/);
  assert.equal(localDate('nonsense'), '');
  store.set({ language: 'English' });
});
