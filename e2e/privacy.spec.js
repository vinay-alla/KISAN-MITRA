// Privacy in a real browser, on a server that requires consent (port 8815): the notice can be read before signing in, sign-up needs the
// box ticked, a person can download their data and delete their account, and a new version of the notice is asked for once.
import { test, expect } from '@playwright/test';
import { at } from './ports.js';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import { codeFor, phone } from './helpers.js';

const APP = at(8815);

async function fillSignUp(page, name, number) {
  await page.goto(`${APP}#/login`);
  await page.locator('[data-role="farmer"]').click();
  await page.locator('[data-mode="signup"]').click();
  await page.locator('#lf-name').fill(name);
  await page.locator('#lf-phone').fill(number);
  await page.locator('#lf-password').fill('e2e-secret1');
  await page.locator('#lf-password2').fill('e2e-secret1');
}

async function finishSignUp(page, name, number) {
  await page.locator('#login-submit').click();
  await expect(page.locator('#lf-code')).toBeVisible();
  await page.locator('#lf-code').fill(await codeFor(number));
  await page.locator('#login-submit').click();
  await expect(page.locator('#welcome-form')).toBeVisible();
  await page.locator('#wf-location').fill('Sinnar, Nashik, Maharashtra');
  await page.locator('#welcome-form button[type="submit"]').click();
  await expect(page.locator('h1').first()).toContainText(name.split(' ')[0]);
}

test('the notice and terms can be read before signing in, and sign-up needs them accepted', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const number = phone('9');
  await fillSignUp(page, 'Pooja Privacy', number);
  await expect(page.locator('#lf-policy')).toBeVisible();
  await page.locator('#login-submit').click();
  await expect(page.locator('#form-error')).toContainText('Tick the box');
  await expect(page.locator('#lf-code')).toHaveCount(0);

  await page.goto(`${APP}#/privacy`);
  await expect(page.locator('h1')).toHaveText('Privacy notice');
  await expect(page.getByText('not yet reviewed by a lawyer')).toBeVisible();
  await expect(page.getByText('Anthropic').first()).toBeVisible();
  await page.goto(`${APP}#/terms`);
  await expect(page.locator('h1')).toHaveText('Terms of use');
  expect(errors).toEqual([]);

  await fillSignUp(page, 'Pooja Privacy', number);
  await page.locator('#lf-policy').check();
  await finishSignUp(page, 'Pooja Privacy', number);
});

test('a person downloads their data and then deletes their account', async ({ page }) => {
  const number = phone('9');
  await fillSignUp(page, 'Devika Delete', number);
  await page.locator('#lf-policy').check();
  await finishSignUp(page, 'Devika Delete', number);

  await page.goto(`${APP}#/profile`);
  await expect(page.locator('#data-download')).toBeVisible();
  const [download] = await Promise.all([page.waitForEvent('download'), page.locator('#data-download').click()]);
  const data = JSON.parse(fs.readFileSync(await download.path(), 'utf8'));
  expect(download.suggestedFilename()).toMatch(/^kisan-mitra-my-data-\d{4}-\d{2}-\d{2}\.json$/);
  expect(data.account.full_name).toBe('Devika Delete');
  expect(data.account.password_hash).toBeUndefined();
  expect(data.account.policy_version).toBe('e2e-v2');

  await page.locator('#account-delete').click();
  await page.locator('#delete-password').fill('not-my-password');
  await page.locator('#delete-form button[type="submit"]').click();
  await expect(page.locator('#delete-error')).not.toBeEmpty();
  await page.locator('#delete-password').fill('e2e-secret1');
  await page.locator('#delete-form button[type="submit"]').click();
  await expect(page.locator('#login-submit')).toBeVisible();

  const answer = await page.request.post(`${APP}api/auth/login`, { data: { phone: number, password: 'e2e-secret1' } });
  expect(answer.status()).toBe(401);
});

test('after the notice changes a person is asked once, can leave instead, and the app works again once they accept', async ({ page }) => {
  const number = phone('9');
  await fillSignUp(page, 'Neha Notice', number);
  await page.locator('#lf-policy').check();
  await finishSignUp(page, 'Neha Notice', number);

  execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['e2e/set_policy.py', number, `${process.env.KM_E2E_SCHEMA}_privacy`], { env: process.env });
  await page.reload();
  await expect(page.getByText('We updated our privacy notice and terms')).toBeVisible();
  await page.getByRole('button', { name: 'Accept' }).click();
  await expect(page.getByText('We updated our privacy notice and terms')).toHaveCount(0);
  const me = await page.evaluate(async () => (await (await fetch('./api/auth/me', { credentials: 'include' })).json()).user.policyVersion);
  expect(me).toBe('e2e-v2');

  execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['e2e/set_policy.py', number, `${process.env.KM_E2E_SCHEMA}_privacy`], { env: process.env });
  await page.reload();
  await expect(page.getByText('We updated our privacy notice and terms')).toBeVisible();
  await page.getByRole('button', { name: 'Log Out' }).click();
  await expect(page.locator('#login-submit')).toBeVisible();
});
