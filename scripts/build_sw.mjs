// Names the service worker's cache after the contents of the app, so that every deploy that changes a file also changes the cache.
//
//   npm run build:sw            write the version into sw.js
//   node scripts/build_sw.mjs --check   exit 1 if sw.js is out of date
//
// Run it last, after changing anything in index.html, manifest.json, sw.js, css/, js/ or assets/. tests/service-worker.test.js fails if you forget.
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const PUBLISHED = ['index.html', 'manifest.json', 'sw.js', 'css', 'js', 'assets'];      // the same list the server and the Pages workflow publish
const TEXT = /\.(js|css|html|json|svg|txt)$/;
const VERSION = /const VERSION = '([^']*)'/;

function files(root) {
  const out = [];
  const add = (rel) => {
    const full = path.join(root, rel);
    if (!fs.existsSync(full)) return;
    if (fs.statSync(full).isDirectory()) for (const name of fs.readdirSync(full)) add(`${rel}/${name}`);
    else out.push(rel);
  };
  PUBLISHED.forEach(add);
  return out.sort();
}

/** Twelve hex digits that depend on every published file's name and contents, and not on the version already written in sw.js. */
export function contentVersion(root) {
  const hash = createHash('sha256');
  for (const rel of files(root)) {
    let data = fs.readFileSync(path.join(root, rel));
    if (TEXT.test(rel)) {
      let text = data.toString('utf8').replace(/\r\n/g, '\n');       // a Windows checkout is the same app
      if (rel === 'sw.js') text = text.replace(VERSION, "const VERSION = ''");
      data = Buffer.from(text, 'utf8');
    }
    hash.update(`${rel}\0${data.length}\0`).update(data);
  }
  return hash.digest('hex').slice(0, 12);
}

export function currentVersion(root) {
  return VERSION.exec(fs.readFileSync(path.join(root, 'sw.js'), 'utf8'))?.[1];
}

export function writeVersion(root) {
  const file = path.join(root, 'sw.js');
  const version = contentVersion(root);
  fs.writeFileSync(file, fs.readFileSync(file, 'utf8').replace(VERSION, `const VERSION = '${version}'`));
  return version;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const root = path.resolve(import.meta.dirname, '..');
  if (process.argv.includes('--check')) {
    if (currentVersion(root) !== contentVersion(root)) { console.error('sw.js is out of date: run npm run build:sw'); process.exit(1); }
  } else console.log(`sw.js: ${writeVersion(root)}`);
}
