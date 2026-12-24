import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';

const { api } = await import('../js/api.js');
const { store } = await import('../js/store.js');
const remote = await import('../js/remote.js');
const chats = await import('../js/pages/chats.js');
const { DICT } = await import('./helpers/dict.js');
const D = await import('../js/data.js');
const { canAccess } = await import('../js/logic.js');

const realFetch = globalThis.fetch;
const reply = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
const settle = () => new Promise((r) => setTimeout(r, 30));

let calls;
let behaviour;
test.beforeEach(async () => {
  calls = [];
  behaviour = () => reply(201, { message: {}, masked: false });
  globalThis.fetch = async (url, init = {}) => {
    const path = String(url).replace('./', '');
    if (path === 'api/health') return reply(200, { status: 'ok' });
    if (path === 'api/sync') return reply(200, { user: { id: 7, role: 'farmer' }, unreadChats: 3 });
    calls.push({ path, body: init.body ? JSON.parse(init.body) : null });
    const out = behaviour(path);
    if (out instanceof Error) throw out;
    return out;
  };
  localStorage.clear();
  store.resetAll();
  store.login({ id: 7, role: 'farmer', name: 'T', fullName: 'T', phone: '9000000007', location: 'X' });
  api.setToken('token');
  await api.detect();
  remote.attachStore();
  remote.loadOutbox();
});
test.afterEach(() => { globalThis.fetch = realFetch; api.setToken(null); store.set({ language: 'English' }); });

test('a message written offline waits in the outbox and is sent when the connection returns', async () => {
  behaviour = () => new TypeError('Failed to fetch');
  store.sendChatMessage({ chatId: 4, clientId: 'MSG-1-a', body: 'first' });
  store.sendChatMessage({ chatId: 4, clientId: 'MSG-2-b', quick: 'tomorrow' });
  store.sendChatMessage({ chatId: 9, clientId: 'MSG-3-c', body: 'another chat' });
  await settle();
  assert.deepEqual(remote.pendingChats(4).map((m) => [m.clientId, m.body, m.quick]), [['MSG-1-a', 'first', null], ['MSG-2-b', '', 'tomorrow']]);
  assert.ok(localStorage.getItem('kisanmitra:outbox:7').includes('MSG-1-a'), 'survives a reload');

  calls.length = 0;
  behaviour = () => reply(201, { message: {}, masked: false });
  remote.loadOutbox();
  await remote.flushOutbox();
  assert.deepEqual(calls.map((c) => [c.path, c.body.clientId]), [['api/chats/4/messages', 'MSG-1-a'], ['api/chats/4/messages', 'MSG-2-b'], ['api/chats/9/messages', 'MSG-3-c']]);
  assert.ok(!('chatId' in calls[0].body));
  assert.deepEqual(remote.pendingChats(4), []);
});

test('being told to slow down keeps the message for later', async () => {
  behaviour = () => reply(429, { error: { code: 'rate_limited', message: 'Wait a moment.' } });
  store.sendChatMessage({ chatId: 4, clientId: 'MSG-4-d', body: 'fast' });
  await settle();
  assert.equal(remote.pendingChats(4).length, 1);
  behaviour = () => reply(201, { message: {} });
  await remote.flushOutbox();
  assert.equal(remote.pendingChats(4).length, 0);
});

test('a refused message is dropped rather than retried for ever', async () => {
  behaviour = () => reply(403, { error: { code: 'chat_blocked', message: "You can't send messages in this chat." } });
  store.sendChatMessage({ chatId: 4, clientId: 'MSG-5-e', body: 'hello' });
  await settle();
  assert.equal(remote.outboxSize(), 0);
});

test('the unread count follows the server', async () => {
  await remote.pull();
  assert.equal(store.get().remote.unreadChats, 3);
  remote.refreshChatUnread(0);
  assert.equal(store.get().remote.unreadChats, 0);
});

test('bubbles escape text, show pictures only from data URLs and mark waiting messages', () => {
  const html = chats.messageHtml({ mine: true, body: '<img src=x onerror=alert(1)>', at: '2026-12-04T10:00:00Z', read: true });
  assert.ok(!html.includes('<img src=x'));
  assert.match(html, /Seen/);
  assert.match(chats.messageHtml({ mine: true, body: 'later', pending: true }), /Waiting to send/);
  assert.match(chats.messageHtml({ mine: false, image: 'data:image/jpeg;base64,AAAA' }), /<img src="data:image\/jpeg/);
  for (const bad of ['https://tracker.example/x.png', 'javascript:alert(1)', 'data:image/svg+xml;base64,AAAA', 'data:image/png;base64,AA" onload="x']) {
    assert.ok(!chats.messageHtml({ mine: false, image: bad }).includes('<img'), bad);
  }
});

test('quick replies appear in the reader’s language', () => {
  store.set({ language: 'हिंदी' });
  assert.match(chats.messageHtml({ mine: false, quick: 'price_final' }), /भाव अंतिम है/);
  store.set({ language: 'मराठी' });
  assert.match(chats.messageHtml({ mine: false, quick: 'tomorrow' }), /उद्या पोहोचवू शकतो/);
  for (const label of Object.values(chats.QUICK_REPLIES)) assert.ok(DICT[label]?.hi && DICT[label]?.mr, label);
});

test('the chat list shows who, what about and how many are unread', () => {
  const html = chats.chatRowHtml({ id: 5, with: '<b>Eve</b>', crop: 'Onion', ref: 'LOT-1', unread: 2, last: { mine: true, quick: null, body: 'ok', image: false } });
  assert.match(html, /#\/chats\/5/);
  assert.match(html, /LOT-1/);
  assert.match(html, />2<\/span>/);
  assert.ok(!html.includes('<b>Eve</b>'));
  assert.equal(chats.previewText({ mine: true, body: '', image: true }), 'You: Photo');
});

test('only farmers and buyers have the Messages page', () => {
  assert.ok(D.FARMER_MORE_NAV.some((n) => n.path === '#/chats'));
  assert.ok(D.BUYER_MORE_NAV.some((n) => n.path === '#/chats'));
  assert.equal(canAccess('fpo_operator', '/chats'), false);
  assert.equal(canAccess('buyer', '/chats/3'), true);
});
