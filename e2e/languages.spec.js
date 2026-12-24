// Every screen in every language: nothing a reader sees, and nothing a screen reader says, may still be in English.
// The routes come from the app's own route table, so a new screen is covered the day it is added.
import { test, expect } from '@playwright/test';
import { at } from './ports.js';
import { execFileSync } from 'node:child_process';
import { phone } from './helpers.js';

const STATIC = at(8811, '/index.html');
const DEMO = at(8810, '/index.html');
const LANGUAGES = { hi: 'हिंदी', mr: 'मराठी', bn: 'বাংলা', te: 'తెలుగు', ta: 'தமிழ்' };
const NAMES = { hi: 'आशा पाटिल', mr: 'आशा पाटील', bn: 'আশা পাতিল', te: 'ఆశా పాటిల్', ta: 'ஆஷா பாட்டில்' };

// Latin letters that are right in any language: names of companies and services, registration schemes, file types and the app's own ids.
const ALLOWED = new RegExp(`\\b(?:${[
  'Kisan Mitra', 'English', 'Anthropic', 'Claude', 'MSG91', 'Razorpay', 'Open-Meteo', 'OpenStreetMap', 'Google', 'GitHub', 'data\\.gov\\.in',
  'FPOs?', 'PAN', 'GSTIN', 'FSSAI', 'KYC', 'SMS', 'UPI', 'OTP', 'AI', 'eNAM', 'e-NAM', 'SIH', 'MSP', 'GPS', 'CSV', 'JPG', 'PNG', 'PDF', '\\d+ ?MB',
  '(?:LOT|ORD|TXN|GRV|CT|DM|AL)-[\\w-]+', 'FM\\d+',
  '\\d{2}[A-Z]{5}\\d{4}[A-Z]\\d[A-Z]\\d', '[A-Z]{5}\\d{4}[A-Z]',       // a GSTIN and a PAN
].join('|')})\\b`, 'g');

// Goes to a route (or stays, without one), lets the page draw, and returns every text and label on it.
const textsOn = (page, route) => page.evaluate(async (hash) => {
  if (hash) location.hash = `#${hash}`;
  for (let i = 0; i < 3; i += 1) await new Promise((next) => { requestAnimationFrame(() => setTimeout(next, 0)); });
  const out = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const text = walker.currentNode.data.trim();
    if (text && !walker.currentNode.parentElement.closest('script, style, noscript')) out.push(text);
  }
  for (const name of ['placeholder', 'aria-label', 'title', 'alt']) {
    for (const element of document.querySelectorAll(`[${name}]`)) out.push(element.getAttribute(name));
  }
  return out;
}, route);

test.describe.configure({ mode: 'parallel' });

async function englishOn(page, route) {
  const texts = await textsOn(page, route);
  expect(texts.length, `${route || 'this screen'} is not empty`).toBeGreaterThan(5);
  return texts.filter((text) => /[A-Za-z]{2}/.test(text.replace(ALLOWED, ''))).map((text) => text.replace(/\s+/g, ' ').slice(0, 90));
}

const useLanguage = (page, language) => page.evaluate((l) => {
  const key = 'kisanmitra:state:v3';
  localStorage.setItem(key, JSON.stringify({ ...JSON.parse(localStorage.getItem(key)), language: l }));
}, language);

const routeTable = (page) => page.evaluate(async () => {
  const { ROUTES } = await import(new URL('js/pages.js', location.href).href);
  return Object.keys(ROUTES);
});

const DETAILS = {
  farmer: ['/lots/LOT-1042', '/lots/LOT-1038', '/lots/LOT-1021', '/lots/none', '/market/tomato', '/market/onion', '/market/wheat', '/market/cotton', '/market/soybean'],
  buyer: ['/lots/LOT-2242', '/market/tomato'],
  fpo_operator: ['/market/tomato'],
};

for (const [code, language] of Object.entries(LANGUAGES)) {
  test(`every screen of the demo is free of English in ${code}`, async ({ page }) => {
    test.setTimeout(120_000);
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    const left = new Set();
    const collect = async (where, route) => { for (const text of await englishOn(page, route)) left.add(`${where}: ${text}`); };
    for (const role of ['farmer', 'buyer', 'fpo_operator']) {
      await page.goto(`${STATIC}#/login`);
      await page.evaluate(() => localStorage.clear());
      await page.reload();
      await page.locator(`[data-role="${role}"]`).click();
      await page.locator('#demo-login').click();
      await expect(page.locator('#app-header')).toBeVisible();
      await useLanguage(page, language);
      await page.reload();
      await expect(page.locator('html')).toHaveAttribute('lang', code);
      const routes = await routeTable(page);
      expect(routes.length).toBeGreaterThan(25);
      for (const route of [...routes.filter((r) => r !== '/login'), ...DETAILS[role]]) {
        await collect(`${role} ${route}`, route);
      }
    }
    // signed out: the sign-in and sign-up forms
    await page.evaluate(() => { const key = 'kisanmitra:state:v3'; localStorage.setItem(key, JSON.stringify({ ...JSON.parse(localStorage.getItem(key)), user: null })); });
    await page.reload();
    for (const mode of ['login', 'signup']) {
      await page.locator(`[data-mode="${mode}"]`).click();
      for (const role of ['farmer', 'buyer', 'fpo_operator']) {
        await page.locator(`[data-role="${role}"]`).click();
        await collect(`${mode} ${role}`);
      }
    }
    expect([...left]).toEqual([]);
    expect(errors).toEqual([]);
  });

  test(`every button's window and message is free of English in ${code}`, async ({ page }) => {
    test.setTimeout(120_000);
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    const left = new Set();
    let windows = 0;
    for (const role of ['farmer', 'buyer', 'fpo_operator']) {
      await page.goto(`${STATIC}#/login`);
      await page.evaluate(() => localStorage.clear());
      await page.reload();
      await page.locator(`[data-role="${role}"]`).click();
      await page.locator('#demo-login').click();
      await expect(page.locator('#app-header')).toBeVisible();
      await useLanguage(page, language);
      await page.reload();
      await expect(page.locator('html')).toHaveAttribute('lang', code);
      const start = await page.evaluate(() => JSON.stringify({ ...localStorage }));
      const pressed = new Set();
      for (const route of [...(await routeTable(page)).filter((r) => !['/login', '/welcome'].includes(r)), ...DETAILS[role]]) {
        await textsOn(page, route);
        // one button of each kind: twenty "Place Bid" buttons open the same window
        const kinds = await page.evaluate(() => [...document.querySelectorAll('#app-main button:not([disabled])')].map((b) =>
          `${b.id}|${Object.keys(b.dataset).join()}|${b.id || Object.keys(b.dataset).length ? '' : b.textContent.trim()}|${b.type}`));
        for (const [index, kind] of kinds.entries()) {
          if (pressed.has(kind) || /lang/i.test(kind)) continue;
          pressed.add(kind);
          await page.evaluate(async ({ at, hash, kept }) => {
            document.querySelector('#modal-root')?.replaceChildren();
            document.querySelector('#toast-root')?.replaceChildren();
            const { store } = await import(new URL('js/store.js', location.href).href);
            store.set(JSON.parse(JSON.parse(kept)['kisanmitra:state:v3']));          // what the last button changed is undone
            if (location.hash !== `#${hash}`) location.hash = `#${hash}`; else window.dispatchEvent(new HashChangeEvent('hashchange'));
            await new Promise((next) => { setTimeout(next, 30); });
            document.querySelectorAll('#app-main button:not([disabled])')[at]?.click();
            await new Promise((next) => { setTimeout(next, 60); });
          }, { at: index, hash: route, kept: start });
          windows += await page.locator('#modal-root > *').count() ? 1 : 0;
          for (const text of await englishOn(page)) left.add(`${role} ${route} ${kind}: ${text}`);
        }
      }
    }
    expect([...left]).toEqual([]);
    expect(errors).toEqual([]);
    expect(windows, 'windows opened').toBeGreaterThan(15);
  });

  test(`the assistant answers every suggested question in ${code}`, async ({ page }) => {
    const left = new Set();
    let answers = 0;
    for (const role of ['farmer', 'buyer', 'fpo_operator']) {
      await page.goto(`${STATIC}#/login`);
      await page.evaluate(() => localStorage.clear());
      await page.reload();
      await page.locator(`[data-role="${role}"]`).click();
      await page.locator('#demo-login').click();
      await expect(page.locator('#app-header')).toBeVisible();
      await useLanguage(page, language);
      await page.reload();
      await expect(page.locator('html')).toHaveAttribute('lang', code);
      await textsOn(page, '/assistant');
      const questions = await page.locator('[data-suggest]').evaluateAll((all) => all.map((b) => b.dataset.suggest));
      expect(questions.length).toBeGreaterThan(2);
      const bubbles = page.locator('#chat-log .chat-bubble-in:not([id^="typing-"])');
      for (const [i, question] of questions.entries()) {
        await page.locator('#chat-input').fill(question);
        await page.locator('#chat-input').press('Enter');
        await expect(bubbles).toHaveCount(1 + 2 * (i + 1));           // the greeting, then a question and an answer each time
        answers += 1;
      }
      for (const text of await englishOn(page)) left.add(`${role}: ${text}`);
    }
    expect([...left]).toEqual([]);
    expect(answers).toBeGreaterThan(8);
  });

  test(`the screens that need a server are free of English in ${code}`, async ({ page }) => {
    test.setTimeout(120_000);
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    const left = new Set();
    const number = phone('8');
    await page.goto(`${DEMO}#/login`);
    await useLanguage(page, language).catch(() => {});
    // an account with a name in the reader's own script, so that any Latin letter left on the screen is the app's
    await page.locator('[data-role="farmer"]').click();
    await page.locator('[data-mode="signup"]').click();
    await page.locator('#lf-name').fill(NAMES[code]);
    await page.locator('#lf-phone').fill(number);
    await page.locator('#lf-password').fill('e2e-secret1');
    await page.locator('#lf-password2').fill('e2e-secret1');
    await page.locator('#login-submit').click();
    await expect(page.locator('#login-submit')).toHaveCount(0);
    const saved = page.waitForResponse((r) => r.url().endsWith('/api/me') && r.request().method() === 'PATCH');
    await page.evaluate(async (l) => { await (await import(new URL('js/i18n.js', location.href).href)).chooseLanguage(l); }, language);       // what the language buttons do
    await saved;
    execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['scripts/make_admin.py', number],
      { env: { ...process.env, KM_DATABASE_URL: process.env.KM_E2E_DATABASE_URL, KM_DB_SCHEMA: process.env.KM_E2E_SCHEMA } });
    await page.reload();
    await expect(page.locator('html')).toHaveAttribute('lang', code);
    const visit = async (route, ready) => {
      await textsOn(page, route);
      if (ready) await expect(page.locator(ready)).toBeVisible();
      await page.waitForLoadState('networkidle');
      for (const text of await englishOn(page)) if (![...typed].some((words) => text.includes(words.slice(0, 80)))) left.add(`${route}: ${text}`);
    };
    // People, businesses and messages are shown as they were typed (here, by the other tests), so those exact words are not the app's.
    const typed = new Set();
    const TYPED = ['name', 'buyer', 'farmer', 'company', 'businessName', 'fpo', 'pan', 'gstin', 'fssai', 'description', 'note', 'reason', 'text', 'phone'];
    const keep = (value) => {
      if (value && typeof value === 'object') for (const [k, v] of Object.entries(value)) { if (TYPED.includes(k) && typeof v === 'string' && v.length > 2) typed.add(v); keep(v); }
    };
    page.on('response', (r) => { if (/\/api\/(admin|demands|sync)/.test(r.url())) r.json().then(keep, () => {}); });
    if (await page.locator('#welcome-form').count()) {
      for (const text of await englishOn(page)) left.add(`/welcome: ${text}`);
      await page.locator('#wf-location').fill('—');
      await page.locator('#wf-location').fill({ hi: 'नासिक', mr: 'नाशिक', bn: 'নাসিক', te: 'నాసిక్', ta: 'நாசிக்' }[code]);
      await page.locator('#welcome-form button[type="submit"]').click();
      await expect(page.locator('#app-header')).toBeVisible();
    }
    for (const route of ['/', '/profile', '/lots', '/orders', '/chats', '/contracts', '/earnings', '/alerts', '/demands', '/crop-health', '/grievances', '/market', '/history']) await visit(route);
    for (const route of ['/admin', '/admin/kyc', '/admin/grievances', '/admin/chats', '/admin/users']) await visit(route, '#admin-body');
    expect([...left]).toEqual([]);
    expect(errors).toEqual([]);
  });
}
