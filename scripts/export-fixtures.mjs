// Writes expected values from the JavaScript logic so the Python port can be checked against them.
//   node scripts/export-fixtures.mjs
import { writeFileSync, mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import * as D from '../js/data.js';
import { generateOptions } from '../js/logic.js';

const FIELDS = ['id', 'label', 'basePrice', 'transport', 'commission', 'storage', 'verified', 'reliability', 'net'];

export function netReturnFixtures() {
  const cases = [];
  for (const c of D.COMMODITIES) {
    for (const grade of ['Premium Quality', 'Grade A', 'Grade B']) {
      cases.push({ crop: c.name, grade, options: generateOptions({ crop: c.name, grade }).map((o) => Object.fromEntries(FIELDS.map((f) => [f, o[f]]))) });
    }
  }
  return cases;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const dir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../tests/fixtures');
  mkdirSync(dir, { recursive: true });
  writeFileSync(path.join(dir, 'net_returns.json'), JSON.stringify(netReturnFixtures(), null, 1) + '\n');
  console.log('wrote tests/fixtures/net_returns.json');
}
