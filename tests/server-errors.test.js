// What the server refuses with, when the sentence has a value inside it (js/server-errors.js).
import { test, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';
const { store } = await import('../js/store.js');
const { chooseLanguage, t, tf } = await import('../js/i18n.js');
const { FORMS, serverError } = await import('../js/server-errors.js');

afterEach(() => store.setLanguage('English'));
const LANGUAGES = ['हिंदी', 'मराठी', 'বাংলা', 'తెలుగు', 'தமிழ்'];

test('every form is translated in every language, and a sentence made from it comes back whole', async () => {
  for (const language of LANGUAGES) {
    await chooseLanguage(language);
    for (const form of FORMS) {
      assert.notEqual(t(form), form, `${language}: ${form}`);
      const names = [...form.matchAll(/\{(\w+)\}/g)].map((m) => m[1]);
      const values = Object.fromEntries(names.map((n, i) => [n, String(41 + i)]));
      const english = form.replace(/\{(\w+)\}/g, (_, n) => values[n]);
      assert.equal(serverError(english), tf(form, values), `${language}: ${english}`);
    }
  }
});

test('the words inside are translated too: a field, a crop, a status, a role', async () => {
  await chooseLanguage('हिंदी');
  assert.equal(serverError('Asking price must be at least 1.'), tf('{field} must be at least {min}.', { field: t('Asking price'), min: '1' }));
  assert.ok(serverError('This demand is for Onion, but that lot is Wheat.').includes(t('Onion')));
  assert.ok(serverError('A accepted offer cannot be withdrawn.').includes(t('Accepted')));
  assert.equal(serverError('This action is only available to: farmer, fpo_operator.'), tf('This action is only available to: {roles}.', { roles: `${t('Farmer')}, ${t('FPO Operator')}` }));
  assert.doesNotMatch(serverError('Grievance not found.'), /[a-z]/i);
});

test('what an admin typed, and anything unknown, is left as it is', async () => {
  await chooseLanguage('हिंदी');
  assert.ok(serverError('This account is suspended. Reason: Onion\nWheat').endsWith('Onion\nWheat'));
  for (const s of ['Something nobody has translated', 'toString', '']) assert.equal(serverError(s), s);
  assert.equal(serverError(undefined), '');
  store.setLanguage('English');
  assert.equal(serverError('Asking price must be at least 1.'), 'Asking price must be at least 1.');
});
