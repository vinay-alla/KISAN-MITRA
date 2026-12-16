// Regenerates docs/screenshots/ from the running app:
//   python devserver.py 8820        (in another terminal, with KM_DATABASE_URL pointing at an empty, migrated database)
//   node scripts/screenshots.mjs http://127.0.0.1:8820/
// Uses the installed Microsoft Edge unless PW_CHANNEL says otherwise.
import { chromium } from '@playwright/test';

const base = process.argv[2] || 'http://127.0.0.1:8820/';
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'msedge' });
const phone = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, serviceWorkers: 'block' };

async function session(role) {
  const context = await browser.newContext(phone);
  const page = await context.newPage();
  await page.goto(`${base}#/login`);
  if (role) {
    await page.locator(`[data-role="${role}"]`).click();
    await page.locator('#demo-login').click();
    await page.waitForURL(/#\/$/);
  }
  return { context, page };
}

async function shot(page, name, route, prepare) {
  if (route !== null) await page.goto(`${base}#/${route}`);
  await page.waitForTimeout(900);
  if (prepare) await prepare(page);
  await page.evaluate(() => document.querySelector('#toast-root')?.replaceChildren());
  await page.waitForTimeout(600);
  await page.screenshot({ path: `docs/screenshots/${name}.jpg`, type: 'jpeg', quality: 78 });
  console.log(name);
}

const out = await session(null);
await shot(out.page, 'login', 'login');
await out.context.close();

const farmer = await session('farmer');
await shot(farmer.page, 'home', '');
await shot(farmer.page, 'market', 'market/onion');
await shot(farmer.page, 'lot-detail', 'lots/LOT-1042');
await shot(farmer.page, 'quality', 'quality-check');
await shot(farmer.page, 'logistics', 'logistics', async (p) => p.locator('[data-tab="storage"]').click());
await shot(farmer.page, 'fpo-pools', 'fpo', async (p) => p.locator('#pools-section').scrollIntoViewIfNeeded());
await shot(farmer.page, 'receipt', 'orders', async (p) => p.locator('[data-receipt]').first().click());
await shot(farmer.page, 'buyer-verification', 'buyers', async (p) => p.locator('#app-main button').filter({ hasText: /verification/i }).first().click());
await shot(farmer.page, 'crop-suggestions', 'crop-suggestions');
await shot(farmer.page, 'assistant', 'assistant');
await shot(farmer.page, 'home-hindi', 'profile', async (p) => { await p.locator('[data-lang="हिंदी"]').click(); await p.goto(`${base}#/`); });
await farmer.page.goto(`${base}#/profile`);
await farmer.page.locator('[data-lang="English"]').click();
await farmer.context.close();

const buyer = await session('buyer');
await shot(buyer.page, 'buyer-browse', 'browse');
await shot(buyer.page, 'buyer-profile', 'profile');
await buyer.context.close();

const fpo = await session('fpo_operator');
await shot(fpo.page, 'fpo-members', 'fpo-members');
await fpo.context.close();
await browser.close();
