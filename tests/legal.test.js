import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import './helpers/env.js';

await import('./helpers/dict.js');
const { allTexts, renderPrivacy, renderTerms } = await import('../js/pages/legal.js');
const LEGAL_TEXT = await allTexts();
const { store } = await import('../js/store.js');
const setLanguage = (name) => store.setLanguage(name);

const headings = (lines) => lines.filter((l) => l.startsWith('## ')).length;

test('privacy notice and terms exist in all six languages with the same sections and lines', () => {
  for (const kind of ['privacy', 'terms']) {
    const texts = LEGAL_TEXT[kind];
    assert.deepEqual(Object.keys(texts).sort(), ['bn', 'en', 'hi', 'mr', 'ta', 'te']);
    for (const lang of ['hi', 'mr', 'bn', 'te', 'ta']) {
      assert.equal(headings(texts[lang].body), headings(texts.en.body), `${kind} ${lang}: same number of sections`);
      assert.equal(texts[lang].body.length, texts.en.body.length, `${kind} ${lang}: same number of lines`);
      assert.ok(texts[lang].title && texts[lang].title !== texts.en.title);
      const shape = (line) => `${/^(## |- )?/.exec(line)[0]}${(line.match(/\*\*/g) || []).length}`;
      assert.deepEqual(texts[lang].body.map(shape), texts.en.body.map(shape), `${kind} ${lang}: same headings, bullets and bold parts`);
      const numbers = (line) => (line.match(/\d+/g) || []).sort().join();
      assert.deepEqual(texts[lang].body.map(numbers), texts.en.body.map(numbers), `${kind} ${lang}: same numbers of days and years`);
    }
  }
});

test('the notice says what the server really keeps and for how long', () => {
  const config = fs.readFileSync(new URL('../server/config.py', import.meta.url), 'utf8');
  const days = (name) => Number(new RegExp(`${name}'\\) or (\\d+)`).exec(config)[1]);
  const text = LEGAL_TEXT.privacy.en.body.join('\n');
  assert.match(text, new RegExp(`Notifications ${days('KM_NOTIFICATION_KEEP_DAYS')} days`));
  assert.match(text, new RegExp(`security log ${days('KM_AUDIT_KEEP_DAYS')} days`));
  assert.match(text, new RegExp(`for ${days('KM_DELETED_CHAT_KEEP_DAYS')} days after you delete`));
});

test('every outside service the app talks to is named in the privacy notice', () => {
  const text = LEGAL_TEXT.privacy.en.body.join('\n');
  for (const name of ['Anthropic', 'MSG91', 'Razorpay', 'Open-Meteo', 'OpenStreetMap']) assert.match(text, new RegExp(name));
  assert.doesNotMatch(text, /Google/, 'the fonts come from the app itself now');
});

test('the pages say they are drafts, and the text is escaped', () => {
  setLanguage('English');
  for (const page of [renderPrivacy().html, renderTerms().html]) {
    assert.match(page, /not yet reviewed by a lawyer/);
    assert.doesNotMatch(page, /<script/i);
  }
  assert.match(renderPrivacy().html, /<h1[^>]*>Privacy notice<\/h1>/);
  assert.match(renderTerms().html, /<h1[^>]*>Terms of use<\/h1>/);
});

test('the pages are shown in the reader\'s language', () => {
  const first = { हिंदी: 'हम कौन हैं', मराठी: 'आम्ही कोण आहोत', বাংলা: 'আমরা কারা', తెలుగు: 'మేము ఎవరం', தமிழ்: 'நாங்கள் யார்' };
  try {
    for (const [language, heading] of Object.entries(first)) {
      setLanguage(language);
      assert.match(renderPrivacy().html, new RegExp(heading));
      for (const html of [renderPrivacy().html, renderTerms().html]) assert.doesNotMatch(html, /Who we are|Your account|What we/, language);
    }
  } finally { setLanguage('English'); }
});
