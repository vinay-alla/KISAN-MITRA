// One whole deal, from sign-up to the receipt, between two people in two browser windows on a real-mode server (demo off, phone codes on):
// on a computer, on a 375-pixel phone, and on that phone in Hindi. Any browser error, console error or failed request fails the test.
import { test, expect } from '@playwright/test';
import { at } from './ports.js';
import { signUp } from './helpers.js';

const APP = at(8812);
const PHONE = { width: 375, height: 667 };
const RUNS = [
  { name: 'on a computer', viewport: { width: 1280, height: 800 }, language: 'English', bidOn: 'New bid on your Cotton lot', receipt: 'Payment Receipt' },
  { name: 'on a 375-pixel phone', viewport: PHONE, language: 'English', bidOn: 'New bid on your Cotton lot', receipt: 'Payment Receipt' },
  { name: 'on a 375-pixel phone in Hindi', viewport: PHONE, language: 'हिंदी', bidOn: 'कपास', receipt: 'रसीद' },
];

function watch(page, who, problems) {
  page.on('pageerror', (e) => problems.push(`${who}: ${e.message}`));
  page.on('console', (m) => { if (m.type() === 'error') problems.push(`${who} console: ${m.text()} ${m.location().url}`); });
  page.on('response', (r) => { if (r.status() >= 400) problems.push(`${who}: ${r.status()} ${r.request().method()} ${r.url()}`); });
}

async function fits(page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${page.url()} is no wider than the screen`).toBeLessThanOrEqual(0);
}

test.describe.configure({ mode: 'parallel' });       // each run has its own two people
for (const run of RUNS) {
  test(`a whole deal ${run.name}`, async ({ browser }) => {
    test.setTimeout(120_000);
    const problems = [];
    const open = async () => (await browser.newContext({ viewport: run.viewport })).newPage();
    const [farmer, buyer] = [await open(), await open()];
    watch(farmer, 'farmer', problems);
    watch(buyer, 'buyer', problems);

    await signUp(farmer, APP, 'farmer', 'Asha Farmer', '9');
    await signUp(buyer, APP, 'buyer', 'Bala Buyer', '8', 'Whole Deal Mills');
    if (run.language !== 'English') {
      for (const page of [farmer, buyer]) {
        await page.goto(`${APP}#/profile`);
        await page.locator(`[data-lang="${run.language}"]`).click();
        await expect(page.locator('html')).toHaveAttribute('lang', 'hi');
      }
    }

    // the farmer lists a lot
    await farmer.goto(`${APP}#/lots`);
    await farmer.locator('#new-lot').click();
    await farmer.locator('#nl-crop').selectOption('Cotton');
    await farmer.locator('#nl-qty').fill('18');
    const saved = farmer.waitForResponse((r) => r.url().endsWith('/api/lots') && r.request().method() === 'POST');
    await farmer.locator('#create-lot-submit').click();
    const lotId = (await (await saved).json()).lot.id;
    await expect(farmer.locator('#app-main')).toContainText(lotId);
    await expect(farmer.locator('#live-badge')).not.toHaveClass(/(^|\s)hidden(\s|$)/);       // the live stream is connected (phones have no room to show the badge)
    await fits(farmer);

    // the buyer bids, and the farmer is told without doing anything
    await buyer.goto(`${APP}#/browse`);
    await buyer.locator(`[data-offer="${lotId}"]`).click();
    await buyer.locator('#offer-price').fill('6600');
    await buyer.locator('#offer-qty').fill('12');
    await fits(buyer);
    await buyer.locator('#send-offer').click();
    await expect(farmer.locator('#toast-root')).toContainText(run.bidOn);

    // the farmer accepts, and the buyer is told
    await farmer.goto(`${APP}#/lots/${lotId}`);
    await expect(farmer.locator('#bids-list')).toContainText('Whole Deal Mills');
    await fits(farmer);
    await farmer.locator('#bids-list [data-accept-bid]').first().click();
    await farmer.locator('#confirm-accept-bid').click();
    await expect(farmer).toHaveURL(/#\/orders/);
    await expect(farmer.locator('#orders-list')).toContainText('79,200');      // 12 quintals at 6,600
    await buyer.goto(`${APP}#/offers`);
    await expect(buyer.locator('#offers-list')).toContainText('79,200');

    // every stage to the end
    for (let stage = 1; stage <= 4; stage += 1) {
      const sent = farmer.waitForResponse((r) => /\/api\/orders\/[^/]+\/stage$/.test(r.url()));
      await farmer.locator(`#orders-list [data-advance][data-stage="${stage}"]`).click();
      expect((await sent).status()).toBe(200);
    }
    await expect(farmer.locator('#orders-list [data-advance]')).toHaveCount(0);
    await fits(farmer);
    await farmer.locator('#orders-list [data-receipt]').click();
    await expect(farmer.locator('body')).toContainText(run.receipt);
    await expect(farmer.locator('body')).toContainText('79,200');

    // the buyer's side reached the end too, from the server and not from this window's memory
    await buyer.reload();
    await expect(buyer.locator('#offers-list')).toContainText('79,200');
    const orders = await buyer.evaluate(async () => (await import('/js/api.js')).api.get('api/orders'));
    expect(orders.orders.map((o) => o.stage)).toEqual([4]);
    await fits(buyer);

    expect(problems).toEqual([]);
    await farmer.context().close();
    await buyer.context().close();
  });
}
