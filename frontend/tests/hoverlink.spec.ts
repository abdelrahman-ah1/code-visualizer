import { test, expect } from '@playwright/test';
// UI step 4: hovering a variable or an object links the frames column, the diagram and the source.
test.beforeEach(async ({ page }) => { await page.goto('/'); });
test('hovering variable b highlights the shared list, both rows that point at it, and the lines using a and b', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('05_alias');
  await page.getByRole('button', { name: 'Last', exact: true }).click();
  await page.getByTestId('var-0-b').locator('.frame-name').hover({ timeout: 5000 });
  await expect(page.getByTestId('structure-svg')).toHaveAttribute('data-hl', 'o1');
  const stroke = await page.locator('[data-testid="box-o1"] .cell-box').first().evaluate((e) => getComputedStyle(e).strokeWidth);
  expect(stroke).toBe('3px');
  const rowFill = (n: string) => page.getByTestId(`var-0-${n}`).locator('.frame-row-bg').evaluate((e) => getComputedStyle(e).fill);
  expect(await rowFill('a')).not.toBe('none');
  expect(await rowFill('a')).not.toBe('rgba(0, 0, 0, 0)');
  // Source: "a = [1]", "b = a" and "b.append(2)" mention a or b; all three lines are marked.
  await expect(page.locator('.code-line.linked')).toHaveCount(3);
  await page.locator('h1').hover();
  await expect(page.locator('.code-line.linked')).toHaveCount(0);
  await expect(page.getByTestId('structure-svg')).not.toHaveAttribute('data-hl', /.+/);
});
test('hovering an object box highlights the variables that refer to it', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('12_linked_list_insert');
  await page.getByRole('button', { name: 'Last', exact: true }).click();
  const head = await page.getByTestId('var-0-head').getAttribute('data-target');
  await page.getByTestId(`box-${head}`).locator('.node-box').hover();
  await expect(page.getByTestId('structure-svg')).toHaveAttribute('data-hl', head!);
  await expect(page.locator('.code-line.linked').first()).toBeVisible();
  const lines = await page.locator('.code-line.linked code').allTextContents();
  expect(lines.every((t) => /\bhead\b/.test(t))).toBe(true);
});
