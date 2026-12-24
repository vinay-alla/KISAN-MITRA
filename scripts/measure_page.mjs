// Measures the first visit on Chrome's own "Slow 3G" setting with Lighthouse, on the static app, compressed and over HTTP/2,
// as GitHub Pages and the Caddy server in deploy/ serve it. Needs `openssl` for a throw-away certificate.
//
//   node scripts/measure_page.mjs [folder] [--runs 3] [--json out.json]
//
// Each run is a browser that has never seen the app: once in English, once with Hindi already chosen. Prints the median run.
// Lighthouse is fetched by npx at a fixed version (about 20 MB, not a dependency of the project).
import { chromium } from '@playwright/test';
import { execFile, spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { promisify } from 'node:util';

const run = promisify(execFile);
const args = process.argv.slice(2);
const option = (name, fallback) => { const i = args.indexOf(`--${name}`); return i < 0 ? fallback : args.splice(i, 2)[1]; };
const runs = Number(option('runs', 3));
const out = option('json', '');
const root = path.resolve(args[0] || path.join(import.meta.dirname, '..'));
const LIGHTHOUSE = 'lighthouse@13.9.1';
const PORT = 8898;
const APP = `https://127.0.0.1:${PORT}/index.html`;
// Chrome DevTools' "Slow 3G": 400 kbit/s, 2 s before every answer. The processor is slowed four times, Lighthouse's stand-in for a cheap phone.
const SLOW = ['--throttling-method=devtools', '--throttling.requestLatencyMs=2000', '--throttling.downloadThroughputKbps=400', '--throttling.uploadThroughputKbps=400', '--throttling.cpuSlowdownMultiplier=4'];

async function measure(language, n) {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'km-measure-'));
  const port = 9340 + n;
  const context = await chromium.launchPersistentContext(profile, { channel: process.env.CI ? undefined : 'msedge', ignoreHTTPSErrors: true, args: [`--remote-debugging-port=${port}`, '--ignore-certificate-errors'] });
  try {
    const page = context.pages()[0] || await context.newPage();
    await page.goto(`https://127.0.0.1:${PORT}/manifest.json`);      // same address, without starting the app
    if (language) await page.evaluate((l) => localStorage.setItem('kisanmitra:state:v3', JSON.stringify({ language: l })), language);
    const file = path.join(profile, 'report.json');
    await run('npx', ['--yes', LIGHTHOUSE, APP, `--port=${port}`, '--disable-storage-reset', '--only-categories=performance', '--output=json', `--output-path=${file}`, '--quiet', '--max-wait-for-load=240000', ...SLOW], { shell: process.platform === 'win32', timeout: 200_000 });
    const report = JSON.parse(fs.readFileSync(file, 'utf8'));
    const value = (id) => report.audits[id].numericValue;
    if (process.env.KM_TRACE) fs.copyFileSync(file, process.env.KM_TRACE);
    const items = report.audits['network-requests'].details.items.filter((r) => r.url.startsWith(APP.replace('index.html', '')) || /^https?:/.test(r.url));
    const shown = value('largest-contentful-paint');
    const size = (test) => Math.round(items.filter(test).reduce((sum, r) => sum + r.transferSize, 0) / 1024);
    const script = (r) => r.resourceType === 'Script';
    return { score: Math.round(report.categories.performance.score * 100), firstPaint: value('first-contentful-paint'), largestPaint: shown, blocked: value('total-blocking-time'), shift: value('cumulative-layout-shift'), speedIndex: value('speed-index'),
      requests: items.length, scriptKB: size(script), scripts: items.filter(script).length, totalKB: size(() => true),
      beforePaintKB: size((r) => r.networkRequestTime < shown), scriptBeforePaintKB: size((r) => script(r) && r.networkRequestTime < shown), warnings: report.runWarnings };
  } finally {
    await context.close();
    fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5 });
  }
}

const tls = fs.mkdtempSync(path.join(os.tmpdir(), 'km-measure-tls-'));
await run('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=localhost', '-keyout', path.join(tls, 'key.pem'), '-out', path.join(tls, 'cert.pem')]);
const server = spawn(process.execPath, [path.join(import.meta.dirname, '..', 'e2e', 'static-server.mjs'), String(PORT), root, tls], { stdio: 'ignore' });
const result = { folder: path.basename(root), runs, tool: LIGHTHOUSE };
try {
  await new Promise((r) => setTimeout(r, 800));
  // Three browsers at a time: the network is throttled in each, so they do not slow one another on a machine with a few free cores.
  const jobs = [['english', ''], ['hindi', 'हिंदी']].flatMap(([name, language]) => Array.from({ length: runs }, () => ({ name, language })));
  const done = { english: [], hindi: [] };
  let next = 0;
  await Promise.all([0, 1, 2].map(async (lane) => {
    while (next < jobs.length) { const job = jobs[next]; next += 1; done[job.name].push(await measure(job.language, lane)); }
  }));
  for (const [name, all] of Object.entries(done)) {
    all.sort((x, y) => x.largestPaint - y.largestPaint);
    result[name] = { median: all[Math.floor(all.length / 2)], largestPaints: all.map((r) => Math.round(r.largestPaint)) };
    console.log(name, JSON.stringify(result[name]));
  }
} finally { server.kill(); fs.rmSync(tls, { recursive: true, force: true }); }
if (out) fs.writeFileSync(out, `${JSON.stringify(result, null, 2)}\n`);
