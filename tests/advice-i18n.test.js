// The sell-or-hold sentences, buyer options, sample notes and alerts were English whatever language was chosen.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import './helpers/env.js';

const { DICT } = await import('./helpers/dict.js');
const { t, tf } = await import('../js/i18n.js');
const { store } = await import('../js/store.js');
const D = await import('../js/data.js');
const { sellOrHoldAnalysis, generateOptions } = await import('../js/logic.js');

const CODES = ['hi', 'mr', 'bn', 'te', 'ta'];
const holes = (s) => (s.match(/\{\w+\}/g) || []).sort().join();
const complete = (key) => CODES.every((c) => DICT[key]?.[c]);

// A sentence or a {key, params} pair, as the advice and option code produces them.
function checkReason(r, where, problems) {
  if (typeof r === 'string') { if (!complete(r)) problems.push(`${where}: ${r}`); return; }
  if (!complete(r.key)) { problems.push(`${where}: ${r.key}`); return; }
  for (const code of CODES) if (holes(DICT[r.key][code]) !== holes(r.key)) problems.push(`${where} ${code} placeholders: ${r.key}`);
  for (const name of holes(r.key).match(/\w+/g) || []) if (!(name in r.params)) problems.push(`${where}: ${r.key} has no value for {${name}}`);
}

test('every sample sentence, option text, note and alert has all five translations', () => {
  const problems = [];
  const need = (s, where) => { if (typeof s === 'string' && s && !complete(s)) problems.push(`${where}: ${s}`); };
  for (const o of Object.values(D.LOT_OPTIONS).flat()) {
    need(o.pickup, 'pickup');
    (o.reasons || []).forEach((r) => need(r, 'reason'));
    if (o.buyer === 'Open Mandi Auction') need(o.buyer, 'buyer');
    if (o.label === 'FPO Combined Lot') need(o.label, 'label');
  }
  for (const b of D.BUYERS) need(b.payment, 'payment');
  for (const c of D.COMMODITIES) { need(c.forecastNote, `${c.name} note`); need(c.bestWindow, `${c.name} window`); }
  for (const a of D.ALERTS) { need(a.title, 'alert'); need(a.desc, 'alert'); need(a.time, 'alert time'); need(a.level, 'alert level'); }
  for (const bids of Object.values(D.SEED_BIDS)) for (const b of bids) need(b.time, 'bid time');
  assert.deepEqual(problems, []);
});

test('every sentence the advice and option code can produce has all five translations', () => {
  const problems = [];
  for (const commodity of D.COMMODITIES) {
    // each way the rules branch: falling, rising and steady, with the trend that goes with it
    for (const [forecast, trend] of [['falling', [10, 9, 8, 7, 6]], ['rising', [6, 7, 8, 9, 10]], ['steady', [8, 8, 8, 8, 8]]]) {
      const c = { ...commodity, forecast, trend };
      for (const lot of [null, { quantity: 30, unit: 'Quintals' }]) {
        const a = sellOrHoldAnalysis(c, lot, null);
        a.reasons.forEach((r) => checkReason(r, `${commodity.name}/${forecast}`, problems));
      }
    }
    for (const grade of ['Premium Quality', 'Grade A', 'Grade B']) {
      for (const o of generateOptions({ crop: commodity.name, grade })) o.reasons.forEach((r) => checkReason(r, `${commodity.name}/${grade} option`, problems));
    }
  }
  assert.deepEqual([...new Set(problems)], []);
});

test('the sentences read in the chosen language, with the numbers filled in', () => {
  const tomato = { ...D.COMMODITIES.find((c) => c.name === 'Tomato'), forecast: 'rising', trend: [6, 7, 8, 9, 10] };
  const reasons = sellOrHoldAnalysis(tomato, { quantity: 30, unit: 'Quintals' }, null).reasons;
  const showing = (r) => (typeof r === 'string' ? t(r) : tf(r.key, r.params));
  store.set({ language: 'हिंदी' });
  for (const r of reasons) assert.match(showing(r), /[ऀ-ॿ]/, JSON.stringify(r));
  assert.ok(reasons.some((r) => typeof r !== 'string' && /\d/.test(showing(r))), 'numbers are still there');
  store.set({ language: 'English' });
  assert.ok(reasons.some((r) => /30 quintals/i.test(showing(r))), 'the English text is unchanged');
});

const PAGES = path.resolve(import.meta.dirname, '..', 'js');
test('the pages translate these texts when they show them', () => {
  const RAW = ['${a.title}', '${a.desc}', '${a.time}', '${a.level}', '${bid.time}', '${o.pickup}', '${best.pickup}', '${o.label}', '${best.label}',
    '${commodity.forecastNote}', '<span>${r}</span>', '${r}</li>'];
  const offenders = [];
  const walk = (dir) => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
      const f = path.join(dir, e.name);
      if (e.isDirectory()) { if (e.name !== 'lang') walk(f); continue; }
      if (!f.endsWith('.js') || f.endsWith('data.js') || f.endsWith('i18n.js')) continue;
      const text = fs.readFileSync(f, 'utf8');
      for (const raw of RAW) if (text.includes(raw)) offenders.push(`${path.relative(PAGES, f)}: ${raw}`);
    }
  };
  walk(PAGES);
  assert.deepEqual(offenders, []);
});

test('the demo sign-in buttons and the "OR" divider are translated', () => {
  for (const key of ['OR', 'Try Demo Farmer Account (Ramesh Patil)', 'Try Demo FPO Operator Account (Vikram Kulkarni)', 'Try Demo Buyer Account (AgroFresh Exports)']) {
    assert.ok(complete(key), key);
  }
  const login = fs.readFileSync(path.join(PAGES, 'pages', 'login.js'), 'utf8');
  assert.ok(!/demoBtn\.textContent = role === 'farmer' \? 'Try/.test(login), 'the demo button text must go through t()');
  assert.ok(!login.includes('font-bold">OR</span>'), 'OR must go through t()');
});
