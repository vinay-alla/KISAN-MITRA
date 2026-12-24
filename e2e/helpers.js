// Shared by the browser tests that sign people up on a server with phone codes on: the server writes each code to a file (KM_SMS_FILE).
import { expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';

export const phone = (first) => `${first}${String(Date.now()).slice(-6)}${String(Math.floor(Math.random() * 900) + 100)}`;

const taken = new Map();
export async function codeFor(number) {
  const used = taken.get(number) || 0;
  for (let i = 0; i < 50; i += 1) {
    const lines = fs.existsSync(process.env.KM_E2E_SMS_FILE) ? fs.readFileSync(process.env.KM_E2E_SMS_FILE, 'utf8').split(String.fromCharCode(10)).filter((l) => l.trim()) : [];
    const mine = lines.map((l) => JSON.parse(l)).filter((m) => m.phone === number);
    if (mine.length > used) { taken.set(number, mine.length); return mine[mine.length - 1].code; }
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error(`no new code was sent to ${number}`);
}

export async function signUp(page, app, role, name, first, company, fpo) {
  const number = phone(first);
  await page.goto(`${app}#/login`);
  await page.locator(`[data-role="${role}"]`).click();
  await page.locator('[data-mode="signup"]').click();
  await page.locator('#lf-name').fill(name);
  await page.locator('#lf-phone').fill(number);
  if (company) await page.locator('#lf-company').fill(company);
  if (fpo) await page.locator('#lf-fpo').fill(fpo);
  await page.locator('#lf-password').fill('e2e-secret1');
  await page.locator('#lf-password2').fill('e2e-secret1');
  if (await page.locator('#lf-policy').count()) await page.locator('#lf-policy').check();          // a server that asks for the privacy notice to be accepted
  await page.locator('#login-submit').click();
  await expect(page.locator('#lf-code')).toBeVisible();
  await page.locator('#lf-code').fill(await codeFor(number));
  await page.locator('#login-submit').click();
  await expect(page.locator('#welcome-form')).toBeVisible();
  await page.locator('#wf-location').fill('Sinnar, Nashik, Maharashtra');
  if (company && !(await page.locator('#wf-company').inputValue())) await page.locator('#wf-company').fill(company);
  await page.locator('#welcome-form button[type="submit"]').click();
  await expect(page.locator('h1').first()).toContainText(name.split(' ')[0]);
}

/** What an authenticator app shows for this key (RFC 6238), `later` half-minutes from now. */
export function oneTimeCode(key, later = 0) {
  const bits = [...key.replace(/\s/g, '')].map((c) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(c).toString(2).padStart(5, '0')).join('');
  const bytes = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const step = Buffer.alloc(8);
  step.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + later));
  const digest = crypto.createHmac('sha1', bytes).update(step).digest();
  return String((digest.readUInt32BE(digest[19] & 15) & 0x7fffffff) % 1_000_000).padStart(6, '0');
}

export const PASSWORD = 'e2e-secret1';

/** Runs scripts/make_admin.py for this phone number, on the database of the server with this schema suffix ('' or '_prod'). */
export const makeAdmin = (number, suffix = '', ...options) => execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['scripts/make_admin.py', number, ...options],
  { env: { ...process.env, KM_DATABASE_URL: process.env.KM_E2E_DATABASE_URL, KM_DB_SCHEMA: `${process.env.KM_E2E_SCHEMA}${suffix}` } });

/** On an admin page that asks for the second step to be set up: goes through it. Returns the key and the recovery codes. */
export async function setUpSecondStep(page) {
  await page.locator('#sf-password').fill(PASSWORD);
  await page.locator('#sf-password-form button[type="submit"]').click();
  const key = await page.locator('#sf-secret').innerText();
  await page.locator('#sf-code').fill(oneTimeCode(key));
  await page.locator('#sf-confirm button[type="submit"]').click();
  await expect(page.locator('#sf-recovery li')).toHaveCount(10);
  const codes = await page.locator('#sf-recovery li').allInnerTexts();
  await page.locator('[data-saved]').click();
  await expect(page.locator('#sf-recovery')).toHaveCount(0);
  return { key, codes };
}
