// Names, places, dates and notes in the demo data read in the chosen language.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import './helpers/env.js';

const { DICT } = await import('./helpers/dict.js');
const { names, dateText, sampleText } = await import('../js/i18n.js');
const { NAMES } = await import('./helpers/dict.js');
const { store } = await import('../js/store.js');
const D = await import('../js/data.js');

const CODES = ['hi', 'mr', 'bn', 'te', 'ta'];
const LANGUAGES = { hi: 'हिंदी', mr: 'मराठी', bn: 'বাংলা', te: 'తెలుగు', ta: 'தமிழ்' };
const inLanguage = (code, fn) => { store.set({ language: LANGUAGES[code] || 'English' }); try { return fn(); } finally { store.set({ language: 'English' }); } };
const complete = (key) => CODES.every((c) => DICT[key]?.[c]);

// Every name in the sample data, split at the separators the pages use.
function sampleNames() {
  const out = new Set();
  const add = (s) => { if (typeof s === 'string') s.split(/\s*(?:,|→|·)\s*/).forEach((part) => part && out.add(part.replace(/\s*\(.*\)$/, ''))); };
  for (const b of D.BUYERS) { add(b.name); add(b.addressText); }
  for (const c of D.COMMODITIES) for (const m of c.mandis) add(m.name);
  for (const l of [...D.LOTS, ...D.AVAILABLE_LOTS, ...D.FPO_MEMBER_LOTS]) { add(l.farmer); add(l.fpo); add(l.location); }
  for (const u of [D.DEFAULT_FARMER, D.DEFAULT_BUYER, D.DEFAULT_FPO_OPERATOR]) { add(u.fullName); add(u.name); add(u.company); add(u.location); add(u.fpo); }
  for (const o of D.ORDERS) add(o.buyer);
  for (const p of D.POOLS) add(p.buyer);
  for (const f of D.FARMER_SUPPLIERS) add(f.name);
  for (const f of D.STORAGE_FACILITIES) add(f.name);
  for (const v of D.TRANSPORT_PROVIDERS) add(v.name);
  for (const s of D.SHARED_TRIPS) add(s.route);
  add(D.FPO_INFO.name);
  return [...out];
}

test('every place, mandi, business and person in the demo data is spelled in all five languages', () => {
  const missing = sampleNames().filter((n) => !/^[A-Z]{1,3}\d+$/.test(n) && !/^\d/.test(n) && !NAMES[n]);
  assert.deepEqual(missing, []);
  for (const [name, spellings] of Object.entries(NAMES)) {
    assert.equal(spellings.length, 5, name);
    for (const s of spellings) assert.ok(s && s !== name && !/[A-Za-z]{4,}/.test(s), `${name}: "${s}" is empty, unchanged or still Latin`);
  }
});

test('names change only the known names, and nothing in English', () => {
  assert.equal(names('Ramesh Patil · Nashik Valley Farmers FPO'), 'Ramesh Patil · Nashik Valley Farmers FPO');
  inLanguage('hi', () => {
    assert.equal(names('Nashik, Maharashtra'), 'नासिक, महाराष्ट्र');
    assert.equal(names('Nashik APMC Mandi'), 'नासिक एपीएमसी मंडी', 'the longest name wins');
    assert.equal(names('Ramesh Patil'), 'रमेश पाटिल');
    assert.equal(names('Rameshwar Patil'), 'Rameshwar Patil', 'a different name that starts the same is untouched');
    assert.equal(names('Priya from Nashikwadi'), 'Priya from Nashikwadi');
    assert.equal(names(undefined), undefined);
  });
});

test('dates read in the chosen language with 0-9 digits, and unknown text is left alone', () => {
  assert.equal(dateText('24 May 2026'), '24 May 2026');
  inLanguage('hi', () => {
    assert.equal(dateText('24 May 2026'), '24 मई 2026');
    assert.equal(dateText('Mar 2024'), 'मार्च 2024');
    assert.equal(dateText('2026-05-24'), '24 मई 2026');
    assert.equal(dateText('May 24 2026'), '24 मई 2026', 'what Date.toDateString gives');
    assert.equal(dateText('Not set'), 'Not set');
    assert.equal(dateText(''), '');
  });
  for (const code of CODES) {
    inLanguage(code, () => {
      const text = dateText('24 May 2026');
      assert.notEqual(text, '24 May 2026', code);
      assert.match(text, /2026/, `${code} keeps 0-9 digits`);
      assert.doesNotMatch(text, /May/, code);
    });
  }
});

test('every free-text note, type, tag, vehicle and measure in the demo data has all five translations', () => {
  const need = new Set();
  const add = (s) => { if (typeof s === 'string' && s) need.add(s); };
  for (const x of Object.values(D.SOIL_BY_STATE)) { add(x.type); add(x.note); }
  add(D.DEFAULT_SOIL.type); add(D.DEFAULT_SOIL.note);
  for (const list of Object.values(D.CROP_PLAN)) for (const c of list) { add(c.note); (c.soils || []).forEach(add); }
  for (const [season, v] of Object.entries(D.CROP_SEASONS)) { add(season); add(v.months); add(v.next); }
  for (const m of Object.values(D.MSP)) add(m.season);
  add(D.WEATHER_FALLBACK.condition);
  for (const a of D.WEATHER_FALLBACK.alerts || []) { add(a.title); add(a.desc); }
  for (const a of D.WEATHER_FALLBACK.tips || []) { add(a.title); add(a.desc); }
  for (const f of D.STORAGE_FACILITIES) { add(f.type); add(f.tempRange); }
  for (const v of D.TRANSPORT_PROVIDERS) { add(v.vehicle); add(v.eta); }
  for (const s of D.SHARED_TRIPS) { add(s.when); add(s.vehicle); add(s.soloVehicle); }
  for (const b of D.BUYERS) { add(b.type); add(b.tag); add(b.capacityNote); add(b.transactionVolume); add(b.addressText && !b.addressText.includes(',') ? b.addressText : null); }
  for (const f of D.FARMER_SUPPLIERS) { add(f.type); if (/this season/.test(f.volume)) add(f.volume); }
  add(D.DEFAULT_FPO_OPERATOR.designation);
  const problems = [...need].filter((s) => /[A-Za-z]{3}/.test(s) && names(s) === s && !complete(s));
  assert.deepEqual(problems, []);
});

test('measures like "1,200 qtl/month" and "8 km away" read in the chosen language', () => {
  assert.equal(sampleText('1,200 qtl/month'), '1,200 qtl/month');
  inLanguage('hi', () => {
    assert.equal(sampleText('1,200 qtl/month'), '1,200 क्विंटल/माह');
    assert.equal(sampleText('8 km away'), '8 किमी दूर');
    assert.equal(sampleText('150 MT available'), '150 मीट्रिक टन उपलब्ध');
    assert.equal(sampleText('Exporter'), 'निर्यातक');
    assert.equal(sampleText('Sharma Trading Co. (Local Trader)'), 'शर्मा ट्रेडिंग कं. (स्थानीय व्यापारी)');
    assert.equal(sampleText('FPO · 186 members'), 'एफपीओ · 186 सदस्य'.replace('एफपीओ', 'FPO'));
  });
});

test('every mandi the server knows and every market with a forecast has a name in each language', () => {
  const places = fs.readFileSync(new URL('../server/places.py', import.meta.url), 'utf8').match(/PLACES = \{([\s\S]*?)\n\}/)[1];
  const known = [...places.matchAll(/'([^']+)': \(/g)].map((m) => m[1]);
  const forecasts = JSON.parse(fs.readFileSync(new URL('../server/forecasts.json', import.meta.url), 'utf8'));
  const markets = [...new Set(forecasts.series.map((f) => f.mandi))];
  assert.ok(known.length > 10 && markets.length > 3);
  for (const code of ['hi', 'mr', 'bn', 'te', 'ta']) {
    inLanguage(code, () => assert.deepEqual([...known, ...markets].filter((name) => /[A-Za-z]{2}/.test(names(name))), [], code));
  }
});
