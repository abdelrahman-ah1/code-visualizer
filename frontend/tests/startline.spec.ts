// Start at line: record only from the first time a chosen line is about to run (live backend).
import { test, expect } from '@playwright/test';

const PROGRAM = `def fib(n):
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)

total = 0
for i in range(50000):
    total += i
answer = fib(3)
print(total, answer)
`;

async function record(page: import('@playwright/test').Page, source: string, startLine: string) {
  await page.goto('/');
  await expect(page.getByTestId('backend-state')).toContainText('Backend online');
  await page.getByLabel('Python source code').fill(source);
  await page.getByTestId('start-line').fill(startLine);
  await page.getByRole('button', { name: 'Run and record' }).click();
}

test('a loop far longer than the event limit is skipped, and recording starts at the chosen line', async ({ page }) => {
  await record(page, PROGRAM, '9');
  // 50,000 loop rounds would use up the 500-step limit; from line 9 the whole rest of the run fits.
  await expect(page.getByTestId('start-note')).toContainText('Recording starts at line 9');
  await expect(page.getByText('Recorded run: ok')).toBeVisible();
  await expect(page.locator('.code-line[aria-current="step"] .line-number')).toHaveText('9');
  await page.getByRole('button', { name: 'Last', exact: true }).click();
  await expect(page.getByTestId('stdout')).toContainText('1249975000 2');
});

test('starting inside a call: the calls already running show no arguments', async ({ page }) => {
  await record(page, PROGRAM, '3');
  await expect(page.getByTestId('start-note')).toContainText('Recording starts at line 3');
  const tab = page.getByRole('tab', { name: 'Call tree' });
  if (await tab.getAttribute('aria-selected') !== 'true') await tab.click();   // opens by itself for a recursive program
  await page.getByRole('button', { name: 'Last', exact: true }).click();
  // At line 3 the run is inside fib(1), called by fib(2), called by fib(3): those three were already running.
  await expect(page.getByTestId('call-1')).toHaveAttribute('aria-label', /^fib\(…\)/);
  await expect(page.getByTestId('call-3')).toHaveAttribute('aria-label', /^fib\(…\)/);
  await expect(page.getByTestId('call-4')).toHaveAttribute('aria-label', /^fib\(n=0\), → 0/);
});

test('a line that never runs records nothing and says so', async ({ page }) => {
  await record(page, 'x = 1\nif x > 5:\n    x = 2\nprint(x)\n', '3');
  await expect(page.getByTestId('start-note')).toContainText('Line 3 never ran');
});

test('a start line past the end of the program is refused before running', async ({ page }) => {
  await record(page, 'x = 1\nprint(x)\n', '40');
  await expect(page.getByTestId('run-error')).toContainText('from 1 to 3');
});
