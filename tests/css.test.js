import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

// css/tailwind.css is built from the classes used in index.html and js/ and committed (the page loads no script from a CDN).
// If this fails, a class was added or removed without rebuilding: run `npm run build:css` and commit the result.
test('css/tailwind.css is up to date with the classes the app uses', () => {
  const out = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'km-css-')), 'tailwind.css');
  const run = spawnSync(process.execPath, ['node_modules/tailwindcss/lib/cli.js', '-c', 'tailwind.config.js', '-i', 'css/tailwind.src.css', '-o', out, '--minify'], { encoding: 'utf8' });
  assert.equal(run.status, 0, run.stderr);
  assert.equal(fs.readFileSync(out, 'utf8').trim(), fs.readFileSync('css/tailwind.css', 'utf8').trim());
});
