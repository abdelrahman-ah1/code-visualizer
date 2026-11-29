import { test, expect } from '@playwright/test';
// Visualization plan D3: predict the next step, see right or wrong, then reveal it.
test.beforeEach(async ({ page }) => { await page.goto('/'); });
test('scalars: predicting x, a right answer and a wrong one, with a running score', async ({ page }) => {
  await page.getByLabel('Example trace').selectOption('01_scalars');
  await page.getByRole('tab', { name: 'Predict' }).click();
  await expect(page.getByTestId('predict-question')).toHaveCount(0);           // off by default
  await page.getByTestId('predict-toggle').click();
  await page.getByLabel('Event timeline').fill('2');                         // x = 3 is about to run
  await expect(page.getByTestId('predict-question')).toHaveText('After line 2 runs, what will x be?');
  await page.getByRole('group', { name: 'Answers' }).getByRole('button', { name: '3', exact: true }).click();
  await expect(page.getByTestId('predict-result')).toContainText('Right!');
  await expect(page.getByTestId('predict-score')).toHaveText('Score: 1 of 1');
  await page.getByRole('button', { name: 'Show the step' }).click();
  await expect(page.getByTestId('var-0-x').locator('.frame-val')).toHaveText(/(^| )3$/);   // the old value 1 may show crossed out before it
  // The next step has its own question; any answer counts towards the score and shows a result.
  await page.getByRole('group', { name: 'Answers' }).getByRole('button').first().click();
  await expect(page.getByTestId('predict-result')).toBeVisible();
  await expect(page.getByTestId('predict-score')).toContainText('of 2');
});
