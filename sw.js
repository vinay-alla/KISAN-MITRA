// Kisan Mitra service worker — keeps the app shell usable on flaky/low-connectivity rural
// networks: the UI, icons and photos load instantly from cache, while data-ish requests
// (page navigation, live weather/geocoding) still prefer the network when it's available.
const CACHE = 'kisan-mitra-v27';

// Relative URLs resolve against this file's location, so the app works both at a domain
// root (python devserver) and under a sub-path (GitHub Pages project site: /<repo>/).
const APP_SHELL = [
  './',
  './index.html',
  './manifest.json',
  './css/tailwind.css',
  './css/style.css',
  './js/api.js',
  './js/app.js',
  './js/crypto.js',
  './js/data.js',
  './js/forecast.js',
  './js/i18n.js',
  './js/icons.js',
  './js/logic.js',
  './js/menu.js',
  './js/langs.js', './js/speech.js', './js/assistant-replies.js', './js/lang/bn.js', './js/lang/te.js', './js/lang/ta.js', './js/lang/names.js', './js/pages/email-card.js',
  './js/pages.js',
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
  './js/pages/shared.js',
  './js/pages/voice-lot.js',
  './js/pages/weather.js',
  './js/remote.js',
  './js/reports.js',
  './js/store.js',
  './js/ui.js',
  './js/util.js',
  './js/voice-lot.js',
  './assets/icon-192.png',
  './assets/icon-512.png',
  './assets/logo-192.png',
  './assets/logo-64.png',
  './assets/logo-32.png',
  './assets/field-hero.avif',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(APP_SHELL)).catch(() => {}),
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))),
  );
  self.clients.claim();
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

  // App shell + local assets: cache-first, so the interface loads instantly and works offline.
  event.respondWith(
    caches.match(req).then((cached) => {
      const network = fetch(req)
        .then((res) => {
          if (res && res.ok) caches.open(CACHE).then((cache) => cache.put(req, res.clone()));
          return res;
        })
        .catch(() => cached);
      return cached || network;
    }),
  );
});
