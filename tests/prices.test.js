import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';

const D = await import('../js/data.js');
const { currentMsp, mspGap, priceCheck } = await import('../js/logic.js');
const { priceCheckHtml, farmerReportsHtml, mspLineHtml } = await import('../js/pages/shared.js');
const { store } = await import('../js/store.js');
const { DICT } = await import('./helpers/dict.js');
const { loadReports, reportsFor, clearReports } = await import('../js/reports.js');
const { api } = await import('../js/api.js');

const reliable = (median, reporters = 4) => ({ days: 3, overall: { reports: reporters + 1, reporters, median, reliable: reporters >= 3 }, mandis: [] });

test('MSP table: official-looking entries only, and none for tomato or onion', () => {
  assert.deepEqual(Object.keys(D.MSP).sort(), ['Cotton', 'Soybean', 'Wheat']);
  for (const [crop, list] of Object.entries(D.MSP)) {
    assert.ok(D.COMMODITIES.some((c) => c.name === crop));
    for (const m of list) {
      assert.match(m.from, /^\d{4}-(04|10)-01$/, 'marketing seasons start on 1 April (rabi) or 1 October (kharif)');
      assert.ok(Number.isInteger(m.price) && m.price > 1000 && m.price < 20000);
      assert.match(m.url, /^https:\/\/www\.pib\.gov\.in\//);
      assert.ok(m.season.length > 5);
    }
    assert.deepEqual(list.map((m) => m.from), [...list.map((m) => m.from)].sort(), 'oldest first');
  }
});

test('currentMsp picks the season in force on a date', () => {
  assert.equal(currentMsp('Wheat', '2026-12-01').price, 2585);
  assert.equal(currentMsp('Wheat', '2027-04-01').price, 2610);
  assert.equal(currentMsp('Wheat', '2026-03-31'), null, 'before the first listed season');
  assert.equal(currentMsp('Soybean', '2026-12-01').price, 5708);
  assert.equal(currentMsp('Tomato', '2026-12-01'), null);
  assert.equal(currentMsp('Onion'), null);
  assert.equal(currentMsp('Nonsense'), null);
});

test('mspGap says how far above or below a price is', () => {
  const msp = { price: 2585 };
  assert.deepEqual(mspGap(2500, msp), { diff: -85, pct: (-85 / 2585) * 100, below: true });
  assert.equal(mspGap(2700, msp).below, false);
  for (const bad of [[0, msp], [NaN, msp], [2500, null], ['abc', msp]]) assert.equal(mspGap(...bad), null);
});

test('priceCheck compares only against enough reports, and is honest otherwise', () => {
  assert.equal(priceCheck({ price: 1500, reports: reliable(1700) }).verdict, 'below');
  assert.equal(priceCheck({ price: 1700, reports: reliable(1700) }).verdict, 'inline');
  assert.equal(priceCheck({ price: 1730, reports: reliable(1700) }).verdict, 'inline', 'within the 5% band');
  assert.equal(priceCheck({ price: 1900, reports: reliable(1700) }).verdict, 'above');
  assert.ok(Math.abs(priceCheck({ price: 1500, reports: reliable(1700) }).gapPct + 11.76) < 0.01);
  for (const reports of [null, undefined, {}, reliable(1700, 2), { overall: { reliable: true, median: 0, reporters: 5 } }]) {
    assert.equal(priceCheck({ price: 1500, reports }).verdict, 'unknown');
  }
  assert.equal(priceCheck({ price: 0, reports: reliable(1700) }).verdict, 'unknown');
});

test('the price panel shows MSP, the comparison and where the data comes from', () => {
  const html = priceCheckHtml({ crop: 'Soybean', price: 5000, reports: reliable(5600) });
  assert.match(html, /below the typical price farmers reported/);
  assert.match(html, /Median of 5 reports from 4 farmers/);
  assert.match(html, /₹708 below MSP/);
  assert.match(html, /pib\.gov\.in/);
  assert.match(priceCheckHtml({ crop: 'Onion', price: 1500, reports: null }), /No government support price/);
  assert.doesNotMatch(priceCheckHtml({ crop: 'Onion', price: 1500, reports: null }), /below MSP|above MSP/);
});

test('the farmer-reported list escapes server text and shows the report button only when allowed', () => {
  const evil = '<img src=x onerror=alert(1)>';
  const reports = { overall: {}, mandis: [{ mandi: evil, reports: 3, median: 1600, low: 1500, high: 1700 }] };
  const html = farmerReportsHtml('Onion', reports, true);
  assert.ok(!html.includes(evil));
  assert.match(html, /data-report-price/);
  assert.doesNotMatch(farmerReportsHtml('Onion', reports, false), /data-report-price/);
  assert.match(farmerReportsHtml('Onion', null, false), /appear when you are connected/);
  assert.doesNotMatch(mspLineHtml('Wheat', 2700), /undefined|NaN/);
});

test('every new price-discovery sentence is translated with the same placeholders', () => {
  const keys = [
    'Support price (MSP)', '{amount} below MSP', '{amount} above MSP', 'Is this price fair?', 'Prices farmers reported', 'Report my price',
    '{pct}% below the typical price farmers reported (₹{ref} per quintal). Other bids may pay more.', 'Close to the typical price farmers reported (₹{ref} per quintal).',
    '{pct}% above the typical price farmers reported (₹{ref} per quintal).', 'Median of {n} reports from {r} farmers in the last {d} days.', '{n} reports · {lo}–{hi}',
    'No prices reported yet. Be the first: tell other farmers what you got.', 'Not enough farmer-reported prices yet to compare. Reports from 3 farmers are needed.',
    'Reported by farmers on Kisan Mitra, last 3 days. Not official data.', 'Report the price you got', 'Thank you — your price was added.',
    'New — no ratings yet', 'paid on time {pct}%', '{n} ratings', 'Rate this buyer', 'Rate this farmer', '{n} changes waiting to sync',
  ];
  const holes = (text) => (text.match(/\{\w+\}/g) || []).sort().join();
  for (const key of keys) {
    assert.ok(DICT[key], `missing translation: ${key}`);
    for (const lang of ['hi', 'mr']) assert.equal(holes(DICT[key][lang]), holes(key), `${lang}: ${key}`);
  }
});

test('reports are fetched once, cached briefly, and only with a backend', async () => {
  const realFetch = globalThis.fetch;
  let hits = 0;
  globalThis.fetch = async (url) => {
    const path = String(url);
    if (path.endsWith('api/health')) return { ok: true, status: 200, json: async () => ({ status: 'ok' }) };
    hits += 1;
    return { ok: true, status: 200, json: async () => ({ crop: 'Onion', days: 3, overall: { reports: 4, reporters: 4, median: 1650, reliable: true }, mandis: [] }) };
  };
  try {
    clearReports();
    store.resetAll();
    assert.equal(await loadReports('Onion'), null, 'signed out: nothing is requested');
    store.login({ id: 1, role: 'farmer', name: 'T', fullName: 'T', phone: '9000000001', location: 'X' });
    api.setToken('t');
    await api.detect();
    const first = await loadReports('Onion');
    await loadReports('Onion');
    assert.equal(hits, 1, 'the second call is served from the cache');
    assert.equal(first.overall.median, 1650);
    assert.equal(reportsFor('Onion').overall.reliable, true);
    await loadReports('Onion', { force: true });
    assert.equal(hits, 2);
  } finally {
    globalThis.fetch = realFetch;
    api.setToken(null);
    clearReports();
  }
});
