// End-to-end tests: `npm run test:e2e`. Starts the real server (throw-away database) and a plain static
// server (what GitHub Pages looks like). Locally it drives the installed Microsoft Edge; CI uses Chromium.
import { defineConfig, devices } from '@playwright/test';
import os from 'node:os';
import path from 'node:path';

const python = process.platform === 'win32' ? 'python' : 'python3';
// kept in the environment so the test workers (other processes) can run server scripts against the same file
process.env.KM_E2E_DB ||= path.join(os.tmpdir(), `km-e2e-${process.pid}.db`);
const db = process.env.KM_E2E_DB;

export default defineConfig({
  testDir: './e2e',
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    ...devices['Desktop Chrome'],
    channel: process.env.CI ? undefined : 'msedge',
    serviceWorkers: 'block',
    trace: 'retain-on-failure',
  },
  webServer: [
    { command: `${python} devserver.py 8810`, url: 'http://127.0.0.1:8810/api/health', reuseExistingServer: false, env: { KM_DB_PATH: db, KM_DEMO_MODE: '1', KM_REGISTER_LIMIT: '200' }, stdout: 'ignore', stderr: 'ignore' },
    { command: `${python} -m http.server 8811 --bind 127.0.0.1`, url: 'http://127.0.0.1:8811/index.html', reuseExistingServer: false, stdout: 'ignore', stderr: 'ignore' },
  ],
});
