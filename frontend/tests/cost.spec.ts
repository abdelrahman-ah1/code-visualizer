import { test, expect } from '@playwright/test';
import { mkdirSync } from 'node:fs';
// The Cost tab and the line counts in the source, in a real browser.
const SHOTS = process.env.SHOTS_DIR || 'test-results/screens';
mkdirSync(SHOTS, { recursive: true });
test.beforeEach(async ({ page }) => { await page.goto('/'); });

test('naive fib(5): the Cost tab counts calls and repeats, and the source shows how often each line ran', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.getByRole('button', { name: 'Explore recursion tree example' }).click();
  await page.getByRole('tab', { name: 'Cost' }).click();
  await page.getByRole('button', { name: 'Last', exact: true }).click();
  await expect(page.getByTestId('cost-stats')).toContainText('15 calls · deepest nesting 5');
  await expect(page.getByTestId('cost-repeat')).toHaveText('fib was called 15 times with only 6 different arguments: 9 calls repeated work already done. '
    + 'If fib has no side effects, remembering its results (memoization) would avoid them.');
  const fibRow = page.getByTestId('cost-functions').getByRole('row', { name: /^fib/ });
  await expect(fibRow.getByRole('cell')).toHaveText(['15', '6', '5', '30']);    // calls, different arguments, deepest, lines run
  await expect(page.getByTestId('cost-hottest').locator('li').first()).toContainText('15× line 2');
  // Counts in the source, from the Cost tab's button or the Source panel's own toggle.
  await page.getByTestId('cost-show-counts').click();
  await expect(page.getByTestId('toggle-counts')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('count-2')).toHaveText('15×');
  await expect(page.getByTestId('count-4')).toHaveText('7×');
  await page.locator('.source-panel').screenshot({ path: `${SHOTS}/cost-source-counts.png` });
  await page.locator('.cost').screenshot({ path: `${SHOTS}/cost-tab.png` });
  // Counts follow the step: at the first step nothing has run yet.
  await page.getByRole('button', { name: 'First', exact: true }).click();
  await expect(page.getByTestId('count-2')).toHaveText('');
  await page.getByTestId('toggle-counts').click();
  await expect(page.getByTestId('count-2')).toHaveCount(0);
});

test('a recording that stopped early says its counts cover only the recorded part', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('10_timeout');
  await page.getByRole('tab', { name: 'Cost' }).click();
  await expect(page.getByTestId('cost-partial')).toBeVisible();
});
