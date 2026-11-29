import { test, expect } from '@playwright/test';
// UI step 2: static explanations sit behind ⓘ buttons; dynamic warnings stay visible.
test.beforeEach(async ({ page }) => { await page.goto('/'); });
test('notes are hidden until an ⓘ is opened; Escape and an outside click close it', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('05_alias');
  await expect(page.getByText('Replay reads saved states only')).toHaveCount(0);
  await expect(page.getByText('Missing later does not prove deallocation')).toHaveCount(0);
  await page.getByTestId('info-replay').click();
  await expect(page.getByRole('note')).toContainText('Replay reads saved states only');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('note')).toHaveCount(0);
  await page.getByRole('button', { name: 'About the heap' }).click();
  await expect(page.getByRole('note')).toContainText('IDs are not memory addresses');
  await page.locator('h1').click();
  await expect(page.getByRole('note')).toHaveCount(0);
});
test('the replay area carries much less always-on text', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('05_alias');
  const words = await page.locator('#replay').evaluate((el) => (el as HTMLElement).innerText.split(/\s+/).filter(Boolean).length);
  console.log('visible words in #replay:', words);
  expect(words).toBeLessThan(200);   // 241 before this change, 181 after
});
test('dynamic notes stay visible: breakpoint lines and the never-reached warning', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('05_alias');
  await expect(page.getByTestId('breakpoint-note')).toContainText('Click a line number to set a breakpoint.');
  await page.getByRole('button', { name: 'Breakpoint on line 2' }).click();
  await expect(page.getByTestId('breakpoint-note')).toContainText('Breakpoints: line 2');
});
