// The documents describe the code as it is: files they name exist, and facts that are easy to count are counted.
// docs/PROGRESS.md and docs/PRODUCTION_PLAN.md are a dated diary and a plan; they say what was true then, and are not checked.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '..');
const read = (f) => fs.readFileSync(path.join(root, f), 'utf8');
const HISTORY = ['docs/PROGRESS.md', 'docs/PRODUCTION_PLAN.md'];
const DOCS = ['README.md', 'CLAUDE.md', 'PROJECT_STATUS.md', 'OWNER_TODO.md', 'ml/README.md', ...fs.readdirSync(path.join(root, 'docs')).filter((f) => f.endsWith('.md')).map((f) => `docs/${f}`)].filter((f) => !HISTORY.includes(f));
const MADE_LATER = /^(ml\/(data|artifacts)|backups|data)\/|^\.env$|^copy-report/;      // written by a command, not in the repository

test('every file a document links to or names exists', () => {
  const missing = [];
  for (const doc of DOCS) {
    const text = read(doc);
    for (const [, target] of text.matchAll(/\]\(([^)#\s]+)(?:#[^)]*)?\)/g)) {
      if (/^[a-z]+:/.test(target)) continue;
      if (!fs.existsSync(path.join(root, path.dirname(doc), target))) missing.push(`${doc}: link to ${target}`);
    }
    for (const [, name] of text.matchAll(/`((?:js|css|server|scripts|tests|ml|e2e|deploy|docs|assets)\/[\w./-]+\.\w+)(?::\d+)?`/g)) {
      if (!MADE_LATER.test(name) && !fs.existsSync(path.join(root, name)) && !fs.existsSync(path.join(root, path.dirname(doc), name))) missing.push(`${doc}: ${name}`);
    }
  }
  assert.deepEqual([...new Set(missing)], []);
});

test('facts that can be counted match the code', () => {
  const tables = [...read('server/schema.py').matchAll(/__tablename__ = /g)].length;
  assert.match(read('docs/DATABASE.md'), new RegExp(`\\b${tables} tables`));
  const migrations = fs.readdirSync(path.join(root, 'server/migrations/versions')).filter((f) => /^\d{4}_/.test(f)).sort();
  assert.ok(read('docs/DATABASE.md').includes(migrations.at(-1).slice(0, 4)), `docs/DATABASE.md mentions the newest migration, ${migrations.at(-1)}`);
});

test('nothing says that finished work is missing', () => {
  assert.doesNotMatch(read('server/schema.py'), /NOT USED BY THE RUNNING SERVER/);
  assert.doesNotMatch(read('README.md'), /^#+ .*Roadmap/m, 'one list of open work: docs/LAUNCH.md and PROJECT_STATUS.md');
  for (const doc of DOCS) assert.doesNotMatch(read(doc), /no second factor|KYC numbers are stored unencrypted|PAN and GSTIN stored unencrypted|Google Fonts|bumped by hand/i, doc);
  assert.doesNotMatch(read('.gitignore'), /SQLite database/);
});
