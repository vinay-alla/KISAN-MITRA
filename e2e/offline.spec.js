// The app fetches a page, and one language, only when they are needed. What that must not cost: opening without a connection, and a
// clear message when a download fails.
import fs from 'node:fs';
import { test, expect } from '@playwright/test';
import { at } from './ports.js';

const APP = at(8811, '/index.html');
const KEY = 'kisanmitra:state:v3';
const HINDI = 'हिंदी';

/** Opens the app in a language and signs in with the demo farmer. */
async function demo(page, language) {
  await page.addInitScript(([key, l]) => { if (!localStorage.getItem(key)) localStorage.setItem(key, JSON.stringify({ language: l })); }, [KEY, language]);
  await page.goto(`${APP}#/login`);
  await page.locator('[data-role="farmer"]').click();
  await page.locator('[data-demo], #demo-login').first().click();
  await expect(page.locator('#app-main h1')).toContainText(/Ramesh|रमेश/);
}

test('after the first visit the app opens with no connection, in the chosen language, also on pages never opened', async ({ browser }) => {
  const context = await browser.newContext({ serviceWorkers: 'allow' });
  const page = await context.newPage();
  await demo(page, HINDI);
  const cached = () => page.evaluate(async () => {
    const names = await caches.keys();
    return { names, urls: names.length ? (await (await caches.open(names[0])).keys()).map((r) => new URL(r.url).pathname) : [] };
  });
  await expect.poll(async () => (await cached()).urls.some((u) => u.endsWith('/js/lang/hi.js')), { timeout: 30_000 }).toBe(true);
  const { names, urls } = await cached();
  const version = /const VERSION = '([^']+)'/.exec(fs.readFileSync('sw.js', 'utf8'))[1];
  expect(names).toEqual([`kisan-mitra-${version}`]);
  expect(urls.filter((u) => /\/js\/lang\/\w+\.js$/.test(u))).toEqual(['/js/lang/hi.js']);

  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await context.setOffline(true);
  await page.reload();
  await expect(page.locator('#app-main h1')).toContainText('रमेश');
  for (const [route, words] of [['/market', 'बाज़ार'], ['/logistics', ''], ['/earnings', '']]) {
    await page.goto(`${APP}#${route}`);
    await expect(page.locator('#app-main h1')).toBeVisible();
    await expect(page.locator('#app-main [data-state="error"]')).toHaveCount(0);
    if (words) await expect(page.locator('#app-main')).toContainText(words);
  }
  expect(errors).toEqual([]);
  await context.close();
});

test('a page that cannot be fetched says so in the reader\'s language, and "try again" opens it', async ({ page }) => {
  await demo(page, HINDI);
  await page.route('**/js/pages/market.js', (route) => route.abort());
  await page.evaluate(() => { location.hash = '#/market'; });
  const error = page.locator('#app-main [data-state="error"]');
  await expect(error).toContainText('यह स्क्रीन लोड नहीं हो सकी');
  await page.evaluate(() => { location.hash = '#/orders'; });
  await expect(page.locator('#app-main h1')).toBeVisible();      // the rest of the app goes on
  await page.evaluate(() => { location.hash = '#/market'; });
  await expect(error).toBeVisible();
  await page.unroute('**/js/pages/market.js');
  await error.locator('[data-retry]').click();
  await expect(page.locator('#app-main')).toContainText('टमाटर');
  await expect(error).toHaveCount(0);
});

test('a slow page shows that it is loading, and does not pull back someone who moved on', async ({ page }) => {
  await demo(page, 'English');
  let release;
  const held = new Promise((r) => { release = r; });
  await page.route('**/js/pages/market.js', async (route) => { await held; await route.continue(); });
  await page.evaluate(() => { location.hash = '#/market'; });
  await expect(page.locator('#app-main [data-state="loading"]')).toBeVisible();
  await page.evaluate(() => { location.hash = '#/orders'; });
  const title = page.locator('#app-main h1');
  await expect(title).toHaveText(/Orders/);
  release();
  await page.waitForResponse('**/js/pages/market.js');
  await page.waitForTimeout(300);
  await expect(title).toHaveText(/Orders/);
});

test('a language that cannot be fetched leaves the screen as it was; the next try works', async ({ page }) => {
  await demo(page, 'English');
  await page.goto(`${APP}#/profile`);
  await page.route('**/js/lang/ta.js', (route) => route.abort());
  await page.locator('[data-lang="தமிழ்"]').click();
  await expect(page.locator('#toast-root')).toContainText('This language could not be loaded');
  await expect(page.locator('[data-lang="English"]')).toHaveAttribute('aria-pressed', 'true');
  expect(await page.evaluate((key) => JSON.parse(localStorage.getItem(key)).language, KEY)).toBe('English');
  await page.unroute('**/js/lang/ta.js');
  await page.locator('[data-lang="हिंदी"]').click();
  await expect(page.locator('html')).toHaveAttribute('lang', 'hi');
});
