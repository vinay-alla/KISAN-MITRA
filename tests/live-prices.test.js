import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';

const { fetchLiveTrend, fetchLiveMandiPrices } = await import('../js/pages/shared.js');
const { mandiRowHtml } = await import('../js/pages/market.js');
const { DICT } = await import('./helpers/dict.js');

const realFetch = globalThis.fetch;
const iso = (daysAgo) => new Date(Date.now() - daysAgo * 86400000).toISOString().slice(0, 10);
function serve(body, { ok = true, status = 200 } = {}) {
  const urls = [];
  globalThis.fetch = async (url) => { urls.push(String(url)); return { ok, status, json: async () => body }; };
  return urls;
}
test.afterEach(() => { globalThis.fetch = realFetch; });

test('a live trend becomes chart values and weekday labels, with today labelled', async () => {
  const urls = serve({ state: 'Maharashtra', days: [{ date: iso(2), price: 1400, markets: 5 }, { date: iso(1), price: 1500, markets: 6 }, { date: iso(0), price: 1650, markets: 9 }] });
  const trend = await fetchLiveTrend('Onion', 'Maharashtra');
  assert.deepEqual(trend.prices, [1400, 1500, 1650]);
  assert.equal(trend.labels.at(-1), 'Today');
  assert.match(trend.labels[0], /^(Sun|Mon|Tue|Wed|Thu|Fri|Sat)$/);
  assert.equal(trend.through, iso(0));
  assert.equal(urls[0], './api/mandi/trend?commodity=Onion&state=Maharashtra');
});

test('fewer than 3 usable days never replaces the sample chart', async () => {
  serve({ days: [{ date: iso(1), price: 1500 }, { date: iso(0), price: 1600 }] });
  await assert.rejects(fetchLiveTrend('Onion', 'Maharashtra'), /Not enough/);
  serve({ days: [{ date: iso(2), price: 0 }, { date: 'nonsense', price: 5 }, { date: iso(1), price: 'x' }, null, { date: iso(0), price: 1600 }] });
  await assert.rejects(fetchLiveTrend('Onion', ''), /Not enough/);
  serve({});
  await assert.rejects(fetchLiveTrend('Onion', ''), /Not enough/);
});

test('an unavailable service (no key, outage) is an error the page falls back from', async () => {
  serve({ error: { code: 'mandi_disabled' } }, { ok: false, status: 503 });
  await assert.rejects(fetchLiveTrend('Wheat', ''), /unavailable/);
});

test('crop names are encoded in the request', async () => {
  const urls = serve({ days: [] });
  await fetchLiveTrend('Soy & bean', 'Madhya Pradesh').catch(() => {});
  assert.equal(urls[0], './api/mandi/trend?commodity=Soy%20%26%20bean&state=Madhya%20Pradesh');
});

test('live price cards do not claim a trend that one day of data cannot show', async () => {
  serve({ records: [{ market: 'Lasalgaon', district: 'Nashik', modal_price: '1650', arrival_date: '02/12/2026' }, { market: 'Bad', modal_price: '0' }] });
  const [row, ...rest] = await fetchLiveMandiPrices('Onion', 'Maharashtra');
  assert.equal(rest.length, 0, 'zero prices are dropped');
  assert.equal(row.trend, null);
  const html = mandiRowHtml(row, 0);
  assert.doesNotMatch(html, /Stable|Rising|Falling/);
  assert.match(html, /Lasalgaon/);
  assert.match(html, /1,650/);
  assert.match(mandiRowHtml({ name: 'Sample', price: 1500, arrivals: '1 qtl', distance: '1 km', trend: 'rising' }, 1), /text-primary/, 'sample rows keep their badge');
});

test('the live-chart caption is translated with its placeholders', () => {
  const key = 'Live prices: median reported each day across {state} mandis, up to {date}. Source: Agmarknet via data.gov.in.';
  for (const lang of ['hi', 'mr']) {
    assert.ok(DICT[key][lang].includes('{state}') && DICT[key][lang].includes('{date}'), lang);
  }
});
