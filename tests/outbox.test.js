import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';

const { api } = await import('../js/api.js');
const { store } = await import('../js/store.js');
const remote = await import('../js/remote.js');

const realFetch = globalThis.fetch;
const reply = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
const grievance = (id) => ({ id, type: 'Other', description: 'a grievance written without signal', ref: '', status: 'Submitted', createdAt: new Date().toISOString(), history: [] });

// A tiny stand-in server: `behaviour` decides how the next write is answered.
let calls;
let behaviour;
function install() {
  calls = [];
  behaviour = () => reply(201, {});
  globalThis.fetch = async (url, init = {}) => {
    const path = String(url).replace('./', '');
    calls.push({ path, method: init.method || 'GET', body: init.body ? JSON.parse(init.body) : null });
    if (path === 'api/health') return reply(200, { status: 'ok' });
    if (path === 'api/sync') return reply(200, { user: { id: 7, role: 'farmer' }, grievances: [], lots: [] });
    const out = behaviour(path, init);
    if (out instanceof Error) throw out;
    return out;
  };
}
const writes = () => calls.filter((c) => c.method !== 'GET');
const offline = () => new TypeError('Failed to fetch');
const settle = () => new Promise((r) => setTimeout(r, 30));

test.beforeEach(async () => {
  install();
  localStorage.clear();
  store.resetAll();
  store.login({ id: 7, role: 'farmer', name: 'T', fullName: 'T', phone: '9000000007', location: 'X' });
  api.setToken('token');
  await api.detect();
  remote.attachStore();
  remote.loadOutbox();
});
test.afterEach(() => { globalThis.fetch = realFetch; api.setToken(null); });

test('a change made offline is kept, then sent in order when the connection returns', async () => {
  behaviour = () => offline();
  store.addGrievance(grievance('GR-10000001'));
  store.addGrievance(grievance('GR-10000002'));
  await settle();
  assert.equal(remote.outboxSize(), 2, 'nothing may be dropped while offline');
  assert.ok(localStorage.getItem('kisanmitra:outbox:7'), 'and it must survive a page reload');
  assert.deepEqual(store.get().grievances.map((g) => g.id), ['GR-10000002', 'GR-10000001'], 'the user still sees their changes');

  behaviour = () => reply(201, {});
  await remote.flushOutbox();
  assert.equal(remote.outboxSize(), 0);
  assert.equal(localStorage.getItem('kisanmitra:outbox:7'), null);
  const sent = writes().filter((c) => c.path === 'api/grievances' && c.method === 'POST' && c.body?.id);
  assert.deepEqual(sent.slice(-2).map((c) => c.body.id), ['GR-10000001', 'GR-10000002'], 'oldest first');
});

test('an unfinished outbox is picked up again after a reload', async () => {
  behaviour = () => offline();
  store.addGrievance(grievance('GR-10000003'));
  await settle();
  assert.equal(remote.outboxSize(), 1);
  remote.loadOutbox();                     // what happens at start-up
  assert.equal(remote.outboxSize(), 1);
  behaviour = () => reply(201, {});
  await remote.flushOutbox();
  assert.equal(remote.outboxSize(), 0);
});

test('a sync never overwrites changes the server has not seen', async () => {
  behaviour = () => offline();
  store.addGrievance(grievance('GR-10000004'));
  await settle();
  calls.length = 0;
  await remote.pull();
  assert.equal(calls.filter((c) => c.path === 'api/sync').length, 0, 'pull must wait for the outbox');
  assert.equal(store.get().grievances.length, 1);
});

test('a reply lost after the server accepted a create is not an error', async () => {
  behaviour = () => reply(409, { error: { code: 'id_taken', message: 'GR-10000005 already exists.' } });
  store.addGrievance(grievance('GR-10000005'));
  await settle();
  assert.equal(remote.outboxSize(), 0);
});

test('a change the server refuses is dropped, so it cannot block the ones behind it', async () => {
  let n = 0;
  behaviour = () => (++n === 1 ? reply(422, { error: { code: 'invalid_input', message: 'Please describe the issue.' } }) : reply(201, {}));
  store.addGrievance(grievance('GR-10000006'));
  store.addGrievance(grievance('GR-10000007'));
  await settle();
  await remote.flushOutbox();
  assert.equal(remote.outboxSize(), 0);
  assert.equal(writes().filter((c) => c.body?.id === 'GR-10000007').length, 1, 'the second change still went through');
});

test('server errors are retried a few times, then given up on', async () => {
  behaviour = () => reply(500, { error: { code: 'internal_error', message: 'Something went wrong on the server.' } });
  store.addGrievance(grievance('GR-10000008'));
  for (let i = 0; i < 8 && remote.outboxSize(); i += 1) await remote.flushOutbox();
  assert.equal(remote.outboxSize(), 0, 'a permanent failure must not block the queue forever');
  assert.equal(writes().filter((c) => c.body?.id === 'GR-10000008').length, 5);
});

test('the outbox belongs to one user', async () => {
  behaviour = () => offline();
  store.addGrievance(grievance('GR-10000009'));
  await settle();
  store.login({ id: 8, role: 'buyer', name: 'B', fullName: 'B', phone: '9000000008', location: 'X' });
  remote.loadOutbox();
  assert.equal(remote.outboxSize(), 0);
  store.login({ id: 7, role: 'farmer', name: 'T', fullName: 'T', phone: '9000000007', location: 'X' });
  remote.loadOutbox();
  assert.equal(remote.outboxSize(), 1);
});

test('without a signed-in server session nothing is queued', async () => {
  api.setToken(null);
  store.addGrievance(grievance('GR-10000010'));
  await settle();
  assert.equal(remote.outboxSize(), 0);
  assert.equal(writes().length, 0);
});

test('an answer to a sync that began before a change was saved is not used: it would undo the change on screen', async () => {
  let release;
  let syncs = 0;
  const snapshot = (onboarded) => reply(200, { user: { id: 7, role: 'farmer', onboarded }, grievances: [], lots: [] });
  const served = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    if (!String(url).endsWith('api/sync')) return served(url, init);
    syncs += 1;
    if (syncs > 1) return snapshot(true);
    await new Promise((go) => { release = go; });
    return snapshot(false);                              // what the server knew when the request arrived
  };
  const pulling = remote.pull();
  await settle();
  await api.post('api/me/onboarding', { location: 'X' });
  store.updateUser({ onboarded: true });
  release();
  await pulling;
  assert.equal(syncs, 2, 'it asks again');
  assert.equal(store.get().user.onboarded, true);
});

test('an answer that arrives after someone else signed in is not used', async () => {
  let release;
  const served = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    if (!String(url).endsWith('api/sync')) return served(url, init);
    await new Promise((go) => { release = go; });
    return reply(200, { user: { id: 7, role: 'farmer', fullName: 'First' }, grievances: [], lots: [] });
  };
  const pulling = remote.pull();
  await settle();
  store.login({ id: 8, role: 'buyer', name: 'Second', fullName: 'Second', phone: '8000000008', location: 'Y' });
  release();
  await pulling;
  assert.deepEqual([store.get().user.id, store.get().user.fullName], [8, 'Second']);
});
