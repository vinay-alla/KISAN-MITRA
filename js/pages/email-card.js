// @ts-check
// The optional email address on the profile page. A sign-in code can be sent to it when a text message does not arrive.
import { api } from '../api.js';
import { t, tf } from '../i18n.js';
import { store } from '../store.js';
import { toast } from '../ui.js';
import { esc } from '../util.js';
import { askErrorText, countdown, readCode } from './otp-flow.js';
import { card } from './shared.js';

const inputClass = 'w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1';
const buttonClass = 'w-full bg-primary text-primary-foreground font-bold py-2.5 rounded-xl disabled:opacity-60';
const field = (id, label, attrs) => `<div><label for="${id}" class="text-xs font-bold text-muted-foreground">${t(label)}</label><input id="${id}" ${attrs} class="${inputClass}" /></div>`;
const passwordField = () => field('email-password', 'Password', 'type="password" autocomplete="current-password" maxlength="128"');

/** @param {{ email?: string | null }} user  @param {string} [pending] the address a code was just sent to */
export function emailCardHtml(user, pending = '') {
  const body = pending
    ? `<p class="text-sm font-semibold">${esc(tf('We sent a 6-digit code to {email}.', { email: pending }))}</p>
      ${field('email-code', 'Enter the 6-digit code', 'inputmode="numeric" autocomplete="one-time-code" maxlength="6"')}
      <button type="submit" class="${buttonClass}">${t('Confirm email')}</button>
      <button type="button" id="email-again" class="text-[11px] font-bold text-primary disabled:text-muted-foreground" disabled></button>`
    : user.email
      ? `<p class="text-sm font-bold break-all">${esc(user.email)}</p>
        ${passwordField()}
        <button type="submit" class="w-full border border-destructive/40 text-destructive font-bold py-2.5 rounded-xl">${t('Remove email')}</button>`
      : `${field('email-address', 'Email address', 'type="email" autocomplete="email" maxlength="254"')}
        ${passwordField()}
        <button type="submit" class="${buttonClass}">${t('Email me the code')}</button>`;
  return card(`
    <h3 class="font-bold text-sm">${t('Email for sign-in codes')}</h3>
    <p class="text-xs text-muted-foreground mt-1 mb-3">${t('Optional. If a text message does not reach you, a sign-in code can be sent here.')}</p>
    <form id="email-form" class="space-y-3" novalidate>
      ${body}
      <p id="email-error" role="alert" class="text-xs text-destructive font-semibold min-h-[1rem]"></p>
    </form>`);
}

export const looksLikeEmail = (value) => /^[^@\s<>,;:"\\]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}$/.test(value);

/** Draws the card into `slot` and runs it. */
export function mountEmail(slot) {
  let pending = '';
  let password = '';
  let stop = () => {};

  const remember = (email) => store.set({ user: { ...store.get().user, email } });

  function draw() {
    stop();
    slot.innerHTML = emailCardHtml(store.get().user || {}, pending);
    const form = slot.querySelector('#email-form');
    const error = slot.querySelector('#email-error');
    const fail = (err) => { error.textContent = askErrorText(err); };
    const send = async () => {
      const sent = await api.post('api/me/email/request', { email: pending, password });
      return sent.resendIn ?? 30;
    };
    const again = slot.querySelector('#email-again');
    if (again) {
      stop = countdown(again, 30);
      again.addEventListener('click', async () => {
        error.textContent = '';
        try { stop(); stop = countdown(again, await send()); } catch (err) { fail(err); }
      });
    }
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      error.textContent = '';
      const button = form.querySelector('button[type="submit"]');
      button.disabled = true;
      try {
        if (pending) {
          const code = readCode(form.querySelector('#email-code').value);
          if (!code) { error.textContent = t('Enter the 6-digit code.'); return; }
          const done = await api.post('api/me/email/verify', { email: pending, code });
          pending = ''; password = '';
          remember(done.email);
          toast(t('Email saved.'), { tone: 'success' });
          draw();
        } else if (store.get().user?.email) {
          await api.del('api/me/email', { password: form.querySelector('#email-password').value });
          remember(null);
          toast(t('Email removed.'), { tone: 'success' });
          draw();
        } else {
          const address = form.querySelector('#email-address').value.trim().toLowerCase();
          password = form.querySelector('#email-password').value;
          if (!looksLikeEmail(address)) { error.textContent = t('Enter a valid email address.'); return; }
          if (!password) { error.textContent = t('Enter your password.'); return; }
          pending = address;
          try { await send(); } catch (err) { pending = ''; throw err; }
          draw();
        }
      } catch (err) {
        fail(err);
      } finally {
        button.disabled = false;
      }
    });
  }

  draw();
}
