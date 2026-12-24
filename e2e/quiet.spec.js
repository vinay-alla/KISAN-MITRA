// Every screen, for every role, in all three modes, opens without an error in the browser's console and without a request that fails.
// The routes come from the app's own route table, so a new screen is covered the day it is added.
import { test, expect } from '@playwright/test';
import { at } from './ports.js';
import { signUp } from './helpers.js';

test.describe.configure({ mode: 'parallel' });
const ROLES = ['farmer', 'buyer', 'fpo_operator'];
const SERVERS = {
  'static demo': at(8811, '/index.html'),
  'demo server': at(8810, '/index.html'),
  'real server': at(8812, '/'),
};

/** Collects what goes wrong on our own address. Weather and place names come from outside services, which may be out of reach here. */
function watch(page, app, problems) {
  const ours = new URL(app).origin;
  const outside = (/** @type {string} */ url) => url.startsWith('http') && !url.startsWith(ours);
  // A page with no server finds that out by asking once. That is the only request that may fail, and only there.
  const probe = (/** @type {string} */ url) => app === SERVERS['static demo'] && url === `${ours}/api/health`;
  page.on('pageerror', (e) => problems.push(`${page.url()}: ${e.message}`));
  page.on('console', (m) => { if (m.type() === 'error' && !outside(m.location().url) && !probe(m.location().url)) problems.push(`${page.url()}: ${m.text()} ${m.location().url}`); });
  page.on('response', (r) => { if (r.status() >= 400 && !outside(r.url()) && !probe(r.url())) problems.push(`${page.url()}: ${r.status()} ${r.url()}`); });
}

for (const [mode, app] of Object.entries(SERVERS)) {
  for (const role of ROLES) {
    test(`${mode}, ${role}: every screen is quiet`, async ({ page }) => {
      test.setTimeout(90_000);
      const problems = [];
      watch(page, app, problems);
      if (mode === 'real server') {
        await signUp(page, app, role, 'Quiet Person', { farmer: '9', buyer: '8', fpo_operator: '7' }[role], role === 'buyer' ? 'Quiet Mills' : undefined, role === 'fpo_operator' ? 'Quiet FPO' : undefined);
      } else {
        await page.goto(`${app}#/login`);
        await page.locator(`[data-role="${role}"]`).click();
        await page.locator('#demo-login').click();
        await expect(page).toHaveURL(/#\/$/);
      }
      const routes = await page.evaluate(async () => {
        const { ROUTES } = await import(new URL('js/pages.js', location.href).href);
        return Object.keys(ROUTES).filter((route) => route !== '/login');
      });
      expect(routes.length).toBeGreaterThan(20);
      if (mode !== 'real server') routes.push('/market/onion', '/market/cotton', '/lots/LOT-1042');
      for (const route of routes) {
        await page.evaluate((to) => { location.hash = `#${to}`; }, route);
        await page.waitForTimeout(150);
        await expect(page.locator('#app-main [data-state="loading"]'), `${route} finishes loading`).toHaveCount(0, { timeout: 12_000 });
      }
      await page.waitForTimeout(1000);                     // answers still on their way
      expect([...new Set(problems)]).toEqual([]);
    });
  }
}
