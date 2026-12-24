// @ts-check
import { icon, iconFilled, navIcon, kisanMitraMark } from './icons.js';
import {
  FARMER_BOTTOM_NAV, FARMER_MORE_NAV, BUYER_BOTTOM_NAV, BUYER_MORE_NAV,
  FPO_OPERATOR_BOTTOM_NAV, FPO_OPERATOR_MORE_NAV, ALERTS,
} from './data.js';
import { ROUTES, loadPage, pageReady, renderDynamic } from './pages.js';
import { setNavigator } from './navigate.js';
import { needsWelcome } from './pages/welcome.js';
import { closeModal, openModal, toast } from './ui.js';
import { store } from './store.js';
import { t, tf, currentLangCode, languageReady, loadLanguage, localDate } from './i18n.js';
import { esc } from './util.js';
import { api } from './api.js';
import { canAccess } from './logic.js';
import { menuHtml } from './menu.js';
import { openPolicyGate } from './pages/privacy-panel.js';
import { loadForecasts } from './forecast.js';
import { fetchNotifications, flushOutbox, initRemote, isLive, isRemote, markNotificationsRead, outboxSize, pull, syncPhase } from './remote.js';
import { errorHtml, loadingHtml } from './pages/states.js';

const headerEl = document.getElementById('app-header');
const syncStateEl = document.getElementById('sync-state');
const mainEl = document.getElementById('app-main');
const bottomNavEl = document.getElementById('bottom-nav');
const overlayEl = document.getElementById('menu-overlay');
const skipLinkEl = document.querySelector('.skip-link');

let menuOpen = false;
let moreOpen = false; // desktop "More" dropdown

function currentPath() {
  const h = location.hash.replace(/^#/, '') || '/';
  return h;
}

function isActive(path, navPath) {
  const p = navPath.slice(1); // strip '#'
  if (p === '/') return path === '/';
  return path === p || path.startsWith(p + '/');
}

const ADMIN_LINK = { path: '#/admin', label: 'Admin', icon: 'shield' };

function navFor(user) {
  const nav = user?.role === 'buyer' ? { bottom: BUYER_BOTTOM_NAV, more: BUYER_MORE_NAV }
    : user?.role === 'fpo_operator' ? { bottom: FPO_OPERATOR_BOTTOM_NAV, more: FPO_OPERATOR_MORE_NAV }
      : { bottom: FARMER_BOTTOM_NAV, more: FARMER_MORE_NAV };
  return user?.isAdmin ? { bottom: nav.bottom, more: [...nav.more, ADMIN_LINK] } : nav;
}

const ROLE_BADGE = { buyer: 'BUYER', fpo_operator: 'FPO OPERATOR' };

// Messages, with the number unread. Only with a server, and only for the two sides who chat.
function chatLinkHtml(user) {
  if (!isRemote() || !['farmer', 'buyer'].includes(user?.role)) return '';
  const unread = store.get().remote.unreadChats || 0;
  return `<a id="chat-link" href="#/chats" aria-label="${esc(unread ? tf('Messages: {n} unread', { n: unread }) : t('Messages'))}" class="relative w-10 h-10 rounded-full border border-border flex items-center justify-center hover:bg-muted transition">
    ${icon('message', 'w-5 h-5')}
    ${unread ? `<span id="chat-unread" class="absolute -top-1 -right-1 min-w-[1.1rem] text-center text-[10px] font-bold bg-destructive text-destructive-foreground rounded-full px-1">${unread > 99 ? '99+' : unread}</span>` : ''}
  </a>`;
}

function renderHeader(path) {
  const user = store.get().user;
  const { bottom, more } = navFor(user);
  const moreActive = more.some((n) => isActive(path, n.path));
  headerEl.innerHTML = `
    <div class="relative max-w-6xl mx-auto flex items-center justify-between gap-2 sm:gap-3 px-3 sm:px-4 md:px-6 py-2">
      <a href="#/" aria-label="${esc(t('Kisan Mitra — home'))}" class="flex items-center gap-2.5 shrink-0">
        <div class="w-9 h-9 rounded-full bg-white border border-border flex items-center justify-center shadow-soft">${kisanMitraMark('w-6 h-6')}</div>
        <span class="font-display font-extrabold text-lg tracking-tight whitespace-nowrap">${t('Kisan Mitra')}</span>
        ${ROLE_BADGE[user?.role] ? `<span class="max-[420px]:hidden whitespace-nowrap text-[10px] font-bold px-2 py-0.5 rounded-full bg-secondary/15 text-secondary">${t(ROLE_BADGE[user.role])}</span>` : ''}
      </a>

      <nav aria-label="${esc(t('Main'))}" class="hidden lg:flex items-center gap-0.5">
        ${bottom.map((n) => `
          <a href="${n.path}" ${isActive(path, n.path) ? 'aria-current="page"' : ''} class="flex items-center gap-1.5 px-2.5 py-2 rounded-lg text-sm font-bold whitespace-nowrap transition ${isActive(path, n.path) ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted'}">
            ${navIcon(n.icon, 'w-5 h-5 hidden xl:block')} ${t(n.label)}
          </a>`).join('')}
        <div>
          <button id="more-toggle" aria-haspopup="true" aria-expanded="${moreOpen}" class="flex items-center gap-1 px-2.5 py-2 rounded-lg text-sm font-bold whitespace-nowrap transition ${moreActive ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-muted'}">
            ${t('More')} ${icon('chevronDown', `w-4 h-4 transition ${moreOpen ? 'rotate-180' : ''}`)}
          </button>
          ${moreOpen ? `
          <div id="more-panel" class="absolute right-4 md:right-6 top-full mt-1 w-[46rem] max-w-[calc(100%-2rem)] max-h-[calc(100vh-4.5rem)] overflow-y-auto bg-card border border-border rounded-2xl shadow-xl p-3 z-50">
            ${menuHtml(more, (p) => isActive(path, p))}
          </div>` : ''}
        </div>
      </nav>

      <div class="flex items-center gap-1.5 sm:gap-2 shrink-0">
        ${chatLinkHtml(user)}
        <span id="sync-badge" role="status" title="${esc(syncText(outboxSize()))}" class="${isRemote() && outboxSize() ? '' : 'hidden'} items-center gap-1 text-[10px] font-bold text-accent-foreground bg-accent/30 rounded-full px-2 py-1 inline-flex">${icon('cloud', 'w-3 h-3')}<span id="sync-count" class="max-sm:sr-only truncate sm:max-w-[7rem] lg:max-xl:max-w-[3rem]">${syncText(outboxSize())}</span></span>
        <span id="live-badge" title="${t('Live updates connected')}" class="${isRemote() && isLive() ? '' : 'hidden'} inline-flex max-sm:hidden items-center gap-1 text-[10px] font-bold text-primary bg-primary/10 rounded-full px-2 py-1"><span class="w-1.5 h-1.5 rounded-full bg-primary animate-pulse"></span><span class="lg:max-xl:sr-only">${t('Live')}</span></span>
        <button id="bell-toggle" aria-label="${esc(t('Market alerts'))}" class="relative w-10 h-10 rounded-full border border-border flex items-center justify-center hover:bg-muted transition">
          ${iconFilled('bell', 'w-5 h-5')}
          ${!isRemote() || store.get().remote.unread > 0 ? '<span class="absolute top-1.5 right-2 w-2 h-2 rounded-full bg-destructive"></span>' : ''}
        </button>
        <button id="menu-toggle" aria-label="${menuOpen ? t('Close menu') : t('Open menu')}" aria-expanded="${menuOpen}" class="lg:hidden w-10 h-10 rounded-full border border-border flex items-center justify-center hover:bg-muted transition">
          ${menuOpen ? icon('x', 'w-5 h-5') : iconFilled('menu', 'w-5 h-5')}
        </button>
      </div>
    </div>`;

  headerEl.querySelector('#more-toggle').addEventListener('click', (e) => {
    e.stopPropagation();
    moreOpen = !moreOpen;
    renderHeader(currentPath());
    if (moreOpen) headerEl.querySelector('#more-panel a')?.focus();
  });

  headerEl.querySelector('#menu-toggle').addEventListener('click', () => {
    menuOpen = !menuOpen;
    renderHeader(currentPath());
    renderOverlay(currentPath());
  });

  headerEl.querySelector('#bell-toggle').addEventListener('click', async () => {
    // Real notifications (bids, accepted offers, order and grievance updates) when signed in to a backend.
    let mine = '';
    if (isRemote()) {
      try {
        const { notifications } = await fetchNotifications();
        mine = notifications.length ? `
          <h3 class="font-extrabold text-lg mb-3">${t('🔔 Your notifications')}</h3>
          <div class="space-y-3 mb-5">
            ${notifications.map((n) => `
              <a href="${n.link && n.link.startsWith('#/') ? esc(n.link) : '#/'}" data-close class="block rounded-xl border border-border p-3 ${n.read ? '' : 'bg-primary-light'}">
                <div class="font-bold text-sm">${esc(n.title)}</div>
                ${n.body ? `<div class="text-xs text-muted-foreground mt-0.5">${esc(n.body)}</div>` : ''}
                <div class="text-[10px] text-muted-foreground mt-1">${esc(localDate(n.at))}</div>
              </a>`).join('')}
          </div>` : `<p class="text-sm text-muted-foreground mb-5">${t('No new notifications.')}</p>`;
        if (notifications.some((n) => !n.read)) markNotificationsRead().then(() => renderHeader(currentPath())).catch(() => {});
      } catch { /* fall back to market alerts only */ }
    }
    openModal(`
      <div class="p-5">
        ${mine}
        <h3 class="font-extrabold text-lg mb-3">${t('🔔 Market Alerts')}</h3>
        <div class="space-y-3">
          ${ALERTS.map((a) => `
            <div class="flex items-start gap-3">
              ${icon('alert', `w-5 h-5 mt-0.5 ${a.level === 'HIGH' ? 'text-destructive' : a.level === 'MEDIUM' ? 'text-accent' : 'text-muted-foreground'}`)}
              <div>
                <div class="flex items-center gap-2 flex-wrap"><span class="font-bold text-sm">${esc(t(a.title))}</span><span class="text-[10px] font-bold px-2 py-0.5 rounded-full border bg-muted text-muted-foreground">${esc(t(a.level))}</span></div>
                <p class="text-sm text-muted-foreground mt-1">${esc(t(a.desc))}</p>
                <p class="text-xs text-muted-foreground mt-1">${esc(t(a.time))}</p>
              </div>
            </div>`).join('')}
        </div>
        <button data-close class="w-full mt-4 border border-border rounded-xl py-2.5 font-semibold">${t('Close')}</button>
      </div>`);
  });
}

function renderOverlay(path) {
  if (!menuOpen) { overlayEl.classList.add('hidden'); overlayEl.innerHTML = ''; return; }
  const user = store.get().user;
  const { bottom, more } = navFor(user);
  overlayEl.classList.remove('hidden');
  overlayEl.style.top = `${headerEl.offsetHeight}px`;
  overlayEl.innerHTML = `
    <div class="absolute inset-0 bg-black/40" data-close-menu></div>
    <div role="dialog" aria-label="${esc(t('Menu'))}" class="absolute top-0 inset-x-0 bg-background border-b border-border shadow-xl max-h-full overflow-y-auto">
      <div class="max-w-5xl mx-auto px-3 md:px-6 py-3">
        <div class="hidden md:grid grid-cols-5 gap-2 mb-3 pb-3 border-b border-border">
          ${bottom.map((n) => `
            <a href="${n.path}" ${isActive(path, n.path) ? 'aria-current="page"' : ''} class="flex flex-col items-center gap-1 p-2 rounded-xl text-[13px] font-bold text-center leading-tight transition ${isActive(path, n.path) ? 'bg-primary text-primary-foreground' : 'text-foreground hover:bg-muted'}">
              ${navIcon(n.icon, 'w-6 h-6')} ${t(n.label)}
            </a>`).join('')}
        </div>
        ${menuHtml(more, (p) => isActive(path, p))}
      </div>
    </div>`;
  overlayEl.querySelector('[data-close-menu]').addEventListener('click', () => {
    menuOpen = false;
    renderHeader(currentPath());
    renderOverlay(currentPath());
  });
}

function renderBottomNav(path) {
  const user = store.get().user;
  const { bottom } = navFor(user);
  bottomNavEl.innerHTML = `
    <div class="grid grid-cols-5" role="list">
      ${bottom.map((n) => {
        const active = isActive(path, n.path);
        return `
        <a href="${n.path}" role="listitem" ${active ? 'aria-current="page"' : ''} class="relative flex flex-col items-center justify-center gap-0.5 py-2 text-[11px] font-bold transition">
          ${active ? '<span class="absolute top-0 w-8 h-1 rounded-full bg-primary"></span>' : ''}
          <span class="px-3 py-1 rounded-full transition-all ${active ? 'bg-primary-light shadow-soft scale-105' : ''}">${navIcon(n.icon, 'w-6 h-6')}</span>
          <span class="${active ? 'text-primary' : 'text-muted-foreground'}">${t(n.label)}</span>
        </a>`;
      }).join('')}
    </div>`;
}

function errorPageHtml() {
  return `
    <div class="page-enter px-4 md:px-6 pt-10">
      <div class="card p-6 text-center max-w-md mx-auto">
        <div class="mx-auto w-14 h-14 rounded-full bg-destructive/10 text-destructive flex items-center justify-center mb-3">${icon('alert', 'w-7 h-7')}</div>
        <h1 class="font-display text-xl font-extrabold">${t('Something went wrong')}</h1>
        <p class="text-sm text-muted-foreground mt-1">${t('This page hit an unexpected problem. Your data is safe — try again, or head back home.')}</p>
        <div class="flex gap-2 mt-5">
          <button id="err-retry" class="flex-1 bg-primary text-primary-foreground font-bold py-2.5 rounded-xl">${t('Try again')}</button>
          <a href="#/" class="flex-1 border border-border font-bold py-2.5 rounded-xl text-center">${t('Go home')}</a>
        </div>
        <button id="err-reset" class="mt-4 text-xs font-semibold text-muted-foreground underline underline-offset-2">${t('Still broken? Reset saved data')}</button>
      </div>
    </div>`;
}

function wireErrorPage(root) {
  root.querySelector('#err-retry')?.addEventListener('click', () => location.reload());
  root.querySelector('#err-reset')?.addEventListener('click', () => {
    if (window.confirm(t('This clears your account and all saved data in this browser. Continue?'))) {
      store.resetAll();
      location.hash = '#/login';
      location.reload();
    }
  });
}

// Last-resort handlers: surface unexpected runtime errors instead of failing silently.
let lastErrorToast = 0;
function reportRuntimeError(detail) {
  console.error(detail);
  const now = Date.now();
  if (now - lastErrorToast < 4000) return;
  lastErrorToast = now;
  toast('Something went wrong. Please try again.', { tone: 'error' });
}
window.addEventListener('error', (e) => {
  if (String(e.message).includes('ResizeObserver')) return;
  reportRuntimeError(e.error || e.message);
});
window.addEventListener('unhandledrejection', (e) => reportRuntimeError(e.reason));

let storageWarned = false;
window.addEventListener('km:storage-failed', () => {
  if (storageWarned) return;
  storageWarned = true;
  toast('Your browser could not save the latest changes (storage is full or blocked). They will be lost when you close this tab.', { tone: 'error' });
});

// Escape closes the mobile menu (modals handle Escape themselves).
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && (menuOpen || moreOpen)) {
    const returnFocus = moreOpen;
    menuOpen = false;
    moreOpen = false;
    renderHeader(currentPath());
    renderOverlay(currentPath());
    if (returnFocus) headerEl.querySelector('#more-toggle')?.focus();
  }
});

// Click anywhere outside the dropdown closes it.
document.addEventListener('click', (e) => {
  if (moreOpen && !e.target.closest('#more-panel')) {
    moreOpen = false;
    renderHeader(currentPath());
  }
});

// The privacy notice and terms can be read before signing in (the sign-up form links to them).
const LEGAL_PATHS = ['/privacy', '/terms'];

let turn = 0;      // counts calls to render(): an answer that arrives late belongs to an older one
function render() {
  const path = currentPath();
  const user = store.get().user;

  // Auth guard: no session -> force login (except the login page itself).
  if (!user && path !== '/login' && !LEGAL_PATHS.includes(path)) { location.hash = '#/login'; return; }
  // Already logged in -> skip the login page.
  if (user && path === '/login') { location.hash = needsWelcome() ? '#/welcome' : '#/'; return; }
  // A new real account says where it is before anything else (see pages/welcome.js).
  if (needsWelcome() && path !== '/welcome') { location.hash = '#/welcome'; return; }
  if (path === '/welcome' && !needsWelcome()) { location.hash = '#/'; return; }
  // Role-scoped routes (see ROLE_RESTRICTED_PATHS); unlisted paths are shared by every role.
  if (user && !canAccess(user.role, path, user.isAdmin)) { location.hash = '#/'; return; }

  menuOpen = false;
  moreOpen = false;
  // The language or the page is not here yet: say so, fetch both, then draw. Whoever moves on meanwhile is not pulled back.
  const mine = ++turn;
  if (!languageReady() || !pageReady(path)) {
    if (painted) mainEl.innerHTML = `<div class="relative z-10 p-4">${loadingHtml()}</div>`;
    Promise.all([loadLanguage(), loadPage(path)]).then(() => { if (mine === turn) render(); }, () => {
      if (mine !== turn) return;
      mainEl.innerHTML = `<div class="relative z-10 p-4">${errorHtml(t('This screen could not be loaded. Check your connection.'))}</div>`;
      mainEl.querySelector('[data-retry]')?.addEventListener('click', () => location.reload());      // a browser may remember that a script failed, so start clean
      signalStarted();
    });
    return;
  }
  document.documentElement.lang = currentLangCode();
  bottomNavEl.setAttribute('aria-label', t('Primary navigation'));
  if (skipLinkEl) skipLinkEl.textContent = t('Skip to main content');

  // Error boundary: a bug in one page must never leave the user on a blank screen.
  let result;
  try {
    result = ROUTES[path] ? ROUTES[path]() : renderDynamic(path);
    if (!result) { location.replace(user ? '#/' : '#/login'); return; }      // no such page
  } catch (err) {
    console.error(`Page failed to render: ${path}`, err);
    result = { html: errorPageHtml(), mount: wireErrorPage };
  }
  mainEl.innerHTML = result.html;
  if (result.mount) {
    try { result.mount(mainEl); } catch (err) {
      console.error(`Page failed to initialise: ${path}`, err);
      toast('Part of this page could not load. Please refresh.', { tone: 'error' });
    }
  }
  const heading = mainEl.querySelector('h1');
  document.title = heading ? `${heading.textContent.trim()} · Kisan Mitra` : 'Kisan Mitra';

  const showChrome = path !== '/login' && path !== '/welcome' && !(LEGAL_PATHS.includes(path) && !user);
  headerEl.classList.toggle('hidden', !showChrome);
  bottomNavEl.classList.toggle('hidden', !showChrome);
  if (showChrome) {
    renderHeader(path);
    renderBottomNav(path);
    renderOverlay(path);
  }
  renderSyncState();
  closeModal();
  askForPolicy();
  window.scrollTo({ top: 0, behavior: 'instant' in window ? 'instant' : 'auto' });
  signalStarted();
}

let started = false;
function signalStarted() {
  if (started) return;
  started = true;
  window.dispatchEvent(new Event('km:started'));      // see boot.js and register-sw.js
}

// A server that requires the privacy notice and terms to be accepted: someone who has not accepted the current version is asked, until they do (or sign out).
function askForPolicy() {
  const user = store.get().user;
  if (!user || user.isDemo || !api.online || !api.policyRequired || user.policyVersion === api.policyVersion || LEGAL_PATHS.includes(currentPath())) return;
  openPolicyGate(() => { store.updateUser({ policyVersion: api.policyVersion }); });
}
window.addEventListener('km:policy', askForPolicy);

// The skip link must not touch location.hash — that is the router's state.
skipLinkEl?.addEventListener('click', (e) => {
  e.preventDefault();
  mainEl.focus({ preventScroll: false });
});

window.addEventListener('hashchange', render);

setNavigator((hash) => {
  if (location.hash === hash) { render(); return; }
  location.hash = hash;
});

const syncText = (n) => tf('{n} changes waiting to sync', { n });
window.addEventListener('km:outbox', (e) => {
  const badge = document.getElementById('sync-badge');
  if (!badge) return;
  badge.classList.toggle('hidden', !e.detail);
  badge.title = syncText(e.detail);
  const count = document.getElementById('sync-count');
  if (count) count.textContent = syncText(e.detail);
});
window.addEventListener('km:live', (e) => {
  const badge = document.getElementById('live-badge');
  if (badge) badge.classList.toggle('hidden', !e.detail);
});
window.addEventListener('km:unread', () => { if (currentPath() !== '/login' && currentPath() !== '/welcome') renderHeader(currentPath()); });

// Pilot feedback: one modal for every page (the button lives on the profile screens).
document.addEventListener('click', (e) => {
  if (!e.target.closest('#feedback-btn')) return;
  if (!isRemote()) { toast('Feedback is sent to the server, so it needs a connection to the Kisan Mitra backend.', { icon: 'info' }); return; }
  let rating = 0;
  openModal(`
    <form class="p-5" id="fb-form" novalidate>
      <h3 class="font-extrabold text-lg mb-1">${t('Send feedback')}</h3>
      <p class="text-xs text-muted-foreground mb-3">${t('Tell us what worked, what broke or what confused you. We read every message.')}</p>
      <div class="flex gap-1 mb-3" role="radiogroup" aria-label="${t('Rating')}">
        ${[1, 2, 3, 4, 5].map((n) => `<button type="button" role="radio" aria-checked="false" data-rate="${n}" aria-label="${n}" class="fb-star w-10 h-10 rounded-xl border border-border font-extrabold text-lg text-muted-foreground transition">${n}</button>`).join('')}
      </div>
      <label for="fb-cat" class="text-xs font-bold text-muted-foreground">${t('Type')}</label>
      <select id="fb-cat" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3">
        <option value="Bug">${t('Something is broken')}</option><option value="Confusing">${t('Something is confusing')}</option>
        <option value="Idea">${t('I have an idea')}</option><option value="Praise">${t('Something works well')}</option>
      </select>
      <label for="fb-msg" class="text-xs font-bold text-muted-foreground">${t('Your message')}</label>
      <textarea id="fb-msg" rows="4" maxlength="2000" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1"></textarea>
      <p id="fb-err" class="text-xs text-destructive font-semibold min-h-[1rem] mt-1 mb-2" role="alert"></p>
      <div class="flex gap-2">
        <button type="button" data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
        <button type="submit" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Send')}</button>
      </div>
    </form>`, {
    onMount: (m) => {
      m.querySelectorAll('[data-rate]').forEach((b) => b.addEventListener('click', () => {
        rating = Number(b.dataset.rate);
        m.querySelectorAll('[data-rate]').forEach((x) => {
          const on = Number(x.dataset.rate) <= rating;
          x.setAttribute('aria-checked', String(Number(x.dataset.rate) === rating));
          x.className = `fb-star w-10 h-10 rounded-xl border font-extrabold text-lg transition ${on ? 'bg-primary text-primary-foreground border-primary' : 'border-border text-muted-foreground'}`;
        });
      }));
      m.querySelector('#fb-form').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const err = m.querySelector('#fb-err');
        const message = m.querySelector('#fb-msg').value.trim();
        if (!rating) { err.textContent = t('Please pick a rating from 1 to 5.'); return; }
        if (message.length < 5) { err.textContent = t('Please write at least a few words.'); return; }
        try {
          await api.post('api/feedback', { rating, category: m.querySelector('#fb-cat').value, message, page: location.hash.slice(0, 80) });
          closeModal();
          toast('Thank you — your feedback was sent.', { tone: 'success', icon: 'checkCircle' });
        } catch (e) { err.textContent = e.message; }
      });
    },
  });
});

// Someone else's action (a new bid, an accepted offer, a filled pool) changed our data: refresh the
// page, unless the user is mid-way through typing or has a dialog open.
window.addEventListener('km:synced', refreshPage);
function refreshPage() {
  const typing = document.activeElement && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
  if (typing || document.querySelector('#modal-root [role="dialog"], [role="dialog"][aria-modal="true"]')) return;
  if (currentPath() === '/login' || currentPath() === '/welcome') return;
  if (currentPath().startsWith('/chats')) return;     // the chat pages refresh themselves, without jumping to the top
  render();
}

// The bar above every page while the account's data is on its way, or when it could not be fetched.
let painted = false;
function renderSyncState() {
  const phase = isRemote() ? syncPhase() : 'idle';
  const hidden = !['loading', 'error'].includes(phase) || currentPath() === '/login' || currentPath() === '/welcome';
  syncStateEl.classList.toggle('hidden', hidden);
  syncStateEl.innerHTML = hidden ? '' : phase === 'loading' ? loadingHtml(t('Loading your data…'))
    : errorHtml(t('Your latest data could not be loaded. You may be seeing what was saved on this phone earlier.'));
  syncStateEl.querySelector('[data-retry]')?.addEventListener('click', () => {
    syncStateEl.innerHTML = loadingHtml(t('Loading your data…'));
    flushOutbox().then(() => pull({ notify: true })).catch(() => {}).finally(renderSyncState);
  });
}
window.addEventListener('km:sync-state', (e) => {
  if (!painted) return;
  renderSyncState();
  if (e.detail.first) refreshPage();
});

if (!location.hash) location.hash = '#/';
// What the first screen needs is fetched while the server is asked, not after.
Promise.allSettled([loadLanguage(), loadPage(store.get().user ? currentPath() : '/login')]);
// Find out whether a backend is available (and sync if we're signed in to it) before the first paint.
initRemote().catch((e) => console.error('remote init failed', e)).finally(() => {
  painted = true;
  render();
  // Forecasts arrive after the first paint; refresh only the screens that show them.
  loadForecasts().then((loaded) => { if (loaded && /^\/(market|lots\/)/.test(currentPath())) render(); });
});
