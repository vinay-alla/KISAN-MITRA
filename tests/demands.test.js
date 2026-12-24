import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';

const { farmerDemandHtml, buyerDemandHtml, renderDemands } = await import('../js/pages/demands.js');
const { ROUTES } = await import('../js/pages.js');
await import('./helpers/pages.js');
const { canAccess } = await import('../js/logic.js');
const D = await import('../js/data.js');
const { DICT } = await import('./helpers/dict.js');
const { store } = await import('../js/store.js');

const evil = '<img src=x onerror=alert(1)>';
const demand = (extra = {}) => ({
  id: 'DEM-1', crop: 'Wheat', quantity: 40, grade: 'Grade A', price: 2600, neededBy: '2026-12-31T00:00:00', note: evil, buyer: evil,
  buyerReputation: null, responses: 2, myLots: [{ id: 'LOT-9', quantity: 40, unit: 'qtl', grade: 'Grade A' }], respondedLots: [], ...extra,
});

test('the demand board is a route every role can reach, listed in each navigation menu', () => {
  assert.equal(typeof ROUTES['/demands'], 'function');
  for (const role of ['farmer', 'buyer', 'fpo_operator']) assert.ok(canAccess(role, '/demands'), role);
  for (const nav of [D.FARMER_MORE_NAV, D.BUYER_MORE_NAV, D.FPO_OPERATOR_MORE_NAV]) assert.ok(nav.some((n) => n.path === '#/demands'));
});

test('a farmer sees the demand and the button to supply it, with server text escaped', () => {
  const html = farmerDemandHtml(demand());
  assert.ok(!html.includes(evil), 'buyer name and note must be escaped');
  assert.match(html, /data-supply="DEM-1"/);
  assert.match(html, /2026-12-31/);
});

test('a farmer who already offered every matching lot is told so, and one with no lot is sent to list one', () => {
  assert.match(farmerDemandHtml(demand({ respondedLots: ['LOT-9'] })), /You offered a lot/);
  assert.doesNotMatch(farmerDemandHtml(demand({ respondedLots: ['LOT-9'] })), /data-supply/);
  const none = farmerDemandHtml(demand({ myLots: [] }));
  assert.match(none, /href="#\/lots"/);
  assert.doesNotMatch(none, /data-supply/);
});

test('a buyer sees how many farmers can supply and can close the demand', () => {
  const html = buyerDemandHtml(demand());
  assert.match(html, /data-close-demand="DEM-1"/);
  assert.match(html, /2 farmers can supply/);
  assert.ok(!html.includes(evil));
  assert.doesNotMatch(buyerDemandHtml(demand({ responses: 0 })), /Open Browse Lots/);
});

test('malformed server values never put "undefined" or "NaN" on screen', () => {
  for (const html of [farmerDemandHtml({ id: 'D', crop: 'Wheat' }), buyerDemandHtml({ id: 'D', crop: 'Wheat' })]) assert.doesNotMatch(html, /undefined|NaN/);
});

test('the page renders for each role without a backend', () => {
  for (const role of ['farmer', 'buyer', 'fpo_operator']) {
    store.resetAll();
    store.login({ id: 1, role, name: 'T', fullName: 'T', phone: '9000000001', location: 'X' });
    const page = renderDemands();
    assert.match(page.html, /Demand Board/);
    assert.equal(/id="new-demand"/.test(page.html), role === 'buyer', role);
  }
});

test('every demand-board sentence is translated with the same placeholders', () => {
  const src = [
    'Demand Board', 'Post a demand', 'I can supply this', 'You offered a lot for this demand', 'List {crop} to respond', 'Will pay up to',
    'up to {price} per quintal', '{n} farmers can supply', 'Open Browse Lots to bid', 'You have no open demands', 'No open demands right now',
    'The demand board needs a connection to the Kisan Mitra server.', 'Offer a lot for this demand', 'Highest price per quintal (₹)',
    'Demand posted. Farmers growing it have been told.', 'The buyer has been told about your lot.',
  ];
  const holes = (text) => (text.match(/\{\w+\}/g) || []).sort().join();
  for (const key of src) {
    assert.ok(DICT[key], `missing translation: ${key}`);
    for (const lang of ['hi', 'mr']) assert.equal(holes(DICT[key][lang]), holes(key), `${lang}: ${key}`);
  }
});
