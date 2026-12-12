// @ts-check
// "Your data and privacy" on the profile page (with a server): the notices, a copy of your data, and deleting the account.
// And the box that asks a signed-in person to accept a new privacy notice and terms.
import { api } from '../api.js';
import { t } from '../i18n.js';
import { endSession } from '../remote.js';
import { closeModal, openModal, toast } from '../ui.js';
import { card, navigateTo } from './shared.js';

export function privacyCardHtml() {
  return card(`
    <b class="text-sm">${t('Your data and privacy')}</b>
    <div class="flex gap-4 mt-2 text-xs font-bold">
      <a href="#/privacy" class="text-primary">${t('Privacy notice')}</a>
      <a href="#/terms" class="text-primary">${t('Terms of use')}</a>
    </div>
    <div class="mt-3 space-y-3">
      <div>
        <button type="button" id="data-download" class="w-full border border-border font-bold text-sm py-2.5 rounded-xl hover:bg-muted transition">${t('Download my data')}</button>
        <p class="text-[11px] text-muted-foreground mt-1">${t('A copy of everything the app holds about you, as a file.')}</p>
      </div>
      <div>
        <button type="button" id="account-delete" class="w-full border border-destructive/40 text-destructive font-bold text-sm py-2.5 rounded-xl hover:bg-destructive/10 transition">${t('Delete my account')}</button>
        <p class="text-[11px] text-muted-foreground mt-1">${t('This erases your name, number, password, documents, alerts and notifications. Orders and contracts the other side relies on stay, without your number.')}</p>
      </div>
    </div>`);
}

function saveFile(name, text) {
  const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
  const a = Object.assign(document.createElement('a'), { href: url, download: name });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function mountPrivacy(slot) {
  slot.innerHTML = privacyCardHtml();
  slot.querySelector('#data-download').addEventListener('click', async (e) => {
    const button = /** @type {HTMLButtonElement} */ (e.currentTarget);
    button.disabled = true;
    try {
      const data = await api.get('api/me/export');
      saveFile(`kisan-mitra-my-data-${new Date().toISOString().slice(0, 10)}.json`, JSON.stringify(data, null, 2));
      toast(t('Your data file was downloaded.'), { tone: 'success' });
    } catch (err) {
      toast(t(err.message), { tone: 'error' });
    } finally {
      button.disabled = false;
    }
  });
  slot.querySelector('#account-delete').addEventListener('click', () => {
    openModal(`
      <form id="delete-form" class="p-5" novalidate>
        <h3 class="font-display font-extrabold text-lg">${t('Delete my account')}</h3>
        <p class="text-sm mt-2">${t('Enter your password to delete your account. This cannot be undone.')}</p>
        <label for="delete-password" class="text-xs font-bold text-muted-foreground mt-3 block">${t('Password')}</label>
        <input id="delete-password" type="password" autocomplete="current-password" maxlength="128" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1" />
        <p id="delete-error" role="alert" class="text-xs text-destructive font-semibold min-h-[1rem] mt-1"></p>
        <div class="flex gap-2 mt-3">
          <button type="button" data-close class="flex-1 border border-border font-bold py-2.5 rounded-xl">${t('Cancel')}</button>
          <button type="submit" class="flex-1 bg-destructive text-white font-bold py-2.5 rounded-xl">${t('Delete my account')}</button>
        </div>
      </form>`, {
      onMount(root) {
        const form = root.querySelector('#delete-form');
        const error = root.querySelector('#delete-error');
        form.addEventListener('submit', async (e) => {
          e.preventDefault();
          const password = form.querySelector('#delete-password').value;
          if (!password) { error.textContent = t('Enter your password.'); return; }
          try {
            await api.del('api/me', { password });
          } catch (err) {
            error.textContent = t(err.message);
            return;
          }
          closeModal();
          await endSession();
          toast(t('Your account was deleted.'), { tone: 'success' });
          navigateTo('#/login', true);
        });
      },
    });
  });
}

/**
 * Asks for the current notice and terms to be accepted, before anything else can be done.
 * @param {() => void} done
 */
export function openPolicyGate(done) {
  openModal(`
    <div class="p-5" data-gate>
      <h3 class="font-display font-extrabold text-lg">${t('We updated our privacy notice and terms')}</h3>
      <p class="text-sm mt-2">${t('Please read and accept them to keep using Kisan Mitra.')}</p>
      <div class="flex gap-4 mt-3 text-sm font-bold">
        <a href="#/privacy" target="_blank" rel="noopener" class="text-primary">${t('Privacy notice')}</a>
        <a href="#/terms" target="_blank" rel="noopener" class="text-primary">${t('Terms of use')}</a>
      </div>
      <p id="gate-error" role="alert" class="text-xs text-destructive font-semibold min-h-[1rem] mt-2"></p>
      <div class="flex gap-2 mt-3">
        <button type="button" id="gate-leave" class="flex-1 border border-border font-bold py-2.5 rounded-xl">${t('Log Out')}</button>
        <button type="button" id="gate-accept" class="flex-1 bg-primary text-primary-foreground font-bold py-2.5 rounded-xl">${t('Accept')}</button>
      </div>
    </div>`, {
    onMount(root) {
      root.querySelector('#gate-accept').addEventListener('click', async () => {
        try {
          await api.post('api/me/policy', { version: api.policyVersion });
        } catch (err) {
          root.querySelector('#gate-error').textContent = t(err.message);
          return;
        }
        closeModal();
        done();
      });
      root.querySelector('#gate-leave').addEventListener('click', async () => {
        closeModal();
        await endSession();
        navigateTo('#/login', true);
      });
    },
  });
}
