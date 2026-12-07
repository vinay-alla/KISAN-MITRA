// @ts-check
// Small SVG charts, no library. Each bar carries a <title> (hover/long-press), and every chart on a page has a
// table beside it, so nothing is readable from colour or shape alone. Colours were checked for colour-vision
// deficiency: one green for amounts, blue/red either side of zero for "above/below".
import { esc } from './util.js';

export const SERIES = '#2a8452';
export const ABOVE = '#257de0';
export const BELOW = '#d63b30';
const INK = '#2e2419';
const MUTED = '#7b6c5b';
const GRID = '#e2d9cd';
const WIDTH = 340;

const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0);
const n1 = (v) => Math.round(v * 10) / 10;

// ₹950 · ₹12.5K · ₹3.4L · ₹1.2Cr
export function shortRupees(value) {
  const v = Math.abs(num(value));
  const sign = num(value) < 0 ? '−' : '';
  if (v >= 1e7) return `${sign}₹${n1(v / 1e7)}Cr`;
  if (v >= 1e5) return `${sign}₹${n1(v / 1e5)}L`;
  if (v >= 1e3) return `${sign}₹${n1(v / 1e3)}K`;
  return `${sign}₹${Math.round(v)}`;
}

// A bar with 4px rounded corners at the data end only. `dir` is the way it grows from its baseline.
function bar(x, y, w, h, dir, fill, title) {
  const r = Math.min(4, w / 2, h / 2);
  const f = (v) => Math.round(v * 100) / 100;
  let d;
  if (dir === 'up') d = `M${f(x)} ${f(y + h)}V${f(y + r)}Q${f(x)} ${f(y)} ${f(x + r)} ${f(y)}H${f(x + w - r)}Q${f(x + w)} ${f(y)} ${f(x + w)} ${f(y + r)}V${f(y + h)}Z`;
  else if (dir === 'right') d = `M${f(x)} ${f(y)}H${f(x + w - r)}Q${f(x + w)} ${f(y)} ${f(x + w)} ${f(y + r)}V${f(y + h - r)}Q${f(x + w)} ${f(y + h)} ${f(x + w - r)} ${f(y + h)}H${f(x)}Z`;
  else d = `M${f(x + w)} ${f(y)}H${f(x + r)}Q${f(x)} ${f(y)} ${f(x)} ${f(y + r)}V${f(y + h - r)}Q${f(x)} ${f(y + h)} ${f(x + r)} ${f(y + h)}H${f(x + w)}Z`;
  return `<path d="${d}" fill="${fill}"><title>${esc(title)}</title></path>`;
}

const text = (x, y, content, { anchor = 'start', size = 11, fill = INK, weight = 600 } = {}) =>
  `<text x="${x}" y="${y}" text-anchor="${anchor}" font-size="${size}" font-weight="${weight}" fill="${fill}">${esc(content)}</text>`;

const svg = (height, label, body) => `<svg viewBox="0 0 ${WIDTH} ${height}" width="100%" style="display:block;max-width:420px;margin:0 auto" role="img" aria-label="${esc(label)}" xmlns="http://www.w3.org/2000/svg">${body}</svg>`;

// Columns over time. items: [{label, value, title}]. Only the tallest and the latest carry a number.
export function columnChart(items, { label, format = shortRupees }) {
  const data = items.slice(-12);
  if (!data.length) return '';
  const top = 18;
  const base = 128;
  const max = Math.max(...data.map((d) => num(d.value)), 1);
  const slot = WIDTH / data.length;
  const w = Math.min(24, slot - 4);
  const tallest = data.findIndex((d) => num(d.value) === Math.max(...data.map((x) => num(x.value))));
  const body = data.map((d, i) => {
    const h = Math.max(num(d.value) > 0 ? 2 : 0, (num(d.value) / max) * (base - top));
    const centre = slot * i + slot / 2;
    const named = i === tallest || i === data.length - 1;
    return bar(centre - w / 2, base - h, w, h, 'up', SERIES, d.title)
      + (named ? text(Math.min(Math.max(centre, 22), WIDTH - 22), base - h - 5, format(d.value), { anchor: 'middle' }) : '')
      + text(centre, base + 14, d.label, { anchor: 'middle', size: 10, fill: MUTED });
  }).join('');
  return svg(base + 20, label, `<line x1="0" y1="${base}" x2="${WIDTH}" y2="${base}" stroke="${GRID}" stroke-width="1"/>${body}`);
}

// Ranked horizontal bars with the value at the tip. items: [{label, value, title}]
export function barChart(items, { label, format = shortRupees }) {
  const data = items.slice(0, 10);
  if (!data.length) return '';
  const row = 34;
  const max = Math.max(...data.map((d) => num(d.value)), 1);
  const body = data.map((d, i) => {
    const y = i * row;
    const w = Math.max(num(d.value) > 0 ? 3 : 0, (num(d.value) / max) * (WIDTH - 64));
    return text(0, y + 11, d.label, { fill: MUTED }) + bar(0, y + 16, w, 12, 'right', SERIES, d.title) + text(w + 6, y + 26, format(d.value));
  }).join('');
  return svg(data.length * row, label, body);
}

// Signed values either side of a zero line (percent above or below the market). items: [{label, value, title}]
export function aboveBelowChart(items, { label }) {
  const data = items.slice(0, 10);
  if (!data.length) return '';
  const row = 34;
  const mid = WIDTH / 2;
  const reach = mid - 52;
  const max = Math.max(...data.map((d) => Math.abs(num(d.value))), 1);
  const body = data.map((d, i) => {
    const y = i * row;
    const v = num(d.value);
    const w = Math.max(v ? 3 : 0, (Math.abs(v) / max) * reach);
    const shown = `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v)}%`;
    return text(0, y + 11, d.label, { fill: MUTED })
      + (v >= 0 ? bar(mid, y + 16, w, 12, 'right', ABOVE, d.title) : bar(mid - w, y + 16, w, 12, 'left', BELOW, d.title))
      + text(v >= 0 ? mid + w + 6 : mid - w - 6, y + 26, shown, { anchor: v >= 0 ? 'start' : 'end' });
  }).join('');
  const height = data.length * row;
  return svg(height, label, `<line x1="${mid}" y1="14" x2="${mid}" y2="${height}" stroke="${MUTED}" stroke-width="1"/>${body}`);
}
