import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';

const A = await import('../js/pages/admin.js');
const { kycCardHtml } = await import('../js/pages/kyc.js');
const { reputationChipHtml } = await import('../js/pages/shared.js');
const { canAccess } = await import('../js/logic.js');
const { api } = await import('../js/api.js');
const { ROUTES, renderDynamic } = await import('../js/pages.js');
await import('./helpers/pages.js');

const nasty = '<img src=x onerror=alert(1)>';

test('only an admin reaches the admin pages, whatever their role', () => {
  for (const role of ['farmer', 'buyer', 'fpo_operator']) {
    for (const path of ['/admin', '/admin/kyc', '/admin/log']) {
      assert.equal(canAccess(role, path), false, `${role} ${path}`);
      assert.equal(canAccess(role, path, true), true, `${role} admin ${path}`);
    }
  }
  assert.equal(typeof ROUTES['/admin'], 'function');
  assert.match(renderDynamic('/admin/grievances').html, /Audit log/);
  assert.match(renderDynamic('/admin/constructor').html, /aria-current="page"[^>]*>Overview/);   // unknown tab: the overview
});

test('durations read as minutes, hours or days, and unknown stays unknown', () => {
  assert.deepEqual([null, 0.5, 6, 47.96, 72].map(A.durationText), ['—', '30 min', '6 h', '48 h', '3 days']);
});

test('the overview shows the counted numbers and says what is left out', () => {
  const counts = (total) => ({ total, last7: 1, last30: total });
  const html = A.overviewHtml({
    metrics: {
      users: { ...counts(7), byRole: { farmer: 4, buyer: 3 } }, activeUsers: { today: 5, last7: 6, last30: 7, countedSince: '2026-12-01' },
      lots: counts(4), bids: counts(3), orders: { ...counts(1), value: 64000 },
      firstBid: { lotsWithBids: 3, lotsWithoutBids: 1, averageHours: 6, medianHours: 4 },
      alertTriggers: { ...counts(2), byKind: { price_reached: 2 } },
      assistant: { ...counts(5), byKind: { ai_chat: 5 } },
      daily: [{ day: '2026-12-20', users: 0, lots: 2, bids: 1, orders: 0 }, { day: '2026-12-21', users: 1, lots: 1, bids: 3, orders: 1 }],
      crops: [{ crop: 'Onion', lots: 2, bids: 3, alerts: 1 }, { crop: 'Tomato', lots: 1, bids: 0, alerts: 0 }],
    },
    grievances: { overdue: 2, avgFirstResponseHours: 10, avgResolutionHours: null, answered: 1, resolved: 0, targetHours: 48 },
    queues: { kyc: 1, grievances: 3, contractClaims: 0, chatReports: 2, suspended: 0 },
  });
  for (const text of ['6 h', 'median 4 h · lots with bids 3, without 1', '₹64,000', 'Price reached 2', '2 overdue', 'demo accounts are left out', 'since 2026-12-01', 'no answer after 48 hours']) {
    assert.ok(html.includes(text), text);
  }
  assert.doesNotMatch(html, /undefined|NaN|\[object/);
  for (const text of ['<svg', 'Last 14 days', 'New lots per day', 'Popular crops', 'Onion', '2 lots · 3 bids · 1 alerts', 'Assistant requests', 'not stored here']) {
    assert.ok(html.includes(text), text);
  }
});

test('the charts are left out, not broken, when the server sent no daily numbers', () => {
  assert.equal(A.chartsHtml({}), '');
  assert.doesNotMatch(A.chartsHtml({ daily: [], crops: [] }), /undefined|NaN/);
});

test('whatever people typed is escaped in every admin list', () => {
  const pieces = [
    A.kycHtml({ userId: 1, name: nasty, company: nasty, role: 'buyer', phone: nasty, location: nasty, status: 'pending', pan: nasty, note: nasty, submittedAt: '2026-12-01T00:00:00Z' }, 'pending'),
    A.grievanceHtml({ id: nasty, type: nasty, status: 'Submitted', description: nasty, user: nasty, ref: nasty, escalationNote: nasty, history: [{ note: nasty }], createdAt: '', ageHours: 1 }, [{ id: 2, name: nasty }]),
    A.claimHtml({ id: nasty, crop: 'Onion', quantity: 5, claimant: nasty, accused: nasty, claim: nasty, answer: nasty, windowStart: nasty, windowEnd: nasty }),
    A.reportHtml({ id: 1, reporter: nasty, reported: nasty, reason: nasty, crop: 'Onion', about: nasty, createdAt: '' }),
    A.transcriptHtml({ report: { reporter: nasty, reported: nasty }, messages: [{ from: 'reported', body: nasty, image: 'javascript:alert(1)', at: '' }] }),
    A.userHtml({ id: 1, name: nasty, role: 'farmer', phone: nasty, suspended: { reason: nasty, since: '' } }),
    A.logHtml([{ action: nasty, entityId: nasty, entity: nasty, admin: nasty, note: nasty, outcome: nasty, at: '' }]),
    kycCardHtml('buyer', { status: 'rejected', note: nasty, pan: nasty }),
  ];
  for (const html of pieces) {
    assert.ok(!html.includes('<img src=x'), html.slice(0, 200));
    assert.ok(!html.includes('javascript:'));
  }
});

test('a grievance that needs a decision has no plain Resolve button', () => {
  const g = { id: 'GR-1', type: 'Chat report', status: 'Submitted', description: 'x', user: 'u', history: [], createdAt: '', ageHours: 1 };
  assert.match(A.grievanceHtml(g, []), /data-resolve="GR-1"/);
  assert.doesNotMatch(A.grievanceHtml({ ...g, chatReportId: 4 }, []), /data-resolve/);
  assert.doesNotMatch(A.grievanceHtml({ ...g, contractId: 'CON-1' }, []), /data-resolve/);
  assert.doesNotMatch(A.grievanceHtml({ ...g, status: 'Resolved' }, []), /<button|<select/);
});

test('admins and demo accounts get no suspend button', () => {
  const u = { id: 3, name: 'n', role: 'farmer', phone: 'p' };
  assert.match(A.userHtml(u), /data-suspend="3"/);
  assert.doesNotMatch(A.userHtml({ ...u, isAdmin: true }), /data-suspend/);
  assert.doesNotMatch(A.userHtml({ ...u, demo: true }), /data-suspend/);
  assert.match(A.userHtml({ ...u, suspended: { reason: 'spam', since: '' } }), /data-unsuspend="3"/);
});

test('the verification card shows the form until there is something to show', () => {
  assert.match(kycCardHtml('buyer', null), /id="kyc-gstin"/);
  assert.match(kycCardHtml('fpo_operator', null), /id="kyc-registration"/);
  const pending = kycCardHtml('buyer', { status: 'pending', pan: 'ABCDE1234F' });
  assert.match(pending, /Waiting for review/);
  assert.doesNotMatch(pending, /<form/);
  assert.match(kycCardHtml('buyer', { status: 'pending', pan: 'ABCDE1234F' }, true), /value="ABCDE1234F"/);
  assert.match(kycCardHtml('buyer', { status: 'rejected', note: 'Wrong firm' }), /Wrong firm[\s\S]*<form/);
});

test('an approved buyer is marked wherever their rating shows', () => {
  assert.match(reputationChipHtml({ count: 0, kycApproved: true }), /KYC approved/);
  assert.doesNotMatch(reputationChipHtml({ count: 0 }), /KYC approved/);
});

test('a suspended account is signed out by whichever request finds out', async () => {
  const seen = [];
  api.onUnauthorized((e) => seen.push(e.code));
  const reply = (status, code) => async () => ({ ok: false, status, json: async () => ({ error: { code, message: 'no' } }) });
  const realFetch = globalThis.fetch;
  try {
    api.setToken('t');
    globalThis.fetch = reply(403, 'account_suspended');
    await assert.rejects(api.get('api/sync'));
    globalThis.fetch = reply(403, 'forbidden');                 // an ordinary refusal keeps the session
    await assert.rejects(api.get('api/admin/metrics'));
    api.setToken(null);                                         // already signed out: nothing more to end
    globalThis.fetch = reply(403, 'account_suspended');
    await assert.rejects(api.get('api/sync'));
  } finally {
    globalThis.fetch = realFetch;
    api.onUnauthorized(null);
    api.setToken(null);
  }
  assert.deepEqual(seen, ['account_suspended']);
});

test('without a server the panel says it needs one', () => {
  const box = { innerHTML: '' };
  A.renderAdmin().mount({ querySelector: () => box });
  assert.match(box.innerHTML, /needs the Kisan Mitra server/);
});

test('grievances that come from the server stay on the Grievances page after a sync', async () => {
  const { store } = await import('../js/store.js');
  const { renderGrievances } = await import('../js/pages/grievances.js');
  store.login({ role: 'buyer', name: 'Kiran', fullName: 'Kiran Rao', phone: '+91 91111 22233' });
  store.applyServerState({ grievances: [{ id: 'GR-9', type: 'Other', description: 'Lost slip', status: 'Resolved', createdAt: '2026-12-01T00:00:00Z',
    history: [{ status: 'Resolved', at: '2026-12-02T00:00:00Z', note: 'It is on your order page.' }] }] });
  const nodes = {};
  const node = () => ({ innerHTML: '', addEventListener() {}, querySelectorAll: () => [] });
  renderGrievances().mount({ querySelector: (id) => (nodes[id] ||= node()) });
  assert.match(nodes['#gr-list'].innerHTML, /Lost slip/);
  assert.match(nodes['#gr-list'].innerHTML, /Answer from support[\s\S]*It is on your order page\./);
});
