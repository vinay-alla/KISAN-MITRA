// @ts-check
// The privacy notice and the terms of use, in all six languages. The texts are in js/lang/legal/, one file per language; only the reader's is fetched.
//
// THESE ARE DRAFTS. They describe what the software really does (see docs/PRIVACY.md) and were written by the developers, not by a lawyer;
// the other texts are machine-assisted translations. A qualified person must review all of them before the service is offered to the public.
// The screen says so, in the reader's language. When the text changes in a way that matters, raise POLICY_VERSION in server/config.py:
// everybody is then asked to accept again.
import { currentLangCode, t } from '../i18n.js';
import { esc } from '../util.js';
import { pageWrap } from './shared.js';

/** @typedef {{ PRIVACY: { title: string, body: string[] }, TERMS: { title: string, body: string[] } }} Texts */
/** @type {Record<string, () => any>} each one fetches Texts */
const FILES = {
  en: () => import('../lang/legal/en.js'), hi: () => import('../lang/legal/hi.js'), mr: () => import('../lang/legal/mr.js'),
  bn: () => import('../lang/legal/bn.js'), te: () => import('../lang/legal/te.js'), ta: () => import('../lang/legal/ta.js'),
};
/** @type {Record<string, Texts>} */
const loaded = {};

// The route table asks these before it draws the page (js/pages.js).
export const textReady = (code = currentLangCode()) => Boolean(loaded[code]);
export async function loadText(code = currentLangCode()) { loaded[code] ||= await FILES[code](); }

const DRAFT_NOTE = 'Draft: written by the developers in English and not yet reviewed by a lawyer. The texts in the other five languages are machine-assisted translations that no native speaker has checked.';

/** Minimal, safe formatting: "## heading", "- item", **bold**; everything is escaped first. */
function format(lines) {
  const inline = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  const out = [];
  let list = false;
  for (const line of lines) {
    if (line.startsWith('- ')) {
      if (!list) { out.push('<ul class="list-disc pl-5 space-y-1.5 text-sm">'); list = true; }
      out.push(`<li>${inline(line.slice(2))}</li>`);
      continue;
    }
    if (list) { out.push('</ul>'); list = false; }
    if (line.startsWith('## ')) out.push(`<h2 class="font-display font-extrabold text-lg mt-5 mb-1.5">${inline(line.slice(3))}</h2>`);
    else out.push(`<p class="text-sm">${inline(line)}</p>`);
  }
  if (list) out.push('</ul>');
  return out.join('');
}

/** @param {'PRIVACY' | 'TERMS'} kind */
function page(kind) {
  const text = loaded[currentLangCode()][kind];
  const html = pageWrap(`
    <div class="px-4 md:px-6 pt-6 pb-10 max-w-3xl mx-auto">
      <a href="#/" class="text-xs font-bold text-primary">← ${t('Back')}</a>
      <h1 class="font-display text-2xl md:text-3xl font-extrabold mt-2">${esc(text.title)}</h1>
      <div class="card p-3 mt-3 text-xs bg-accent-light text-accent-foreground font-semibold">${t('Draft: written by the developers in English and not yet reviewed by a lawyer. The texts in the other five languages are machine-assisted translations that no native speaker has checked.')}</div>
      <div class="mt-3 space-y-2 leading-relaxed">${format(text.body)}</div>
    </div>`);
  return { html };
}

export const renderPrivacy = () => page('PRIVACY');
export const renderTerms = () => page('TERMS');
/** Every language at once, for the tests. */
export async function allTexts() {
  await Promise.all(Object.keys(FILES).map(loadText));
  const pick = (/** @type {'PRIVACY' | 'TERMS'} */ kind) => Object.fromEntries(Object.entries(loaded).map(([code, texts]) => [code, texts[kind]]));
  return { privacy: pick('PRIVACY'), terms: pick('TERMS'), draftNote: DRAFT_NOTE };
}
