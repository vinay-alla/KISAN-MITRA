// @ts-check
// The grouped menu behind "More" (wide screens) and the menu button (narrower ones).
import { icon } from './icons.js';
import { t } from './i18n.js';
import { esc } from './util.js';

/** @typedef {{ path: string, label: string, icon: string }} NavItem */

const GROUPS = [
  { title: 'Buy & sell', tint: 'bg-primary/10 text-primary', paths: ['#/buyers', '#/farmers', '#/fpo', '#/demands', '#/contracts', '#/alerts'] },
  { title: 'Farm help', tint: 'bg-secondary/15 text-secondary', paths: ['#/quality-check', '#/crop-health', '#/crop-suggestions', '#/weather'] },
  { title: 'Delivery & money', tint: 'bg-accent/30 text-accent-foreground', paths: ['#/logistics', '#/history', '#/earnings'] },
  { title: 'Help & support', tint: 'bg-muted text-foreground', paths: ['#/assistant', '#/chats', '#/grievances', '#/admin'] },
];

/**
 * Splits menu links into titled groups. A link no group names still shows, under "More".
 * @param {NavItem[]} items
 */
export function groupMenu(items) {
  const groups = GROUPS.map((g) => ({
    title: g.title,
    tint: g.tint,
    items: /** @type {NavItem[]} */ (g.paths.map((p) => items.find((i) => i.path === p)).filter(Boolean)),
  })).filter((g) => g.items.length);
  const named = new Set(GROUPS.flatMap((g) => g.paths));
  const rest = items.filter((i) => !named.has(i.path));
  if (rest.length) groups.push({ title: 'More', tint: 'bg-muted text-foreground', items: rest });
  return groups;
}

/**
 * @param {NavItem} n
 * @param {string} tint
 * @param {boolean} active
 */
function linkHtml(n, tint, active) {
  return `<a href="${n.path}" ${active ? 'aria-current="page"' : ''} class="flex items-center gap-2 p-1.5 rounded-xl text-[13px] font-bold leading-tight transition ${active ? 'bg-primary text-primary-foreground' : 'text-foreground hover:bg-muted'}">
    <span class="shrink-0 w-7 h-7 rounded-lg flex items-center justify-center ${active ? 'bg-white/20' : tint}">${icon(n.icon, 'w-4 h-4')}</span>
    <span class="min-w-0 break-words">${esc(t(n.label))}</span>
  </a>`;
}

/**
 * @param {NavItem[]} items
 * @param {(path: string) => boolean} isActive
 */
export function menuHtml(items, isActive) {
  return `<div class="grid grid-cols-2 sm:grid-cols-4 gap-x-2 gap-y-4 items-start">
    ${groupMenu(items).map((g) => `
      <section class="min-w-0">
        <h2 class="px-1.5 mb-1 text-[11px] font-bold uppercase tracking-wide text-muted-foreground">${esc(t(g.title))}</h2>
        <div class="space-y-0.5">${g.items.map((n) => linkHtml(n, g.tint, isActive(n.path))).join('')}</div>
      </section>`).join('')}
  </div>`;
}
