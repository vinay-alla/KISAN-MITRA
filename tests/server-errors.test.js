// What the server refuses with, in the reader's language (js/server-errors.js and js/lang/errors/).
import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';

const { store } = await import('../js/store.js');
const { chooseLanguage, t } = await import('../js/i18n.js');
const { FORMS, serverError } = await import('../js/server-errors.js');
const LANGUAGES = { hi: 'हिंदी', mr: 'मराठी', bn: 'বাংলা', te: 'తెలుగు', ta: 'தமிழ்' };
const TEXT = Object.fromEntries(await Promise.all(Object.keys(LANGUAGES).map(async (code) => [code, (await import(`../js/lang/errors/${code}.js`)).default])));
const slots = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
test.afterEach(() => store.setLanguage('English'));

test('the five files translate the same sentences and keep their values', () => {
  const keys = Object.keys(TEXT.hi);
  assert.ok(keys.length > 100);
  for (const code of Object.keys(LANGUAGES)) {
    assert.deepEqual(Object.keys(TEXT[code]), keys, code);
    for (const key of keys) {
      assert.ok(TEXT[code][key].trim() && TEXT[code][key] !== key, `${code}: ${key}`);
      assert.deepEqual(slots(TEXT[code][key]), slots(key), `${code}: ${key}`);
    }
  }
});

test('a sentence made from any form comes back whole, in every language', async () => {
  for (const [code, language] of Object.entries(LANGUAGES)) {
    await chooseLanguage(language);
    for (const form of FORMS) {
      const values = Object.fromEntries(slots(form).map((n, i) => [n, String(41 + i)]));
      const fill = (s) => s.replace(/\{(\w+)\}/g, (_, n) => values[n]);
      assert.ok(TEXT[code][form], `${code}: ${form}`);
      assert.equal(await serverError(fill(form)), fill(TEXT[code][form]), `${code}: ${form}`);
    }
  }
});

test('the words inside are translated too: a field, a crop, a status, a role', async () => {
  await chooseLanguage('हिंदी');
  assert.equal(await serverError('Asking price must be at least 1.'), 'माँगा गया भाव: कम से कम 1 होना चाहिए।');
  assert.ok((await serverError('This demand is for Onion, but that lot is Wheat.')).includes(t('Onion')));
  assert.ok((await serverError('A accepted offer cannot be withdrawn.')).includes(t('Accepted')));
  assert.ok((await serverError('This action is only available to: farmer, fpo_operator.')).includes(`${t('Farmer')}, ${t('FPO Operator')}`));
  assert.equal(await serverError('Grievance not found.'), 'यह नहीं मिला: शिकायत');
});

test('what an admin typed, and anything unknown, is left as it is', async () => {
  await chooseLanguage('हिंदी');
  assert.ok((await serverError('This account is suspended. Reason: Onion\nWheat')).endsWith('Onion\nWheat'));
  for (const s of ['Something nobody has translated', 'toString', '']) assert.equal(await serverError(s), s);
  assert.equal(await serverError(undefined), '');
  store.setLanguage('English');
  assert.equal(await serverError('Asking price must be at least 1.'), 'Asking price must be at least 1.');
});
