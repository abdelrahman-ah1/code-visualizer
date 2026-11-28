import { test, expect } from '@playwright/test';
// Visualization plan D2: call / return / exception marks under the timeline jump to their step.
test.beforeEach(async ({ page }) => { await page.goto('/'); });
test('recursion: marks for each call and return; clicking one jumps there', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('03_recursion');
  await expect(page.locator('.tl-mark.call')).toHaveCount(3);
  await expect(page.locator('.tl-mark.return')).toHaveCount(3);
  await page.locator('.tl-mark.call').nth(2).click();
  await expect(page.locator('.frame-box')).toHaveCount(4);
  await expect(page.locator('.event-status')).toContainText('call');
});
test('exception example: one warning mark', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('09_exception');
  await expect(page.locator('.tl-mark.exception')).toHaveCount(1);
  await page.locator('.tl-mark.exception').click();
  await expect(page.getByTestId('wc-headline')).toContainText('raised ZeroDivisionError');
});
