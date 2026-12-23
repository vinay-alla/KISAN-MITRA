import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';
import './helpers/dict.js';

const { csvFor, earningsHtml, fpoHtml, marketCard, renderEarnings, savingsCard, toCsv } = await import('../js/pages/earnings.js');
const { aboveBelowChart, barChart, columnChart, shortRupees } = await import('../js/charts.js');
const { store } = await import('../js/store.js');
const D = await import('../js/data.js');
const { canAccess } = await import('../js/logic.js');

const sale = (extra = {}) => ({ id: 'ORD-1', crop: 'Onion', quantity: 10, rate: 1650, amount: 16500, party: 'Ledger Foods', stage: 4, paid: true,
  agreedOn: '2026-05-10', paidOn: '2026-05-12', provisional: false, mandiAverage: 1600, markets: 2, ...extra });
const totals = (extra = {}) => ({ amount: 16500, quantity: 10, sales: 1, averageRate: 1650, ...extra });
const farmer = (extra = {}) => ({
  role: 'farmer', totals: totals(), byCrop: [{ crop: 'Onion', ...totals() }], byMonth: [{ month: '2026-05', ...totals() }],
  market: { of: 2, compared: 1, quantity: 10, received: 1650, mandiAverage: 1600, difference: 500, diffPct: 3.1, byCrop: [{ crop: 'Onion', received: 1650, mandiAverage: 1600, diffPct: 3.1 }] },
  savings: { total: 0, count: 0, items: [] }, pending: { ...totals({ amount: 0, sales: 0 }), items: [] }, sales: [sale()], share: { fpo: null, shared: false }, ...extra,
});

test('charts: one bar per item, a title on each, and the values stay inside the drawing', () => {
  const items = [{ label: 'May', value: 15000, title: 'May: 15,000' }, { label: 'Jun', value: 47000, title: 'Jun: 47,000' }, { label: 'Jul', value: 0, title: 'Jul: 0' }];
  for (const chart of [columnChart, barChart]) {
    const svg = chart(items, { label: 'Months' });
    assert.equal((svg.match(/<path /g) || []).length, 3);
    assert.equal((svg.match(/<title>/g) || []).length, 3);
    assert.match(svg, /role="img" aria-label="Months"/);
    assert.doesNotMatch(svg, /NaN|Infinity|undefined/);
    assert.equal(chart([], { label: 'x' }), '');
  }
  assert.equal([shortRupees(950), shortRupees(12500), shortRupees(340000), shortRupees(-12000000)].join(' '), '₹950 ₹12.5K ₹3.4L −₹1.2Cr');
});

test('above and below the market are drawn on opposite sides, in different colours, with signs', () => {
  const svg = aboveBelowChart([{ label: 'Onion', value: 5, title: 'a' }, { label: 'Wheat', value: -10, title: 'b' }], { label: 'x' });
  assert.match(svg, /fill="#257de0"/);
  assert.match(svg, /fill="#d63b30"/);
  assert.match(svg, />\+5%</);
  assert.match(svg, />−10%</);
  assert.doesNotMatch(aboveBelowChart([{ label: 'Onion', value: 0, title: 'a' }], { label: 'x' }), /NaN/);
});

test('the market verdict says yes, no or not enough data, and how many sales it rests on', () => {
  const m = farmer().market;
  assert.match(marketCard(m), /Yes: 3\.1% above/);
  assert.match(marketCard(m), /Compared 1 of 2 sales/);
  assert.match(marketCard({ ...m, diffPct: -2, difference: -300 }), /No: 2% below/);
  assert.match(marketCard({ of: 3, compared: 0, byCrop: [] }), /Not enough data/);
});

test('savings are always labelled an estimate', () => {
  assert.match(savingsCard({ total: 0, count: 0, items: [] }), /An estimate, not money measured/);
  const some = savingsCard({ total: -200, count: 1, items: [{ crop: 'Onion', choice: 'Lasalgaon Mandi', baseline: 'Nashik APMC', quantity: 10, amount: -200 }] });
  assert.match(some, /An estimate/);
  assert.match(some, /−₹200/);
  assert.match(some, /instead of Nashik APMC/);
});

test('CSV: quoting, and text that looks like a formula is disarmed while numbers stay numbers', () => {
  assert.equal(toCsv(['a', 'b'], [['x, "y"', -5], ['=HYPERLINK("http://evil")', null], ['+91', '@cmd']]),
    'a,b\r\n"x, ""y""",-5\r\n"\'=HYPERLINK(""http://evil"")",\r\n\'+91,\'@cmd\r\n');
  const csv = csvFor(farmer({ sales: [sale(), sale({ id: 'ORD-2', paid: false, paidOn: null, mandiAverage: null, markets: 0 })] }));
  const lines = csv.trim().split('\r\n');
  assert.equal(lines.length, 3);
  assert.match(lines[0], /^Order,Agreed on,Paid on,Status,Crop/);
  assert.equal(lines[1], 'ORD-1,2026-05-10,2026-05-12,Paid,Onion,10,1650,16500,Ledger Foods,1600,2');
  assert.equal(lines[2], 'ORD-2,2026-05-10,,Pending,Onion,10,1650,16500,Ledger Foods,,');
  assert.doesNotMatch(csvFor({ role: 'buyer', sales: [sale()] }), /Mandi average/);
});

test('buyer and FPO views, and an unverified operator sees no numbers', () => {
  const buyer = earningsHtml({ role: 'buyer', totals: totals(), byCrop: [{ crop: 'Onion', ...totals() }], bySupplier: [{ supplier: 'Ramesh', ...totals() }],
    byMonth: [], pending: { ...totals({ amount: 0, sales: 0 }), items: [] }, sales: [sale()] });
  assert.match(buyer, /Spend by supplier/);
  assert.match(buyer, /Ramesh/);
  assert.match(buyer, /export-csv/);
  const hidden = fpoHtml({ role: 'fpo_operator', fpo: 'River FPO', verified: false });
  assert.match(hidden, /after an administrator has verified/);
  assert.doesNotMatch(hidden, /₹/);
  const shown = earningsHtml({ role: 'fpo_operator', fpo: 'River FPO', verified: true, totals: totals(), byCrop: [], expectedPremium: 1600,
    members: [{ name: 'Asha', ...totals(), pooledQty: 40, expectedPremium: 1600 }], pools: [{ id: 'P1', crop: 'Tomato', buyer: 'Agro', memberQty: 40, pooledQty: 110, uplift: 40, expectedPremium: 1600 }] });
  assert.match(shown, /Asha/);
  assert.match(shown, /It is earned only if the pooled sale goes through/);
});

test('names from other users are escaped everywhere, charts included', () => {
  const nasty = '<img src=x onerror=alert(1)>';
  const html = earningsHtml({ role: 'buyer', totals: totals(), byCrop: [], bySupplier: [{ supplier: nasty, ...totals() }], byMonth: [],
    pending: { ...totals(), items: [sale({ party: nasty, paid: false, stage: 1 })] }, sales: [sale()] });
  assert.ok(!html.includes('<img src=x'));
});

test('every role has the page, in its own words and language', () => {
  for (const nav of [D.FARMER_MORE_NAV, D.BUYER_MORE_NAV, D.FPO_OPERATOR_MORE_NAV]) assert.ok(nav.some((n) => n.path === '#/earnings'));
  for (const role of ['farmer', 'buyer', 'fpo_operator']) assert.equal(canAccess(role, '/earnings'), true);
  assert.match(renderEarnings().html, /id="earnings"/);
  store.set({ language: 'मराठी' });
  const html = earningsHtml(farmer());
  store.set({ language: 'English' });
  assert.match(html, /मला बाजारापेक्षा चांगला भाव मिळाला का/);
  assert.match(html, /बाकी पेमेंट/);
});
