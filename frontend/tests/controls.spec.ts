import { test, expect } from '@playwright/test';
// Fewer equal-weight buttons: Next is the main action, breakpoint jumps appear only when a breakpoint stops somewhere,
// and the three save actions sit in one "Save or share" menu with a line on each.
test.beforeEach(async ({ page }) => { await page.goto('/'); });

test('Next carries the accent; First and Last are compact; breakpoint jumps appear with a breakpoint', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('12_linked_list_insert');
  await expect(page.getByRole('button', { name: 'Next', exact: true })).toHaveClass(/primary/);
  await expect(page.getByRole('button', { name: 'Play', exact: true })).not.toHaveClass(/primary/);
  await expect(page.getByRole('button', { name: 'First', exact: true })).toHaveAttribute('title', 'First step');
  await expect(page.getByRole('group', { name: 'Breakpoints' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Breakpoint on line 8' }).click();
  await expect(page.getByRole('group', { name: 'Breakpoints' })).toBeVisible();
  await page.getByRole('button', { name: 'Next breakpoint' }).click();
  await expect(page.getByTestId('breakpoint-hit')).toHaveText('Breakpoint · line 8');
});

test('Save or share opens a short list, explains each action and what a file contains; Escape closes it', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('05_alias');
  const menu = page.getByRole('button', { name: 'Save or share' });
  await expect(page.getByRole('button', { name: 'Export session (.html)' })).toHaveCount(0);
  await menu.click();
  await expect(menu).toHaveAttribute('aria-expanded', 'true');
  await expect(page.getByRole('button', { name: 'Export session (.html)' })).toBeVisible();
  await expect(page.locator('.export-options')).toContainText('replays offline');
  await expect(page.locator('.export-options')).toContainText('Anyone who gets the file can read all of it');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: 'Export session (.html)' })).toHaveCount(0);
  await expect(menu).toBeFocused();
  await menu.click();
  await page.locator('h1').click();                               // a click elsewhere closes it too
  await expect(page.locator('.export-options')).toHaveCount(0);
});
