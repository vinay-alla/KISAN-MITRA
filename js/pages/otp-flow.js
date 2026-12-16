// @ts-check
// The pieces of the sign-in page that deal with a one-time code sent to the phone (sign up, log in with a code, forgot password).
import { api } from '../api.js';
import { t, tf } from '../i18n.js';
import { esc } from '../util.js';

const inputClass = 'w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1';

/** The screen that asks for the 6-digit code. */
export function codeStepHtml(phone) {
  return `
    <p class="text-sm font-semibold">${tf('We sent a 6-digit code to {phone}.', { phone: esc(phone) })}</p>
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

/** The two links under the password box on the log-in tab. Empty when the server cannot send codes. */
export function loginLinksHtml() {
  if (!api.online || !api.otp) return '';
  return `<div class="flex items-center justify-between text-[11px] font-bold">
    <button type="button" id="use-code" class="text-primary">${t('Log in with a code instead')}</button>
    <button type="button" id="forgot-password" class="text-primary">${t('Forgot password?')}</button>
  </div>`;
}

/** Asks the server to send a code. Resolves to the seconds before another may be asked for. */
export async function askForCode(phone, purpose) {
  const sent = await api.post('api/auth/otp/request', { phone, purpose }, { auth: false });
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
