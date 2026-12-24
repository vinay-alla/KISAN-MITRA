// The core marketplace flow with two real users in two browser windows, against the real server.
import { test, expect } from '@playwright/test';
import { at } from './ports.js';
import { execFileSync } from 'node:child_process';

const APP = at(8810);
const STATIC = at(8811);
const phone = (first) => `${first}${String(Date.now()).slice(-6)}${String(Math.floor(Math.random() * 900) + 100)}`;

async function signUp(page, role, name, number, extra = {}) {
  await page.goto(`${APP}#/login`);
  await page.locator(`[data-role="${role}"]`).click();
  await page.locator('[data-mode="signup"]').click();
  await page.locator('#lf-name').fill(name);
  await page.locator('#lf-phone').fill(number);
  if (extra.company) await page.locator('#lf-company').fill(extra.company);
  await page.locator('#lf-password').fill('e2e-secret1');
  await page.locator('#lf-password2').fill('e2e-secret1');
  await page.locator('#login-submit').click();
  await expect(page.locator('h1').first()).toContainText(name.split(' ')[0]);
}

test('farmer lists a lot, buyer bids, farmer is told live and accepts, both see the order', async ({ browser }) => {
  const farmerContext = await browser.newContext();
  const buyerContext = await browser.newContext();
  const farmer = await farmerContext.newPage();
  const buyer = await buyerContext.newPage();
  const errors = [];
  for (const p of [farmer, buyer]) p.on('pageerror', (e) => errors.push(e.message));

  await signUp(farmer, 'farmer', 'Eshwari Farmer', phone('9'));
  await expect(farmer.getByText('List your first lot')).toBeVisible();
  await farmer.goto(`${APP}#/lots`);
  await farmer.locator('#new-lot').click();
  await farmer.locator('#nl-crop').selectOption('Cotton');
  await farmer.locator('#nl-qty').fill('18');
  const saved = farmer.waitForResponse((r) => r.url().endsWith('/api/lots') && r.request().method() === 'POST');
  await farmer.locator('#create-lot-submit').click();
  const lotId = (await (await saved).json()).lot.id;
  await expect(farmer.locator('#app-main')).toContainText(lotId);
  await expect(farmer.locator('#live-badge')).toBeVisible(); // the live stream is connected

  await signUp(buyer, 'buyer', 'Bhavin Buyer', phone('8'), { company: 'E2E Textiles' });
  await buyer.goto(`${APP}#/browse`);
  await buyer.locator(`[data-offer="${lotId}"]`).click();
  await buyer.locator('#offer-price').fill('6600');
  await buyer.locator('#offer-qty').fill('12');
  await buyer.locator('#send-offer').click();

  // the farmer does nothing: the bid must arrive by itself
  await expect(farmer.locator('#toast-root')).toContainText('New bid on your Cotton lot', { timeout: 8000 });
  await farmer.goto(`${APP}#/lots/${lotId}`);
  await expect(farmer.locator('#bids-list')).toContainText('E2E Textiles');
  await farmer.locator('#bids-list [data-accept-bid]').first().click();
  await farmer.locator('#confirm-accept-bid').click();
  await expect(farmer).toHaveURL(/#\/orders/);
  await expect(farmer.locator('#orders-list')).toContainText('E2E Textiles');
  await expect(farmer.locator('#orders-list')).toContainText('79,200'); // 12 quintals x 6,600

  await expect(buyer.locator('#toast-root')).toContainText('was accepted', { timeout: 8000 });
  await buyer.goto(`${APP}#/offers`);
  await expect(buyer.locator('#offers-list')).toContainText('Accepted');

  await farmer.locator('#orders-list [data-advance]').first().click();
  await expect(buyer.locator('#toast-root')).toContainText('Picked Up', { timeout: 8000 });

  expect(errors).toEqual([]);
  await farmerContext.close();
  await buyerContext.close();
});

test('a buyer posts a demand, the farmer growing it is told and offers a lot, the buyer sees the response', async ({ browser }) => {
  const farmerContext = await browser.newContext();
  const buyerContext = await browser.newContext();
  const farmer = await farmerContext.newPage();
  const buyer = await buyerContext.newPage();
  const errors = [];
  for (const p of [farmer, buyer]) p.on('pageerror', (e) => errors.push(e.message));

  await signUp(farmer, 'farmer', 'Divya Farmer', phone('9'));
  await farmer.goto(`${APP}#/lots`);
  await farmer.locator('#new-lot').click();
  await farmer.locator('#nl-crop').selectOption('Soybean');
  await farmer.locator('#nl-qty').fill('30');
  await farmer.locator('#create-lot-submit').click();
  await expect(farmer.locator('#app-main')).toContainText('Soybean');

  await signUp(buyer, 'buyer', 'Chetan Buyer', phone('8'), { company: 'E2E Oils' });
  await buyer.goto(`${APP}#/demands`);
  await buyer.locator('#new-demand').click();
  await buyer.locator('#dm-crop').selectOption('Soybean');
  await buyer.locator('#dm-qty').fill('25');
  await buyer.locator('#dm-price').fill('5900');
  await buyer.locator('#demand-form button[type="submit"]').click();
  await expect(buyer.locator('#demand-list')).toContainText('Soybean');
  await expect(buyer.locator('#demand-list')).toContainText('0 farmers can supply');

  await expect(farmer.locator('#toast-root')).toContainText('wants 25 qtl of Soybean', { timeout: 8000 });
  await farmer.goto(`${APP}#/demands`);
  await expect(farmer.locator('#demand-list')).toContainText('E2E Oils');
  await farmer.locator('[data-supply]').first().click();
  await farmer.locator('#supply-form button[type="submit"]').click();
  await expect(farmer.locator('#demand-list')).toContainText('You offered a lot');

  await expect(buyer.locator('#toast-root')).toContainText('can supply your Soybean demand', { timeout: 8000 });
  await buyer.goto(`${APP}#/demands`);
  await expect(buyer.locator('#demand-list')).toContainText('1 farmer can supply');

  expect(errors).toEqual([]);
  await farmerContext.close();
  await buyerContext.close();
});

test('a farmer and a buyer chat live, and a message written offline is sent when the connection returns', async ({ browser }) => {
  const farmerContext = await browser.newContext();
  const buyerContext = await browser.newContext();
  const farmer = await farmerContext.newPage();
  const buyer = await buyerContext.newPage();
  const errors = [];
  for (const p of [farmer, buyer]) p.on('pageerror', (e) => errors.push(e.message));

  await signUp(farmer, 'farmer', 'Farida Farmer', phone('9'));
  await farmer.goto(`${APP}#/lots`);
  await farmer.locator('#new-lot').click();
  await farmer.locator('#nl-crop').selectOption('Wheat');
  await farmer.locator('#nl-qty').fill('20');
  const saved = farmer.waitForResponse((r) => r.url().endsWith('/api/lots') && r.request().method() === 'POST');
  await farmer.locator('#create-lot-submit').click();
  const lotId = (await (await saved).json()).lot.id;
  await expect(farmer.locator('#live-badge')).toBeVisible();

  await signUp(buyer, 'buyer', 'Gopal Buyer', phone('8'), { company: 'E2E Mills' });
  await buyer.goto(`${APP}#/browse`);
  await buyer.locator(`[data-chat="lotId"][data-ref="${lotId}"]`).click();
  await expect(buyer).toHaveURL(/#\/chats\/\d+$/);
  await expect(buyer.locator('#chat-head')).toContainText('Farida Farmer');
  await expect(buyer.locator('#chat-head')).toContainText('Phone numbers are shared once an order is accepted.');
  await buyer.locator('#chat-input').fill('Is the wheat dry? Call 98765 43210');
  await buyer.locator('#chat-input').press('Enter');
  await expect(buyer.locator('#chat-thread')).toContainText('Is the wheat dry?');

  // the farmer is told without doing anything, then opens the conversation
  await expect(farmer.locator('#chat-unread')).toHaveText('1', { timeout: 8000 });
  await farmer.locator('#chat-link').click();
  await farmer.locator('#chat-list a').first().click();
  await expect(farmer.locator('#chat-thread')).toContainText('Is the wheat dry?');
  await expect(farmer.locator('#chat-thread')).not.toContainText('43210');
  await expect(farmer.locator('#chat-unread')).toHaveCount(0);
  await expect(buyer.locator('#chat-thread')).toContainText('Seen', { timeout: 8000 });

  // both are now looking at the chat: replies appear on the other screen by themselves
  await farmer.locator('[data-quick="price_final"]').click();
  await expect(buyer.locator('#chat-thread')).toContainText('Price is final', { timeout: 8000 });
  await buyer.locator('#chat-input').fill('Agreed, thank you');
  await buyer.locator('#chat-form button[type="submit"]').click();
  await expect(farmer.locator('#chat-thread')).toContainText('Agreed, thank you', { timeout: 8000 });

  // no signal on the farm: the message waits on the phone, then goes
  await farmerContext.setOffline(true);
  await farmer.locator('#chat-input').fill('Loading the truck now');
  await farmer.locator('#chat-input').press('Enter');
  await expect(farmer.locator('#chat-thread')).toContainText('Waiting to send');
  await expect(buyer.locator('#chat-thread')).not.toContainText('Loading the truck now');
  await farmerContext.setOffline(false);
  await expect(buyer.locator('#chat-thread')).toContainText('Loading the truck now', { timeout: 15000 });
  await expect(farmer.locator('#chat-thread')).not.toContainText('Waiting to send');

  expect(errors).toEqual([]);
  await farmerContext.close();
  await buyerContext.close();
});

test('a buyer offers a forward contract, the farmer counters, the buyer accepts and prints it', async ({ browser }) => {
  const farmerContext = await browser.newContext();
  const buyerContext = await browser.newContext();
  const farmer = await farmerContext.newPage();
  const buyer = await buyerContext.newPage();
  const errors = [];
  for (const p of [farmer, buyer]) {
    p.on('pageerror', (e) => errors.push(e.message));
    p.on('dialog', (d) => d.accept());
  }

  await signUp(farmer, 'farmer', 'Hema Farmer', phone('9'));
  await farmer.goto(`${APP}#/lots`);
  await farmer.locator('#new-lot').click();
  await farmer.locator('#nl-crop').selectOption('Onion');
  await farmer.locator('#nl-qty').fill('40');
  const saved = farmer.waitForResponse((r) => r.url().endsWith('/api/lots') && r.request().method() === 'POST');
  await farmer.locator('#create-lot-submit').click();
  const lotId = (await (await saved).json()).lot.id;
  await expect(farmer.locator('#live-badge')).toBeVisible();
  await farmer.goto(`${APP}#/contracts`);
  await expect(farmer.locator('#contract-list')).toContainText('No contracts yet');

  await signUp(buyer, 'buyer', 'Irfan Buyer', phone('8'), { company: 'E2E Foods' });
  await buyer.goto(`${APP}#/browse`);
  await buyer.locator(`[data-contract="${lotId}"]`).click();
  await buyer.locator('#ct-qty').fill('50');
  await buyer.locator('#ct-price').fill('1800');
  await buyer.locator('#terms-form button[type="submit"]').click();
  await expect(buyer).toHaveURL(/#\/contracts\/CON-\d+$/);
  await expect(buyer.locator('#contract-detail')).toContainText('Hema Farmer');

  // the farmer's open list updates by itself
  await expect(farmer.locator('#contract-list')).toContainText('E2E Foods', { timeout: 8000 });
  await farmer.locator('#contract-list a').first().click();
  await farmer.locator('[data-action="counter"]').click();
  await farmer.locator('#ct-price').fill('1950');
  await farmer.locator('#terms-form button[type="submit"]').click();
  await expect(farmer.locator('#contract-detail')).toContainText('1,950');

  await expect(buyer.locator('#contract-detail')).toContainText('1,950', { timeout: 8000 });
  await buyer.locator('[data-action="accept"]').click();
  await expect(buyer.locator('#contract-detail')).toContainText('Accepted');
  await expect(farmer.locator('[data-action="cancel"]')).toBeVisible({ timeout: 8000 });
  await expect(farmer.locator('#contract-detail')).toContainText('Either side may cancel free of cost');

  await buyer.getByText('Printable agreement').click();
  await expect(buyer.locator('#agreement')).toContainText('Forward sale agreement');
  await expect(buyer.locator('#agreement')).toContainText('Hema Farmer');
  await expect(buyer.locator('#agreement')).not.toContainText('Not in force');
  await buyer.emulateMedia({ media: 'print' });
  await expect(buyer.locator('#app-header')).toBeHidden();
  await expect(buyer.locator('#print-agreement')).toBeHidden();
  await expect(buyer.locator('#agreement')).toBeVisible();

  expect(errors).toEqual([]);
  await farmerContext.close();
  await buyerContext.close();
});

test('an admin checks a buyer, answers a grievance and suspends the account, which is signed out at once', async ({ browser }) => {
  const adminContext = await browser.newContext();
  const buyerContext = await browser.newContext();
  const admin = await adminContext.newPage();
  const buyer = await buyerContext.newPage();
  const errors = [];
  for (const p of [admin, buyer]) p.on('pageerror', (e) => errors.push(e.message));

  const buyerPhone = phone('7');
  await signUp(buyer, 'buyer', 'Kiran Buyer', buyerPhone, { company: 'Check Me Foods' });
  await buyer.goto(`${APP}#/admin`);
  await expect(buyer).toHaveURL(`${APP}#/`);                       // not an admin: sent home
  await buyer.goto(`${APP}#/profile`);
  await buyer.locator('#kyc-pan').fill('ABCDE1234F');             // made-up numbers in the right shape
  await buyer.locator('#kyc-gstin').fill('27ABCDE1234F1Z5');
  await buyer.locator('#kyc-form button[type="submit"]').click();
  await expect(buyer.locator('#kyc-slot')).toContainText('Waiting for review');
  await buyer.goto(`${APP}#/grievances`);
  await buyer.locator('#gr-new').click();
  await buyer.locator('#gr-type').selectOption('Other');
  await buyer.locator('#gr-desc').fill('I cannot find the weighing slip for my order.');
  const raised = buyer.waitForResponse((r) => r.url().endsWith('/api/grievances') && r.request().method() === 'POST');
  await buyer.locator('#gr-form button[type="submit"]').click();
  await raised;

  const adminPhone = phone('6');
  await signUp(admin, 'farmer', 'Asha Admin', adminPhone);
  execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['scripts/make_admin.py', adminPhone],
    { env: { ...process.env, KM_DATABASE_URL: process.env.KM_E2E_DATABASE_URL, KM_DB_SCHEMA: process.env.KM_E2E_SCHEMA } });
  await admin.reload();                                           // the next sync brings the new role
  await expect(async () => {
    await admin.goto(`${APP}#/admin`);
    await expect(admin.locator('#admin-body')).toContainText('Waiting for you', { timeout: 2000 });
  }).toPass();

  await admin.goto(`${APP}#/admin/kyc`);
  const application = admin.locator('#admin-body .card', { hasText: 'Check Me Foods' });
  await application.getByRole('button', { name: 'Approve' }).click();
  await admin.locator('#note-form button[type="submit"]').click();
  await expect(application).toHaveCount(0);
  await expect(buyer.locator('#toast-root')).toContainText('approved', { timeout: 8000 });   // told live

  await admin.goto(`${APP}#/admin/grievances`);
  const grievance = admin.locator('#admin-body .card', { hasText: 'weighing slip' });
  await grievance.getByRole('button', { name: 'Resolve' }).click();
  await admin.locator('#note-text').fill('The slip is attached to your order page.');
  await admin.locator('#note-form button[type="submit"]').click();
  await expect(grievance).toHaveCount(0);
  await expect(buyer.locator('#gr-list')).toContainText('The slip is attached', { timeout: 8000 });

  await admin.goto(`${APP}#/admin/users`);
  await admin.locator('#user-q').fill(buyerPhone);
  await admin.locator('#user-search button[type="submit"]').click();
  await expect(admin.locator('[data-suspend]')).toHaveCount(1);
  await admin.locator('[data-suspend]').click();
  await admin.locator('#note-text').fill('Testing the suspension screen.');
  await admin.locator('#note-form button[type="submit"]').click();
  await expect(admin.locator('#admin-body')).toContainText('Testing the suspension screen.');
  await expect(buyer).toHaveURL(/#\/login$/, { timeout: 15_000 });

  await admin.goto(`${APP}#/admin/log`);
  for (const action of ['suspend_user', 'resolve_grievance', 'decide_kyc', 'grant_admin']) {
    await expect(admin.locator('#admin-body')).toContainText(action);
  }
  expect(errors).toEqual([]);
  await adminContext.close();
  await buyerContext.close();
});

test('the demo farmer sees earnings with charts and can export them', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto(`${APP}#/login`);
  await page.locator('#demo-login').click();
  await expect(page.locator('h1').first()).toContainText('Ramesh');
  await page.goto(`${APP}#/earnings`);
  await expect(page.locator('#earnings')).toContainText('Did I beat the market?');
  await expect(page.locator('#earnings')).toContainText('1,32,600');          // the paid wheat order in the demo history
  await expect(page.locator('#earnings svg').first()).toBeVisible();
  const download = page.waitForEvent('download');
  await page.locator('#export-csv').click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/^kisan-mitra-farmer-\d{4}-\d{2}-\d{2}\.csv$/);
  let text = '';
  for await (const chunk of await file.createReadStream()) text += chunk;
  expect(text).toContain('ORD-8845');
  expect(errors).toEqual([]);
});

test('a farmer creates a lot from a sentence, checks the fields and saves it (Hindi screen)', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await signUp(page, 'farmer', 'Vani Farmer', phone('9'));
  // set before the app starts on every load: the page that just signed up can still write its own English state back otherwise
  await page.addInitScript(() => { const s = JSON.parse(localStorage.getItem('kisanmitra:state:v3') || 'null'); if (s) { s.language = 'हिंदी'; localStorage.setItem('kisanmitra:state:v3', JSON.stringify(s)); } });
  await page.goto(`${APP}index.html?hi#/lots`);
  await page.locator('#voice-lot').click();
  await page.locator('#vl-text').fill('पचास क्विंटल प्याज़, सोमवार को तैयार, लासलगांव');
  await page.locator('#vl-say button[type="submit"]').click();
  await expect(page.locator('#vc-crop')).toHaveValue('Onion');
  await expect(page.locator('#vc-qty')).toHaveValue('50');
  await expect(page.locator('#vc-location')).toHaveValue('Lasalgaon');
  await expect(page.locator('#vc-grade')).toHaveValue('');
  await page.locator('#vl-confirm button[type="submit"]').click();        // no grade yet: nothing is saved
  await expect(page.locator('#vc-error')).not.toBeEmpty();
  await page.locator('#vc-grade').selectOption('Grade A');
  const saved = page.waitForResponse((r) => r.url().endsWith('/api/lots') && r.request().method() === 'POST');
  await page.locator('#vl-confirm button[type="submit"]').click();
  const response = await saved;
  expect(response.status()).toBe(201);
  expect((await response.json()).lot).toMatchObject({ crop: 'Onion', quantity: 50, grade: 'Grade A', location: 'Lasalgaon' });
  await page.goto(`${APP}index.html?hi#/lots`);
  await expect(page.locator('#app-main')).toContainText('50 क्विंटल');          // the size and unit are in the chosen language
  await expect(page.locator('#app-main')).not.toContainText('Quintals');
  await expect(page.locator('#app-main')).not.toContainText('Harvest');
  // the buyer options and the sell-or-hold advice for that lot are in the chosen language too
  await page.locator('#app-main a[href^="#/lots/"]').first().click();
  await expect(page.locator('#app-main')).toContainText('क्विंटल');
  const text = await page.locator('#app-main').innerText();
  for (const english of ['Pickup in', 'Pickup same day', 'Open Mandi Auction', 'Verified buyer', 'Prices are', 'Prices have', 'Perishable crop', 'Based on your lot']) {
    expect(text, english).not.toContain(english);
  }
  expect(errors).toEqual([]);
});

test('with a backend the demo farmer sees the real pending bid and no built-in sample bids', async ({ page }) => {
  await page.goto(`${APP}#/login`);
  await page.locator('#demo-login').click();
  await expect(page.locator('h1').first()).toContainText('Ramesh');
  await page.goto(`${APP}#/lots/LOT-1042`);
  await expect(page.locator('#bids-list [data-accept-bid]')).toHaveCount(1);
  await expect(page.locator('#bids-list')).toContainText('1,645');
  await expect(page.locator('#bids-list')).not.toContainText('Sharma Trading');
});

test('a demo visitor cannot take over the shared account', async ({ page }) => {
  await page.goto(`${APP}#/login`);
  await page.locator('#demo-login').click();
  await expect(page.locator('h1').first()).toContainText('Ramesh');
  const status = await page.evaluate(async () => {
    const response = await fetch('./api/me', {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': document.cookie.split('; ').find((c) => c.startsWith('km_csrf=')).slice(9) },   // the session is a cookie; the page proves it is the app with this header
      body: JSON.stringify({ password: 'demo123' }),
    });
    return response.status;
  });
  expect(status).toBe(403);
});

test('without a backend (as on GitHub Pages) the demo still works', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto(`${STATIC}#/login`);
  await expect(page.getByText('account data stays in this browser only')).toBeVisible();
  await page.locator('#demo-login').click();
  await expect(page.locator('h1').first()).toContainText('Ramesh');
  for (const route of ['lots', 'orders', 'market', 'logistics', 'fpo', 'assistant', 'quality-check', 'crop-health', 'grievances', 'contracts', 'earnings']) {
    await page.goto(`${STATIC}#/${route}`);
    await expect(page.locator('#app-main h1').first()).toBeVisible();
    await expect(page.locator('#app-main')).not.toContainText('Something went wrong');
  }
  await page.goto(`${STATIC}#/market/onion`);
  await expect(page.getByText('Sample outlook (not from a model)')).toBeVisible();
  expect(errors).toEqual([]);
});

test('every page of each role opens against the backend without a script error', async ({ browser }) => {
  const roles = {
    farmer: ['', 'demands', 'market', 'lots', 'orders', 'profile', 'buyers', 'fpo', 'quality-check', 'logistics', 'weather', 'history', 'crop-suggestions', 'assistant', 'grievances', 'alerts', 'chats', 'contracts', 'earnings', 'crop-health', 'lots/LOT-1042'],
    buyer: ['', 'demands', 'browse', 'offers', 'market', 'profile', 'farmers', 'logistics', 'history', 'assistant', 'chats', 'contracts', 'earnings'],
    fpo_operator: ['', 'demands', 'fpo-members', 'buyers', 'market', 'profile', 'logistics', 'earnings'],
  };
  for (const [role, routes] of Object.entries(roles)) {
    const context = await browser.newContext();
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    await page.goto(`${APP}#/login`);
    await page.locator(`[data-role="${role}"]`).click();
    await page.locator('#demo-login').click();
    await expect(page).toHaveURL(/#\/$/);
    for (const route of routes) {
      await page.goto(`${APP}#/${route}`);
      await expect(page.locator('#app-main h1:visible, #app-main h2:visible').first()).toBeVisible();
      await expect(page.locator('#app-main')).not.toContainText(/Something went wrong|undefined|NaN/);
    }
    // leaving a page before its data has arrived must not throw (answers are slowed so it really happens)
    await page.route(/\/api\/(?!stream)/, async (r) => { await new Promise((done) => setTimeout(done, 300)); await r.continue().catch(() => {}); });
    for (let i = 0; i < 2; i += 1) {
      for (const route of routes) await page.evaluate((r) => new Promise((done) => { window.location.hash = `#/${r}`; setTimeout(done, 5); }), route);
    }
    await page.waitForTimeout(1500);
    expect(errors, role).toEqual([]);
    await context.close();
  }
});
