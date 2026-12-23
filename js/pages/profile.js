// @ts-check
// The profile page.
import { t, tf, names, dateText } from '../i18n.js';
import { icon } from '../icons.js';
import { allLots, allOrders, endSession } from '../remote.js';
import { store } from '../store.js';
import { toast } from '../ui.js';
import { esc, initials } from '../util.js';
import { api } from '../api.js';
import { mountKyc } from './kyc.js';
import { mountEmail } from './email-card.js';
import { mountPrivacy } from './privacy-panel.js';
import { card, currentFarmer, languageButtonsHtml, navigateTo, openEditProfileModal, pageWrap, prototypeDisclaimerHtml, renderBuyerProfile, renderFpoOperatorProfile } from './shared.js';
import { productionMode } from '../production.js';

export function renderProfile() {
  const role = store.get().user?.role;
  if (role === 'buyer') return withExtras(renderBuyerProfile(), role);
  if (role === 'fpo_operator') return withExtras(renderFpoOperatorProfile(), role);
  return withExtras(renderFarmerProfile(), role);
}

// Under the verification form (buyers, FPO operators) and above the disclaimer: the privacy box, when there is a server.
function withExtras(page, role) {
  return {
    html: page.html,
    mount(root) {
      page.mount(root);
      const slot = root.querySelector('#kyc-slot');
      if (slot) mountKyc(slot, role);
      const privacy = root.querySelector('#privacy-slot');
      if (privacy && api.online && !store.get().user?.isDemo) mountPrivacy(privacy);
      else if (privacy) privacy.innerHTML = legalLinksHtml();
      const email = root.querySelector('#email-slot');
      if (email && api.online && api.emailCodes && !store.get().user?.isDemo) mountEmail(email);
    },
  };
}

function legalLinksHtml() {
  return `<p class="text-xs text-center text-muted-foreground"><a href="#/privacy" class="font-bold text-primary">${t('Privacy notice')}</a> · <a href="#/terms" class="font-bold text-primary">${t('Terms of use')}</a></p>`;
}

function renderFarmerProfile() {
  const F = currentFarmer();
  const st = store.get();
  const html = `<div class="page-photo-bg" style="background-image:url('./assets/farmer-profile-hero.jpg')"></div>` + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6 pb-2">
      <h1 class="font-display text-2xl md:text-3xl font-extrabold text-white drop-shadow-md">${t('Profile')}</h1>
      <p class="text-white/90 mt-1 drop-shadow">${t('Your account, language &amp; voice preferences')}</p>
    </div>
    <div class="px-4 md:px-6">
      ${card(`
        <div class="flex items-center gap-3">
          <div class="w-16 h-16 rounded-full bg-primary text-primary-foreground flex items-center justify-center text-2xl font-extrabold shrink-0">${initials(names(F.fullName))}</div>
          <div class="flex-1 min-w-0">
            <div class="font-extrabold text-lg">${esc(names(F.fullName))}</div>
            <div class="text-xs text-muted-foreground">${esc(F.phone)}</div>
            <div class="text-xs text-muted-foreground">${esc(names(F.location))} · ${tf('Member since {date}', { date: esc(dateText(F.memberSince)) })}</div>
          </div>
          <button id="edit-profile-btn" class="text-xs font-bold text-primary shrink-0 inline-flex items-center gap-1">${icon('edit', 'w-3.5 h-3.5')}${t('Edit Profile')}</button>
        </div>
      `)}
    </div>

    <div class="px-4 md:px-6 mt-5 grid grid-cols-3 gap-3">
      ${[[allLots().length, 'Lots Listed'], [allOrders().filter((o) => o.stage >= 3).length, 'Completed Sales'], productionMode() ? [allOrders().length, 'Orders'] : ['+9%', 'Avg. FPO Gain']].map(([v, l]) => card(`<div class="text-center"><div class="text-lg font-extrabold text-primary">${v}</div><div class="text-[10px] text-muted-foreground font-semibold mt-0.5">${t(l)}</div></div>`)).join('')}
    </div>

    <div class="px-4 md:px-6 mt-6">
      <h3 class="font-extrabold mb-3 flex items-center gap-2 text-white drop-shadow-md">${icon('languages', 'w-4 h-4')}${t('Language')}</h3>
      ${card(`
        <div class="grid grid-cols-3 gap-2" id="lang-options">
          ${languageButtonsHtml(st.language)}
        </div>
      `)}
    </div>

    <div class="px-4 md:px-6 mt-5">
      ${card(`
        <div class="flex items-center justify-between">
          <div class="flex items-center gap-2 font-bold text-sm">${icon('mic', 'w-4 h-4 text-primary')}${t('Tap &amp; Speak (Voice Queries)')}</div>
          <button id="voice-toggle" class="w-12 h-7 rounded-full ${st.voiceEnabled === false ? 'bg-muted' : 'bg-primary'} relative transition">
            <span class="absolute top-0.5 ${st.voiceEnabled === false ? 'left-0.5' : 'left-5'} w-6 h-6 bg-white rounded-full shadow transition-all"></span>
          </button>
        </div>
      `)}
    </div>

    <div class="px-4 md:px-6 mt-5">
      ${card(`
        <div class="flex items-center gap-3 mb-3">
          ${icon('users', 'w-5 h-5 text-primary')}
          <div>
            <div class="font-bold text-sm">${F.fpo ? esc(names(F.fpo)) : t('No FPO added')}</div>
            <div class="text-xs text-muted-foreground">${t(st.fpoJoined !== false ? 'Active member' : 'Not a member')}</div>
          </div>
          <a href="#/fpo" class="ml-auto text-xs font-bold text-primary">${t('Manage')}</a>
        </div>
      `)}
    </div>

    <div class="px-4 md:px-6 mt-6">
      <button id="logout-btn" class="w-full inline-flex items-center justify-center gap-2 border border-destructive/40 text-destructive font-bold py-3 rounded-xl hover:bg-destructive/10 transition">${icon('logout', 'w-4 h-4')}${t('Log Out')}</button>
    </div>
    <div class="px-4 md:px-6 mt-5" id="email-slot"></div>
    <div class="px-4 md:px-6 mt-5" id="privacy-slot"></div>
    ${prototypeDisclaimerHtml()}
  `);

  function mount(root) {
    root.querySelectorAll('.lang-btn').forEach((b) => b.addEventListener('click', () => {
      store.setLanguage(b.dataset.lang);
      toast(tf('Language set to {lang}', { lang: b.dataset.lang }), { tone: 'success', icon: 'languages' });
      navigateTo('#/profile', true);
    }));
    root.querySelector('#voice-toggle').addEventListener('click', () => {
      store.set({ voiceEnabled: st.voiceEnabled === false ? true : false });
      navigateTo('#/profile', true);
    });
    root.querySelector('#edit-profile-btn').addEventListener('click', () => openEditProfileModal([
      { key: 'fullName', label: 'Full Name', value: F.fullName },
      { key: 'phone', label: 'Phone Number', value: F.phone },
      { key: 'location', label: 'Village / District', value: F.location },
    ]));
    root.querySelector('#logout-btn').addEventListener('click', async () => {
      await endSession();
      toast('Logged out', { icon: 'logout' });
      navigateTo('#/login', true);
    });
  }

  return { html, mount };
}
