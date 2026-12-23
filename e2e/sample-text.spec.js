// The demo (no backend, as on GitHub Pages) in each language: no sample name, place, date or note stays in English.
import { test, expect } from '@playwright/test';
import { at } from './ports.js';
import { pathToFileURL } from 'node:url';
import path from 'node:path';

const STATIC = at(8811, '/index.html');
test.describe.configure({ mode: 'parallel' });

const LANGUAGES = { hi: 'हिंदी', mr: 'मराठी', bn: 'বাংলা', te: 'తెలుగు', ta: 'தமிழ்' };
const common = ['', 'profile', 'weather', 'history', 'alerts', 'market', 'market/tomato', 'market/onion', 'market/wheat', 'market/cotton', 'market/soybean',
  'grievances', 'contracts', 'earnings', 'logistics', 'fpo', 'orders', 'lots', 'demands'];
const ROUTES = {
  farmer: [...common, 'lots/LOT-1042', 'lots/LOT-1038', 'lots/LOT-1021', 'buyers', 'crop-suggestions'],
  buyer: [...common, 'browse', 'offers', 'farmers', 'lots/LOT-2242'],
  fpo_operator: [...common, 'fpo-members', 'browse'],
};
// The assistant is left out here because its replies depend on what is asked; tests/advice-i18n.test.js and e2e/languages.spec.js cover them.

async function sampleStrings() {
  const root = path.resolve(import.meta.dirname, '..', 'js');
  const names = (await import(pathToFileURL(path.join(root, 'lang', 'hi.js')).href)).NAMES;
  return {
    // whole words only: "Nashik" must not appear, but "Ramesh" inside a longer unknown word is not our business
    names: Object.keys(names).filter((n) => n.length > 5),
    dates: ['24 May 2026', '18 May 2026', '2 May 2026', '2 Jun 2026', 'Mar 2024', 'Jan 2024', 'Jan 2022'],
    sentences: ['Prices rising on festival demand', 'moisture-retentive', 'Reduce irrigation', 'Partly Cloudy', 'Feels like', 'Mini Truck', 'Pickup in', 'Cold Storage',
      'Individual Farmer', 'Local Trader', 'Top Rated', 'FPO Partner', 'Bulk Buyer', 'qtl', 'Rabi', 'Kharif', 'Zaid', 'Tomorrow ·', 'Heavy rainfall'],
  };
}

for (const [code, language] of Object.entries(LANGUAGES)) {
  for (const [role, routes] of Object.entries(ROUTES)) {
    test(`demo ${role} in ${code}: sample names, dates and notes are not in English`, async ({ page }) => {
      test.setTimeout(120_000);
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      const sample = await sampleStrings();
      await page.goto(`${STATIC}#/login`);
      await page.evaluate(() => localStorage.clear());
      await page.goto(`${STATIC}#/login`);
      const demo = { farmer: 'Ramesh', buyer: 'AgroFresh', fpo_operator: 'Vikram' }[role];
      await page.locator(`[data-role="${role}"]`).click();
      await expect(page.locator('#demo-login')).toContainText(demo);
      await page.locator('#demo-login').click();
      await expect(page.locator('h1').first()).toContainText({ farmer: 'Ramesh', buyer: 'Anjali', fpo_operator: 'Vikram' }[role]);
      await page.addInitScript((l) => { const s = JSON.parse(localStorage.getItem('kisanmitra:state:v3') || 'null'); if (s) { s.language = l; localStorage.setItem('kisanmitra:state:v3', JSON.stringify(s)); } }, language);
      const problems = [];
      for (const route of routes) {
        await page.goto(`${STATIC}?${code}${role}#/${route}`);
        await expect(page.locator('#app-main')).toBeVisible();
        await page.waitForTimeout(250);
        const text = await page.evaluate(() => `${document.querySelector('header')?.innerText || ''}\n${document.querySelector('#app-main')?.innerText || ''}`);
        for (const word of [...sample.names, ...sample.dates, ...sample.sentences]) {
          if (word === 'qtl' ? /\bqtl\b/.test(text) : text.includes(word)) problems.push(`${route}: "${word}"`);
        if (/\bkm\b/.test(text)) problems.push(`${route}: km`);          // also km/h and /km
        }
      }
      expect(problems).toEqual([]);
      expect(errors).toEqual([]);
    });
  }
}
