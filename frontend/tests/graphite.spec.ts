// Graphite screens: Findings quotes the lines a finding names and jumps to the step; the editor flags Start at line.
import { test, expect } from '@playwright/test';

test('a use-after-free finding quotes the three lines involved and goes to the step that reads freed memory', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Explore C++ memory example' }).click();
  const lines = page.getByRole('list', { name: 'The lines involved' });
  await expect(lines.getByRole('listitem')).toHaveText([/^4\s*Node\* n = new Node\{1, nullptr\};\s*made$/, /^5\s*delete n;\s*freed$/, /^6.*used after free$/]);
  await page.getByRole('button', { name: 'Go to the step on line 6' }).click();
  await expect(page.locator('.code-line[aria-current="step"] .line-number')).toHaveText('6');
});

test('the editor flags the line recording will start at', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('Python source code').fill('a = 1\nb = 2\nc = 3\n');
  await expect(page.locator('.gutter-mark')).toHaveCount(0);
  await page.getByTestId('start-line').fill('2');
  await expect(page.locator('.gutter-mark')).toHaveText('2');
  await page.getByTestId('start-line').fill('');
  await expect(page.locator('.gutter-mark')).toHaveCount(0);
});
