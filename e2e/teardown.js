// Runs once after the browser tests: removes the private schema the run created (see playwright.config.js).
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';

export default async function teardown() {
  if (process.env.KM_E2E_SMS_FILE) fs.rmSync(process.env.KM_E2E_SMS_FILE, { force: true });
  for (const name of [process.env.KM_E2E_SCHEMA, `${process.env.KM_E2E_SCHEMA}_prod`, `${process.env.KM_E2E_SCHEMA}_empty`, `${process.env.KM_E2E_SCHEMA}_pay`, `${process.env.KM_E2E_SCHEMA}_privacy`]) {
    try {
      execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['scripts/prepare_schema.py', 'drop', name], { env: process.env, stdio: 'ignore' });
    } catch {
      // the server may still hold a connection; a leftover schema is harmless and the next run uses a new name
    }
  }
}
