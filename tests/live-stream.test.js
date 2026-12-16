import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';

const { api } = await import('../js/api.js');
const { store } = await import('../js/store.js');
const remote = await import('../js/remote.js');

const realFetch = globalThis.fetch;
const reply = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });

// Stands in for the browser's EventSource: remembers the address it was opened with and lets a test send events.
class FakeSource {
  static all = [];
  constructor(url) { this.url = url; this.listeners = {}; FakeSource.all.push(this); }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  close() { this.closed = true; }
  send(type, data, id = '') { for (const fn of this.listeners[type] || []) fn({ data: JSON.stringify(data), lastEventId: id }); }
}

let ownWindow;
test.beforeEach(async () => {
  FakeSource.all = [];
  remote.resetLive();
  globalThis.EventSource = FakeSource;
  globalThis.window ||= new EventTarget();                  // the hello event tells the page it is live
  ownWindow = globalThis.window;
  globalThis.fetch = async (url) => {
    const path = String(url).replace('./', '');
    if (path === 'api/health') return reply(200, { status: 'ok' });
    if (path === 'api/stream/ticket') return reply(200, { ticket: 'a-ticket', expiresIn: 60 });
    return reply(200, { user: { id: 7, role: 'farmer' }, grievances: [], lots: [] });
  };
  localStorage.clear();
  store.resetAll();
  store.login({ id: 7, role: 'farmer', name: 'T', fullName: 'T', phone: '9000000007', location: 'X' });
  api.setToken('token');
  await api.detect();
});
test.afterEach(() => {
  remote.disconnectLive();
  globalThis.fetch = realFetch;
  delete globalThis.EventSource;
  api.setToken(null);
});

test('the first connection asks for nothing to be replayed', async () => {
  await remote.connectLive();
  assert.equal(FakeSource.all.length, 1);
  assert.match(FakeSource.all[0].url, /api\/stream\?ticket=a-ticket$/);
});

test('after an event with an id, the next connection asks for what came after it', async () => {
  await remote.connectLive();
  FakeSource.all[0].send('market', {}, '1700000000000-0');
  FakeSource.all[0].send('chat', { chatId: 'c1' }, '1700000000005-2');
  await remote.connectLive();                              // what the reconnect does, with a fresh ticket
  assert.equal(FakeSource.all.length, 2);
  assert.match(FakeSource.all[1].url, /&last=1700000000005-2$/, 'the newest id the tab has seen, nothing older');
});

test('events without an id do not change what is asked for', async () => {
  await remote.connectLive();
  FakeSource.all[0].send('hello', { online: 1 });
  FakeSource.all[0].send('resync', {});
  await remote.connectLive();
  assert.doesNotMatch(FakeSource.all[1].url, /last=/);
});
