import { test, expect } from '@playwright/test';
import { mkdirSync } from 'node:fs';
// The recursion tree in a real browser: it grows as you step, highlights the stack, marks repeats, and jumps on click.
const SHOTS = process.env.SHOTS_DIR || 'test-results/screens';
mkdirSync(SHOTS, { recursive: true });
test.beforeEach(async ({ page }) => { await page.goto('/'); });

test('naive fib(5): the tree opens by itself, grows while stepping, and repeated calls are dashed', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.getByRole('button', { name: 'Explore recursion tree example' }).click();
  await expect(page.getByRole('tab', { name: 'Call tree' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByTestId('calltree-summary')).toHaveText('15 calls · 5 levels deep · 9 repeated');
  await expect(page.locator('.ct-node')).toHaveCount(1);                       // first step: only the program has started
  await page.getByRole('button', { name: 'Last', exact: true }).click();
  await expect(page.locator('.ct-node')).toHaveCount(16);                      // the program and its 15 calls
  await expect(page.locator('.ct-node.repeat')).toHaveCount(9);
  await expect(page.getByTestId('call-1-result')).toHaveText('→ 5');          // fib(5)
  await page.screenshot({ path: `${SHOTS}/calltree-fib-end.png`, fullPage: false });
  // Jump into the middle: clicking a call goes to its step, and that call becomes the current one.
  await page.locator('.ct-node.repeat').first().click();
  const current = page.locator('.ct-node.current');
  await expect(current).toHaveCount(1);
  await expect(page.getByTestId('calltree-current')).toContainText('fib(n=');
  await expect(page.locator('.ct-node.active')).not.toHaveCount(0);          // its callers stay highlighted
  await page.getByTestId('calltree-whole').click();                          // show the calls not made yet, faintly
  await expect(page.locator('.ct-node')).toHaveCount(16);
  await expect(page.locator('.ct-node.future')).not.toHaveCount(0);
  await page.locator('.calltree').screenshot({ path: `${SHOTS}/calltree-fib-middle.png` });
});

test('the call tree works from the keyboard and in the simple view, and a program without calls says so', async ({ page }) => {
  await page.getByRole('button', { name: 'Explore C++ tree example' }).click();     // insert() calls itself, and leaks
  await expect(page.getByRole('tab', { name: 'Findings' })).toHaveAttribute('aria-selected', 'true');   // findings still come first
  await page.getByRole('tab', { name: 'Call tree' }).click();
  await page.getByRole('button', { name: 'Last', exact: true }).click();
  await page.getByTestId('toggle-simple').click();
  await expect(page.locator('.ct-node .ct-call').filter({ hasText: 'insert(r=a T' }).first()).toBeVisible();
  await page.locator('.ct-node').nth(1).focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('.ct-node').nth(1)).toHaveAttribute('data-state', 'current');
  await page.getByTestId('toggle-simple').click();
  await page.getByLabel('Example trace').selectOption('05_alias');
  await expect(page.getByRole('tab', { name: 'Heap' })).toHaveAttribute('aria-selected', 'true');   // no recursion: Heap stays first
  await page.getByRole('tab', { name: 'Call tree' }).click();
  await expect(page.getByTestId('calltree-empty')).toHaveText('This recording calls no functions.');
});

test('phone width, light theme: the tree scrolls inside its panel, never the page', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: 'Explore recursion tree example' }).click();
  await page.getByRole('button', { name: 'Dark mode' }).or(page.getByRole('button', { name: 'Light mode' })).click();
  await page.getByRole('button', { name: 'Last', exact: true }).click();
  await expect(page.locator('.ct-node')).toHaveCount(16);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  await page.locator('.calltree').screenshot({ path: `${SHOTS}/calltree-phone-light.png` });
});
