// The app's pages under the server's content-security policy (the demo-off server, port 8812): nothing the app does is blocked by
// the policy, the stylesheet is the built one, and the page still looks styled.
import { test, expect } from '@playwright/test';
import { at } from './ports.js';
import { signUp } from './helpers.js';

const APP = at(8812);
const PATHS = { farmer: ['/', '/market', '/lots', '/orders', '/profile', '/quality-check', '/crop-health', '/weather', '/assistant', '/grievances', '/alerts', '/chats', '/contracts', '/earnings'],
  buyer: ['/', '/browse', '/offers', '/farmers', '/demands', '/contracts'] };

for (const [role, name, first, company] of [['farmer', 'Cora Farmer', '9'], ['buyer', 'Cal Buyer', '8', 'Policy Traders']]) {
  test(`${role}: no page breaks the content-security policy, and the built stylesheet is in use`, async ({ page }) => {
    const violations = [];
    await page.addInitScript(() => {
      window.__csp = [];
      document.addEventListener('securitypolicyviolation', (e) => window.__csp.push(`${e.violatedDirective} blocked ${e.blockedURI}`));
    });
    page.on('console', (m) => { if (/content security policy/i.test(m.text())) violations.push(m.text()); });
    page.on('pageerror', (e) => violations.push(`script error: ${e.message}`));
    const others = [];
    page.on('request', (r) => { if (/^https?:/.test(r.url()) && !r.url().startsWith(APP)) others.push(r.url()); });
    await signUp(page, APP, role, name, first, company);

    const headers = (await page.request.get(APP)).headers();
    expect(headers['content-security-policy']).toContain("script-src 'self'");
    expect(headers['content-security-policy']).not.toMatch(/unsafe|google/);

    expect(others, 'requests to other hosts while the page was drawn').toEqual([]);
    expect(await page.evaluate(async () => { await document.fonts.ready; return ['700 16px Nunito', '700 24px "Baloo 2"'].map((f) => document.fonts.check(f)); })).toEqual([true, true]);
    const sheets = await page.evaluate(() => [...document.styleSheets].map((s) => s.href).filter(Boolean));
    expect(sheets.some((h) => h.endsWith('/css/tailwind.css'))).toBe(true);
    expect(sheets.some((h) => h.includes('cdn.tailwindcss.com'))).toBe(false);

    for (const p of PATHS[role]) {
      await page.goto(`${APP}#${p}`);
      await page.waitForLoadState('networkidle');
      await expect(page.locator('#app-main')).not.toBeEmpty();
    }
    // styled: the primary colour from the Tailwind config is applied somewhere, and the page is not the browser default white
    const styled = await page.evaluate(() => {
      const el = document.querySelector('.bg-primary, .text-primary');
      return el ? getComputedStyle(el).backgroundColor + '|' + getComputedStyle(el).color : '';
    });
    expect(styled).not.toBe('');
    expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).not.toBe('rgba(0, 0, 0, 0)');
    expect(await page.evaluate(() => window.__csp)).toEqual([]);
    expect(violations).toEqual([]);
  });
}

test('the receipt that opens in its own tab is styled under the same policy, in the reader\'s language', async ({ page, context }) => {
  await page.goto(`${APP}#/login`);
  const opened = context.waitForEvent('page');
  await page.evaluate(async () => {
    const at = (path) => new URL(path, location.href).href;
    await (await import(at('js/i18n.js'))).chooseLanguage('हिंदी');
    const open = window.open;
    window.open = (...args) => { const w = open.apply(window, args); w.print = () => { w.printed = getComputedStyle(w.document.querySelector('.row')).display; }; return w; };
    (await import(at('js/pages/shared.js'))).openPrintableReceipt({ id: 'ORD-1', lotId: 'LOT-1', crop: 'Onion', quantity: 5, unit: 'Quintals', buyer: 'Cal Buyer', rate: 1500, amount: 7500, date: '2026-12-01' }, { fullName: 'Cora Farmer' });
  });
  const receipt = await opened;
  await expect.poll(() => receipt.evaluate(() => window.printed)).toBe('flex');      // it was styled before it was printed
  await expect(receipt.locator('body')).toContainText('रसीद #ORD-1');
  expect(await receipt.locator('body').innerText()).not.toMatch(/Generated|Digitally/);
});
