import { test } from '@playwright/test';

test('phone direct sheet button legibility', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/projects/proj_bc719e89');
  await page.locator('#timeline').waitFor({ timeout: 15000 });
  await page.evaluate(() => sessionStorage.setItem('cc-booted', '1'));
  await page.reload();
  await page.locator('#timeline').waitFor({ timeout: 15000 });
  await page.locator('.mobile-tabbar .tabbar-btn', { hasText: 'Direct' }).click();
  await page.waitForTimeout(900);
  const info = await page.evaluate(() => {
    const btn = [...document.querySelectorAll('#directBody button')].find((b) => b.textContent.includes('Apply'));
    if (!btn) return null;
    const cs = getComputedStyle(btn);
    const r = btn.getBoundingClientRect();
    return { text: btn.textContent?.trim(), color: cs.color, bg: cs.backgroundColor, w: Math.round(r.width), h: Math.round(r.height), disabled: (btn as HTMLButtonElement).disabled };
  });
  console.log('APPLY-BTN', JSON.stringify(info));
  await page.locator('#directBody').screenshot({ path: 'test-results/audit-phone-direct-body.png' });
  await page.screenshot({ path: 'test-results/audit-phone-direct-full.png' });
});
