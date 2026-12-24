// A server with demo mode off (KM_DEMO_MODE=0, port 8812): every page opens without a script error, and none of the
// built-in sample people, prices, providers or listings is on screen. Empty states say so instead.
import { test, expect } from '@playwright/test';
import { at } from './ports.js';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';

const APP = at(8812);
const phone = (first) => `${first}${String(Date.now()).slice(-6)}${String(Math.floor(Math.random() * 900) + 100)}`;

// Words that only appear in the built-in sample catalogue (js/data.js, server/seed.json).
const SAMPLE_MARKERS = ['Nashik Valley Farmers FPO', 'AgroFresh', 'Sharma Trading', 'Suresh Jadhav', 'Patil Logistics', 'Heavy rainfall expected',
  'Tomato prices rising fast', 'illustrative', 'LOT-2201', 'LOT-2242'];

const ROLES = {
  farmer: { name: 'Pia Farmer', first: '9', paths: ['/', '/market', '/lots', '/orders', '/profile', '/buyers', '/fpo', '/quality-check', '/crop-health', '/logistics', '/weather', '/history', '/crop-suggestions', '/assistant', '/grievances', '/demands', '/alerts', '/chats', '/contracts', '/earnings'] },
  buyer: { name: 'Bela Buyer', first: '8', extra: { company: 'Prod Traders' }, paths: ['/', '/market', '/browse', '/offers', '/farmers', '/weather', '/history', '/assistant', '/grievances', '/demands', '/chats', '/contracts', '/earnings'] },
  fpo_operator: { name: 'Fenil Operator', first: '7', extra: { fpo: 'Prod FPO' }, paths: ['/', '/market', '/fpo-members', '/buyers', '/logistics', '/weather', '/history', '/assistant', '/grievances', '/demands', '/earnings'] },
};

// The server under test writes each code it "sends" to a file (development sender); this is the phone's inbox.
const taken = new Map();         // how many of a number's codes the tests have already used: each call waits for the next one
async function codeFor(number) {
  const used = taken.get(number) || 0;
  for (let i = 0; i < 50; i += 1) {
    const lines = fs.existsSync(process.env.KM_E2E_SMS_FILE) ? fs.readFileSync(process.env.KM_E2E_SMS_FILE, 'utf8').split(String.fromCharCode(10)).filter((l) => l.trim()) : [];
    const mine = lines.map((l) => JSON.parse(l)).filter((m) => m.phone === number);
    if (mine.length > used) { taken.set(number, mine.length); return mine[mine.length - 1].code; }
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error(`no new code was sent to ${number}`);
}

// Forgets everything the browser holds for the app. The page is let to finish its own follow-up requests first: it saves what they bring
// back, which would otherwise put the session back after it was cleared.
async function signedOut(page) {
  await page.waitForLoadState('networkidle');
  await page.goto(`${APP}manifest.json`);          // the app is closed first: a late event cannot save its state again after this
  await page.evaluate(() => { localStorage.clear(); });
  await page.context().clearCookies();
}

// Fills the sign-up form and answers the code screen. Stops at the first-run screen; `finish` fills that too.
async function startSignUp(page, role, number = phone(ROLES[role].first)) {
  const spec = ROLES[role];
  await page.goto(`${APP}#/login`);
  await page.locator(`[data-role="${role}"]`).click();
  await page.locator('[data-mode="signup"]').click();
  await page.locator('#lf-name').fill(spec.name);
  await page.locator('#lf-phone').fill(number);
  if (spec.extra?.company) await page.locator('#lf-company').fill(spec.extra.company);
  if (spec.extra?.fpo) await page.locator('#lf-fpo').fill(spec.extra.fpo);
  await page.locator('#lf-password').fill('e2e-secret1');
  await page.locator('#lf-password2').fill('e2e-secret1');
  await page.locator('#login-submit').click();
  await expect(page.locator('#lf-code')).toBeVisible();
  return number;
}

async function signUp(page, role) {
  const spec = ROLES[role];
  const number = await startSignUp(page, role);
  await page.locator('#lf-code').fill(await codeFor(number));
  await page.locator('#login-submit').click();
  await expect(page.locator('#welcome-form')).toBeVisible();          // a new account says where it is first
  await page.locator('#wf-location').fill('Sinnar, Nashik, Maharashtra');
  if (spec.extra?.company && !(await page.locator('#wf-company').inputValue())) await page.locator('#wf-company').fill(spec.extra.company);
  if (spec.extra?.fpo && !(await page.locator('#wf-fpo').inputValue())) await page.locator('#wf-fpo').fill(spec.extra.fpo);
  await page.locator('#welcome-form button[type="submit"]').click();
  await expect(page.locator('h1').first()).toContainText(spec.name.split(' ')[0]);
  return number;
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
  // The home page of a farmer who has a lot: it used to look for the first sample lot, which a real server does not have.
  for (const route of ['/', '/profile']) {
    await page.goto(`${APP}#${route}`);
    await expect(page.locator('h1')).not.toHaveText('Something went wrong');
    const page1 = await page.locator('#app-main').innerText();
    expect(page1).not.toMatch(/\+9%|undefined|NaN|null/);
    if (route === '/') expect(page1).toContain('No recommendation yet');
  }
  expect(errors).toEqual([]);
});

test('a wrong code is refused, the right one makes the account, and the session is a cookie the page cannot read', async ({ page }) => {
  const number = await startSignUp(page, 'farmer');
  const right = await codeFor(number);
  await page.locator('#lf-code').fill(right === '000000' ? '111111' : '000000');
  await page.locator('#login-submit').click();
  await expect(page.locator('#form-error')).toContainText('not right');
  await page.locator('#lf-code').fill(right);
  await page.locator('#login-submit').click();
  await expect(page.locator('#welcome-form')).toBeVisible();
  // the page holds a marker, never the session token; the cookie that carries it is HttpOnly
  expect(await page.evaluate(() => localStorage.getItem('kisanmitra:token'))).toBe('cookie-session');
  expect(await page.evaluate(() => document.cookie)).not.toContain('km_session');
  const cookies = await page.context().cookies();
  const session = cookies.find((c) => c.name === 'km_session');
  expect(session?.httpOnly).toBe(true);
  expect(session?.sameSite).toBe('Lax');
  expect(cookies.find((c) => c.name === 'km_csrf')?.httpOnly).toBe(false);
});

test('until the first-run screen is done no other page opens; after it the account is marked set up', async ({ page }) => {
  await startSignUp(page, 'buyer').then(async (number) => {
    await page.locator('#lf-code').fill(await codeFor(number));
    await page.locator('#login-submit').click();
  });
  await expect(page.locator('#welcome-form')).toBeVisible();
  await page.goto(`${APP}#/market`);
  await expect(page.locator('#welcome-form')).toBeVisible();
  await page.locator('#welcome-form button[type="submit"]').click();
  await expect(page.locator('#welcome-error')).toContainText('where you are');
  await page.locator('#wf-location').fill('Pune');
  await page.locator('#wf-company').fill('');
  await page.locator('#welcome-form button[type="submit"]').click();
  await expect(page.locator('#welcome-error')).toContainText('company');
  await page.locator('#wf-company').fill('Prod Traders');
  await page.locator('#welcome-form button[type="submit"]').click();
  await expect(page.locator('#welcome-form')).toBeHidden();
  await page.reload();
  await expect(page.locator('#welcome-form')).toBeHidden();             // shown once
  const me = await page.evaluate(async () => (await (await fetch('./api/auth/me')).json()).user);
  expect(me).toMatchObject({ onboarded: true, phoneVerified: true, location: 'Pune' });
});

test('logging in with a code, and a forgotten password reset with a code', async ({ page }) => {
  const number = await signUp(page, 'farmer');
  await signedOut(page);
  await page.goto('about:blank');                                      // a fresh load: nothing of the old session stays in memory
  await page.goto(`${APP}#/login`);
  await page.locator('[data-role="farmer"]').click();
  await page.locator('[data-mode="login"]').click();
  await page.locator('#lf-phone').fill(number);
  await page.locator('#use-code').click();
  await expect(page.locator('#lf-code')).toBeVisible();
  await page.locator('#lf-code').fill(await codeFor(number));
  await page.locator('#login-submit').click();
  await expect(page.locator('h1').first()).toContainText('Pia');

  await signedOut(page);
  await page.goto('about:blank');                                      // a fresh load: nothing of the old session stays in memory
  await page.goto(`${APP}#/login`);
  await page.locator('[data-mode="login"]').click();
  await page.locator('#lf-phone').fill(number);
  await page.locator('#forgot-password').click();
  await page.locator('#lf-code').fill(await codeFor(number));
  await page.locator('#login-submit').click();
  await page.locator('#lf-new-password').fill('brand-new-1');
  await page.locator('#lf-new-password2').fill('brand-new-1');
  await page.locator('#login-submit').click();
  await expect(page.locator('#lf-password')).toBeVisible();           // back on the log-in tab
  await page.locator('#lf-phone').fill(number);
  await page.locator('#lf-password').fill('brand-new-1');
  await page.locator('#login-submit').click();
  await expect(page.locator('h1').first()).toContainText('Pia');
});

test('a buyer attaches a document to the business verification, sees it listed and can remove it', async ({ page }) => {
  await signUp(page, 'buyer');
  await page.goto(`${APP}#/profile`);
  await expect(page.locator('#kyc-doc-file')).toBeAttached();
  const png = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(64, 7)]);
  await page.locator('#kyc-doc-file').setInputFiles({ name: 'pan card.png', mimeType: 'image/png', buffer: png });
  await expect(page.locator('#kyc-docs-box')).toContainText('pan card.png');
  await page.locator('#kyc-form #kyc-pan').fill('ABCDE1234F');
  await page.locator('#kyc-form #kyc-gstin').fill('27ABCDE1234F1Z5');
  await page.locator('#kyc-form button[type="submit"]').click();
  await expect(page.locator('#kyc-form')).toBeHidden();                 // sent: the form closes, the document stays
  await expect(page.locator('#kyc-docs-box')).toContainText('pan card.png');
  await page.locator('[data-doc-remove]').click();
  await expect(page.locator('#kyc-docs-box')).toContainText('No documents attached yet');
});

test('a sign-in code can come by email, once an address has been proved on the profile page', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const number = await signUp(page, 'farmer');
  const address = `farmer-${number}@example.org`;
  const emailed = async () => {
    for (let i = 0; i < 50; i += 1) {
      const lines = fs.existsSync(process.env.KM_E2E_MAIL_FILE) ? fs.readFileSync(process.env.KM_E2E_MAIL_FILE, 'utf8').split(String.fromCharCode(10)).filter((l) => l.trim()) : [];
      const mine = lines.map((l) => JSON.parse(l)).filter((m) => m.to === address);
      if (mine.length) return /[0-9]{6}/.exec(mine[mine.length - 1].body)[0];
      await new Promise((r) => setTimeout(r, 100));
    }
    throw new Error(`no email was sent to ${address}`);
  };

  await page.goto(`${APP}#/profile`);
  await page.locator('#email-address').fill(address);
  await page.locator('#email-password').fill('e2e-secret1');
  await page.locator('#email-form button[type="submit"]').click();
  await page.locator('#email-code').fill(await emailed());
  await page.locator('#email-form button[type="submit"]').click();
  await expect(page.locator('#email-slot')).toContainText(address);
  fs.rmSync(process.env.KM_E2E_MAIL_FILE);

  await signedOut(page);
  await page.goto(`${APP}#/login`);
  await page.reload();
  await page.locator('[data-mode="login"]').click();
  await page.locator('#lf-phone').fill(number);
  await page.locator('#use-email-code').click();
  await expect(page.locator('#app-main')).toContainText('email address on its account');
  await page.locator('#lf-code').fill(await emailed());
  await page.locator('#login-submit').click();
  await expect(page.locator('h1').first()).toContainText('Pia');
  expect(errors).toEqual([]);
});
