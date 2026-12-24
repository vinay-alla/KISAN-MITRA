import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import './helpers/env.js';
import './helpers/dict.js';

const { alertHtml, historyHtml, statusNotesHtml } = await import('../js/pages/alerts.js');
const { keyBytes, pushSupported, disablePush } = await import('../js/push.js');
const { canAccess } = await import('../js/logic.js');
const { FARMER_MORE_NAV } = await import('../js/data.js');
const { store } = await import('../js/store.js');

const base = { id: 3, crop: 'Onion', mandi: 'Lasalgaon', targetPrice: 2000, watchRise: true, status: 'active', latest: null };

test('an alert says what it watches, and server text is escaped', () => {
  const html = alertHtml({ ...base, mandi: '<img src=x>', latest: { mandi: 'Pune', price: 1800, date: '2026-12-04' } });
  assert.doesNotMatch(html, /<img src=x>/);
  assert.match(html, /at or above ₹2,000 per quintal/);
  assert.match(html, /forecast rise above 8%/);
  assert.match(html, /Latest: ₹1,800 at Pune \(2026-12-04\)/);
  assert.match(html, /data-status="paused"/);
  const radius = alertHtml({ ...base, mandi: null, radiusKm: 40, near: 'Nashik', status: 'paused', targetPrice: null });
  assert.match(radius, /any market within 40 km of Nashik/);
  assert.match(radius, /data-status="active"/);
  assert.doesNotMatch(radius, /at or above/);
});

test('history never words a forecast as a price that was reached', () => {
  const h = { crop: 'Onion', price: 2100, mandi: 'Pune', date: '2026-12-09', at: '2026-12-04T10:00:00+00:00', risePct: 12.5 };
  assert.match(historyHtml({ ...h, kind: 'price_reached' }), /Onion reached ₹2,100 at Pune/);
  assert.match(historyHtml({ ...h, kind: 'forecast_target' }), /Forecast: Onion may reach ₹2,100/);
  assert.match(historyHtml({ ...h, kind: 'forecast_rise' }), /Forecast: Onion up 12\.5% to about ₹2,100/);
});

test('the page says when alerts cannot fire', () => {
  assert.equal(statusNotesHtml({ prices: { liveFeed: true }, forecast: { current: true } }), '');
  const html = statusNotesHtml({ prices: { liveFeed: false }, forecast: { current: false } });
  assert.match(html, /no live price feed/);
  assert.match(html, /out of date/);
});

test('alerts are offered to farmers and translated', () => {
  assert.ok(FARMER_MORE_NAV.some((n) => n.path === '#/alerts'));
  assert.equal(canAccess('buyer', '/alerts'), false);
  assert.equal(canAccess('farmer', '/alerts'), true);
  store.set({ language: 'हिंदी' });
  try { assert.match(historyHtml({ kind: 'price_reached', crop: 'Onion', price: 1, mandi: 'x', date: '', at: '' }), /पहुँचा/); } finally { store.set({ language: 'English' }); }
});

test('push helpers: key conversion, and nothing happens where push does not exist', async () => {
  assert.deepEqual([...keyBytes('AQID_-8')], [1, 2, 3, 255, 239]);
  assert.equal(pushSupported(), false);
  await disablePush();
});

// The service worker, run on its own with a stand-in for the browser's worker globals.
function worker({ windows = [] } = {}) {
  const handlers = {}, shown = [], opened = [];
  const self = {
    addEventListener: (type, fn) => { handlers[type] = fn; },
    registration: { scope: 'https://example.test/app/', showNotification: async (title, options) => shown.push({ title, ...options }) },
    clients: { matchAll: async () => windows, openWindow: async (url) => opened.push(url), claim() {} },
    skipWaiting() {}, location: { origin: 'https://example.test' },
  };
  vm.runInNewContext(readFileSync(new URL('../sw.js', import.meta.url), 'utf8'), { self, URL, caches: {}, fetch() {} });
  const fire = async (type, event) => { let done; handlers[type]({ ...event, waitUntil: (p) => { done = p; } }); await done; };
  return { fire, shown, opened };
}

test('a push message becomes a notification even if it is empty', async () => {
  const sw = worker();
  await sw.fire('push', { data: { json: () => ({ title: 'Onion reached your price', body: '₹2,100', url: './#/alerts', tag: 't1' }) } });
  await sw.fire('push', { data: null });
  assert.equal(sw.shown[0].title, 'Onion reached your price');
  assert.equal(sw.shown[0].data.url, './#/alerts');
  assert.equal(sw.shown[1].title, 'Kisan Mitra');
});

test('tapping a notification opens this app only', async () => {
  const click = (url) => ({ notification: { data: { url }, close() {} } });
  const sw = worker();
  await sw.fire('notificationclick', click('./#/alerts'));
  await sw.fire('notificationclick', click('https://evil.example/phish'));
  assert.deepEqual(sw.opened, ['https://example.test/app/#/alerts', 'https://example.test/app/']);
  const visited = [];
  const open = worker({ windows: [{ url: 'https://example.test/app/#/', focus: async () => {}, navigate: async (u) => visited.push(u) }] });
  await open.fire('notificationclick', click('./#/alerts'));
  assert.deepEqual([visited, open.opened], [['https://example.test/app/#/alerts'], []]);
});
