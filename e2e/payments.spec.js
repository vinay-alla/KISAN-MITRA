// The advance on an accepted bid, in a real browser, against a server with Razorpay test keys pointed at a local stand-in (port 8814)
// and demo mode off (port 8813). Razorpay's own checkout script is replaced in the browser by a small fake that answers the way
// Checkout does, signed with the stand-in's key secret: what is proved is our side (the amount, the signature check, the pickup gate).
import { test, expect } from '@playwright/test';
import { at } from './ports.js';
import { signUp } from './helpers.js';

const APP = at(8813);
const KEY_SECRET = 'standin_key_secret';
// Calls the API the way the app does (same module, so the cookie session and its CSRF header are handled).
const call = (page, method, path, body) => page.evaluate(async ([m, p, b]) => {
  const { api } = await import('/js/api.js');
  return m === 'post' ? api.post(p, b) : api.get(p);
}, [method, path, body]);

const FAKE_CHECKOUT = `
window.Razorpay = class {
  constructor(options) { this.options = options; window.__checkout = options; }
  on() {}
  open() {
    const o = this.options, enc = new TextEncoder();
    crypto.subtle.importKey('raw', enc.encode(${JSON.stringify(KEY_SECRET)}), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign'])
      .then((k) => crypto.subtle.sign('HMAC', k, enc.encode(o.order_id + '|pay_browser1')))
      .then((sig) => o.handler({ razorpay_order_id: o.order_id, razorpay_payment_id: 'pay_browser1', razorpay_signature: [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, '0')).join('') }));
  }
};`;

test('a buyer pays the advance on an accepted bid, and only then can the farmer start pickup', async ({ browser }) => {
  const farmer = await (await browser.newContext()).newPage();
  const buyer = await (await browser.newContext()).newPage();
  const errors = [];
  for (const p of [farmer, buyer]) p.on('pageerror', (e) => errors.push(e.message));
  await buyer.route('https://checkout.razorpay.com/v1/checkout.js', (route) => route.fulfill({ contentType: 'text/javascript', body: FAKE_CHECKOUT }));

  await signUp(farmer, APP, 'farmer', 'Faye Farmer', '9');
  await signUp(buyer, APP, 'buyer', 'Barry Buyer', '8', 'Advance Traders');
  expect((await (await farmer.request.get(`${APP}api/health`)).json()).features.payments).toBe(true);

  const { lot } = await call(farmer, 'post', 'api/lots', { crop: 'Onion', quantity: 10, grade: 'Grade A', location: 'Sinnar' });
  const { offer } = await call(buyer, 'post', 'api/offers', { lotId: lot.id, price: 2000, quantity: 10 });
  const { order } = await call(farmer, 'post', `api/lots/${lot.id}/accept`, { optionId: offer.id, offerId: offer.id });
  expect(order.advance).toMatchObject({ amount: 2000, status: 'due' });              // 10% of 10 x 2000

  // The farmer sees the advance is due, and cannot start pickup.
  await farmer.goto(`${APP}#/orders`);
  await expect(farmer.locator('#orders-list')).toContainText('Advance of ₹2,000 due from the buyer');
  await expect(farmer.locator(`[data-advance="${order.id}"]`)).toBeDisabled();

  // The buyer pays through Checkout.
  await buyer.goto(`${APP}#/offers`);
  const pay = buyer.locator(`[data-pay-advance="${order.id}"]`);
  await expect(pay).toContainText('Pay advance');
  await pay.click();
  await expect(buyer.locator('#offers-list')).toContainText('Advance of ₹2,000 paid');
  await expect(pay).toHaveCount(0);
  expect(await buyer.evaluate(() => window.__checkout.amount)).toBe(200000);          // paise, from the server

  // Now the farmer can.
  await farmer.goto(`${APP}#/orders`);
  await farmer.reload();
  await expect(farmer.locator('#orders-list')).toContainText('Advance received. Pickup can start.');
  const next = farmer.locator(`[data-advance="${order.id}"]`);
  await expect(next).toBeEnabled();
  await next.click();
  // the page shows the change at once and sends it in the background: wait for the server to have it
  await expect.poll(async () => (await call(farmer, 'get', `api/orders/${order.id}`)).order.stage).toBe(1);
  expect(errors).toEqual([]);
});
