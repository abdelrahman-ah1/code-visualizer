// C++ pointers into an array end on the cell they point at (a `cell` on the reference), not on the array as a whole.
import { test, expect } from '@playwright/test';
import type { Page } from '@playwright/test';

async function record(page: Page, source: string) {
  await page.goto('/');
  await expect(page.getByTestId('backend-state')).toContainText('Backend online');
  await page.getByLabel('Language').selectOption('cpp');
  await page.getByLabel('C++ source code').fill(source);
  await page.getByRole('button', { name: 'Run and record' }).click();
  await expect(page.getByText(/Step 1 of \d+/)).toBeVisible({ timeout: 30000 });
  await page.getByRole('button', { name: 'Last', exact: true }).click();
  await page.waitForTimeout(500);
}
// Which cell of `box-<id>` (counting from 0) is horizontally under the end of the arrow `selector`.
const cellUnderEnd = (page: Page, selector: string, id: string) => page.evaluate(([sel, box]) => {
  const p = document.querySelector(sel) as SVGPathElement, m = p.getScreenCTM()!, q = p.getPointAtLength(p.getTotalLength());
  const end = new DOMPoint(q.x, q.y).matrixTransform(m);
  const cells = [...document.querySelectorAll(`[data-testid="box-${box}"] .cell-box`)].map((r) => r.getBoundingClientRect());
  return cells.findIndex((c) => end.x >= c.left && end.x <= c.right);
}, [selector, id] as const);

test('a variable pointing at a[3] ends its arrow on cell 3, and the summary says so', async ({ page }) => {
  await record(page, 'int main() {\n    int a[5] = {5, 3, 8, 1, 9};\n    int* p = &a[3];\n    *p = 4;\n    return 0;\n}\n');
  await expect(page.getByTestId('lane-summaries')).toContainText('[5, 3, 8, 4, 9] (p at cell 3)');
  const to = await page.locator('[data-name="p"]').getAttribute('data-target');
  expect(await cellUnderEnd(page, '[data-testid$=":p"] path.var-arrow, path.var-arrow[data-from$=":p"]', to!)).toBe(3);
});

test('a struct field pointing into its own array field ends on that cell', async ({ page }) => {
  await record(page, 'struct Buffer { int data[4]; int* cur; };\nint main() {\n    Buffer b{{7, 8, 9, 10}, nullptr};\n    b.cur = &b.data[1];\n    return 0;\n}\n');
  const arrows = page.locator('path.arrow');
  await expect(arrows).toHaveCount(2);                                   // b.data to the array, b.cur to cell 1
  const to = await arrows.first().getAttribute('data-to');
  const cells = await Promise.all([0, 1].map((i) => page.evaluate(([n, box]) => {
    const p = document.querySelectorAll('path.arrow')[n] as SVGPathElement, m = p.getScreenCTM()!, q = p.getPointAtLength(p.getTotalLength());
    const end = new DOMPoint(q.x, q.y).matrixTransform(m);
    return [...document.querySelectorAll(`[data-testid="box-${box}"] .cell-box`)].map((r) => r.getBoundingClientRect()).findIndex((c) => end.x >= c.left && end.x <= c.right);
  }, [i, to] as const)));
  expect(cells).toContain(1);
});
