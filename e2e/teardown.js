// Runs once after the browser tests: removes the private schema the run created (see playwright.config.js).
import { execFileSync } from 'node:child_process';

export default async function teardown() {
  for (const name of [process.env.KM_E2E_SCHEMA, `${process.env.KM_E2E_SCHEMA}_prod`]) {
    try {
      execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['scripts/prepare_schema.py', 'drop', name], { env: process.env, stdio: 'ignore' });
    } catch {
      // the server may still hold a connection; a leftover schema is harmless and the next run uses a new name
    }
  }
}
