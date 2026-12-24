// End-to-end tests: `npm run test:e2e`. Starts the real server (throw-away database) and a plain static
// server (what GitHub Pages looks like). Locally it drives the installed Microsoft Edge; CI uses Chromium.
import { defineConfig, devices } from '@playwright/test';
import os from 'node:os';
import path from 'node:path';
import { at, portOf } from './e2e/ports.js';

const python = process.platform === 'win32' ? 'python' : 'python3';
// The server needs PostgreSQL 16 (CI starts one; locally `docker compose up -d db`). Each run gets its own schema of
// empty tables, dropped afterwards. Kept in the environment so the test workers (other processes) can run server
// scripts against the same database.
process.env.KM_E2E_DATABASE_URL ||= process.env.KM_TEST_DATABASE_URL || 'postgresql+psycopg://km@127.0.0.1:5432/kisan_mitra';
process.env.KM_E2E_SCHEMA ||= `e2e_${process.pid}`;
process.env.KM_E2E_REDIS_URL ||= process.env.KM_TEST_REDIS_URL || 'redis://127.0.0.1:6379/0';
// The demo-off server sends its one-time codes to this file (KM_SMS_PROVIDER=file, development only), so a test can read them.
process.env.KM_E2E_SMS_FILE ||= path.join(os.tmpdir(), `km-e2e-sms-${process.pid}.jsonl`);
process.env.KM_E2E_MAIL_FILE ||= path.join(os.tmpdir(), `km-e2e-mail-${process.pid}.jsonl`);   // the same for email codes
const dataKey = 'browser-tests-only-not-a-secret-000000';      // what the demo-off servers encrypt with; the tables are dropped afterwards
const { KM_E2E_DATABASE_URL: dbUrl, KM_E2E_SCHEMA: schema, KM_E2E_REDIS_URL: redisUrl } = process.env;

export default defineConfig({
  testDir: './e2e',
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: process.env.CI ? 1 : 3,        // spec files use their own accounts, so they can run side by side; CI machines are smaller
  globalTeardown: './e2e/teardown.js',
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    ...devices['Desktop Chrome'],
    channel: process.env.CI ? undefined : 'msedge',
    serviceWorkers: 'block',
    trace: 'retain-on-failure',
  },
  webServer: [
    { command: `${python} scripts/prepare_schema.py create ${schema} && ${python} devserver.py ${portOf(8810)}`, url: at(8810, '/api/health'), reuseExistingServer: false, env: { KM_DATABASE_URL: dbUrl, KM_DB_SCHEMA: schema, KM_REDIS_URL: redisUrl, KM_REDIS_PREFIX: `${schema}:`, KM_JOBS_INLINE: '1', KM_DEMO_MODE: '1', KM_REGISTER_LIMIT: '200' }, stdout: 'ignore', stderr: 'ignore', timeout: 120_000 },
    { command: `${python} scripts/prepare_schema.py create ${schema}_prod && ${python} devserver.py ${portOf(8812)}`, url: at(8812, '/api/health'), reuseExistingServer: false, env: { KM_DATABASE_URL: dbUrl, KM_DB_SCHEMA: `${schema}_prod`, KM_REDIS_URL: redisUrl, KM_REDIS_PREFIX: `${schema}_prod:`, KM_JOBS_INLINE: '1', KM_DEMO_MODE: '0', KM_DATA_KEYS: dataKey, KM_REGISTER_LIMIT: '200', KM_SMS_PROVIDER: 'file', KM_DEV_SMS: '1', KM_SMS_FILE: process.env.KM_E2E_SMS_FILE, KM_OTP_RESEND: '0', KM_OTP_PER_IP_HOUR: '1000', KM_OTP_PER_PHONE_HOUR: '1000', KM_MAIL_PROVIDER: 'file', KM_MAIL_FILE: process.env.KM_E2E_MAIL_FILE }, stdout: 'ignore', stderr: 'ignore', timeout: 120_000 },
    // the same with nobody else on it: e2e/states.spec.js looks at screens with nothing to show, and some of them list everyone's lots
    { command: `${python} scripts/prepare_schema.py create ${schema}_empty && ${python} devserver.py ${portOf(8816)}`, url: at(8816, '/api/health'), reuseExistingServer: false, env: { KM_DATABASE_URL: dbUrl, KM_DB_SCHEMA: `${schema}_empty`, KM_REDIS_URL: redisUrl, KM_REDIS_PREFIX: `${schema}_empty:`, KM_JOBS_INLINE: '1', KM_DEMO_MODE: '0', KM_DATA_KEYS: dataKey, KM_REGISTER_LIMIT: '200', KM_SMS_PROVIDER: 'file', KM_DEV_SMS: '1', KM_SMS_FILE: process.env.KM_E2E_SMS_FILE, KM_OTP_RESEND: '0', KM_OTP_PER_IP_HOUR: '1000', KM_OTP_PER_PHONE_HOUR: '1000', KM_MAIL_PROVIDER: 'file', KM_MAIL_FILE: process.env.KM_E2E_MAIL_FILE }, stdout: 'ignore', stderr: 'ignore', timeout: 120_000 },
    { command: `${python} -m server.tests.razorpay_standin ${portOf(8814)}`, url: at(8814, '/'), reuseExistingServer: false, stdout: 'ignore', stderr: 'ignore' },
    { command: `${python} scripts/prepare_schema.py create ${schema}_pay && ${python} devserver.py ${portOf(8813)}`, url: at(8813, '/api/health'), reuseExistingServer: false, env: { KM_DATABASE_URL: dbUrl, KM_DB_SCHEMA: `${schema}_pay`, KM_REDIS_URL: redisUrl, KM_REDIS_PREFIX: `${schema}_pay:`, KM_JOBS_INLINE: '1', KM_DEMO_MODE: '0', KM_DATA_KEYS: dataKey, KM_REGISTER_LIMIT: '200', KM_SMS_PROVIDER: 'file', KM_DEV_SMS: '1', KM_SMS_FILE: process.env.KM_E2E_SMS_FILE, KM_OTP_RESEND: '0', KM_OTP_PER_IP_HOUR: '1000', KM_OTP_PER_PHONE_HOUR: '1000', KM_RAZORPAY_KEY_ID: 'rzp_test_standin', KM_RAZORPAY_KEY_SECRET: 'standin_key_secret', KM_RAZORPAY_WEBHOOK_SECRET: 'standin_webhook_secret', KM_RAZORPAY_BASE_URL: at(8814, ''), KM_ADVANCE_PERCENT: '10' }, stdout: 'ignore', stderr: 'ignore', timeout: 120_000 },
    { command: `${python} scripts/prepare_schema.py create ${schema}_privacy && ${python} devserver.py ${portOf(8815)}`, url: at(8815, '/api/health'), reuseExistingServer: false, env: { KM_DATABASE_URL: dbUrl, KM_DB_SCHEMA: `${schema}_privacy`, KM_REDIS_URL: redisUrl, KM_REDIS_PREFIX: `${schema}_privacy:`, KM_JOBS_INLINE: '1', KM_DEMO_MODE: '0', KM_DATA_KEYS: dataKey, KM_REGISTER_LIMIT: '200', KM_SMS_PROVIDER: 'file', KM_DEV_SMS: '1', KM_SMS_FILE: process.env.KM_E2E_SMS_FILE, KM_OTP_RESEND: '0', KM_OTP_PER_IP_HOUR: '1000', KM_OTP_PER_PHONE_HOUR: '1000', KM_REQUIRE_CONSENT: '1', KM_POLICY_VERSION: 'e2e-v2', KM_LOG_FORMAT: 'json' }, stdout: 'ignore', stderr: 'ignore', timeout: 120_000 },
    { command: `node e2e/static-server.mjs ${portOf(8811)}`, url: at(8811, '/index.html'), reuseExistingServer: false, stdout: 'ignore', stderr: 'ignore' },
  ],
});
