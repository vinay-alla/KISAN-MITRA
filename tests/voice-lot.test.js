import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import './helpers/env.js';
import './helpers/dict.js';

const { normalize, parseLot, toQuintals, wordsToDigits } = await import('../js/voice-lot.js');
const fixture = JSON.parse(fs.readFileSync(new URL('./fixtures/voice-lot-sentences.json', import.meta.url), 'utf8'));

test('there are test sentences for every language of the app', () => {
  assert.equal(fixture.sentences.length, 38);
  for (const lang of ['en', 'hi', 'bn', 'mr', 'te', 'ta']) assert.ok(fixture.sentences.filter((s) => s.lang === lang).length >= 6, lang);
});

for (const [index, s] of fixture.sentences.entries()) {
  test(`sentence ${index + 1} (${s.lang}): ${s.say}`, () => {
    assert.deepEqual(parseLot(s.say, fixture.today), s.expect);
  });
}

test('words nobody said are left empty rather than guessed', () => {
  const empty = { crop: null, quantity: null, unit: null, grade: null, readyDate: null, location: null };
  for (const say of ['', 'hello how are you', 'मुझे मदद चाहिए', 'আমার সাহায্য দরকার', 'నాకు ఒక సహాయం కావాలి', 'எனக்கு ஒரு உதவி வேண்டும்', 'call me on 9876543210']) assert.deepEqual(parseLot(say, '2026-12-04'), empty, say);
  assert.equal(parseLot('onion 10 or 20', '2026-12-04').quantity, null, 'two numbers and no unit is ambiguous');
  assert.equal(parseLot('a good onion', '2026-12-04').grade, null, '"a" alone is not a grade');
  assert.equal(parseLot('999999 quintal onion', '2026-12-04').quantity, null, 'out of range');
});

test('dates are worked out from the day it is said', () => {
  assert.equal(parseLot('onion Friday', '2026-12-04').readyDate, '2026-12-11', 'said on a Friday, "Friday" means the next one');
  assert.equal(parseLot('onion 3 January', '2026-12-04').readyDate, '2027-01-03', 'a date already past is next year');
  assert.equal(parseLot('onion December 20', '2026-12-04').readyDate, '2026-12-20');
  assert.equal(parseLot('onion tomorrow', '2026-12-31').readyDate, '2027-01-01');
  assert.equal(parseLot('onion 31 february', '2026-12-04').readyDate, null);
});

test('number words, other digits and spellings are understood', () => {
  assert.deepEqual(wordsToDigits(normalize('two thousand five hundred kg').split(' ')), ['2500', 'kg']);
  assert.equal(parseLot('डेढ़ टन प्याज', '2026-12-04').quantity, 1.5);
  assert.equal(parseLot('२,५०० किलो कांदा', '2026-12-04').quantity, 2500);
  assert.equal(parseLot('50qtl onion', '2026-12-04').quantity, 50);
  assert.equal(parseLot('ஒரு டன் வெங்காயம்', '2026-12-04').quantity, 1);
  assert.equal(parseLot('ఒక టన్ను ఉల్లి', '2026-12-04').quantity, 1);
  assert.equal(parseLot('௨௫ குவிண்டால் வெங்காயம்', '2026-12-04').quantity, 25);
  assert.equal(parseLot('পেয়াজ ২৫ কুইন্টাল', '2026-12-04').crop, 'Onion', 'with or without the chandrabindu');
});

test('kilograms and tonnes become quintals', () => {
  assert.equal(toQuintals(500, 'kg'), 5);
  assert.equal(toQuintals(2, 'tonne'), 20);
  assert.equal(toQuintals(7.5, 'quintal'), 7.5);
});

const { api } = await import('../js/api.js');
const { store } = await import('../js/store.js');
const { confirmHtml, localDay, readLot } = await import('../js/pages/voice-lot.js');

test('the check screen shows what was heard, converts units and marks what is missing', () => {
  const html = confirmHtml('500 kg onion', { fields: parseLot('500 kg onion', '2026-12-04'), source: 'rules', failed: false }, 'Nashik');
  assert.match(html, /<option value="Onion" selected>/);
  assert.match(html, /id="vc-qty"[^>]*value="5"/);
  assert.match(html, /500 kg, which is 5 quintals/);
  assert.match(html, /Fill in the marked fields/);
  assert.doesNotMatch(html, /<option value="Grade [AB]" selected>/, 'a grade nobody said is not pre-filled');
  assert.match(html, /id="vc-location"[^>]*value="Nashik"/);
});

test('the check screen escapes what was said and what came back', () => {
  const fields = { crop: '"><img src=x>', quantity: 5, unit: 'quintal', grade: null, readyDate: '"><script>', location: '"><b>x</b>' };
  const html = confirmHtml('<img src=x onerror=alert(1)>', { fields, source: 'claude', failed: false });
  assert.ok(!html.includes('<img src=x') && !html.includes('<script>') && !html.includes('<b>x</b>'));
});

test('grade values stay in English when the screen is in Hindi', () => {
  store.set({ language: 'हिंदी' });
  const html = confirmHtml('x', { fields: parseLot('प्याज ग्रेड ए', '2026-12-04'), source: 'rules', failed: false });
  store.set({ language: 'English' });
  assert.match(html, /<option value="Grade A" selected>ग्रेड A<\/option>/);
});

test('without a server the rules on the phone are used', async () => {
  assert.equal(api.online, false);
  const out = await readLot('50 quintal onion tomorrow', '2026-12-04');
  assert.deepEqual([out.source, out.failed, out.fields.quantity, out.fields.readyDate], ['rules', false, 50, '2026-12-05']);
});

test('if Claude cannot be reached the rules take over and say so', async () => {
  const realFetch = globalThis.fetch;
  const reply = (status, body) => ({ ok: status < 300, status, json: async () => body });
  let answer = () => reply(502, { error: { code: 'ai_unavailable', message: 'x' } });
  globalThis.fetch = async (url) => (String(url).endsWith('api/health') ? reply(200, { status: 'ok', ai: true }) : answer());
  store.login({ id: 1, role: 'farmer', name: 'T', fullName: 'T', phone: '9000000001', location: 'X' });
  api.setToken('t');
  await api.detect();
  const failed = await readLot('8 quintal wheat', '2026-12-04');
  assert.deepEqual([failed.source, failed.failed, failed.fields.crop], ['rules', true, 'Wheat']);
  answer = () => reply(200, { fields: { crop: 'Cotton', quantity: 3, unit: 'quintal', grade: null, readyDate: null, location: null }, source: 'claude' });
  const ok = await readLot('three quintal cotton', '2026-12-04');
  assert.deepEqual([ok.source, ok.fields.crop], ['claude', 'Cotton']);
  api.setToken(null);
  globalThis.fetch = realFetch;
});

test('today is the day where the phone is', () => {
  assert.equal(localDay(new Date(2026, 0, 5, 0, 30)), '2026-01-05');
});
