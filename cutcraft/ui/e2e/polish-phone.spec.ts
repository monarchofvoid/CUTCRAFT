import { test, expect } from '@playwright/test';

test('phone polish: job pill, sheet motion, readable disabled', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/projects/proj_bc719e89');
  await page.locator('#timeline').waitFor({ timeout: 15000 });
  await page.evaluate(() => sessionStorage.setItem('cc-booted', '1'));
  await page.reload();
  await page.locator('#timeline').waitFor({ timeout: 15000 });

  // sheet transition duration (iOS-curve ~420ms)
  await page.locator('.mobile-tabbar .tabbar-btn', { hasText: 'Media' }).click();
  await page.waitForTimeout(800);
  const trans = await page.evaluate(() => getComputedStyle(document.getElementById('left')!).transitionDuration);
  console.log('SHEET-TRANSITION', trans);
  expect(parseFloat(trans)).toBeGreaterThanOrEqual(0.35);
  await page.screenshot({ path: 'test-results/polish-phone-sheet.png' });
  await page.locator('#left .mobile-close').click();
  await page.waitForTimeout(600);

  // disabled Apply stays readable (empty instruction)
  await page.locator('.mobile-tabbar .tabbar-btn', { hasText: 'Direct' }).click();
  await page.waitForTimeout(700);
  const applyInfo = await page.evaluate(() => {
    const btn = [...document.querySelectorAll('#directBody button')].find((b) => b.textContent.includes('Apply'));
    if (!btn) return null;
    const cs = getComputedStyle(btn);
    return { opacity: cs.opacity, color: cs.color, bg: cs.backgroundColor, disabled: (btn as HTMLButtonElement).disabled };
  });
  console.log('APPLY-STATE', JSON.stringify(applyInfo));
  await page.locator('.sheet-scrim').click({ force: true, position: { x: 20, y: 20 } });
  await page.waitForTimeout(500);

  // render via tabbar -> pill appears with status + cancel works
  await page.locator('.mobile-tabbar .tabbar-btn', { hasText: 'Render' }).click();
  await page.waitForTimeout(2200);
  const pill = page.locator('.mobile-jobpill');
  await expect(pill).toBeVisible();
  const pillText = await pill.innerText();
  console.log('JOB-PILL', pillText);
  await page.screenshot({ path: 'test-results/polish-phone-jobpill.png' });
  await pill.locator('.jp-cancel').click();
  await page.waitForTimeout(1800);
  await expect(pill).toBeHidden({ timeout: 10000 });
});
