// An admin on a real server: the panel stays shut until the second step is set up, and asks again at every sign-in.
import { test, expect } from '@playwright/test';
import { makeAdmin, oneTimeCode, PASSWORD, setUpSecondStep, signUp } from './helpers.js';
import { at } from './ports.js';

const APP = at(8812);

async function logIn(page, number) {
  await page.goto(`${APP}manifest.json`);
  await page.evaluate(() => localStorage.clear());
  await page.context().clearCookies();
  await page.goto(`${APP}#/login`);
  await page.locator('[data-role="farmer"]').click();
  await page.locator('[data-mode="login"]').click();
  await page.locator('#lf-phone').fill(number);
  await page.locator('#lf-password').fill(PASSWORD);
  await page.locator('#login-submit').click();
  await expect(page.locator('h1').first()).toContainText('Tara');
  await page.goto(`${APP}#/admin`);
}

test('set up on the first visit, then a code at every sign-in, a recovery code for a lost phone, and a reset from the server', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await signUp(page, APP, 'farmer', 'Tara Admin', '9');
  const number = await page.evaluate(() => JSON.parse(localStorage.getItem('kisanmitra:state:v3')).user.phone);
  makeAdmin(number, '_prod');
  await page.reload();
  await expect(async () => { await page.goto(`${APP}#/admin`); await expect(page.locator('#sf-password')).toBeVisible({ timeout: 2000 }); }).toPass();
  await expect(page.locator('#admin-body')).not.toContainText('Waiting for you');

  await page.locator('#sf-password').fill('wrong-password');
  await page.locator('#sf-password-form button').click();
  await expect(page.locator('#sf-password-form [role="alert"]')).toHaveText('Password is incorrect.');
  const { key, codes } = await setUpSecondStep(page);
  expect(codes).toHaveLength(10);
  await expect(page.locator('#admin-body')).toContainText('Waiting for you');
  await expect(page.locator('[data-second-factor]')).toContainText('Recovery codes left: 10');

  await logIn(page, number);
  await page.locator('#sf-code').fill('000000');
  await page.locator('#sf-verify button').click();
  await expect(page.locator('#sf-verify [role="alert"]')).toContainText('This code is wrong');
  await page.locator('#sf-code').fill(oneTimeCode(key, 1));           // the next one: this half-minute's was used above
  await page.locator('#sf-verify button').click();
  await expect(page.locator('#admin-body')).toContainText('Waiting for you');

  await logIn(page, number);
  await page.locator('#sf-code').fill(codes[3]);
  await page.locator('#sf-verify button').click();
  await expect(page.locator('[data-second-factor]')).toContainText('Recovery codes left: 9');

  // It runs out while the panel is open: pressing a button brings the question back instead of a dead end.
  await page.goto(`${APP}#/admin/grievances`);
  await expect(page.locator('[data-filter]').first()).toBeVisible();
  makeAdmin(number, '_prod', '--reset-2fa');
  await page.locator('[data-filter="grievances"][data-value="all"]').click();
  await expect(page.locator('#sf-password')).toBeVisible();
  await page.goto(`${APP}#/admin/users`);
  await expect(page.locator('#sf-password')).toBeVisible();
  expect(errors).toEqual([]);
});
