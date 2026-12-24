import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { USERS } from './helpers/env.js';

// All prices here are made up for testing the logic.
const D = await import('../js/data.js');
const { store } = await import('../js/store.js');
const { forecastVerdict, sellOrHoldAnalysis } = await import('../js/logic.js');
const { setForecasts, forecastFor } = await import('../js/forecast.js');
const { DICT } = await import('./helpers/dict.js');
const { tf } = await import('../js/i18n.js');
const { ROUTES, renderDynamic } = await import('../js/pages.js');
await import('./helpers/pages.js');

const TODAY = '2026-03-10';
const day = (offset) => new Date(Date.parse(`${TODAY}T00:00:00Z`) + offset * 86400000).toISOString().slice(0, 10);

// prices: forecast for days 1..n after today; `spread` is the half-width of the band
function series(crop, prices, { method = 'model', spread = 20, mandi = 'Lasalgaon Mandi', lastDate = TODAY, backtest = { mape: 8.2, naiveMape: 10.4 } } = {}) {
  return { crop, mandi, method, lastDate, lastPrice: 1000, backtest, points: prices.map((p, i) => ({ date: day(i + 1), price: p, low: p - spread, high: p + spread })) };
}
const ramp = (to, n = 14) => Array.from({ length: n }, (_, i) => Math.round(1000 + ((to - 1000) * (i + 1)) / n));
const wheat = D.COMMODITIES.find((c) => c.name === 'Wheat');
const tomato = D.COMMODITIES.find((c) => c.name === 'Tomato');

test.afterEach(() => { setForecasts(null); store.set({ language: 'English' }); });

test('a crop that keeps well: hold when the expected rise clears storage losses', () => {
  const v = forecastVerdict('Wheat', series('Wheat', ramp(1100)), TODAY);
  assert.equal(v.verdict, 'HOLD');
  assert.equal(v.source, 'forecast');
  assert.equal(v.confidence, null, 'no invented confidence percentage');
  assert.equal(v.best.days, 14);
});

test('a perishable crop: spoilage can cancel a modest rise', () => {
  // +10% over 14 days, but 1.5% a day is lost at the farm: waiting is not worth it
  assert.equal(forecastVerdict('Tomato', series('Tomato', ramp(1100)), TODAY).verdict, 'SELL NOW');
  // a sharp early jump is worth a short wait
  assert.equal(forecastVerdict('Tomato', series('Tomato', [1200, 1190, 1180]), TODAY).verdict, 'SELL SOON');
});

test('falling prices mean sell now', () => {
  assert.equal(forecastVerdict('Wheat', series('Wheat', ramp(900)), TODAY).verdict, 'SELL NOW');
});

test('the sentence describes a sensible day, and says "tomorrow" rather than "1 days"', () => {
  const first = (v) => v.reasons[0];
  const selling = forecastVerdict('Wheat', series('Wheat', ramp(900)), TODAY);
  assert.equal(first(selling).params.days, 7, 'when selling now, describe about a week ahead');
  const jump = forecastVerdict('Wheat', series('Wheat', [1300, 1000, 1000]), TODAY);
  assert.match(first(jump).key, /tomorrow/);
  const short = forecastVerdict('Wheat', series('Wheat', [900, 890]), TODAY);
  assert.equal(first(short).params.days, 2);
});

test('uncertainty is stated when the low end of the band loses money', () => {
  const sure = forecastVerdict('Wheat', series('Wheat', ramp(1100), { spread: 10 }), TODAY);
  const unsure = forecastVerdict('Wheat', series('Wheat', ramp(1100), { spread: 200 }), TODAY);
  const says = (v) => v.reasons.some((r) => r.key.startsWith('The low end'));
  assert.equal(says(sure), false);
  assert.equal(says(unsure), true);
});

test('forecast days that are already past are ignored', () => {
  const s = series('Wheat', [1500, 900, 900, 900]);
  assert.equal(forecastVerdict('Wheat', s, day(1)).verdict, 'SELL NOW', 'the day-1 spike is today, not the future');
  assert.equal(forecastVerdict('Wheat', s, day(10)), null, 'nothing left to say');
});

test('the rules are used without a model forecast', () => {
  for (const f of [null, series('Wheat', ramp(1100), { method: 'naive' }), series('Wheat', [])]) {
    const a = sellOrHoldAnalysis(wheat, { quantity: 10 }, f, TODAY);
    assert.equal(a.source, 'rules');
    assert.ok(a.reasons.every((r) => typeof r === 'string' || (r.key && r.params)), 'sentences with numbers are keys, so they can be translated');
  }
});

test('forecastFor: prefers a model series, hides stale or unavailable data', () => {
  const doc = { available: true, stale: false, dataThrough: TODAY, source: 'unit test',
    series: [series('Onion', ramp(1100), { method: 'naive', mandi: 'Nashik APMC' }), series('Onion', ramp(1100), { mandi: 'Pune Market Yard' })] };
  setForecasts(doc);
  assert.equal(forecastFor('Onion').mandi, 'Pune Market Yard');
  assert.equal(forecastFor('Onion').dataThrough, TODAY);
  assert.equal(forecastFor('Wheat'), null);
  for (const bad of [{ ...doc, stale: true }, { ...doc, available: false }, {}, null]) {
    setForecasts(bad);
    assert.equal(forecastFor('Onion'), null);
  }
});

test('an out-of-date forecast is shown with a warning but never drives the advice', () => {
  setForecasts({ available: true, stale: true, dataThrough: '2026-01-01', source: 'unit test', series: [series('Tomato', ramp(1400))] });
  assert.equal(forecastFor('Tomato'), null);
  store.login(USERS.farmer);
  const html = renderDynamic('/market/tomato').html;
  assert.match(html, /Past forecast — out of date/);
  assert.match(html, /Rule of thumb/);
  assert.doesNotMatch(html, /Model forecast/);
});

test('every new forecast sentence is translated, with the same placeholders', () => {
  const used = new Set();
  for (const s of [series('Wheat', ramp(1100), { spread: 300 }), series('Wheat', ramp(900)), series('Wheat', [1300, 1000])]) {
    for (const r of sellOrHoldAnalysis(wheat, { quantity: 5 }, s, TODAY).reasons) used.add(r.key);
  }
  assert.ok(used.size >= 8, `only ${used.size} reason sentences were exercised`);
  const fromReasons = used.size;
  for (const f of readdirSync(new URL('../js/pages', import.meta.url)).map((name) => `pages/${name}`)) {
    for (const m of readFileSync(new URL(`../js/${f}`, import.meta.url), 'utf8').matchAll(/tf?\('((?:Forecast|Price forecast|Model forecast|Rule of thumb|Sample outlook|Sample 7-day|Shaded|No model beat|\{mandi\}|Prices from)[^']*)'/g)) used.add(m[1]);
  }
  assert.ok(used.size >= fromReasons + 8, `the scan of the page modules found only ${used.size - fromReasons} sentences`);
  const holes = (text) => (text.match(/\{\w+\}/g) || []).sort().join();
  for (const key of used) {
    assert.ok(DICT[key], `missing translation: ${key}`);
    for (const lang of ['hi', 'mr']) assert.equal(holes(DICT[key][lang]), holes(key), `${lang}: ${key}`);
  }
});

test('tf fills placeholders and leaves unknown ones visible', () => {
  assert.equal(tf('{a} and {b}', { a: 1 }), '1 and {b}');
});

test('market and lot screens show the forecast, in every language, with server text escaped', () => {
  const today = new Date().toISOString().slice(0, 10);
  const from = (n) => new Date(Date.now() + n * 86400000).toISOString().slice(0, 10);
  const evil = '<img src=x onerror=alert(1)>';
  const live = (crop, method) => ({ crop, mandi: evil, method, lastDate: today, lastPrice: 1500, backtest: { mape: 7, naiveMape: 9 },
    points: Array.from({ length: 14 }, (_, i) => ({ date: from(i + 1), price: 1500 + i * 20, low: 1400, high: 1900 })) });
  setForecasts({ available: true, stale: false, dataThrough: today, source: evil, series: [live('Tomato', 'model'), live('Wheat', 'naive')] });
  store.login(USERS.farmer);
  for (const language of ['English', 'हिंदी', 'मराठी']) {
    store.set({ language });
    for (const html of [ROUTES['/market']().html, renderDynamic('/market/wheat').html, renderDynamic('/lots/LOT-1042').html]) {
      assert.ok(!html.includes(evil), 'unescaped server text');
      assert.doesNotMatch(html, /undefined|NaN|\[object|\{(mandi|price|days|change|last|low|high|date|mape|naive|loss|net|qty|margin)\}/);
    }
  }
  store.set({ language: 'English' });
  assert.match(renderDynamic('/market/tomato').html, /Model forecast/);
  assert.match(renderDynamic('/market/wheat').html, /No model beat the simple estimate/);
  assert.match(renderDynamic('/market/wheat').html, /Rule of thumb/);
});

test('without forecasts the market page says its outlook is a sample, and shows no confidence percentage', () => {
  store.login(USERS.farmer);
  const html = renderDynamic('/market/tomato').html;
  assert.match(html, /Sample outlook \(not from a model\)/);
  assert.doesNotMatch(html, /% confidence|AI model predicts|AI Price Forecast/);
  assert.ok(readdirSync(new URL('../js', import.meta.url)).includes('forecast.js'));
  assert.match(readFileSync(new URL('../sw.js', import.meta.url), 'utf8'), /\.\/js\/forecast\.js/);
  assert.equal(sellOrHoldAnalysis(tomato, null).source, 'rules');
});
