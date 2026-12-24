import { test, expect } from '@playwright/test';

test('projects -> editor -> select clip -> play -> export dialog', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Projects' })).toBeVisible();
  const firstCard = page.locator('.glass-card').first();
  await expect(firstCard).toBeVisible({ timeout: 15_000 });

  await firstCard.getByRole('button', { name: 'Open' }).click();

  // Editor shell regions
  await expect(page.locator('#timeline')).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('#center')).toBeVisible();
  await expect(page.locator('#right')).toBeVisible();

  // Timeline clip exists and selects into the Clip inspector
  const clip = page.locator('.it.clip').first();
  await expect(clip).toBeVisible();
  await clip.click();
  await expect(page.locator('#inspBody')).toContainText('Timing');

  // If the opened project has no built proxy yet, build it via the Media tab button.
  const buildPreview = page.getByRole('button', { name: 'Build preview' });
  if (await buildPreview.isVisible().catch(() => false)) {
    await buildPreview.click();
    await expect(buildPreview).toBeHidden({ timeout: 120_000 });
  }

  // Playback actually runs (video element unpaused)
  await page.getByRole('button', { name: 'Play', exact: true }).click();
  await page.waitForFunction(() => {
    const v = document.querySelector<HTMLVideoElement>('#vA.on, #vR.on');
    return !!v && !v.paused && v.readyState >= 2;
  }, null, { timeout: 15_000 });
  await page.getByRole('button', { name: 'Pause', exact: true }).click();

  // Export dialog opens with presets
  await page.locator('#rFinal').click();
  const dialog = page.getByRole('dialog', { name: 'Export' });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('Shorts');
  await dialog.getByRole('button', { name: 'Close' }).click();
  await expect(dialog).toBeHidden();

  expect(errors).toEqual([]);
});
