import { test, expect } from '@playwright/test';
import type { Page } from '@playwright/test';
// The details panel behaves like tabs: picking a tab only selects it, a separate button hides the panel, and tabs reached
// with the keyboard move with the arrow keys, Home and End. After a mouse click on a tab the arrow keys step the replay.
test.beforeEach(async ({ page }) => { await page.goto('/'); });
const step = (page: Page) => page.getByLabel('Step timeline');
const tab = (page: Page, name: string) => page.getByRole('tab', { name });

test('clicking the open tab keeps it open; Hide details folds the panel and a tab brings it back', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('05_alias');
  await expect(tab(page, 'Heap')).toHaveAttribute('aria-selected', 'true');
  await tab(page, 'Heap').click();
  await expect(page.getByRole('tabpanel')).toHaveCount(1);
  await page.getByRole('button', { name: 'Hide details' }).click();
  await expect(page.getByRole('tabpanel')).toHaveCount(0);
  await expect(page.getByTestId('details-toggle')).toHaveAttribute('aria-expanded', 'false');
  await tab(page, 'Call stack').click();
  await expect(page.getByRole('tabpanel')).toHaveCount(1);
  await expect(page.locator('.frame').first()).toBeVisible();
  await page.getByRole('button', { name: 'Hide details' }).click();
  await page.getByRole('button', { name: 'Show details' }).click();
  await expect(tab(page, 'Call stack')).toHaveAttribute('aria-selected', 'true');
});

test('keyboard: one tab stop, arrows, Home and End move between tabs without stepping', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('05_alias');
  await expect(page.locator('[role=tab][tabindex="0"]')).toHaveCount(1);
  await page.locator('.structure-scroll').focus();
  await page.keyboard.press('Tab');
  await expect(tab(page, 'Heap')).toBeFocused();
  await page.keyboard.press('ArrowRight');
  await expect(tab(page, 'Call stack')).toBeFocused();
  await expect(tab(page, 'Call stack')).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('End');
  await expect(tab(page, 'Findings')).toBeFocused();
  await page.keyboard.press('ArrowRight');                    // wraps around
  await expect(tab(page, 'Heap')).toBeFocused();
  await page.keyboard.press('ArrowLeft');
  await expect(tab(page, 'Findings')).toBeFocused();
  await expect(step(page)).toHaveValue('0');                  // the replay did not move
});

test('after a mouse click on a tab, the arrow keys step the replay', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('05_alias');
  await tab(page, 'Call stack').click();
  await page.keyboard.press('ArrowRight');
  await expect(step(page)).toHaveValue('1');
  await expect(tab(page, 'Call stack')).toHaveAttribute('aria-selected', 'true');
});
