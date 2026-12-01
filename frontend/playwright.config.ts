import { defineConfig } from '@playwright/test';
// Two servers: the Vite dev server (the app) and the FastAPI backend (/api, proxied by Vite).
// CODEVIZ_PYTHON picks the Python that has backend/requirements.txt installed (default: python3).
const python = process.env.CODEVIZ_PYTHON || 'python3';
export default defineConfig({
  testDir: './tests', testMatch: '**/*.spec.ts', workers: 1,
  // Dark system theme: the app follows it, and the tests were written against the dark theme by default.
  use: { baseURL: 'http://127.0.0.1:5173', headless: true, colorScheme: 'dark' },
  // Three engines: Chromium, Firefox (Gecko) and WebKit (Safari's engine). Pick one with --project=firefox, for example.
  projects: [
    { name: 'chromium', use: { browserName: 'chromium', launchOptions: { executablePath: process.env.CHROME_BIN || undefined } } },
    { name: 'firefox', use: { browserName: 'firefox' } },
    { name: 'webkit', use: { browserName: 'webkit' } },
  ],
  webServer: [
    { command: 'npm run dev -- --port 5173 --strictPort', url: 'http://127.0.0.1:5173', reuseExistingServer: !process.env.CI },
    { command: `${python} -m uvicorn backend.app:app --host 127.0.0.1 --port 8000`, cwd: '..', url: 'http://127.0.0.1:8000/api/health', reuseExistingServer: !process.env.CI },
  ],
});
