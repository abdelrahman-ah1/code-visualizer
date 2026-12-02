import { test, expect } from '@playwright/test';
import type { Page } from '@playwright/test';
import { mkdirSync } from 'node:fs';
// The growth estimate end to end: real counting runs through the local backend at growing sizes, then the verdict.
const SHOTS = process.env.SHOTS_DIR || 'test-results/screens';
mkdirSync(SHOTS, { recursive: true });
test.beforeEach(async ({ page }) => { await page.goto('/'); await expect(page.getByTestId('backend-state')).toContainText('Backend online'); });

async function measure(page: Page) {
  await page.getByRole('tab', { name: 'Cost' }).click();
  await page.getByTestId('growth-run').click();
  await expect(page.getByTestId('growth-verdict')).toBeVisible({ timeout: 80000 });
}

test('naive fib: the number in fib(5) is the input size, and the work grows exponentially, about 1.62 per step', async ({ page }) => {
  test.setTimeout(100000);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.getByRole('button', { name: 'Explore recursion tree example' }).click();
  await page.getByRole('tab', { name: 'Cost' }).click();
  await expect(page.getByLabel('Input size')).toHaveValue('0');
  await expect(page.getByLabel('Input size').locator('option').first()).toHaveText('line 6: 5 in answer = fib(5)');
  await page.getByTestId('growth-run').click();
  await expect(page.getByTestId('growth-verdict')).toBeVisible({ timeout: 80000 });
  await expect(page.getByTestId('growth-verdict')).toContainText(/grow like exponential \(about 1\.6\dⁿ\)/);
  await expect(page.getByTestId('growth-verdict')).toContainText(/Each \+1 to n multiplies the lines run by about ×1\.6/);
  expect(await page.getByTestId('growth-table').locator('tbody tr').count()).toBeGreaterThanOrEqual(8);
  await expect(page.getByTestId('growth-chart')).toBeVisible();
  // fib's counts span far more than a hundredfold, so the chart opens on a log scale (an exponential is a straight
  // line there); the reader can switch it to linear and back.
  await expect(page.getByTestId('growth-chart')).toHaveAttribute('data-scale', 'log');
  await page.getByTestId('growth-log').click();
  await expect(page.getByTestId('growth-chart')).toHaveAttribute('data-scale', 'linear');
  await page.getByTestId('growth-log').click();
  await page.getByRole('button', { name: 'Calls', exact: true }).click();          // the same verdict counting calls
  await expect(page.getByTestId('growth-verdict')).toContainText('calls grow like exponential');
  await page.getByRole('button', { name: 'Lines run', exact: true }).click();
  await page.getByTestId('growth-chart').scrollIntoViewIfNeeded();
  await page.getByTestId('growth-chart').screenshot({ path: `${SHOTS}/growth-fib-chart.png` });
});

test('a single loop grows linearly', async ({ page }) => {
  test.setTimeout(100000);
  await page.getByLabel('Example trace').selectOption('02_loop');     // total = 0; for i in range(3): total += i
  await measure(page);
  await expect(page.getByTestId('growth-verdict')).toContainText('grow like n (linear)');
  await expect(page.getByTestId('growth-verdict')).toContainText(/Doubling n from \d+ to \d+ multiplied the lines run by ×2\.0/);
});

test('C++: recursive factorial grows linearly, counted with the compiler\'s own counters', async ({ page }) => {
  test.setTimeout(100000);
  await page.getByLabel('Example trace').selectOption('cpp_03_recursion');   // int r = fact(4);
  await page.getByRole('tab', { name: 'Cost' }).click();
  await expect(page.getByLabel('Input size').locator('option').first()).toContainText('4 in int r = fact(4);');
  await page.getByTestId('growth-run').click();
  await expect(page.getByTestId('growth-verdict')).toBeVisible({ timeout: 80000 });
  await expect(page.getByTestId('growth-verdict')).toContainText('grow like n (linear)');
});
