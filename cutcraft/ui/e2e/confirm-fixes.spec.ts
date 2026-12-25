import { test, expect } from '@playwright/test';

test('confirmation: splash legible early + touch trim handles wide', async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const page = await ctx.newPage();
  await page.goto('/');
  await page.waitForTimeout(1500);
  const letters = await page.evaluate(() =>
    [...document.querySelectorAll('.boot-word span')].filter((s) => getComputedStyle(s).opacity > 0.5).length);
  await page.screenshot({ path: 'test-results/confirm-splash-phone.png' });
  console.log('SPLASH-LETTERS-VISIBLE@1.5s', letters);
  expect(letters).toBeGreaterThan(0);

  await page.evaluate(() => sessionStorage.setItem('cc-booted', '1'));
  await page.goto('/projects/proj_bc719e89');
  await page.locator('#timeline').waitFor({ timeout: 15000 });
  await page.waitForTimeout(1500);
  const edgeW = await page.evaluate(() => {
    const e = document.querySelector('.it.clip .edge.r');
    return e ? Math.round(e.getBoundingClientRect().width) : -1;
  });
  console.log('TRIM-EDGE-W', edgeW);
  expect(edgeW).toBeGreaterThanOrEqual(20);
  await ctx.close();
});

test('confirmation: history labels humanized', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/projects/proj_bc719e89');
  await page.locator('#timeline').waitFor({ timeout: 15000 });
  await page.evaluate(() => sessionStorage.setItem('cc-booted', '1'));
  await page.reload();
  await page.locator('#timeline').waitFor({ timeout: 15000 });
  await page.locator('#rtabs button', { hasText: 'History' }).click();
  await page.waitForTimeout(1200);
  const body = await page.locator('#versionsBody').innerText();
  const hasRawId = /clip_[0-9a-f]{6,}/.test(body);
  console.log('HISTORY-RAW-IDS', hasRawId);
  expect(hasRawId).toBe(false);
});
