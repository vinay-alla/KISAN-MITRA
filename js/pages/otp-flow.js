// @ts-check
// The pieces of the sign-in page that deal with a one-time code sent to the phone (sign up, log in with a code, forgot password).
import { api } from '../api.js';
import { t, tf } from '../i18n.js';
import { esc } from '../util.js';

const inputClass = 'w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1';

/** The screen that asks for the 6-digit code. */
export function codeStepHtml(phone, channel = 'sms') {
  // By email the page cannot say a code was sent: whether this number has an address is not revealed.
  const sentTo = channel === 'email' ? t('If this number has an email address on its account, we sent a 6-digit code to it.')
    : tf('We sent a 6-digit code to {phone}.', { phone: esc(phone) });
  return `
    <p class="text-sm font-semibold">${sentTo}</p>
    <div>
      <label for="lf-code" class="text-xs font-bold text-muted-foreground">${t('Enter the 6-digit code')}</label>
      <input id="lf-code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="••••••" class="${inputClass} text-center tracking-[0.5em] text-lg font-bold" />
    </div>
    <div class="flex items-center justify-between text-[11px] font-bold">
      <button type="button" id="resend-code" class="text-primary disabled:text-muted-foreground" disabled></button>
      <button type="button" id="change-number" class="text-primary">${t('Change number')}</button>
    </div>`;
}

/** The screen that asks for the new password after a reset code was accepted. */
export function newPasswordHtml() {
  const field = (id, label) => `<div><label for="${id}" class="text-xs font-bold text-muted-foreground">${t(label)}</label><input id="${id}" type="password" placeholder="••••••••" class="${inputClass}" /></div>`;
  return field('lf-new-password', 'New password') + field('lf-new-password2', 'Confirm Password');
}

/** The links under the password box on the log-in tab. Empty when the server cannot send codes. */
export function loginLinksHtml() {
  if (!api.online || !(api.otp || api.emailCodes)) return '';
  const link = (id, label) => `<button type="button" id="${id}" class="text-primary">${t(label)}</button>`;
  return `<div class="flex flex-wrap items-center justify-between gap-2 text-[11px] font-bold">
    ${api.otp ? link('use-code', 'Log in with a code instead') + link('forgot-password', 'Forgot password?') : ''}
    ${api.emailCodes ? link('use-email-code', 'Email me a code instead') : ''}
  </div>`;
}

/** Asks the server to send a code. Resolves to the seconds before another may be asked for. */
export async function askForCode(phone, purpose, channel = 'sms') {
  const sent = await api.post('api/auth/otp/request', { phone, purpose, ...(channel === 'email' ? { channel } : {}) }, { auth: false });
  return sent.resendIn ?? 30;
}

/** Counts the resend button down. Returns a function that stops it. */
export function countdown(button, seconds) {
  let left = seconds;
  const draw = () => {
    button.disabled = left > 0;
    button.textContent = left > 0 ? tf('Resend code in {s}s', { s: left }) : t('Resend code');
  };
  draw();
  const timer = setInterval(() => { left -= 1; draw(); if (left <= 0) clearInterval(timer); }, 1000);
  return () => clearInterval(timer);
}

/** A 6-digit string, or '' */
export const readCode = (value) => (/^\d{6}$/.test(String(value || '').trim()) ? String(value).trim() : '');

/** A server's error message in the person's language. */
export const askErrorText = (err) => t(err?.message || 'Something went wrong. Please try again.');
