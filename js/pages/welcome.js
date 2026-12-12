// @ts-check
// First run for a real account: where you farm or trade, and the name of your business or FPO. Shown once, before the home screen.
import { api } from '../api.js';
import { t } from '../i18n.js';
import { icon } from '../icons.js';
import { store } from '../store.js';
import { toast } from '../ui.js';
import { esc } from '../util.js';
import { navigateTo, wireLocateButton } from './shared.js';

const input = 'w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1';

export function renderWelcome() {
  const user = store.get().user || {};
  const role = user.role;
  const business = role === 'buyer'
    ? `<div><label for="wf-company" class="text-xs font-bold text-muted-foreground">${t('Company / Firm')}</label><input id="wf-company" maxlength="80" value="${esc(user.company || '')}" class="${input}" /></div>`
    : role === 'fpo_operator'
    ? `<div><label for="wf-fpo" class="text-xs font-bold text-muted-foreground">${t('FPO Name')}</label><input id="wf-fpo" maxlength="80" value="${esc(user.fpo || '')}" class="${input}" /></div>`
    : `<div><label for="wf-fpo" class="text-xs font-bold text-muted-foreground">${t('Your FPO (if you are in one)')}</label><input id="wf-fpo" maxlength="80" value="${esc(user.fpo || '')}" class="${input}" /></div>`;
  const html = `
    <div class="page-photo-bg"></div>
    <div class="min-h-screen flex items-start justify-center px-4 py-10 relative z-10 page-enter">
      <div class="w-full max-w-sm card p-5 shadow-soft bg-white/95 backdrop-blur">
        <h1 class="font-display text-2xl font-extrabold">${t('Welcome to Kisan Mitra')}</h1>
        <p class="text-sm text-muted-foreground mt-1">${t('Tell us where you are so we can show prices and buyers near you. You can change this later in your profile.')}</p>
        <form id="welcome-form" class="space-y-3 mt-4" novalidate>
          <div>
            <div class="flex items-center justify-between">
              <label for="wf-location" class="text-xs font-bold text-muted-foreground">${t(role === 'farmer' ? 'Village / District' : 'Location')}</label>
              <button type="button" id="wf-locate" class="text-[11px] font-bold text-primary inline-flex items-center gap-1">${icon('pin', 'w-3 h-3')}${t('Use my current location')}</button>
            </div>
            <input id="wf-location" maxlength="80" value="${esc(user.location || '')}" placeholder="${esc(t('e.g. Nashik, Maharashtra'))}" class="${input}" />
          </div>
          ${business}
          <p id="welcome-error" class="text-xs text-destructive font-semibold min-h-[1rem]" role="alert"></p>
          <button type="submit" class="w-full bg-primary text-primary-foreground font-display font-bold py-3 rounded-xl hover:opacity-90 transition shadow-soft">${t('Continue')}</button>
        </form>
      </div>
    </div>`;

  function mount(root) {
    const form = root.querySelector('#welcome-form');
    const errorEl = root.querySelector('#welcome-error');
    const locationEl = root.querySelector('#wf-location');
    wireLocateButton(root.querySelector('#wf-locate'), ({ location }) => { locationEl.value = location; });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      errorEl.textContent = '';
      const location = locationEl.value.trim();
      const company = root.querySelector('#wf-company')?.value.trim() || '';
      const fpo = root.querySelector('#wf-fpo')?.value.trim() || '';
      if (location.length < 2) { errorEl.textContent = t('Tell us where you are (village, district, state).'); return; }
      if (role === 'buyer' && !company) { errorEl.textContent = t('Enter your company or firm name.'); return; }
      if (role === 'fpo_operator' && !fpo) { errorEl.textContent = t('Enter the name of your FPO.'); return; }
      try {
        const { user: saved } = await api.post('api/me/onboarding', { location, language: store.get().language, ...(role === 'buyer' ? { company } : { fpo }) });
        store.set({ user: { ...store.get().user, ...saved }, fpoJoined: !!saved.fpo });
        toast('You are all set', { tone: 'success', icon: 'checkCircle' });
        navigateTo('#/', true);
      } catch (err) { errorEl.textContent = err.message; }
    });
  }

  return { html, mount };
}

/** Whether this signed-in account still has to go through the first-run screen. Only a real server (demo mode off) asks for it. */
export function needsWelcome() {
  const user = store.get().user;
  return api.online && !api.demoMode && !!api.token && !!user && user.onboarded === false;
}
