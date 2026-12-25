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
    await page.evaluate(() => sessionStorage.setItem('cc-booted', '1')); // dismiss boot splash for layout shots
    await page.reload();
    await page.locator('.project-card').first().waitFor({ timeout: 15000 }).catch(() => {});
    await page.screenshot({ path: `test-results/responsive-${d.name}-projects.png` });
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
    if (d.name !== 'phone-390') {
      const headerH = await page.locator('header').evaluate((el) => el.getBoundingClientRect().height);
      expect(headerH).toBeLessThan(60); // desktop/tablet header stays one compact row
    }
    if (d.name === 'phone-390') expect(overflow.labelW).toBeLessThan(98); // narrow gutter on phones
    await expect(page.locator('#tPlay')).toBeVisible(); // transport reachable at every size

    if (d.name === 'phone-390') {
      // CapCut-style mobile shell: bottom tab bar opens bottom sheets.
      await expect(page.locator('.mobile-tabbar')).toBeVisible();
      await expect(page.locator('.tb-mobile')).toBeVisible();
      await page.locator('.mobile-tabbar .tabbar-btn', { hasText: 'Media' }).click();
      await page.waitForTimeout(600);
      const sheet = await page.evaluate(() => {
        const el = document.getElementById('left');
        const r = el?.getBoundingClientRect();
        return { open: document.body.classList.contains('ui-left-open'), bottom: r ? Math.round(r.bottom) : -1, h: window.innerHeight };
      });
      expect(sheet.open).toBe(true);
      expect(Math.abs(sheet.bottom - sheet.h)).toBeLessThanOrEqual(2); // sheet anchored to viewport bottom
      await page.locator('.sheet-scrim').click({ force: true });
      await page.waitForTimeout(500);
      const closed = await page.evaluate(() => !document.body.classList.contains('ui-left-open'));
      expect(closed).toBe(true);
    } else {
      await expect(page.locator('.mobile-tabbar')).toBeHidden();
    }
  });
}
