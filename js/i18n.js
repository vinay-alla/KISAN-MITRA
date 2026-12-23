// @ts-check
// The interface text. A page writes English and calls t(); the chosen language's file (js/lang/) has the translations and is fetched
// only when it is needed: before the first paint, or when the person picks another language. Without it, or for a sentence it does not
// have, the English shows.
import { store } from './store.js';
import { esc } from './util.js';
import { LANGS } from './langs.js';

const LANG_CODE = Object.fromEntries(LANGS.map((l) => [l.name, l.code]));

/** @type {Record<string, () => Promise<{ default: Record<string, string>, NAMES: Record<string, string> }>>} */
const FILES = {
  hi: () => import('./lang/hi.js'), mr: () => import('./lang/mr.js'), bn: () => import('./lang/bn.js'),
  te: () => import('./lang/te.js'), ta: () => import('./lang/ta.js'),
};
/** @type {Map<string, { text: Map<string, string>, names: Map<string, string>, pattern: RegExp }>} */
const loaded = new Map();

const wholeWords = (/** @type {string[]} */ words) => new RegExp(`(?<![\\p{L}\\p{N}])(${words.join('|')})(?![\\p{L}\\p{N}])`, 'gu');

/** True when the text of this language is here (English always is). */
export function languageReady(code = currentLangCode()) { return code === 'en' || loaded.has(code); }

/** Fetches a language. Rejects when it cannot be fetched (no connection). */
export async function loadLanguage(code = currentLangCode()) {
  if (languageReady(code)) return;
  const file = await FILES[code]();
  const names = Object.keys(file.NAMES).sort((a, b) => b.length - a.length).map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  loaded.set(code, { text: new Map(Object.entries(file.default)), names: new Map(Object.entries(file.NAMES)), pattern: wholeWords(names) });
}

/** What the language buttons do: fetch first, then switch, so that no half-translated screen is ever shown. */
export async function chooseLanguage(/** @type {string} */ name) {
  await loadLanguage(LANG_CODE[name]);
  store.setLanguage(name);
}

/** The translation of a whole string, or undefined. */
const lookUp = (/** @type {string} */ str, code = currentLangCode()) => loaded.get(code)?.text.get(str);

export function currentLangCode() {
  return LANG_CODE[store.get().language] || 'en';
}

export function t(str) {
  const code = currentLangCode();
  if (code === 'en' || !str) return str;
  return lookUp(str, code) || str;
}

// A reason is a plain sentence or { key, params }. Text in params is translated too (a crop, a grade), and a list is joined with "/".
export function reasonText(r) {
  if (typeof r === 'string') return t(r);
  const params = {};
  for (const [name, value] of Object.entries(r.params || {})) params[name] = Array.isArray(value) ? value.map((v) => t(v)).join('/') : typeof value === 'string' ? t(value) : value;
  return tf(r.key, params);
}

// Places, mandis, businesses and people from the demo data, in the chosen language. Anything else is left as written.
export function names(str) {
  const code = currentLangCode();
  const language = loaded.get(code);
  if (!language || typeof str !== 'string' || !str) return str;
  return str.replace(language.pattern, (name) => language.names.get(name) || name);
}

const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
const LOCALES = { hi: 'hi-IN', mr: 'mr-IN', bn: 'bn-IN', te: 'te-IN', ta: 'ta-IN' };
// "24 May 2026", "May 2026" or "2026-05-24" in the chosen language's own month names (digits stay 0-9, like the rest of the app).
export function dateText(str) {
  const code = currentLangCode();
  if (code === 'en' || typeof str !== 'string') return str;
  let day = null; let month; let year;
  let m = /^(\d{1,2}) ([A-Za-z]{3})[a-z]* (\d{4})$/.exec(str.trim());
  if (m) { day = Number(m[1]); month = MONTHS.indexOf(m[2].toLowerCase()); year = Number(m[3]); }
  else if ((m = /^([A-Za-z]{3}) (\d{1,2}) (\d{4})$/.exec(str.trim()))) { month = MONTHS.indexOf(m[1].toLowerCase()); day = Number(m[2]); year = Number(m[3]); }
  else if ((m = /^([A-Za-z]{3})[a-z]* (\d{4})$/.exec(str.trim()))) { month = MONTHS.indexOf(m[1].toLowerCase()); year = Number(m[2]); }
  else if ((m = /^(\d{4})-(\d{2})-(\d{2})/.exec(str.trim()))) { year = Number(m[1]); month = Number(m[2]) - 1; day = Number(m[3]); }
  else return str;
  if (month < 0 || month > 11) return str;
  /** @type {Intl.DateTimeFormatOptions} */
  const options = day === null ? { month: 'short', year: 'numeric' } : { day: 'numeric', month: 'short', year: 'numeric' };
  return new Intl.DateTimeFormat(`${LOCALES[code]}-u-nu-latn`, { ...options, timeZone: 'UTC' }).format(new Date(Date.UTC(year, month, day ?? 1)));
}

/**
 * A moment in the reader's own time zone and language, digits 0-9: "23 Dec, 11:07 am". '' when it is not a date.
 * Outside English the clock is the 24-hour one: several of these languages have no short "am" and "pm" that people use.
 * @param {string | number | Date} value @param {Intl.DateTimeFormatOptions} [options]
 */
export function localDate(value, options = { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) {
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '';
  const code = currentLangCode();
  if (code === 'en') return d.toLocaleString('en-IN', options);
  return new Intl.DateTimeFormat(`${LOCALES[code]}-u-nu-latn`, options.hour ? { ...options, hourCycle: 'h23' } : options).format(d);
}

// Words inside a measure such as "1,200 qtl/month" or "Mini Truck (3 tonne) · 8 km away".
const MEASURE_WORDS = ['qtl', 'km', 'm', 'MT', 'month', 'week', 'members', 'available', 'away'];
const MEASURE_PATTERN = wholeWords(MEASURE_WORDS);
// Text that comes from the demo data: a whole sentence that has a translation, else its names, dates and measures.
export function sampleText(str) {
  const code = currentLangCode();
  if (code === 'en' || typeof str !== 'string' || !str) return str;
  const whole = lookUp(str, code);
  if (whole) return whole;
  const date = dateText(str);
  if (date !== str) return date;
  const inner = (text) => text.replace(/\(([^()]+)\)/g, (all, word) => (lookUp(word, code) ? `(${lookUp(word, code)})` : all));   // "Sharma Trading Co. (Local Trader)"
  return names(inner(str.replace(MEASURE_PATTERN, (w) => lookUp(w, code) || w)));
}

// t() for sentences with {placeholders}. Values are inserted as-is: escape the RESULT before using it in HTML.
export function tf(key, params = {}) {
  return t(key).replace(/\{(\w+)\}/g, (m, name) => (name in params ? String(params[name]) : m));
}

const GREETING = Object.fromEntries(LANGS.map((l) => [l.code, l.greeting]));
export function greet(name) {
  return `${GREETING[currentLangCode()]}, ${esc(names(name))}!`;
}
