// The page asks nothing of other hosts to be drawn, and has no inline styles, so the server can forbid both (PAGE_CSP in server/web.py).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '..');
const read = (file) => fs.readFileSync(path.join(root, file), 'utf8');
const scripts = fs.readdirSync(path.join(root, 'js'), { recursive: true }).map(String).filter((f) => f.endsWith('.js')).map((f) => `js/${f.replaceAll('\\', '/')}`);

test('no style attribute or <style> block in the page or in anything a script writes', () => {
  const found = [];
  for (const file of ['index.html', ...scripts]) {
    read(file).split('\n').forEach((line, i) => { if (/\sstyle\s*=\s*["'`$]|<style|setAttribute\(\s*['"`]style|createElement\(\s*['"`]style/.test(line)) found.push(`${file}:${i + 1}`); });
  }
  assert.deepEqual(found, []);
});

test('fonts, styles and scripts come from the app itself', () => {
  const html = read('index.html');
  for (const [, address] of html.matchAll(/<(?:link|script|img)\b[^>]*?(?:href|src)="([^"]+)"/g)) assert.match(address, /^\.\//, address);
  for (const file of ['css/style.css', 'css/print.css', 'css/tailwind.css']) assert.doesNotMatch(read(file), /url\(\s*["']?(?:https?:)?\/\//, file);
});

test('every font and picture a stylesheet names exists, and the fonts come with their licence', () => {
  const css = read('css/style.css');
  const named = [...css.matchAll(/url\("?([^")]+)"?\)/g)].map((m) => m[1]);
  assert.ok(named.filter((n) => n.endsWith('.woff2')).length >= 5);
  for (const n of named) assert.ok(fs.existsSync(path.join(root, 'css', n)), n);
  for (const licence of ['LICENSE-nunito.txt', 'LICENSE-baloo2.txt']) assert.match(read(`assets/fonts/${licence}`), /SIL Open Font License/i);
  assert.equal([...css.matchAll(/@font-face/g)].length, [...css.matchAll(/font-display: swap/g)].length, 'text is readable before its font arrives');
});

test('every class made up from a value is in the stylesheet', async () => {
  await import('./helpers/env.js');
  const D = await import('../js/data.js');
  const css = read('css/style.css');
  for (let n = 0; n <= 100; n += 1) assert.ok(css.includes(`.pct-${n} `), `.pct-${n}`);
  for (const file of scripts) for (const [, name] of read(file).matchAll(/page-photo-bg (hero-[a-z-]+)/g)) assert.ok(css.includes(`.${name} `), `${file}: .${name}`);
  for (const name of Object.values(D.LOT_HERO_CLASS)) assert.ok(css.includes(`.${name} `), name);
});
