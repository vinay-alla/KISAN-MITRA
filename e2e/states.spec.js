// Every screen says so while it is loading, when there is nothing to show, and when it could not load (with a way to try again).
// It runs on a server of its own with demo mode off, where a new account really is empty and nobody else has listed anything. A route missing from the tables below fails the first test.
import { test as base, expect } from '@playwright/test';
import { at } from './ports.js';
import { makeAdmin, setUpSecondStep, signUp } from './helpers.js';

const APP = at(8816);
const SYNC = '**/api/sync';

// route -> the request that fills it. Where `empty` is a selector, the screen has a form or notice in place of an empty list.
const SCREENS = {
  farmer: {
    '/': SYNC, '/lots': SYNC, '/orders': SYNC, '/fpo': SYNC, '/logistics': SYNC, '/history': SYNC, '/grievances': SYNC, '/buyers': SYNC,
    '/market': '**/api/prices?*', '/alerts': '**/api/alerts', '/chats': '**/api/chats', '/contracts': '**/api/contracts',
    '/earnings': '**/api/earnings', '/demands': '**/api/demands', '/crop-health': '**/api/crop-health',
    '/profile': { request: SYNC, empty: '#logout-btn' },
  },
  buyer: {
    '/': SYNC, '/browse': SYNC, '/offers': SYNC, '/farmers': SYNC, '/history': SYNC, '/grievances': SYNC,
    '/demands': '**/api/demands', '/chats': '**/api/chats', '/contracts': '**/api/contracts', '/earnings': '**/api/earnings',
    '/profile': { request: '**/api/kyc', empty: '#kyc-form' },
  },
  fpo_operator: {
    '/': SYNC, '/fpo-members': SYNC, '/logistics': SYNC, '/buyers': SYNC, '/history': SYNC, '/earnings': '**/api/earnings',
    '/profile': { request: '**/api/kyc', empty: '#kyc-form' },
  },
  admin: {
    '/admin': { request: '**/api/admin/metrics', empty: '#admin-body .card' },
    '/admin/kyc': '**/api/admin/kyc?*', '/admin/grievances': '**/api/admin/grievances?*', '/admin/chats': '**/api/admin/chat-reports?*',
    '/admin/users': { request: '**/api/admin/users', empty: '#user-q' }, '/admin/log': { request: '**/api/admin/audit?*', empty: '#admin-body .card' },
  },
};
// Nothing to load, or loaded only when asked: these have their own tests at the end of this file or in the ones named.
const ON_DEMAND = { '/weather': 'below', '/assistant': 'below', '/quality-check': 'below' };
const NOTHING_TO_LOAD = ['/login', '/welcome', '/privacy', '/terms', '/crop-suggestions'];

const PEOPLE = { farmer: ['Stavan Farmer', '9'], buyer: ['Sejal Buyer', '8', 'State Traders'], fpo_operator: ['Soham Operator', '7', '', 'State FPO'], admin: ['Sarita Admin', '9'] };

// One signed-in account per role for each worker, kept as saved browser storage, so 36 tests do not sign up 36 times.
const test = base.extend({
  sessions: [async ({ browser }, use) => {
    const made = {};
    await use(async (role) => {
      if (made[role]) return made[role];
      const context = await browser.newContext({ serviceWorkers: 'block' });
      const page = await context.newPage();
      const [name, first, company, fpo] = PEOPLE[role];
      await signUp(page, APP, role === 'admin' ? 'farmer' : role, name, first, company, fpo);
      if (role === 'admin') {
        const phone = await page.evaluate(() => JSON.parse(localStorage.getItem('kisanmitra:state:v3')).user.phone);
        makeAdmin(phone, '_empty');
        await page.reload();
        await expect(async () => { await page.goto(`${APP}#/admin`); await expect(page.locator('#sf-password')).toBeVisible({ timeout: 2000 }); }).toPass();
        await setUpSecondStep(page);
      }
      await page.waitForLoadState('networkidle');
      made[role] = await context.storageState();
      await context.close();
      return made[role];
    });
  }, { scope: 'worker' }],
});

test.describe.configure({ mode: 'parallel' });
test.use({ actionTimeout: 8000 });

test('every route is in one of the tables', async ({ page }) => {
  await page.goto(`${APP}#/login`);
  const routes = await page.evaluate(async () => Object.keys((await import(new URL('js/pages.js', location.href).href)).ROUTES));
  const listed = new Set([...Object.values(SCREENS).flatMap((s) => Object.keys(s)), ...Object.keys(ON_DEMAND), ...NOTHING_TO_LOAD]);
  expect(routes.filter((r) => !listed.has(r))).toEqual([]);
});

for (const [role, screens] of Object.entries(SCREENS)) {
  for (const [route, spec] of Object.entries(screens)) {
    const { request, empty } = typeof spec === 'string' ? { request: spec, empty: '[data-state="empty"]' } : spec;
    test(`${role} ${route}: loading, empty, error and try again`, async ({ browser, sessions }) => {
      const context = await browser.newContext({ storageState: await sessions(role), serviceWorkers: 'block' });
      const page = await context.newPage();
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      const loading = page.locator('[data-state="loading"]').first();
      const failed = page.locator('[data-state="error"]').first();
      const nothing = page.locator('#app-main').locator(empty).first();

      let answer = () => {};
      let mode = 'hold';
      let failures = 0;
      await page.route('**/api/stream/ticket', (r) => r.abort());       // each reconnection fetches the data again, which would recover before the click
      await page.route(request, async (r) => {
        if (mode === 'hold') await new Promise((go) => { answer = go; });
        if (mode === 'fail') failures += 1;
        if (mode === 'fail') return r.fulfill({ status: 500, contentType: 'application/json', body: '{"error":{"code":"internal","message":"Something went wrong on the server."}}' });
        return r.continue();
      });
      await page.goto(`${APP}#${route}`);
      await expect(loading, 'says it is loading').toBeVisible();
      await expect(page.locator('#app-main [data-state="empty"]:not([data-always])'), 'does not say "nothing here" before it knows').toHaveCount(0);

      mode = 'pass';
      answer();
      await expect(nothing, 'says there is nothing yet').toBeVisible();
      await expect(loading).toHaveCount(0);
      await expect(failed).toHaveCount(0);

      mode = 'fail';
      await page.reload();
      await expect(failed, 'says it could not load').toBeVisible();
      await expect(loading).toHaveCount(0);
      if (request === SYNC) await expect.poll(() => failures).toBe(2);      // the first try and the one that follows by itself
      mode = 'pass';
      await failed.getByRole('button').click();
      await expect(nothing, 'trying again works').toBeVisible();
      await expect(page.locator('[data-state="error"]')).toHaveCount(0);
      expect(errors).toEqual([]);
      await context.close();
    });
  }
}

test('a contract and a chat that cannot be opened say so, with a way to try again', async ({ browser, sessions }) => {
  const context = await browser.newContext({ storageState: await sessions('farmer'), serviceWorkers: 'block' });
  const page = await context.newPage();
  for (const route of ['/contracts/CT-none', '/contracts/CT-none/agreement', '/chats/999999']) {
    await page.goto(`${APP}#${route}`);
    await expect(page.locator('#app-main [data-state="error"]'), route).toBeVisible();
    await expect(page.locator('#app-main [data-state="error"] button'), route).toBeVisible();
  }
  await context.close();
});

test('weather: nothing until asked, then loading, a failure that can be retried, and the forecast', async ({ browser, sessions }) => {
  const context = await browser.newContext({ storageState: await sessions('farmer'), serviceWorkers: 'block', geolocation: { latitude: 19.99, longitude: 73.78 }, permissions: ['geolocation'] });
  const page = await context.newPage();
  let mode = 'fail';
  let answer = () => {};
  await page.route(/nominatim\.openstreetmap\.org/, (r) => r.fulfill({ json: { address: { city: 'Nashik', state: 'Maharashtra' } } }));
  await page.route(/api\.open-meteo\.com/, async (r) => {
    if (!r.request().url().includes('daily=')) return r.fulfill({ json: { current: { temperature_2m: 24 } } });
    if (mode === 'hold') await new Promise((go) => { answer = go; });
    if (mode === 'fail') return r.fulfill({ status: 503, body: '' });
    return r.fulfill({ json: {
      current: { temperature_2m: 24, relative_humidity_2m: 50, apparent_temperature: 25, weather_code: 0, wind_speed_10m: 9 },
      daily: { time: ['2026-12-23', '2026-12-24'], weather_code: [0, 1], temperature_2m_max: [30, 31], temperature_2m_min: [12, 13], precipitation_probability_max: [0, 5] },
    } });
  });
  await page.goto(`${APP}#/weather`);
  const body = page.locator('#weather-body');
  await expect(body.locator('[data-state="empty"]')).toBeVisible();
  await page.locator('#weather-locate').click();
  await expect(body.locator('[data-state="error"]')).toBeVisible();
  mode = 'hold';
  await body.locator('[data-state="error"] button').click();
  await expect(body.locator('[data-state="loading"]')).toBeVisible();
  mode = 'pass';
  answer();
  await expect(body).toContainText('24°C');
  await context.close();
});

test('assistant without a model on a real server: it says so, and never answers with sample prices or buyers', async ({ browser, sessions }) => {
  const context = await browser.newContext({ storageState: await sessions('farmer'), serviceWorkers: 'block' });
  const page = await context.newPage();
  await page.goto(`${APP}#/assistant`);
  await expect(page.locator('#chat-log > div')).toHaveCount(1);      // the greeting is there before anything is counted
  for (const question of ['When should I sell tomato?', 'What is the mandi price?', 'Which buyers are verified?']) {
    const before = await page.locator('#chat-log > div').count();
    await page.locator('#chat-input').fill(question);
    await page.locator('#chat-form button[type="submit"]').click();
    await expect(page.locator('#chat-log > div')).toHaveCount(before + 2);
    await expect(page.locator('#chat-log > div').last()).toContainText('switched off');
  }
  expect(await page.locator('#chat-log').innerText()).not.toMatch(/₹|AgroFresh|Nashik Valley|%/);
  await context.close();
});

test('quality check: a file that is not a photo is refused and the page stays usable', async ({ browser, sessions }) => {
  const context = await browser.newContext({ storageState: await sessions('farmer'), serviceWorkers: 'block' });
  const page = await context.newPage();
  await page.goto(`${APP}#/quality-check`);
  await page.locator('#qc-file').setInputFiles({ name: 'broken.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('not a photo') });
  await expect(page.locator('#app-main [data-state="error"]')).toBeVisible();
  await expect(page.locator('#qc-file')).toHaveCount(1);
  await context.close();
});

test('one script that fails to download: the page reloads itself, and says so when that does not help', async ({ browser }) => {
  const context = await browser.newContext({ serviceWorkers: 'block' });
  const page = await context.newPage();
  let failures = 1;      // how many times opening the page goes wrong; the script is asked for twice each time (index.html's preload, then the import)
  await page.route('**/index.html*', (r) => { failures -= 1; return r.continue(); });
  await page.route(`${APP}`, (r) => { failures -= 1; return r.continue(); });
  await page.route('**/js/logic.js', (r) => (failures >= 0 ? r.abort() : r.continue()));
  await page.goto(`${APP}#/login`);
  await expect(page.locator('#login-submit')).toBeVisible();
  await page.evaluate(async () => { await (await import(new URL('js/i18n.js', location.href).href)).chooseLanguage('हिंदी'); });
  failures = 3;
  await page.reload();
  const box = page.locator('[data-state="error"]');
  await expect(box).toContainText('ऐप लोड नहीं हो सका');
  await box.getByRole('button').click();
  await expect(page.locator('#login-submit')).toBeVisible();
  await context.close();
});
