// Click Run to first picture, in real Chromium against a running server (public mode, serving the built page). Usage:
//   node perf/first-picture.mjs http://127.0.0.1:8000 [repeats]
// backend/targets_bench.py starts such a server and runs this. Each measurement opens the page fresh, as a new visitor
// would, types a small Python program (35 steps), waits a moment as a person does, then times from the click on
// "Run and record" until the replay's first step is on screen and painted (the step controls exist, two frames later).
// Every timed program carries a unique comment, so the server's repeat-run cache cannot answer it; a second set of
// runs repeats one program to time a cache hit. Prints one JSON line.
import { chromium } from '@playwright/test';
import { readFileSync } from 'node:fs';

const base = process.argv[2] ?? 'http://127.0.0.1:8000';
const repeats = Number(process.argv[3] ?? 7);
const small = readFileSync(new URL('../programs/11_linked_list_build.py', import.meta.url), 'utf8');
const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN || undefined });
const median = (a) => [...a].sort((x, y) => x - y)[Math.floor(a.length / 2)];
let mark = Date.now() % 1e7;

async function once(source) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  try {
    await page.goto(base);
    await page.getByTestId('backend-state').filter({ hasText: /(Backend|Server) online/ }).waitFor({ timeout: 30000 });
    const edit = page.getByRole('button', { name: 'Edit code' });
    if (await edit.isVisible()) await edit.click();
    await page.getByLabel('Python source code').fill(source);
    await page.waitForTimeout(800);                      // a person reads what they typed before pressing Run
    const ms = await page.evaluate(() => new Promise((resolve, reject) => {
      const run = [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Run and record');
      if (!run) return reject(new Error('no Run and record button'));
      const started = performance.now();
      const deadline = started + 30000;
      const look = () => {
        if (document.querySelector('.controls')) {
          requestAnimationFrame(() => requestAnimationFrame(() => resolve(performance.now() - started)));
        } else if (performance.now() > deadline) {
          reject(new Error('the replay did not appear within 30 s: ' + (document.querySelector('.run-status')?.textContent ?? '')));
        } else {
          requestAnimationFrame(look);
        }
      };
      run.click();
      requestAnimationFrame(look);
    }));
    const status = await page.locator('.run-status').textContent();
    if (!/Recorded run: ok/.test(status ?? '')) throw new Error(`unexpected run status: ${status}`);
    return ms;
  } finally {
    await page.close();
  }
}

try {
  await once(`${small}\n# warm-up ${mark++}\n`);       // the first page load fills the browser's caches, as for a returning visitor
  const runs = [];
  for (let i = 0; i < repeats; i++) runs.push(await once(`${small}\n# first picture ${mark++}\n`));
  const repeated = `${small}\n# cached ${mark++}\n`;
  await once(repeated);
  const cachedRuns = [];
  for (let i = 0; i < repeats; i++) cachedRuns.push(await once(repeated));
  console.log(JSON.stringify({ medianMs: +median(runs).toFixed(1), runs: runs.map((x) => +x.toFixed(1)),
    cachedMedianMs: +median(cachedRuns).toFixed(1), cachedRuns: cachedRuns.map((x) => +x.toFixed(1)) }));
} finally {
  await browser.close();
}
