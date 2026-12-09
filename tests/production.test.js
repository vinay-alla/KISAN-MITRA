// A server with demo mode off shows no sample data (js/production.js). Offline (GitHub Pages) and demo servers keep it.
import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';

const { api } = await import('../js/api.js');
const D = await import('../js/data.js');
const { applyProductionMode, productionMode } = await import('../js/production.js');

const health = (body) => { globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => body }); return api.detect(); };
const counts = () => [D.AVAILABLE_LOTS, D.BUYERS, D.POOLS, D.SHARED_TRIPS, D.TRANSPORT_PROVIDERS, D.STORAGE_FACILITIES, D.ALERTS].map((a) => a.length);

test('with no server (the GitHub Pages demo) nothing is removed', async () => {
  globalThis.fetch = async () => { throw new TypeError('network'); };
  await api.detect();
  assert.equal(productionMode(), false);
  assert.equal(applyProductionMode(), false);
  assert.ok(counts().every((n) => n > 0), 'sample data is still there');
});

test('a demo-mode server keeps the sample data', async () => {
  await health({ status: 'ok', demoMode: true });
  assert.equal(productionMode(), false);
  assert.equal(applyProductionMode(), false);
  assert.ok(D.COMMODITIES[0].mandis.length > 0);
});

test('a server with demo mode off empties every sample list and keeps crop names and units', async () => {
  const names = D.COMMODITIES.map((c) => [c.id, c.name, c.unit]);
  await health({ status: 'ok', demoMode: false });
  assert.equal(productionMode(), true);
  assert.equal(applyProductionMode(), true);
  assert.deepEqual(counts(), [0, 0, 0, 0, 0, 0, 0]);
  assert.deepEqual(D.COMMODITIES.map((c) => [c.id, c.name, c.unit]), names);
  for (const c of D.COMMODITIES) assert.deepEqual([c.mandis, c.trend, c.forecast], [[], [], null], c.name);
  assert.deepEqual([D.FPO_MEMBER_LOTS.length, D.WEATHER_FALLBACK.daily.length, D.WEATHER_FALLBACK.alerts.length], [0, 0, 0]);
  assert.equal(D.FPO_INFO.members, 0);
  for (const user of [D.DEFAULT_FARMER, D.DEFAULT_BUYER, D.DEFAULT_FPO_OPERATOR]) {
    assert.equal(user.phone, '');
    assert.equal(user.weather, null);
  }
  assert.equal(D.DEFAULT_FARMER.fpo, '', 'no stand-in FPO');
});

test('applying it twice changes nothing more', async () => {
  assert.equal(applyProductionMode(), false);
});
