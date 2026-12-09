// A server with demo mode off (KM_DEMO_MODE=0, port 8812): every page opens without a script error, and none of the
// built-in sample people, prices, providers or listings is on screen. Empty states say so instead.
import { test, expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';

const APP = 'http://127.0.0.1:8812/';
const phone = (first) => `${first}${String(Date.now()).slice(-6)}${String(Math.floor(Math.random() * 900) + 100)}`;

// Words that only appear in the built-in sample catalogue (js/data.js, server/seed.json).
const SAMPLE_MARKERS = ['Nashik Valley Farmers FPO', 'AgroFresh', 'Sharma Trading', 'Suresh Jadhav', 'Patil Logistics', 'Heavy rainfall expected',
  'Tomato prices rising fast', 'illustrative', 'LOT-2201', 'LOT-2242'];

const ROLES = {
  farmer: { name: 'Pia Farmer', first: '9', paths: ['/', '/market', '/lots', '/orders', '/profile', '/buyers', '/fpo', '/quality-check', '/crop-health', '/logistics', '/weather', '/history', '/crop-suggestions', '/assistant', '/grievances', '/demands', '/alerts', '/chats', '/contracts', '/earnings'] },
  buyer: { name: 'Bela Buyer', first: '8', extra: { company: 'Prod Traders' }, paths: ['/', '/market', '/browse', '/offers', '/farmers', '/weather', '/history', '/assistant', '/grievances', '/demands', '/chats', '/contracts', '/earnings'] },
  fpo_operator: { name: 'Fenil Operator', first: '7', extra: { fpo: 'Prod FPO' }, paths: ['/', '/market', '/fpo-members', '/buyers', '/logistics', '/weather', '/history', '/assistant', '/grievances', '/demands', '/earnings'] },
};

async function signUp(page, role) {
  const spec = ROLES[role];
  await page.goto(`${APP}#/login`);
  await page.locator(`[data-role="${role}"]`).click();
  await page.locator('[data-mode="signup"]').click();
  await page.locator('#lf-name').fill(spec.name);
  await page.locator('#lf-phone').fill(phone(spec.first));
  if (spec.extra?.company) await page.locator('#lf-company').fill(spec.extra.company);
  if (spec.extra?.fpo) await page.locator('#lf-fpo').fill(spec.extra.fpo);
  await page.locator('#lf-password').fill('e2e-secret1');
  await page.locator('#lf-password2').fill('e2e-secret1');
  await page.locator('#login-submit').click();
  await expect(page.locator('h1').first()).toContainText(spec.name.split(' ')[0]);
}

test('the server says it is not a demo and offers no demo sign-in', async ({ page }) => {
  const health = await (await page.request.get(`${APP}api/health`)).json();
  expect(health.demoMode).toBe(false);
  await page.goto(`${APP}#/login`);
  await expect(page.locator('#demo-login, [data-demo]').first()).toBeHidden();
});

for (const role of Object.keys(ROLES)) {
  test(`${role}: every page opens, with no script error and no sample data on screen`, async ({ page }) => {
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    await signUp(page, role);
    const seen = [];
    for (const path of ROLES[role].paths) {
      await page.goto(`${APP}#${path}`);
      await page.waitForLoadState('networkidle');
      await expect(page.locator('#app-main')).not.toBeEmpty();
      const text = await page.locator('body').innerText();
      for (const marker of SAMPLE_MARKERS) if (text.includes(marker)) seen.push(`${path}: shows "${marker}"`);
    }
    expect(errors, 'script errors').toEqual([]);
    expect(seen, 'sample data on screen').toEqual([]);
  });
}

test('the market page says "no recent data" when nothing has been ingested, and invents no price', async ({ page }) => {
  await signUp(page, 'farmer');
  await page.goto(`${APP}#/market`);
  await expect(page.locator('#mandi-list [data-no-data]')).toContainText('No recent data');
  await expect(page.locator('#today-price')).toHaveText('—');
  expect(await page.locator('#mandi-list').innerText()).not.toMatch(/₹\s?\d/);
  expect(await page.locator('#trend-chart').innerText()).toBe('');
});

test('stored prices from the ingestion are listed with their date, and the stale ones are not', async ({ page }) => {
  // Rows the way server/ingest.py stores them: this inserts test rows into the private test schema, nothing more.
  const script = [
    'import os, time, datetime',
    'from server.config import Config',
    'from server.db import Database',
    'cfg = Config(); db = Database(cfg.database_url, schema=cfg.db_schema)',
    "today = datetime.date.today()",
    "rows = [('Onion','lasalgaon','Lasalgaon',today,2750),('Onion','pune','Pune',today - datetime.timedelta(days=1),2600),('Onion','nagpur','Nagpur',today - datetime.timedelta(days=30),2100)]",
    "for crop, key, name, day, price in rows: db.write(\"INSERT INTO mandi_prices(crop, mandi_key, mandi, state, price_date, price, source, fetched_at) VALUES (?,?,?,'Maharashtra',?,?,'data.gov.in',?)\", (crop, key, name, day.isoformat(), price, int(time.time()*1000)))",
  ].join('\n');
  execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['-c', script],
    { env: { ...process.env, KM_DATABASE_URL: process.env.KM_E2E_DATABASE_URL, KM_DB_SCHEMA: `${process.env.KM_E2E_SCHEMA}_prod` } });
  await signUp(page, 'farmer');
  await page.goto(`${APP}#/market/onion`);
  const list = page.locator('#mandi-list');
  await expect(list).toContainText('Lasalgaon');
  await expect(list).toContainText('Pune');
  await expect(list).not.toContainText('Nagpur');                       // 30 days old: older than the limit
  await expect(page.locator('#today-price')).toContainText('2,750');
  await expect(page.locator('#live-note')).toContainText('Agmarknet');
});

test('a farmer lists a lot and its page opens: no estimated options, no sample bids, no script error', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await signUp(page, 'farmer');
  await page.goto(`${APP}#/lots`);
  await page.locator('#new-lot').click();
  await page.locator('#nl-crop').selectOption('Cotton');
  await page.locator('#nl-qty').fill('18');
  const saved = page.waitForResponse((r) => r.url().endsWith('/api/lots') && r.request().method() === 'POST');
  await page.locator('#create-lot-submit').click();
  const lotId = (await (await saved).json()).lot.id;
  await page.goto(`${APP}#/lots/${lotId}`);
  await expect(page.locator('#app-main')).toContainText(lotId);
  await page.waitForLoadState('networkidle');
  const text = await page.locator('#app-main').innerText();
  for (const marker of SAMPLE_MARKERS) expect(text).not.toContain(marker);
  expect(text).not.toMatch(/Nashik APMC|Lasalgaon|Pune APMC/);       // sample mandis that estimated "ways to sell" would have named
  expect(errors).toEqual([]);
});
