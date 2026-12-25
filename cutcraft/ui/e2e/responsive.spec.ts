import { test, expect } from '@playwright/test';

const DEVICES = [
  { name: 'phone-390', width: 390, height: 844 },
  { name: 'tablet-768', width: 768, height: 1024 },
  { name: 'tv-2560', width: 2560, height: 1440 },
];

for (const d of DEVICES) {
  test(`responsive ${d.name}`, async ({ page }) => {
    await page.setViewportSize({ width: d.width, height: d.height });
    await page.goto('/');
    await page.locator('.project-card').first().waitFor({ timeout: 15000 }).catch(() => {});
    await page.screenshot({ path: `test-results/responsive-${d.name}-projects.png` });
    await page.evaluate(() => sessionStorage.setItem('cc-booted', '1'));
    await page.goto('/projects/proj_bc719e89');
    await page.locator('#timeline').waitFor({ timeout: 15000 }).catch(() => {});
    await page.waitForTimeout(1800);
    await page.screenshot({ path: `test-results/responsive-${d.name}-editor.png` });
    const overflow = await page.evaluate(() => ({
      docScrollW: document.documentElement.scrollWidth,
      innerW: window.innerWidth,
      labelW: document.querySelector('.tlabel')?.getBoundingClientRect().width ?? -1,
    }));
    expect(overflow.docScrollW).toBeLessThanOrEqual(overflow.innerW + 1); // no horizontal page overflow
    if (d.name === 'phone-390') expect(overflow.labelW).toBeLessThan(98); // narrow gutter on phones
    await expect(page.locator('#tPlay')).toBeVisible(); // transport reachable at every size
  });
}
