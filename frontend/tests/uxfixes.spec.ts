import { test, expect } from '@playwright/test';
import type { Page } from '@playwright/test';
// Fixes from the UI review: hints inside the details tabs, arrow keys after a click, links into the Heap tab, each
// language's own null word, step controls that stay on screen, and an editor that matches the recording.
test.beforeEach(async ({ page }) => { await page.goto('/'); });
const step = (page: Page) => page.getByLabel('Step timeline');
const load = (page: Page, name: string) => page.getByLabel('Example trace').selectOption(name);

test('hints inside the details tabs are shown', async ({ page }) => {
  await load(page, '05_alias');
  await page.getByRole('tab', { name: 'Findings' }).click();
  await expect(page.getByText('No findings for this recording.')).toBeVisible();
  await page.getByRole('tab', { name: 'Watch' }).click();
  await expect(page.getByText('Add a variable name to follow it')).toBeVisible();
  await page.getByLabel('Watch expression').fill('b');
  await page.getByRole('button', { name: 'Add watch' }).click();
  await expect(page.getByTestId('watch-row').getByText(/Changes at \d+ steps?|Never changes/)).toBeVisible();
});

test('C++ findings: one error reads "1 error", and the run-twice note is visible', async ({ page }) => {
  await load(page, 'cpp_06_use_after_free');
  await expect(page.getByTestId('diagnostics').locator('h2 small')).toHaveText('1 error · 0 warnings');
  await expect(page.getByTestId('twice-note')).toBeVisible();
});

test('arrow keys step after a click on a line number or the diagram, and scroll the diagram after Tab', async ({ page }) => {
  await load(page, '12_linked_list_insert');
  await page.getByRole('button', { name: 'Breakpoint on line 8' }).click();
  await page.keyboard.press('ArrowRight');
  await expect(step(page)).toHaveValue('1');
  await page.locator('.structure-scroll').click();
  await expect(page.locator('.structure-scroll')).toBeFocused();
  await page.keyboard.press('ArrowRight');
  await expect(step(page)).toHaveValue('2');
  // Reached with Tab, the diagram keeps the arrow keys for scrolling, as before.
  await page.getByRole('button', { name: '100%' }).focus();
  await page.keyboard.press('Tab');
  await expect(page.locator('.structure-scroll')).toBeFocused();
  await page.keyboard.press('ArrowRight');
  await expect(step(page)).toHaveValue('2');
});

test('a reference in the Call stack tab opens the object in the Heap tab', async ({ page }) => {
  await load(page, '05_alias');
  await page.getByRole('button', { name: 'Last', exact: true }).click();
  await page.getByRole('tab', { name: 'Call stack' }).click();
  await page.locator('.frame a.ref').first().click();
  await expect(page.getByRole('tab', { name: 'Heap' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('.heap-node:focus')).toHaveCount(1);
});

test('Python values read None, C++ values read null', async ({ page }) => {
  await load(page, '05_alias');
  await page.getByRole('button', { name: 'Last', exact: true }).click();
  await expect(page.locator('.event-status')).toContainText('Recorded return value: None');
  await load(page, '12_linked_list_insert');
  await step(page).fill('12');                      // o1 = Node(4) exists, its next is None; Heap is the open tab
  await expect(page.locator('.heap-node').filter({ hasText: 'next' }).first()).toContainText('None');
  await expect(page.locator('.heap-node', { hasText: 'null' })).toHaveCount(0);
  await load(page, 'cpp_04_binary_tree_insert');     // opens on Findings (it reports leaks)
  await page.getByRole('button', { name: 'Last', exact: true }).click();
  await page.getByRole('tab', { name: 'Heap' }).click();
  await expect(page.locator('.heap-node', { hasText: 'null' }).first()).toBeVisible();
  await expect(page.locator('.heap-node', { hasText: 'None' })).toHaveCount(0);
});

test('the fixture menu puts the program in the editor, but never over code the reader typed', async ({ page }) => {
  await load(page, 'cpp_06_use_after_free');
  await expect(page.getByLabel('Language')).toHaveValue('cpp');
  await page.getByRole('button', { name: 'Edit code' }).click();             // the editor folds away when a recording opens
  await expect(page.getByLabel('C++ source code')).toHaveValue(/delete n;/);
  await expect(page.getByTestId('editor-differs')).toHaveCount(0);
  await page.getByLabel('C++ source code').fill('// my own program\n');
  await expect(page.getByTestId('stale-note')).toBeVisible();
  await load(page, '05_alias');
  await page.getByRole('button', { name: 'Edit code' }).click();
  await expect(page.getByLabel('C++ source code')).toHaveValue('// my own program\n');
  await expect(page.getByTestId('editor-differs')).toBeVisible();
  await page.getByTestId('editor-differs').getByRole('button', { name: 'Put this program in the editor' }).click();
  await expect(page.getByLabel('Python source code')).toHaveValue(/b\.append\(2\)/);
  await expect(page.getByTestId('editor-differs')).toHaveCount(0);
  await expect(page.getByTestId('stale-note')).toHaveCount(0);
});

test('the step controls stay on screen while the page scrolls', async ({ page }) => {
  await load(page, '12_linked_list_insert');
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await expect(page.getByRole('button', { name: 'Next', exact: true })).toBeInViewport();
});
