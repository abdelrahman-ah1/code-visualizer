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

test('C++ gets a longer default time limit for more steps; a limit the reader picks stays', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('Language').selectOption('cpp');
  await expect(page.getByLabel('Time limit')).toHaveValue('5');
  await page.getByLabel('Event limit').selectOption('2000');
  await expect(page.getByLabel('Time limit')).toHaveValue('10');
  await page.getByLabel('Time limit').selectOption('2');
  await page.getByLabel('Event limit').selectOption('500');
  await expect(page.getByLabel('Time limit')).toHaveValue('2');
});

test('Cancel frees the run on this computer: two cancelled slow runs do not block a third', async ({ page }) => {
  test.setTimeout(60000);
  await page.goto('/');
  await expect(page.getByTestId('backend-state')).toContainText('Backend online');
  await page.getByLabel('Time limit').selectOption('10');
  const editor = page.getByLabel('Python source code');
  for (let i = 0; i < 2; i++) {                                     // the backend runs two at a time
    await editor.fill(`import time\ntime.sleep(30)\nprint(${i})\n`);
    await page.getByRole('button', { name: 'Run and record' }).click();
    await page.waitForTimeout(1200);                                  // the program is running on the backend now
    await page.getByRole('button', { name: 'Cancel' }).click();
    await expect(page.getByTestId('run-error')).toContainText('Cancelled');
  }
  await editor.fill('x = 1\nprint(x)\n');
  const started = Date.now();
  await page.getByRole('button', { name: 'Run and record' }).click();
  await expect(page.getByText(/Step 1 of \d+/)).toBeVisible({ timeout: 8000 });   // not "2 runs are already in progress"
  expect(Date.now() - started).toBeLessThan(8000);
});

test('Python can record 10,000 steps (sent compact); C++ offers at most 2,000', async ({ page }) => {
  test.setTimeout(60000);
  await page.goto('/');
  await expect(page.getByTestId('backend-state')).toContainText('Backend online');
  await page.getByLabel('Python source code').fill('t = 0\nfor i in range(6000):\n    t += i\n');
  await page.getByLabel('Event limit').selectOption('10000');
  await expect(page.getByLabel('Time limit')).toHaveValue('5');
  await page.getByRole('button', { name: 'Run and record' }).click();
  await expect(page.getByText('Step 1 of 10000')).toBeVisible({ timeout: 30000 });
  await page.reload();
  await page.getByLabel('Language').selectOption('cpp');
  await expect(page.getByLabel('Event limit').locator('option')).toHaveText(['500', '1000', '2000']);
});
