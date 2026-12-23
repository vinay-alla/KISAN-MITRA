import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';
import './helpers/dict.js';

const { agreementHtml, contractRowHtml, detailHtml, priceText, renderContract, renderContracts, rulesText, termsFormHtml } = await import('../js/pages/contracts.js');
const { reputationChipHtml } = await import('../js/pages/shared.js');
const { store } = await import('../js/store.js');
const D = await import('../js/data.js');
const { canAccess } = await import('../js/logic.js');

const contract = (extra = {}) => ({
  id: 'CON-11111111', status: 'offered', crop: 'Onion', quantity: 50, grade: 'Grade A', priceType: 'fixed', price: 1800, mandi: null, pct: null,
  windowStart: '2027-01-20', windowEnd: '2027-01-30', note: '', version: 1, yourSide: 'farmer', yourTurn: true,
  farmer: { name: 'Ramesh', location: 'Sinnar', reputation: null }, buyer: { name: 'Forward Foods', location: 'Pune', reputation: null },
  expiresAt: '2026-12-11T00:00:00Z', freeCancelUntil: '2027-01-13', lateCancel: false, orderId: null, orderStage: null, claim: null,
  actions: ['accept', 'counter', 'decline'], history: [], ...extra,
});

test('a formula price reads as a mandi price plus or minus a percentage', () => {
  const formula = { priceType: 'formula', mandi: 'Lasalgaon', pct: -2 };
  assert.equal(priceText(formula), 'Lasalgaon mandi price on delivery day − 2%');
  assert.equal(priceText({ ...formula, pct: 3.5 }), 'Lasalgaon mandi price on delivery day + 3.5%');
  assert.equal(priceText({ ...formula, pct: 0 }), 'Lasalgaon mandi price on delivery day');
  assert.match(priceText(contract()), /1,800 per quintal/);
});

test('only the actions the server allows are offered', () => {
  const buttons = (c) => [...detailHtml(c).matchAll(/data-action="([a-z-]+)"/g)].map((m) => m[1]);
  assert.deepEqual(buttons(contract()), ['accept', 'counter', 'decline']);
  assert.deepEqual(buttons(contract({ actions: ['withdraw'], yourTurn: false })), ['withdraw']);
  assert.deepEqual(buttons(contract({ status: 'completed', actions: [], yourTurn: false, expiresAt: null })), []);
});

test('both sides always see the terms, the cancellation rule and what a default costs', () => {
  for (const c of [contract(), contract({ yourSide: 'buyer' })]) {
    const html = detailHtml(c);
    assert.match(html, /Grade A/);
    assert.match(html, /Either side may cancel free of cost up to and including 13 Jan 2027/);
    assert.match(html, /shown on that person’s profile/);
    assert.match(html, /does not hold money/);
    assert.match(html, /contracts\/CON-11111111\/agreement/);
  }
  assert.match(detailHtml(contract()), /Forward Foods/);
  assert.match(detailHtml(contract({ yourSide: 'buyer' })), /Ramesh/);
});

test('the printable agreement names both parties and says when it is not in force', () => {
  const draft = agreementHtml(contract());
  assert.match(draft, /Ramesh/);
  assert.match(draft, /Forward Foods/);
  assert.match(draft, /Not in force/);
  assert.match(draft, /not legal advice/);
  const binding = agreementHtml(contract({ status: 'accepted' }));
  assert.doesNotMatch(binding, /Not in force/);
  assert.equal(rulesText(contract()).length, 5);
});

test('names, notes and claim reasons are escaped', () => {
  const nasty = '<img src=x onerror=alert(1)>';
  const c = contract({
    status: 'active', note: nasty, buyer: { name: nasty, location: nasty }, claim: { by: 'them', reason: nasty, disputed: false, answerBy: '2027-02-07T00:00:00Z' },
    history: [{ action: 'claimed', by: 'buyer', at: '2027-01-31T00:00:00Z', detail: { reason: nasty } }], actions: ['dispute'],
  });
  const html = detailHtml(c) + contractRowHtml(c) + agreementHtml(c) + termsFormHtml({ ...c, mandi: nasty, priceType: 'formula' }, { title: 'Counter-offer', submit: 'Send new terms', intro: nasty });
  assert.ok(!html.includes('<img src=x'));
});

test('a default is visible on the profile chip, with or without star ratings', () => {
  assert.doesNotMatch(reputationChipHtml(null), /Defaulted/);
  assert.match(reputationChipHtml({ count: 0, average: null, contractsDefaulted: 1 }), /Defaulted on 1 contracts/);
  assert.match(reputationChipHtml({ count: 4, average: 4.5, contractsCompleted: 2 }), /2 contracts completed/);
});

test('the contract screens follow the language', () => {
  store.set({ language: 'हिंदी' });
  const html = detailHtml(contract());
  store.set({ language: 'English' });
  assert.match(html, /रद्द करना और चूक/);
  assert.match(html, /स्वीकार करें/);
});

test('farmers and buyers have the page; without a server it says so', () => {
  for (const nav of [D.FARMER_MORE_NAV, D.BUYER_MORE_NAV]) assert.ok(nav.some((n) => n.path === '#/contracts'));
  assert.equal(canAccess('fpo_operator', '/contracts'), false);
  assert.equal(canAccess('fpo_operator', '/contracts/CON-1'), false);
  assert.match(renderContracts().html, /contract-list/);
  assert.match(renderContract('CON-1').html, /contract-detail/);
  assert.match(renderContract('CON-1/agreement').html, /print-agreement/);
});
