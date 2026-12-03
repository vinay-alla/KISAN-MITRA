// The core marketplace flow with two real users in two browser windows, against the real server.
import { test, expect } from '@playwright/test';

const APP = 'http://127.0.0.1:8810/';
const STATIC = 'http://127.0.0.1:8811/';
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
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${localStorage.getItem('kisanmitra:token')}` },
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
  for (const route of ['lots', 'orders', 'market', 'logistics', 'fpo', 'assistant', 'quality-check', 'grievances']) {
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
    farmer: ['', 'demands', 'market', 'lots', 'orders', 'profile', 'buyers', 'fpo', 'quality-check', 'logistics', 'weather', 'history', 'crop-suggestions', 'assistant', 'grievances', 'alerts', 'lots/LOT-1042'],
    buyer: ['', 'demands', 'browse', 'offers', 'market', 'profile', 'farmers', 'logistics', 'history', 'assistant'],
    fpo_operator: ['', 'demands', 'fpo-members', 'buyers', 'market', 'profile', 'logistics'],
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
    expect(errors, role).toEqual([]);
    await context.close();
  }
});
