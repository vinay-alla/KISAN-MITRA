// Records docs/demo.gif from the running app: one deal, the farmer's phone and the buyer's side by side (storyboard: docs/DEMO_GIF.md).
//   python devserver.py 8820        (in another terminal, demo mode on, with KM_DATABASE_URL pointing at an empty, migrated database)
//   node scripts/record_demo.mjs http://127.0.0.1:8820/ docs/demo.gif
// Everything shown really happens on that server, at its real speed. Needs Pillow (in requirements.txt) to put the frames together:
// PYTHON names the Python to use. Uses the installed Microsoft Edge unless PW_CHANNEL says otherwise.
import { chromium, expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const base = process.argv[2] || 'http://127.0.0.1:8820/';
const out = process.argv[3] || 'docs/demo.gif';
const SIZE = { width: 420, height: 760 };
const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'km-demo-'));
const frames = [], captions = [];
const start = Date.now();
const wait = (seconds) => new Promise((r) => setTimeout(r, seconds * 1000));
const say = (text) => { captions.push({ at: Date.now() - start, text }); console.log(((Date.now() - start) / 1000).toFixed(1), text); };

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'msedge' });
async function person(side) {
  const page = await (await browser.newContext({ viewport: SIZE, serviceWorkers: 'block' })).newPage();
  const cdp = await page.context().newCDPSession(page);
  let n = 0;
  cdp.on('Page.screencastFrame', async ({ data, sessionId }) => {
    const file = `${side}-${String(n += 1).padStart(5, '0')}.jpg`;
    frames.push({ side, at: Date.now() - start, file });
    fs.writeFileSync(path.join(folder, file), Buffer.from(data, 'base64'));
    await cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {});
  });
  await cdp.send('Page.startScreencast', { format: 'jpeg', quality: 92, maxWidth: SIZE.width, maxHeight: SIZE.height });
  return page;
}
const farmer = await person('farmer');
const buyer = await person('buyer');
const type = (page, selector, text) => page.locator(selector).pressSequentially(text, { delay: 45 });

say('A farmer signs in with one tap');
await Promise.all([farmer.goto(`${base}#/login`), buyer.goto(`${base}#/login`)]);
await wait(2.5);
await farmer.locator('[data-role="farmer"]').click();
await farmer.locator('#demo-login').click();
await farmer.waitForURL(/#\/$/);
say('Home: what to do with the crop today, and why (sample data)');
await wait(3);
await farmer.mouse.move(200, 400);
for (let i = 0; i < 4; i += 1) { await farmer.mouse.wheel(0, 160); await wait(0.6); }
await wait(2);

say('The farmer lists 18 quintals of cotton');
await farmer.goto(`${base}#/lots`);
await wait(1.5);
await farmer.locator('#new-lot').click();
await wait(1);
await farmer.locator('#nl-crop').selectOption('Cotton');
await farmer.locator('#nl-qty').fill('');
await type(farmer, '#nl-qty', '18');
await wait(1);
const saved = farmer.waitForResponse((r) => r.url().endsWith('/api/lots') && r.request().method() === 'POST');
await farmer.locator('#create-lot-submit').click();
const lotId = (await (await saved).json()).lot.id;
await expect(farmer.locator('#live-badge')).not.toHaveClass(/(^|\s)hidden(\s|$)/);       // the live stream is connected (phones have no room to show the badge)
await wait(1.5);

say('A buyer creates an account');
await buyer.locator('[data-role="buyer"]').click();
await buyer.locator('[data-mode="signup"]').click();
await type(buyer, '#lf-name', 'Demo Buyer');
await type(buyer, '#lf-phone', `8${String(Date.now()).slice(-9)}`);
await type(buyer, '#lf-company', 'Demo Textiles');
await buyer.locator('#lf-password').fill('demo-secret1');
await buyer.locator('#lf-password2').fill('demo-secret1');
await wait(0.8);
await buyer.locator('#login-submit').click();
await buyer.waitForURL(/#\/$/);
await wait(1.5);

say('The buyer finds the lot and bids ₹6,600 for 12 quintals');
await buyer.goto(`${base}#/browse`);
await buyer.locator(`[data-offer="${lotId}"]`).scrollIntoViewIfNeeded();
await wait(2);
await buyer.locator(`[data-offer="${lotId}"]`).click();
await wait(0.8);
for (const [selector, value] of [['#offer-price', '6600'], ['#offer-qty', '12']]) {
  await buyer.locator(selector).fill('');
  await type(buyer, selector, value);
}
await wait(1);
await buyer.locator('#send-offer').click();
say('The bid reaches the farmer by itself');
await expect(farmer.locator('#toast-root')).toContainText('New bid on your Cotton lot');
await wait(3);

say('The farmer opens the lot and accepts');
await farmer.goto(`${base}#/lots/${lotId}`);
await farmer.locator('#bids-list [data-accept-bid]').first().scrollIntoViewIfNeeded();
await wait(2);
await farmer.locator('#bids-list [data-accept-bid]').first().click();
await wait(1.5);
await farmer.locator('#confirm-accept-bid').click();
await farmer.waitForURL(/#\/orders/);
say('An order for ₹79,200, and the buyer is told at once');
await expect(farmer.locator('#orders-list')).toContainText('79,200');
await wait(2.5);
await buyer.goto(`${base}#/offers`);
await expect(buyer.locator('#offers-list')).toContainText('Accepted');
await wait(3);

say('The same app in Hindi (six languages)');
await farmer.goto(`${base}#/profile`);
await farmer.locator('[data-lang="हिंदी"]').scrollIntoViewIfNeeded();
await wait(1.2);
await farmer.locator('[data-lang="हिंदी"]').click();
await wait(1);
await farmer.goto(`${base}#/`);
await wait(2.5);
await farmer.goto(`${base}#/market/onion`);
await wait(4);

const length = Date.now() - start;
await browser.close();
fs.writeFileSync(path.join(folder, 'recording.json'), JSON.stringify({ frames, captions, length, size: SIZE }));
execFileSync(process.env.PYTHON || 'python', [path.join(import.meta.dirname, 'make_gif.py'), folder, out], { stdio: 'inherit' });
fs.rmSync(folder, { recursive: true, force: true });
