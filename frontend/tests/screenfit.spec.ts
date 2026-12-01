import { test, expect } from '@playwright/test';
import type { Page } from '@playwright/test';
// The replay gets the screen at every width: any load folds the editor and scrolls to the replay, two columns from
// 900px, one column below with the diagram right after the source, and on a phone the main step buttons stay at the
// bottom of the screen wherever the page is scrolled.
const box = async (page: Page, sel: string) => (await page.locator(sel).first().boundingBox())!;
async function open(page: Page, w: number, h: number) {
  await page.setViewportSize({ width: w, height: h });
  await page.goto('/');
  await page.getByRole('button', { name: 'Explore linked list example' }).click();
  await expect(page.getByText(/^Step 1 of \d+$/)).toBeVisible();
}

test('an example card folds the editor, compacts the title and scrolls the replay to the top of the screen', async ({ page }) => {
  await open(page, 1440, 900);
  await expect(page.locator('.editor')).toHaveCount(0);
  await expect(page.locator('.subtitle')).toBeHidden();
  expect(Math.abs((await box(page, '.replay-root')).y)).toBeLessThan(2);
  // The recording's name and Save or share are the replay's first row, so they are on screen with it.
  await expect(page.locator('.replay-root .recording-bar')).toContainText('12_linked_list_insert');
  for (const sel of ['.recording-bar', '.sticky-bar', '.source-panel', '.structures', '.tabs-row']) {
    const b = await box(page, sel); expect(b.y + b.height, sel).toBeLessThanOrEqual(901);
  }
});

test('two columns at 1024x768', async ({ page }) => {
  await open(page, 1024, 768);
  const src = await box(page, '.source-panel'), str = await box(page, '.structures');
  expect(src.x + src.width).toBeLessThanOrEqual(str.x + 1);
  expect(Math.abs(src.y - str.y)).toBeLessThan(4);
});

test('one column below 900px: the diagram comes right after the source', async ({ page }) => {
  await open(page, 800, 1000);
  const src = await box(page, '.source-panel'), str = await box(page, '.structures'), wc = await box(page, '.what-changed');
  expect(str.y).toBeGreaterThan(src.y + src.height - 1);
  expect(wc.y).toBeGreaterThan(str.y + str.height - 1);
});

test('phone: the step bar stays at the bottom of the screen while the diagram is in view', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await page.getByRole('button', { name: 'Explore linked list example' }).click();
  await page.locator('.structures').scrollIntoViewIfNeeded();
  const next = page.getByRole('button', { name: 'Next', exact: true });
  await expect(next).toBeInViewport();
  expect((await next.boundingBox())!.y).toBeGreaterThan(844 - 80);
  await next.click(); await next.click();
  await expect(page.locator('.step-count')).toHaveText(/^3\/\d+$/);
  await expect(page.locator('.structures')).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
});
