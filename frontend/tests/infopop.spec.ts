import { test, expect } from '@playwright/test';
// ⓘ notes on a phone: every note opens fully on screen, and none of them makes the page scroll sideways.
test('at 390 px wide every ⓘ note stays on screen without sideways page scroll', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await page.getByLabel('Example trace').selectOption('05_alias');
  await page.getByRole('button', { name: 'Last', exact: true }).click();
  const buttons = page.locator('.info-button');
  const n = await buttons.count();
  expect(n).toBeGreaterThan(3);
  let checked = 0, nearRight = 0;
  for (let i = 0; i < n; i++) {
    const b = buttons.nth(i);
    if (!(await b.isVisible())) continue;
    await b.scrollIntoViewIfNeeded();
    if ((await b.boundingBox())!.x > 390 - 320) nearRight++;
    await b.click();
    const pop = page.locator('.info-pop');
    await expect(pop).toHaveCount(1);
    const r = (await pop.boundingBox())!, label = await b.getAttribute('aria-label');
    expect(r.x, `${label}: left edge`).toBeGreaterThanOrEqual(0);
    expect(r.x + r.width, `${label}: right edge`).toBeLessThanOrEqual(390);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(wide, `${label}: sideways page scroll`).toBeLessThanOrEqual(0);
    await page.keyboard.press('Escape');
    await expect(pop).toHaveCount(0);
    checked++;
  }
  expect(checked).toBeGreaterThan(3);
  expect(nearRight, 'at least one button sits where a 320 px note would overflow').toBeGreaterThan(0);
});
