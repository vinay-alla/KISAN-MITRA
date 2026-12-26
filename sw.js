// Kisan Mitra service worker — keeps the app shell usable on flaky/low-connectivity rural
// networks: the UI, icons and photos load instantly from cache, while data-ish requests
// (page navigation, live weather/geocoding) still prefer the network when it's available.
// VERSION is worked out from the contents of the app's files (`npm run build:sw`), never typed by hand: a deploy that changes any
// file changes this line, the browser sees a new worker, and the new worker starts with a new, complete cache.
const VERSION = '05f760e7e873';
const CACHE = `kisan-mitra-${VERSION}`;

// Relative URLs resolve against this file's location, so the app works both at a domain
// root (python devserver) and under a sub-path (GitHub Pages project site: /<repo>/).
const APP_SHELL = [
  './',
  './index.html',
  './manifest.json',
  './css/tailwind.css',
  './css/style.css',
  './css/print.css',
  './assets/fonts/nunito-latin.woff2',
  './assets/fonts/nunito-rupee.woff2',
  './assets/fonts/baloo2-latin.woff2',
  './assets/fonts/baloo2-rupee.woff2',
  './js/api.js',
  './js/app.js',
  './js/boot.js',
  './js/crypto.js',
  './js/data.js',
  './js/forecast.js',
  './js/i18n.js',
  './js/icons.js',
  './js/logic.js',
  './js/menu.js',
  './js/langs.js', './js/speech.js', './js/assistant-replies.js', './js/pages/email-card.js',
  './js/pages.js',
  './js/navigate.js',
  './js/production.js',
  './js/payments.js',
  './js/register-sw.js',
  './js/push.js',
  './js/pages/alerts.js',
  './js/pages/demands.js',
  './js/pages/assistant.js',
  './js/pages/buyer-browse.js',
  './js/pages/buyer-home.js',
  './js/pages/buyer-offers.js',
  './js/pages/buyer-suppliers.js',
  './js/pages/buyers.js',
  './js/pages/chats.js',
  './js/pages/crop-health.js', './js/pages/contracts.js', './js/pages/earnings.js', './js/charts.js', './js/pages/admin.js', './js/pages/kyc.js', './js/pages/kyc-documents.js', './js/pages/legal.js', './js/pages/privacy-panel.js',
  './js/pages/crop-suggestions.js',
  './js/pages/fpo-home.js',
  './js/pages/fpo-members.js',
  './js/pages/fpo.js',
  './js/pages/grievances.js',
  './js/pages/history.js',
  './js/pages/home.js',
  './js/pages/login.js',
  './js/pages/otp-flow.js',
  './js/pages/welcome.js',
  './js/pages/logistics.js',
  './js/pages/lot-detail.js',
  './js/pages/lots.js',
  './js/pages/market.js',
  './js/pages/orders.js',
  './js/pages/profile.js',
  './js/pages/quality.js',
  './js/pages/second-factor.js',
  './js/pages/shared.js',
  './js/pages/states.js',
  './js/pages/voice-lot.js',
  './js/pages/weather.js',
  './js/remote.js',
  './js/reports.js',
  './js/server-errors.js',
  './js/store.js',
  './js/ui.js',
  './js/util.js',
  './js/voice-lot.js',
  './assets/icon-192.png',
  './assets/icon-512.png',
  './assets/logo-192.webp',
  './assets/logo-64.png',
  './assets/logo-32.png',
  './assets/small/field-hero.webp',
];

// Kept only for the language a person uses: a phone on a slow line should not fetch the other four. The page says which it fetched, and
// a new version takes along what the old one had.
const ONE_LANGUAGE = [
  './js/lang/hi.js', './js/lang/legal/hi.js', './js/lang/errors/hi.js',
  './js/lang/mr.js', './js/lang/legal/mr.js', './js/lang/errors/mr.js',
  './js/lang/bn.js', './js/lang/legal/bn.js', './js/lang/errors/bn.js',
  './js/lang/te.js', './js/lang/legal/te.js', './js/lang/errors/te.js',
  './js/lang/ta.js', './js/lang/legal/ta.js', './js/lang/errors/ta.js',
  './js/lang/legal/en.js',
];

self.addEventListener('install', (event) => {
  // `no-cache` asks the server about every file, whatever the browser's own HTTP cache holds; a file that has not changed is not sent
  // again, so the first visit does not download the app twice. If anything is missing the install fails on purpose: the worker that is
  // already running, and its complete cache, stay in charge until the next try.
  event.waitUntil(
    Promise.all(ONE_LANGUAGE.map((url) => caches.match(new Request(url)))).then((had) => Promise.all([caches.open(CACHE), had]))
      .then(([cache, had]) => cache.addAll([...APP_SHELL, ...ONE_LANGUAGE.filter((_, i) => had[i])].map((url) => new Request(url, { cache: 'no-cache' }))))
      .catch((error) => caches.delete(CACHE).then(() => { throw error; })),
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))),
  );
  self.clients.claim();
});

// The page tells which language files it fetched before this worker was there to see it.
self.addEventListener('message', (event) => {
  const known = new Set(ONE_LANGUAGE.map((url) => new Request(url).url));
  const wanted = Array.isArray(event.data?.keep) ? event.data.keep.filter((/** @type {any} */ url) => known.has(url)) : [];
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(wanted.map((/** @type {string} */ url) => new Request(url, { cache: 'no-cache' })))).catch(() => {}));
});

// Web Push: shown by the browser even when no tab of the app is open.
self.addEventListener('push', (event) => {
  let data = {};
  try { data = event.data.json(); } catch { /* an empty or unreadable message still shows something */ }
  event.waitUntil(self.registration.showNotification(data.title || 'Kisan Mitra', {
    body: data.body || '', tag: data.tag, icon: './assets/icon-192.png', badge: './assets/logo-64.png', data: { url: data.url || './' },
  }));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  // Only ever open a page of this app, whatever the message says.
  let target = new URL(event.notification.data?.url || './', self.registration.scope);
  if (!target.href.startsWith(self.registration.scope)) target = new URL(self.registration.scope);
  event.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(async (open) => {
    const tab = open.find((c) => c.url.startsWith(self.registration.scope));
    if (!tab) return self.clients.openWindow(target.href);
    await tab.focus();
    return tab.navigate ? tab.navigate(target.href) : null;
  }));
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);

  // Never intercept cross-origin calls (live weather/geocoding APIs) — those need the network.
  if (url.origin !== self.location.origin) return;

  // Live mandi prices come from the dev server's /api proxy — always go to the network so
  // a cached response can't pin stale prices.
  if (url.pathname.includes('/api/')) return;

  // App shell + local assets: cache-first, so the interface loads instantly and works offline. Only this version's cache is
  // read, and a cached file is not refreshed one by one: files of two versions must never be mixed. New files arrive together,
  // with a new worker.
  event.respondWith(
    caches.match(req, { cacheName: CACHE }).then((cached) => cached || fetch(req).then((res) => {
      if (res && res.ok) {
        const copy = res.clone();
        caches.open(CACHE).then((cache) => cache.put(req, copy)).catch(() => {});      // a full disk must not break the page
      }
      return res;
    })),
  );
});
