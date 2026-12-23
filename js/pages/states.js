// @ts-check
// What a screen shows in place of its content: still loading, nothing there, or could not be loaded (with a way to try again).
// e2e/states.spec.js checks all three on every screen, through the data-state attribute.
import { t } from '../i18n.js';
import { icon } from '../icons.js';
import { hasSynced, isRemote, syncPhase } from '../remote.js';
import { esc } from '../util.js';

/** @param {string} [text] already translated */
export function loadingHtml(text = t('Loading…')) {
  return `<div data-state="loading" role="status" class="card p-4 flex items-center justify-center gap-2 text-sm font-semibold text-muted-foreground"><span class="spinner inline-block w-4 h-4 border-2 border-primary border-t-transparent rounded-full" aria-hidden="true"></span>${esc(text)}</div>`;
}

/**
 * `always`: true whatever the server says (a built-in list), so it need not wait for the account's data.
 * @param {string} text already translated @param {{ detail?: string, iconName?: string, always?: boolean }} [options]
 */
export function emptyHtml(text, { detail = '', iconName = 'package', always = false } = {}) {
  return `<div data-state="empty" ${always ? 'data-always' : ''} class="card p-4 text-center">
    <div class="mx-auto w-14 h-14 rounded-full bg-primary-light flex items-center justify-center text-primary mb-3">${icon(iconName, 'w-6 h-6')}</div>
    <div class="font-bold">${esc(text)}</div>${detail ? `<p class="text-sm text-muted-foreground mt-1">${esc(detail)}</p>` : ''}</div>`;
}

/** @param {string} message already translated @param {{ retry?: boolean }} [options] */
export function errorHtml(message, { retry = true } = {}) {
  return `<div data-state="error" role="alert" class="card p-4 text-center">
    <div class="flex items-center justify-center gap-2 text-sm font-semibold text-destructive">${icon('alert', 'w-4 h-4 shrink-0')}<span>${esc(message)}</span></div>
    ${retry ? `<button type="button" data-retry class="mt-3 border border-primary text-primary text-sm font-bold px-5 py-2 rounded-xl hover:bg-primary-light transition">${t('Try again')}</button>` : ''}</div>`;
}

/**
 * For a list kept in the store: "nothing here" is only true once the account's data has arrived.
 * @param {string} text already translated @param {{ detail?: string, iconName?: string }} [options]
 */
export function syncedEmptyHtml(text, options) {
  if (!isRemote() || hasSynced()) return emptyHtml(text, options);
  if (syncPhase() === 'error') return `<p class="card p-4 text-center text-sm text-muted-foreground">${t('Not loaded yet.')}</p>`;      // the bar above says why, and has the button
  return loadingHtml();
}

/**
 * Fills `box` from the server: loading at first, then `draw(data)`, or the reason it failed with a button to try again.
 * With `quiet` (a refresh in the background) what is on screen stays while it runs, and stays if it fails.
 * @param {HTMLElement} box @param {() => any} fetcher @param {(data: any) => void} draw
 */
export function loader(box, fetcher, draw) {
  let latest = 0;
  return async function load({ quiet = false } = {}) {
    const mine = ++latest;
    if (!quiet) box.innerHTML = loadingHtml();
    let data;
    try { data = await fetcher(); } catch (e) {
      if (mine !== latest || !box.isConnected || quiet) return;
      box.innerHTML = errorHtml(t(/** @type {Error} */ (e).message));
      box.querySelector('[data-retry]')?.addEventListener('click', () => load());
      return;
    }
    if (mine === latest && box.isConnected) draw(data);      // a slow answer never lands on a page the person has left
  };
}
