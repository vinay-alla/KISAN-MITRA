import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';

const { api, pictureSrc } = await import('../js/api.js');
const { advanceDue, payAdvance } = await import('../js/payments.js');

const realFetch = globalThis.fetch;
test.afterEach(() => { globalThis.fetch = realFetch; api.setToken(null); });

const TINY = 'data:image/jpeg;base64,/9j/4AAQSkZJRg==';
const SERVED = `api/files/FIL-abc123?e=1800000000&s=${'a'.repeat(32)}`;

test('a picture is shown from an inline image or a signed address of ours, and from nothing else', () => {
  assert.equal(pictureSrc(TINY), TINY);
  assert.equal(pictureSrc(SERVED), `./${SERVED}`);
  for (const bad of ['', null, undefined, 42, 'https://evil.example/x.jpg', '//evil.example/x', 'javascript:alert(1)', 'data:text/html;base64,PGI+', 'data:image/svg+xml;base64,PHN2Zz4=',
    'api/files/x?e=1&s=short', 'api/files/../../etc/passwd?e=1&s=' + 'a'.repeat(32), `${SERVED}&x=1`, `/${SERVED}`]) {
    assert.equal(pictureSrc(bad), '', String(bad));
  }
});

test('a signed address follows the API base when the backend is on another origin', () => {
  const store = new Map();
  globalThis.localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) };
  store.set('kisanmitra:apiBase', 'https://api.example.org/');
  assert.equal(pictureSrc(SERVED), `https://api.example.org/${SERVED}`);
  store.delete('kisanmitra:apiBase');
});

test('only an unpaid advance counts as due', () => {
  assert.deepEqual(advanceDue({ advance: { amount: 100, status: 'due' } }), { amount: 100, status: 'due' });
  assert.equal(advanceDue({ advance: { amount: 100, status: 'paid' } }), null);
  assert.equal(advanceDue({ advance: null }), null);
  assert.equal(advanceDue({}), null);
});

function serverThatSays(answers, seen) {
  globalThis.fetch = async (url, init) => {
    seen.push({ url, body: init.body ? JSON.parse(init.body) : null });
    const out = answers[url.replace('./', '')];
    return { ok: out.status < 300, status: out.status, json: async () => out.body };
  };
}

const START = { status: 201, body: { checkout: { keyId: 'rzp_test_k', orderId: 'order_1', amount: 200000, currency: 'INR' }, payment: {} } };

test('paying: the amount and ids come from the server, and the signed answer goes back to be checked', async () => {
  const seen = [];
  serverThatSays({ 'api/orders/ORD-1/payments': START, 'api/orders/ORD-1/payments/verify': { status: 200, body: { status: 'paid' } } }, seen);
  let options;
  class Fake { constructor(o) { options = o; } open() { options.handler({ razorpay_order_id: 'order_1', razorpay_payment_id: 'pay_1', razorpay_signature: 'sig' }); } }
  assert.equal(await payAdvance('ORD-1', { loader: async () => Fake }), 'paid');
  assert.deepEqual([options.key, options.order_id, options.amount, options.currency], ['rzp_test_k', 'order_1', 200000, 'INR']);
  assert.deepEqual(seen.map((s) => s.url), ['./api/orders/ORD-1/payments', './api/orders/ORD-1/payments/verify']);
  assert.deepEqual(seen[1].body, { razorpayOrderId: 'order_1', razorpayPaymentId: 'pay_1', razorpaySignature: 'sig' });
});

test('closing the window is not a payment and sends nothing to confirm', async () => {
  const seen = [];
  serverThatSays({ 'api/orders/ORD-2/payments': START }, seen);
  let options;
  class Fake { constructor(o) { options = o; } open() { options.modal.ondismiss(); } }
  assert.equal(await payAdvance('ORD-2', { loader: async () => Fake }), 'closed');
  assert.equal(seen.length, 1);
});

test('a refused confirmation reaches the caller instead of looking like success', async () => {
  const seen = [];
  serverThatSays({ 'api/orders/ORD-3/payments': START, 'api/orders/ORD-3/payments/verify': { status: 400, body: { error: { code: 'invalid_signature', message: 'The payment could not be confirmed.' } } } }, seen);
  let options;
  class Fake { constructor(o) { options = o; } open() { options.handler({ razorpay_order_id: 'order_1', razorpay_payment_id: 'pay_1', razorpay_signature: 'forged' }); } }
  await assert.rejects(payAdvance('ORD-3', { loader: async () => Fake }), (e) => e.code === 'invalid_signature');
});

test('when the server cannot start a payment, Checkout is never opened', async () => {
  const seen = [];
  serverThatSays({ 'api/orders/ORD-4/payments': { status: 502, body: { error: { code: 'payment_provider_error', message: 'The payment service did not answer.' } } } }, seen);
  let loaded = false;
  await assert.rejects(payAdvance('ORD-4', { loader: async () => { loaded = true; } }), (e) => e.status === 502);
  assert.equal(loaded, false);
});
