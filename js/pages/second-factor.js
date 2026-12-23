// @ts-check
// The second step of an admin's sign-in: a code from an authenticator app. The server asks for it (server/routes_second_factor.py).
import { api } from '../api.js';
import { t, tf } from '../i18n.js';
import { icon } from '../icons.js';
import { esc } from '../util.js';
import { card } from './shared.js';

const INPUT = 'w-full border border-input rounded-xl px-3 py-2.5 bg-background';
const PRIMARY = 'w-full bg-primary text-primary-foreground font-bold px-5 py-2.5 rounded-xl disabled:opacity-60';

const title = (text) => `<h2 class="font-extrabold flex items-center gap-2">${icon('shield', 'w-5 h-5 text-primary shrink-0')}${t(text)}</h2>`;
const field = (id, label, attrs) => `<label class="block text-sm font-bold mt-3" for="${id}">${t(label)}<input id="${id}" required class="mt-1 font-normal ${INPUT}" ${attrs}></label>`;
const form = (id, inner, button) => card(`<form id="${id}" class="max-w-md mx-auto">${inner}
  <p class="text-sm text-destructive font-semibold mt-2" role="alert"></p>
  <button type="submit" class="mt-3 ${PRIMARY}">${t(button)}</button></form>`);
const codeField = (attrs = 'inputmode="numeric" maxlength="7"') => field('sf-code', 'Code', `autocomplete="one-time-code" autocapitalize="characters" ${attrs}`);

/** Is this error the server asking for the second step? */
export const asksForSecondStep = (error) => ['second_factor_required', 'second_factor_setup_required'].includes(error?.code);

export const verifyHtml = () => form('sf-verify', `${title('Two-step sign-in')}
  <p class="text-sm text-muted-foreground mt-1">${t('Enter the 6-digit code from your authenticator app, or one of your recovery codes.')}</p>${codeField('maxlength="24"')}`, 'Continue');

export const passwordHtml = (required) => form('sf-password-form', `${title('Set up two-step sign-in')}
  <p class="text-sm text-muted-foreground mt-1">${t(required ? 'The admin panel needs it. ' : '')}${t('After your password you will also enter a code from an authenticator app on your phone, such as Google Authenticator or Aegis.')}</p>
  ${field('sf-password', 'Your password', 'type="password" autocomplete="current-password"')}`, 'Continue');

/** @param {{ secret: string, uri: string }} key */
export const keyHtml = ({ secret, uri }) => form('sf-confirm', `${title('Set up two-step sign-in')}
  <p class="text-sm text-muted-foreground mt-1">${t('Add this key to your authenticator app, then enter the 6-digit code it shows.')}</p>
  <code id="sf-secret" class="block mt-3 p-3 rounded-xl bg-muted text-center font-mono font-bold break-words select-all">${esc(secret.match(/.{1,4}/g)?.join(' ') || '')}</code>
  <a href="${esc(uri)}" class="block mt-2 text-center text-sm font-bold text-primary underline">${t('Open in the authenticator app on this device')}</a>${codeField()}`, 'Turn on');

/** @param {string[]} codes */
export const recoveryHtml = (codes) => card(`<div id="sf-recovery" class="max-w-md mx-auto">${title('Save your recovery codes')}
  <p class="text-sm text-muted-foreground mt-1">${t('If you lose your phone, each of these codes lets you in once. They are shown only now. Write them down and keep them away from your phone.')}</p>
  <ul class="grid sm:grid-cols-2 gap-2 mt-3">${codes.map((c) => `<li class="p-2 rounded-lg bg-muted text-center font-mono text-sm font-bold select-all">${esc(c)}</li>`).join('')}</ul>
  <button type="button" data-saved class="mt-4 ${PRIMARY}">${t('I have saved them')}</button></div>`);

/** On the overview: whether it is on, and what can be done about it. */
export const securityHtml = (s) => card(`<div class="flex flex-wrap items-center gap-3" data-second-factor>
  <div class="flex-1 min-w-[12rem]">${title('Two-step sign-in')}<p class="text-sm text-muted-foreground mt-1">${s.enabled
    ? esc(tf('It is on. Recovery codes left: {n}.', { n: s.recoveryCodesLeft }))
    : t('It is off. Anyone who learns your password can open this panel.')}</p></div>
  <div class="flex flex-wrap gap-2">${s.enabled ? `<button type="button" data-sf="recovery" class="text-xs font-bold px-3 py-2 rounded-lg border border-border">${t('New recovery codes')}</button>` : ''}
  <button type="button" data-sf="setup" class="text-xs font-bold px-3 py-2 rounded-lg ${s.enabled ? 'border border-border' : 'bg-primary text-primary-foreground'}">${t(s.enabled ? 'Use another phone' : 'Set it up')}</button></div></div>`);

/** Shows `html` in `box` and sends its form through `send`; an error from the server is shown under the field. */
function step(box, html, send) {
  box.innerHTML = html;
  const el = box.querySelector('form');
  el.querySelector('input').focus();
  el.addEventListener('submit', async (e) => {
    e.preventDefault();
    const button = el.querySelector('button[type="submit"]');
    const error = el.querySelector('[role="alert"]');
    button.disabled = true;
    error.textContent = '';
    try { await send(el.querySelector('input').value); } catch (err) {
      error.textContent = t(err.message);
      button.disabled = false;
      el.querySelector('input').select();
    }
  });
}

function showRecovery(box, codes, done) {
  box.innerHTML = recoveryHtml(codes);
  box.querySelector('[data-saved]').addEventListener('click', done);
}

/** Password, then the key, then a code from it, then the recovery codes. */
export function startSetup(box, done, required = false) {
  step(box, passwordHtml(required), async (password) => {
    const key = await api.post('api/admin/2fa/setup', { password });
    step(box, keyHtml(key), async (code) => { showRecovery(box, (await api.post('api/admin/2fa/confirm', { code })).recoveryCodes, done); });
  });
}

/** Draws whichever step the server asked for. `done` opens the page that was wanted. */
export function askSecondStep(box, error, done) {
  if (error.code === 'second_factor_setup_required') startSetup(box, done, true);
  else step(box, verifyHtml(), async (code) => { await api.post('api/admin/2fa/verify', { code }); done(); });
}

/** The two buttons of `securityHtml`. */
export function wireSecurity(root, done) {
  const page = (e) => e.currentTarget.closest('#admin-body');
  root.querySelector('[data-sf="setup"]')?.addEventListener('click', (e) => startSetup(page(e), done));
  root.querySelector('[data-sf="recovery"]')?.addEventListener('click', (e) => showNewCodesForm(page(e), done));
}

function showNewCodesForm(box, done) {
  step(box, form('sf-new-codes', `${title('New recovery codes')}
    <p class="text-sm text-muted-foreground mt-1">${t('The old recovery codes stop working. Enter the 6-digit code from your authenticator app.')}</p>${codeField()}`, 'Continue'),
  async (code) => { showRecovery(box, (await api.post('api/admin/2fa/recovery', { code })).recoveryCodes, done); });
}
