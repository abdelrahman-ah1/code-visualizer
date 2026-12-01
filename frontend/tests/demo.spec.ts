import { test, expect } from '@playwright/test';
import type { Page } from '@playwright/test';
// docs/DEMO.md, step by step. Each test is one demo and checks the "you should see" lines written there, so the
// demo script cannot drift from what the app does. Keep the two in step: change a demo, change its test.
test.beforeEach(async ({ page }) => { await page.goto('/'); });
const changes = (page: Page) => page.getByTestId('what-changed');
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const summaries = (page: Page) => page.getByTestId('lane-summaries');

test('Demo 1: two names, one list', async ({ page }) => {
  await page.getByRole('button', { name: 'Explore alias example' }).click();
  await button(page, 'Last').click();
  await expect(changes(page)).toContainText('list o1 grew from 1 to 2 items (added 2)');
  await expect(page.locator('[data-testid^="box-"]')).toHaveCount(1);              // one list...
  await expect(page.locator('path.var-arrow[data-to="o1"]')).toHaveCount(2);       // ...and an arrow from each name
  await button(page, 'Previous').click();
  await expect(changes(page)).toContainText('b now refers to list o1');
  await page.getByTestId('toggle-simple').click();
  await expect(changes(page)).toContainText('b now refers to the same list as a');
  await page.getByTestId('toggle-simple').click();
});

test('Demo 2: a linked list, a breakpoint and a cycle', async ({ page }) => {
  await page.getByRole('button', { name: 'Explore linked list example' }).click();
  await page.getByRole('button', { name: 'Breakpoint on line 8' }).click();
  await page.getByLabel('Next breakpoint').click();
  await expect(page.getByTestId('breakpoint-hit')).toHaveText('Breakpoint · line 8');
  await expect(summaries(page)).toContainText('1 (head) → 2 (prev) → 4 → None');
  await button(page, 'Next').click();
  await expect(changes(page)).toContainText('o2.next now points to Node o4 (was o1)');
  await expect(summaries(page)).toContainText('1 (head) → 2 (prev) → 3 (new) → 4 → None');
  await button(page, 'Last').click();
  await expect(summaries(page)).toContainText('4 (tail) → 10 (head) → 2 (prev) → 3 (new) → back to 4');
});

test('Demo 3: record your own program, then follow it with a breakpoint and a watch', async ({ page }) => {
  test.setTimeout(60000);
  await expect(page.getByTestId('backend-state')).toContainText('Backend online');
  await page.getByLabel('Example program').selectOption('18_fibonacci_memo');
  await page.getByRole('button', { name: 'Run and record' }).click();
  await expect(page.getByText(/Event 1 of \d+/)).toBeVisible({ timeout: 30000 });
  await page.getByRole('button', { name: 'Breakpoint on line 9' }).click();
  await page.getByRole('tab', { name: 'Watch' }).click();
  await page.getByLabel('Watch expression').fill('result');
  await page.getByRole('button', { name: 'Add watch' }).click();
  await page.getByLabel('Next breakpoint').click();
  const value = page.getByTestId('watch-value');
  const seen: string[] = [];
  for (let k = 0; k < 7; k++) {
    await expect(page.getByTestId('breakpoint-hit')).toHaveText('Breakpoint · line 9');
    seen.push((await value.textContent())!.trim());
    if (k < 6) await page.getByLabel('Next breakpoint').click();
  }
  expect(seen).toEqual(['1', '2', '3', '5', '8', '13', '21']);
  await button(page, 'Last').click();
  await expect(page.getByTestId('stdout')).toHaveText('21\n');
});

test('Demo 4: a C++ use after free, found and explained', async ({ page }) => {
  await page.getByRole('button', { name: 'Explore C++ memory example' }).click();
  const findings = page.getByTestId('diagnostics');
  await expect(findings).toContainText('Memory used after it was freed');
  await expect(findings).toContainText('freed on line 5, allocated on line 4');
  await button(page, 'Next').click(); await button(page, 'Next').click();   // Event 3 of 5: the step after `delete n;`
  await expect(page.getByText('Event 3 of 5')).toBeVisible();
  await expect(changes(page)).toContainText('Node o1 was freed (delete). Pointers to it are now dangling');
  await expect(page.getByTestId('box-o1')).toContainText('(freed)');
});
