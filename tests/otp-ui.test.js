import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';

const { api, COOKIE_SESSION } = await import('../js/api.js');
const { store } = await import('../js/store.js');
const { codeStepHtml, loginLinksHtml, readCode, askForCode } = await import('../js/pages/otp-flow.js');
const { needsWelcome, renderWelcome } = await import('../js/pages/welcome.js');
const { documentsHtml, prepareFile, kindLabel } = await import('../js/pages/kyc-documents.js');

const realFetch = globalThis.fetch;
const health = (features, demoMode = false) => async () => ({ ok: true, status: 200, json: async () => ({ status: 'ok', demoMode, features }) });
test.afterEach(() => { globalThis.fetch = realFetch; api.setToken(null); delete globalThis.document; });

test('health tells the page whether codes and cookie sessions exist', async () => {
  globalThis.fetch = health({ otp: true, otpRequired: true, cookieSessions: true });
  await api.detect();
  assert.deepEqual([api.otp, api.otpRequired, api.cookieSessions], [true, true, true]);
  globalThis.fetch = health({});
  await api.detect();
  assert.deepEqual([api.otp, api.otpRequired, api.cookieSessions], [false, false, false]);
});

test('a cookie session sends no token, and every change carries the CSRF token from the cookie', async () => {
  globalThis.document = { cookie: 'a=1; km_csrf=tok%2Bvalue; b=2' };
  const seen = [];
  globalThis.fetch = async (url, init) => { seen.push(init); return { ok: true, status: 200, json: async () => ({}) }; };
  api.setToken(COOKIE_SESSION);
  await api.get('api/auth/me');
  await api.post('api/lots', { crop: 'Onion' });
  assert.equal(seen[0].headers.Authorization, undefined);
  assert.equal(seen[0].headers['X-CSRF-Token'], undefined, 'reads need none');
  assert.equal(seen[1].headers.Authorization, undefined);
  assert.equal(seen[1].headers['X-CSRF-Token'], 'tok+value');
});

test('a signed token still goes out as a bearer header, with no CSRF header', async () => {
  globalThis.document = { cookie: 'km_csrf=zzz' };
  let seen;
  globalThis.fetch = async (url, init) => { seen = init; return { ok: true, status: 200, json: async () => ({}) }; };
  api.setToken('abc.def');
  await api.post('api/lots', {});
  assert.equal(seen.headers.Authorization, 'Bearer abc.def');
  assert.equal(seen.headers['X-CSRF-Token'], undefined);
});

test('a sign-in asks for a cookie on the same origin and keeps a marker, not a token', async () => {
  globalThis.fetch = health({ cookieSessions: true });
  await api.detect();
  assert.deepEqual(api.sessionRequest(), { session: 'cookie' });
  api.keepSession({ user: {} });
  assert.equal(api.token, COOKIE_SESSION);
  api.keepSession({ token: 'x.y', user: {} });
  assert.equal(api.token, 'x.y');
  localStorage.setItem('kisanmitra:apiBase', 'https://api.example.org');       // a page on another origin cannot use the cookie
  assert.deepEqual(api.sessionRequest(), {});
  localStorage.removeItem('kisanmitra:apiBase');
});

test('asking for a code sends the number and purpose, and says how long to wait', async () => {
  let seen;
  globalThis.fetch = async (url, init) => { seen = { url, body: JSON.parse(init.body) }; return { ok: true, status: 200, json: async () => ({ sent: true, resendIn: 45 }) }; };
  assert.equal(await askForCode('9876543210', 'signup'), 45);
  assert.equal(seen.url, './api/auth/otp/request');
  assert.deepEqual(seen.body, { phone: '9876543210', purpose: 'signup' });
});

test('only six digits count as a code', () => {
  assert.equal(readCode(' 123456 '), '123456');
  for (const bad of ['12345', '1234567', 'abcdef', '12 3456', '', null, undefined]) assert.equal(readCode(bad), '');
});

test('the code screen shows the number safely and the log-in links appear only when the server can send codes', async () => {
  assert.match(codeStepHtml('9876543210'), /9876543210/);
  assert.doesNotMatch(codeStepHtml('<img src=x onerror=1>'), /<img/, 'what was typed is never markup');
  globalThis.fetch = health({ otp: false });
  await api.detect();
  assert.equal(loginLinksHtml(), '');
  globalThis.fetch = health({ otp: true });
  await api.detect();
  assert.match(loginLinksHtml(), /id="use-code"[\s\S]*id="forgot-password"/);
});

test('first-run screen: only a real server and an account that has not been set up', async () => {
  store.login({ role: 'farmer', name: 'A', phone: '9000000000', onboarded: false });
  api.setToken('t');
  globalThis.fetch = health({}, false);
  await api.detect();
  assert.equal(needsWelcome(), true);
  globalThis.fetch = health({}, true);                      // a demo server never asks
  await api.detect();
  assert.equal(needsWelcome(), false);
  globalThis.fetch = health({}, false);
  await api.detect();
  store.login({ role: 'farmer', name: 'A', phone: '9000000000', onboarded: true });
  assert.equal(needsWelcome(), false);
  store.login({ role: 'farmer', name: 'A', phone: '9000000000' });          // an account that came from before this existed
  assert.equal(needsWelcome(), false);
  api.setToken(null);
  store.logout();
});

test('the first-run screen asks for what the role needs and escapes what it shows', () => {
  store.set({ language: 'English' });
  store.login({ role: 'buyer', name: 'B', phone: '9000000001', company: '"><script>x</script>', location: '' });
  const html = renderWelcome().html;
  assert.match(html, /id="wf-company"/);
  assert.doesNotMatch(html, /<script>x/);
  store.login({ role: 'fpo_operator', name: 'F', phone: '9000000002' });
  assert.match(renderWelcome().html, /id="wf-fpo"/);
  store.login({ role: 'farmer', name: 'R', phone: '9000000003' });
  assert.match(renderWelcome().html, /Village \/ District/);
  store.logout();
});

test('the documents box lists what was attached, escapes file names and offers no changes once approved', () => {
  store.set({ language: 'English' });
  const docs = [{ id: 7, kind: 'pan', filename: '"><img src=x>.png', size: 48_000 }];
  const open = documentsHtml(docs, { maxBytes: 1_000_000, maxDocuments: 3 });
  assert.match(open, /data-doc-remove="7"/);
  assert.match(open, /id="kyc-doc-file"/);
  assert.doesNotMatch(open, /<img src=x>/);
  assert.match(open, /48 KB/);
  const approved = documentsHtml(docs, {}, true);
  assert.doesNotMatch(approved, /data-doc-remove|kyc-doc-file/);
  const full = documentsHtml(docs, { maxDocuments: 1 });
  assert.doesNotMatch(full, /kyc-doc-file/);
  assert.match(documentsHtml([], {}), /No documents attached yet/);
  assert.equal(kindLabel('gstin'), 'GST certificate');
});

test('a small file is sent as it is; a big PDF is refused with a plain message', async () => {
  const small = { name: 'pan.png', type: 'image/png', arrayBuffer: async () => Uint8Array.from([137, 80, 78, 71]).buffer };
  const out = await prepareFile(small, 1000);
  assert.deepEqual(out, { filename: 'pan.png', data: Buffer.from([137, 80, 78, 71]).toString('base64') });
  const big = { name: 'scan.pdf', type: 'application/pdf', arrayBuffer: async () => new Uint8Array(2000).buffer };
  await assert.rejects(() => prepareFile(big, 1000), /larger than 1 KB/);
});
