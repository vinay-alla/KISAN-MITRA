// @ts-check
// Helpers used by more than one page.
import { loadReports } from '../reports.js';
import { api, pictureSrc } from '../api.js';
import * as D from '../data.js';
import { forecastFor } from '../forecast.js';
import { productionMode } from '../production.js';
import { chooseLanguage, currentLangCode, localDate, t, tf, reasonText, names, dateText, sampleText } from '../i18n.js';
import { LANGS } from '../langs.js';
import { SPEECH_LOCALE, listenError, sayAloud, stopSpeaking } from '../speech.js';
import { icon } from '../icons.js';
import { GRIEVANCE_TYPES, currentMsp, mspGap, priceCheck, sellOrHoldAnalysis, validateGrievance } from '../logic.js';
import { allLots, allOrders, endSession, isRemote, pull as pullNow } from '../remote.js';
import { store } from '../store.js';
import { closeModal, openModal, toast } from '../ui.js';
import { navigateTo } from '../navigate.js';
import { esc, initials, inr, newId, pct, phoneKey, toNumber } from '../util.js';

/* ---------------- helpers ---------------- */

export function badgeTone(level) {
  const l = (level || '').toLowerCase();
  if (l === 'high' || l === 'urgent') return 'bg-destructive/10 text-destructive border-destructive/20';
  if (l === 'medium') return 'bg-accent/20 text-accent-foreground border-accent/30';
  return 'bg-muted text-muted-foreground border-border';
}

export function stars(rating) {
  return `<span class="inline-flex items-center gap-1 text-sm font-semibold text-foreground">${icon('star', 'w-3.5 h-3.5 fill-accent text-accent')}${rating}</span>`;
}

// Styled crop badge (replaces emoji): a real produce photo when we have one (data.js's
// CROP_STYLE), falling back to a tinted circle with a flat line-art icon otherwise.
export function cropBadge(cropName, box = 'w-12 h-12', iconSize = 'w-6 h-6', userPhoto = null) {
  if (pictureSrc(userPhoto)) {
    return `<img src="${esc(pictureSrc(userPhoto))}" alt="${esc(t(cropName))}" class="${box} rounded-xl object-cover shrink-0 ring-1 ring-black/5" />`;
  }
  const s = D.cropStyle(cropName);
  if (s.photo) {
    return `<img src="${s.photo}" alt="${esc(t(cropName))}" class="${box} rounded-xl object-cover shrink-0 ring-1 ring-black/5" />`;
  }
  return `<div class="${box} rounded-xl flex items-center justify-center shrink-0 bg-primary-light text-primary">${icon(s.icon, iconSize)}</div>`;
}

// Small round version for inline use (chips, pills).
export function cropThumb(cropName, size = 'w-4 h-4') {
  const s = D.cropStyle(cropName);
  if (s.photo) return `<img src="${s.photo}" alt="" class="${size} rounded-full object-cover shrink-0" />`;
  return icon(s.icon, size);
}

export function sectionHead(title, subtitle) {
  return `<div class="px-4 md:px-6 pt-6 pb-2">
    <h1 class="text-2xl md:text-3xl font-extrabold">${t(title)}</h1>
    ${subtitle ? `<p class="text-muted-foreground mt-1">${t(subtitle)}</p>` : ''}
  </div>`;
}

export function card(inner, cls = '') {
  return `<div class="card p-4 ${cls}">${inner}</div>`;
}

export function pageWrap(inner) {
  return `<div class="page-enter pb-6">${inner}</div>`;
}

export function telHref(phone) { return `tel:${(phone || '').replace(/[^+\d]/g, '')}`; }

export function uploadBox(id, title, subtitle) {
  return `
  <div class="card p-6 text-center">
    <div class="mx-auto w-16 h-16 rounded-full bg-primary-light flex items-center justify-center text-primary mb-4">
      ${icon('upload', 'w-7 h-7')}
    </div>
    <h3 class="font-bold text-lg">${title}</h3>
    <p class="text-muted-foreground text-sm mt-1 mb-4">${subtitle}</p>
    <div class="flex items-center justify-center gap-3 flex-wrap">
      <button data-action="take-photo" class="inline-flex items-center gap-2 bg-primary text-primary-foreground font-semibold px-5 py-2.5 rounded-xl hover:opacity-90 transition">
        ${icon('camera', 'w-4 h-4')} ${t('Take Photo')}
      </button>
      <button data-action="upload-file" class="inline-flex items-center gap-2 border border-border bg-card font-semibold px-5 py-2.5 rounded-xl hover:bg-muted transition">
        ${icon('image', 'w-4 h-4')} ${t('Upload')}
      </button>
    </div>
    <input type="file" accept="image/*" id="${id}" class="hidden" />
  </div>`;
}

export function wireUpload(root, inputId) {
  const input = root.querySelector(`#${inputId}`);
  root.querySelector('[data-action="upload-file"]').addEventListener('click', () => { input.removeAttribute('capture'); input.click(); });
  root.querySelector('[data-action="take-photo"]').addEventListener('click', () => { input.setAttribute('capture', 'environment'); input.click(); });
  return input;
}

export function readAsDataUrl(file) {
  return new Promise((resolve) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.readAsDataURL(file);
  });
}

// Phone photos are several MB; stored as-is they would exhaust localStorage's ~5 MB quota and
// silently stop everything from saving. Downscale to a thumbnail-sized JPEG first.
export async function compactImageDataUrl(file, maxDim = 800, quality = 0.8) {
  const raw = await readAsDataUrl(file);
  try {
    const img = await new Promise((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = reject;
      el.src = raw;
    });
    const scale = Math.min(1, maxDim / Math.max(img.width, img.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(img.width * scale));
    canvas.height = Math.max(1, Math.round(img.height * scale));
    canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/jpeg', quality);
  } catch {
    return raw.length < 400_000 ? raw : null; // can't shrink it and it's too big to keep
  }
}

export function sparkline(trend, days) {
  if (!trend.length) return '';
  const min = Math.min(...trend), max = Math.max(...trend);
  const range = max - min || 1;
  return `<div class="flex items-end gap-2">
    ${trend.map((v, i) => {
      const h = 20 + ((v - min) / range) * 80;
      const isLast = i === trend.length - 1;
      return `<div class="flex-1 flex flex-col items-center gap-1.5">
        <div class="w-full h-20 flex items-end"><div class="w-full rounded-t-md spark ${isLast ? 'spark-now' : ''} h-pct ${pct(h)}"></div></div>
        <span class="text-[10px] font-semibold ${isLast ? 'text-primary' : 'text-muted-foreground'}">${t(days[i])}</span>
      </div>`;
    }).join('')}
  </div>`;
}

export function trendBadge(dir) {
  if (dir === 'rising' || dir === 'up') return `<span class="inline-flex items-center gap-1 text-[11px] font-bold px-2 py-1 rounded-full bg-primary/10 text-primary">${icon('trending', 'w-3.5 h-3.5')}${t('Rising')}</span>`;
  if (dir === 'falling' || dir === 'down') return `<span class="inline-flex items-center gap-1 text-[11px] font-bold px-2 py-1 rounded-full bg-destructive/10 text-destructive">${icon('trending', 'w-3.5 h-3.5 rotate-90')}${t('Falling')}</span>`;
  return `<span class="inline-flex items-center gap-1 text-[11px] font-bold px-2 py-1 rounded-full bg-muted text-muted-foreground">${t('Stable')}</span>`;
}

export function findLot(id) {
  return allLots().find((l) => l.id === id);
}

export function effectiveStatus(lot) { return store.getLotStatus(lot.id, lot.status); }

export function currentFarmer() {
  const u = store.get().user;
  return { ...D.DEFAULT_FARMER, ...(u && u.role === 'farmer' ? u : {}) };
}

export function currentBuyer() {
  const u = store.get().user;
  return { ...D.DEFAULT_BUYER, ...(u && u.role === 'buyer' ? u : {}) };
}

export function currentFpoOperator() {
  const u = store.get().user;
  return { ...D.DEFAULT_FPO_OPERATOR, ...(u && u.role === 'fpo_operator' ? u : {}) };
}

export { SPEECH_LOCALE, navigateTo };

export function speakOrToast(input) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { toast('Voice input not supported in this browser — try Chrome on Android/desktop.', { tone: 'error', icon: 'mic' }); return; }
  try {
    stopSpeaking();
    const rec = new SR();
    rec.lang = SPEECH_LOCALE[currentLangCode()] || 'en-IN';
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    toast('Listening… speak now', { icon: 'mic' });
    rec.onresult = (e) => {
      const text = e.results[0][0].transcript;
      input.value = text;
      toast(tf('Heard: "{text}"', { text }), { tone: 'success', icon: 'mic' });
    };
    rec.onerror = (e) => { const message = listenError(e?.error); if (message) toast(message, { tone: 'error', icon: 'mic' }); };
    rec.start();
  } catch (e) {
    toast('Voice input unavailable right now.', { tone: 'error', icon: 'mic' });
  }
}

// Spoken replies, in the language the reply is written in. Respects the preference set on the Profile page.
// A device without a voice for that language is told once, rather than staying silent without a word.
const voiceMissingTold = new Set();
export function speak(text) {
  if (!window.speechSynthesis || store.get().voiceEnabled === false) return;
  try {
    sayAloud(text, {
      appCode: currentLangCode(),
      onNoVoice: (code) => {
        if (voiceMissingTold.has(code)) return;
        voiceMissingTold.add(code);
        const name = LANGS.find((l) => l.code === code)?.name || code;
        toast(tf('This device has no {lang} voice, so replies are shown as text. You can add one in the text-to-speech settings.', { lang: name }), { icon: 'volumeOff' });
      },
    });
  } catch (e) { /* speaking is a convenience: the text is on screen */ }
}

export function languageButtonsHtml(current) {
  return LANGS.map((l) => `<button data-lang="${l.name}" lang="${l.code}" aria-pressed="${current === l.name}" class="lang-btn text-sm font-bold py-2.5 rounded-xl border ${current === l.name ? 'bg-primary text-primary-foreground border-primary' : 'border-border'}">${l.name}</button>`).join('');
}

export function wireLanguageButtons(root) {
  root.querySelectorAll('.lang-btn').forEach((b) => b.addEventListener('click', async () => {
    b.disabled = true;
    try { await chooseLanguage(b.dataset.lang); } catch {
      b.disabled = false;
      toast('This language could not be loaded. Check your connection and try again.', { tone: 'error', icon: 'alert' });
      return;
    }
    toast(tf('Language set to {lang}', { lang: b.dataset.lang }), { tone: 'success', icon: 'languages' });
    navigateTo(location.hash || '#/', true);
  }));
}

// Reads the device's real GPS position, reverse-geocodes it to a place name (OpenStreetMap
// Nominatim) and pulls live temperature for those coordinates (Open-Meteo) — no API key needed.
function getBrowserPosition() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) { reject(new Error('Geolocation is not supported on this device/browser.')); return; }
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve(pos.coords),
      (err) => reject(new Error(err.code === 1 ? 'Location permission denied. Enable it in your browser settings and try again.' : 'Could not get your location. Try again.')),
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 },
    );
  });
}

async function reverseGeocode(lat, lon) {
  const res = await fetch(`https://nominatim.openstreetmap.org/reverse?format=json&lat=${lat}&lon=${lon}&zoom=10&addressdetails=1`, {
    headers: { Accept: 'application/json' },
  });
  if (!res.ok) throw new Error('Could not resolve an address for your location.');
  const data = await res.json();
  const a = data.address || {};
  const place = a.village || a.town || a.city || a.suburb || a.county || a.state_district || '';
  const found = [place, a.state || a.country].filter(Boolean).join(', ');
  if (!found) throw new Error('Could not resolve an address for your location.');
  return found;
}

function weatherIconFor(code) {
  if (code === 0) return 'sun';
  if (code <= 2) return 'cloud-sun';
  if (code === 3 || code === 45 || code === 48) return 'cloud';
  if (code >= 51) return 'cloud-rain';
  return 'cloud-sun';
}

function weatherConditionFor(code) {
  if (code === 0) return 'Clear Sky';
  if (code <= 2) return 'Partly Cloudy';
  if (code === 3) return 'Overcast';
  if (code === 45 || code === 48) return 'Foggy';
  if (code >= 51 && code <= 67) return 'Rainy';
  if (code >= 80 && code <= 82) return 'Rain Showers';
  if (code >= 95) return 'Thunderstorm';
  return 'Partly Cloudy';
}

// Live current conditions + 5-day forecast for the given coordinates (Open-Meteo, no API key).
export async function fetchFullWeather(lat, lon) {
  const res = await fetch(`https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&current=temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code&timezone=auto&forecast_days=5`);
  if (!res.ok) throw new Error('Weather data unavailable right now.');
  const data = await res.json();
  const cur = data.current || {};
  const daily = data.daily || {};
  const days = (daily.time || []).map((date, i) => ({
    day: i === 0 ? 'Today' : new Date(date).toLocaleDateString('en-IN', { weekday: 'short' }),
    icon: weatherIconFor(daily.weather_code?.[i]),
    max: Math.round(daily.temperature_2m_max?.[i]),
    min: Math.round(daily.temperature_2m_min?.[i]),
    rain: Math.round(daily.precipitation_probability_max?.[i] ?? 0),
  }));
  return {
    // A value the service did not send stays null ("—" on screen): no made-up 28 °C or 60 %.
    temp: rounded(cur.temperature_2m),
    condition: weatherConditionFor(cur.weather_code),
    conditionIcon: weatherIconFor(cur.weather_code),
    humidity: rounded(cur.relative_humidity_2m),
    wind: rounded(cur.wind_speed_10m),
    rainChance: days[0]?.rain ?? null,
    feelsLike: rounded(cur.apparent_temperature ?? cur.temperature_2m),
    daily: days.length ? days : D.WEATHER_FALLBACK.daily,
  };
}

function rounded(v) { return typeof v === 'number' && Number.isFinite(v) ? Math.round(v) : null; }

async function fetchLiveTemp(lat, lon) {
  const res = await fetch(`https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&current=temperature_2m`);
  if (!res.ok) throw new Error('weather unavailable');
  const data = await res.json();
  return rounded(data?.current?.temperature_2m);
}

async function getLiveLocation() {
  const coords = await getBrowserPosition();
  const [location, weather] = await Promise.all([
    reverseGeocode(coords.latitude, coords.longitude).catch(() => 'Your Location'),
    fetchLiveTemp(coords.latitude, coords.longitude).catch(() => null),
  ]);
  return { location, weather, lat: coords.latitude, lon: coords.longitude };
}

// Live mandi (APMC) prices, sourced from the same daily eNAM/Agmarknet arrival-and-price
// feed that data.gov.in republishes as open government data. data.gov.in's API sends no
// CORS headers, so the browser can't call it directly — devserver.py proxies the request
// server-side at /api/mandi and hands back plain same-origin JSON. Always falls back to the
// existing mock mandi trend on any failure (offline, rate limit, no proxy) so the page never breaks.
export async function fetchLiveMandiPrices(commodityName, stateName) {
  const url = `./api/mandi?commodity=${encodeURIComponent(commodityName)}` +
    (stateName ? `&state=${encodeURIComponent(stateName)}` : '');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 6000);
  let res;
  try {
    res = await fetch(url, { signal: controller.signal });
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) throw new Error('eNAM/Agmarknet price feed unavailable');
  const data = await res.json();
  const records = data?.records || [];
  if (!records.length) throw new Error('No live mandi records for this commodity right now');
  return records
    .map((r) => ({
      name: r.market || r.district || 'Mandi',
      price: Number(r.modal_price) || Number(r.max_price) || 0,
      minPrice: Number(r.min_price) || null,
      maxPrice: Number(r.max_price) || null,
      arrivals: r.district ? `${r.district} dist.` : '—',
      distance: '—',
      trend: null,            // one day of data says nothing about direction: show no badge rather than a made-up "Stable"
      arrivalDate: r.arrival_date || null,
    }))
    .filter((m) => m.price > 0);
}

// The last 7 days of prices from the server's trend endpoint (median modal price across the state's mandis,
// from data.gov.in). Throws unless at least 3 days came back, so a thin answer never replaces the sample chart.
const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
export async function fetchLiveTrend(commodityName, stateName) {
  const url = `./api/mandi/trend?commodity=${encodeURIComponent(commodityName)}` + (stateName ? `&state=${encodeURIComponent(stateName)}` : '');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 9000);
  let res;
  try {
    res = await fetch(url, { signal: controller.signal });
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) throw new Error('7-day price trend unavailable');
  const data = await res.json();
  const days = (Array.isArray(data?.days) ? data.days : []).filter((d) => Number(d?.price) > 0 && /^\d{4}-\d{2}-\d{2}$/.test(String(d?.date)));
  if (days.length < 3) throw new Error('Not enough live days to draw a trend');
  const today = new Date().toISOString().slice(0, 10);
  return {
    prices: days.map((d) => Number(d.price)),
    labels: days.map((d) => (d.date === today ? 'Today' : WEEKDAYS[new Date(`${d.date}T12:00:00Z`).getUTCDay()])),
    state: String(data.state || stateName || ''),
    through: days[days.length - 1].date,
  };
}

// The newest stored price per market for one crop (GET /api/prices: what the scheduled data.gov.in ingestion saved).
// Resolves with `available: false` and the newest date we do have when nothing is recent enough: callers say
// "no recent data" and show nothing else. Never a sample figure.
export async function fetchStoredPrices(crop) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 9000);
  try {
    const res = await fetch(`./api/prices?crop=${encodeURIComponent(crop)}`, { signal: controller.signal });
    if (!res.ok) throw new Error('Stored prices unavailable');
    const data = await res.json();
    const mandis = (Array.isArray(data?.mandis) ? data.mandis : []).filter((m) => Number(m?.price) > 0)
      .map((m) => ({ name: String(m.name), price: Number(m.price), date: String(m.date || ''), arrivals: m.district ? `${m.district} dist.` : '—', distance: '—', trend: null }));
    const days = (Array.isArray(data?.days) ? data.days : []).filter((d) => Number(d?.price) > 0 && /^\d{4}-\d{2}-\d{2}$/.test(String(d?.date)));
    return { available: !!data?.available && mandis.length > 0, mandis, days, asOf: data?.asOf || null, newest: data?.newestPriceDate || null };
  } finally {
    clearTimeout(timer);
  }
}

// Wires a "use my location" button: shows a locating state, resolves real GPS + live
// weather, and hands the result to onResolved (or shows a toast if the user declines/fails).
export function wireLocateButton(btn, onResolved) {
  const original = btn.innerHTML;
  btn.addEventListener('click', async () => {
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner inline-block w-3.5 h-3.5 border-2 border-current border-t-transparent rounded-full"></span> ${t('Locating…')}`;
    try {
      const result = await getLiveLocation();
      toast(tf('Location set to {place}', { place: result.location }), { tone: 'success', icon: 'pin' });
      onResolved(result);
    } catch (e) {
      toast(e.message || 'Could not access your location.', { tone: 'error', icon: 'pin' });
    } finally {
      btn.disabled = false;
      btn.innerHTML = original;
    }
  });
}

/* ---------------- AI SELL-OR-HOLD ADVISOR ---------------- */
export function sellHoldCardHtml(commodity, lot) {
  if (productionMode() && !forecastFor(commodity.name)) return '';      // the rule of thumb reads the sample prices: with no model forecast there is nothing real to suggest
  const a = sellOrHoldAnalysis(commodity, lot, forecastFor(commodity.name));
  const modelled = a.source === 'forecast';
  const selling = a.verdict !== 'HOLD';
  const tone = selling
    ? { chip: 'bg-primary text-primary-foreground', text: 'text-primary', ring: 'border-primary/40', iconBg: 'bg-primary/10' }
    : { chip: 'bg-accent text-accent-foreground', text: 'text-accent-foreground', ring: 'border-accent/40', iconBg: 'bg-accent/20' };
  return `
    <div class="card p-4 border-2 ${tone.ring}">
      <div class="flex items-center gap-3 mb-1">
        <div class="w-10 h-10 rounded-full ${tone.iconBg} flex items-center justify-center shrink-0">${icon('zap', `w-5 h-5 ${tone.text}`)}</div>
        <div class="min-w-0">
          <div class="text-[10px] font-bold text-muted-foreground uppercase tracking-wide">${t('Sell-or-Hold Suggestion')}</div>
          <div class="flex items-center gap-2 flex-wrap">
            <span class="font-extrabold text-xl ${tone.text}">${t(a.verdict)}</span>
            <span class="text-[10px] font-bold px-2 py-0.5 rounded-full ${modelled ? tone.chip : 'bg-muted text-muted-foreground'}">${modelled ? t('Model forecast') : t('Rule of thumb')}</span>
          </div>
        </div>
      </div>
      <ul class="mt-3 space-y-1.5 text-xs text-muted-foreground">
        ${a.reasons.map((r) => `<li class="flex gap-1.5">${icon('check', 'w-3.5 h-3.5 text-primary shrink-0 mt-0.5')}<span>${esc(reasonText(r))}</span></li>`).join('')}
      </ul>
    </div>`;
}

/* ---------------- MY LOTS ---------------- */

export function statusTone(status) {
  if (status === 'Sold' || status === 'Payment Received') return 'bg-secondary/15 text-secondary';
  if (status === 'Offer Accepted') return 'bg-primary/10 text-primary';
  return 'bg-accent/20 text-accent-foreground';
}

/* ---------------- PAYMENT RECEIPT ---------------- */

const receiptFooter = () => esc(tf('Made on {date} by Kisan Mitra. No signature is needed.', { date: localDate(new Date(), { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) }));

export function receiptModalHtml(o, farmer) {
  return `
    <div class="p-5">
      <div class="flex items-center gap-2 mb-1">
        <div class="w-9 h-9 rounded-full bg-primary/10 flex items-center justify-center text-primary shrink-0">${icon('receipt', 'w-5 h-5')}</div>
        <div class="min-w-0">
          <h3 class="font-extrabold text-lg">${t('Payment Receipt')}</h3>
          <p class="text-xs text-muted-foreground">${t('Kisan Mitra')} · ${t('Receipt')} #${esc(o.id)}-RCPT</p>
        </div>
        <span class="ml-auto text-[10px] font-bold px-2 py-1 rounded-full bg-primary/10 text-primary shrink-0">${t('PAID')}</span>
      </div>
      <div class="border-t border-border my-3"></div>
      <div class="space-y-1.5 text-sm">
        <div class="flex justify-between"><span class="text-muted-foreground">${t('Order ID')}</span><span class="font-semibold">${o.id}</span></div>
        <div class="flex justify-between"><span class="text-muted-foreground">${t('Lot')}</span><span class="font-semibold">${o.lotId}</span></div>
        <div class="flex justify-between"><span class="text-muted-foreground">${t('Crop')}</span><span class="font-semibold">${esc(t(o.crop))} · ${o.quantity} ${esc(t(o.unit))}</span></div>
        <div class="flex justify-between"><span class="text-muted-foreground">${t('Buyer')}</span><span class="font-semibold">${esc(names(o.buyer))}</span></div>
        <div class="flex justify-between"><span class="text-muted-foreground">${t('Farmer')}</span><span class="font-semibold">${esc(names(farmer.fullName))}</span></div>
        <div class="flex justify-between"><span class="text-muted-foreground">${t('Rate')}</span><span class="font-semibold">${inr(o.rate)}/${t('qtl')}</span></div>
        <div class="flex justify-between"><span class="text-muted-foreground">${t('Order Date')}</span><span class="font-semibold">${esc(dateText(o.date))}</span></div>
      </div>
      <div class="border-t border-dashed border-border my-3"></div>
      <div class="flex justify-between items-baseline">
        <span class="font-bold">${t('Total Paid')}</span>
        <span class="text-2xl font-extrabold text-primary">${inr(o.amount)}</span>
      </div>
      <p class="text-[10px] text-muted-foreground mt-3">${receiptFooter()}</p>
      <div class="flex gap-2 mt-4">
        <button data-close class="border border-border rounded-xl px-4 py-2.5 font-semibold">${t('Close')}</button>
        <button id="print-receipt" class="flex-1 min-w-0 bg-primary text-primary-foreground rounded-xl px-2 py-2.5 font-semibold flex items-center justify-center gap-1.5">${icon('receipt', 'w-4 h-4 shrink-0')}${t('Print or save as PDF')}</button>
      </div>
    </div>`;
}

// Opens a standalone printable document in a new tab (not the modal itself) so the
// browser's native "Print → Save as PDF" gives a clean receipt-only page.
export function openPrintableReceipt(o, farmer) {
  const win = window.open('', '_blank');
  if (!win) { toast('Please allow pop-ups to print the receipt.', { tone: 'error', icon: 'alert' }); return; }
  win.document.write(`<!doctype html><html lang="${document.documentElement.lang}"><head><title>${t('Receipt')} ${o.id}</title>
    <meta charset="UTF-8" />
    <link rel="stylesheet" href="${new URL('css/print.css', location.href).href}" /></head><body>
    <h1>${t('Kisan Mitra — Payment Receipt')}</h1>
    <p>${t('Receipt')} #${o.id}-RCPT<span class="paid">${t('PAID')}</span></p>
    <div class="row"><span>${t('Order ID')}</span><b>${o.id}</b></div>
    <div class="row"><span>${t('Lot')}</span><b>${o.lotId}</b></div>
    <div class="row"><span>${t('Crop')}</span><b>${esc(t(o.crop))} · ${o.quantity} ${esc(t(o.unit))}</b></div>
    <div class="row"><span>${t('Buyer')}</span><b>${esc(names(o.buyer))}</b></div>
    <div class="row"><span>${t('Farmer')}</span><b>${esc(names(farmer.fullName))}</b></div>
    <div class="row"><span>${t('Rate')}</span><b>${inr(o.rate)}/${t('qtl')}</b></div>
    <div class="row"><span>${t('Order Date')}</span><b>${esc(dateText(o.date))}</b></div>
    <div class="total"><span>${t('Total Paid')}</span><span>${inr(o.amount)}</span></div>
    <p class="footer">${receiptFooter()}</p>
    </body></html>`);
  win.document.close();
  win.focus();
  // The styles are a file (the page's policy allows no inline ones), so wait for it before printing.
  const sheet = win.document.querySelector('link');
  const print = () => win.print();
  if (sheet && !sheet.sheet) { sheet.addEventListener('load', print, { once: true }); sheet.addEventListener('error', print, { once: true }); } else print();
}

/* ---------------- BUYER VERIFICATION (KYC / trust checklist) ---------------- */
// Full due-diligence checklist behind the "Verified" badge — not just a price quote.
// Farmers can inspect exactly what was checked (GSTIN, PAN, FSSAI, bank, capacity,
// track record) before accepting an offer, especially from processors.

function verifyStatusChip(status) {
  const map = {
    verified: { cls: 'bg-primary/10 text-primary', icon: 'checkCircle', label: 'Verified' },
    pending: { cls: 'bg-accent/20 text-accent-foreground', icon: 'clock', label: 'Pending' },
    not_verified: { cls: 'bg-destructive/10 text-destructive', icon: 'x', label: 'Not Verified' },
    not_applicable: { cls: 'bg-muted text-muted-foreground', icon: 'check', label: 'N/A' },
  };
  const s = map[status] || map.not_verified;
  return `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full ${s.cls} shrink-0">${icon(s.icon, 'w-3 h-3')}${t(s.label)}</span>`;
}

function verifyRow(label, status, detail) {
  return `
    <div class="flex items-start justify-between gap-3 py-2 border-b border-border last:border-0">
      <div class="min-w-0">
        <div class="text-sm font-semibold">${t(label)}</div>
        ${detail ? `<div class="text-xs text-muted-foreground mt-0.5">${esc(sampleText(detail))}</div>` : ''}
      </div>
      ${verifyStatusChip(status)}
    </div>`;
}

function scoreBar(value, max = 100) {
  const share = Math.max(0, Math.min(100, Math.round((value / max) * 100)));
  const tone = share >= 85 ? 'bg-primary' : share >= 60 ? 'bg-accent' : 'bg-destructive';
  return `<div class="progress-track h-2 mt-1"><div class="h-2 rounded-full ${tone} w-pct ${pct(share)}"></div></div>`;
}

function buyerVerificationHtml(b) {
  const k = b.kyc || {};
  return `
    <div class="p-5">
      <div class="flex items-center gap-2 flex-wrap mb-1">
        <h3 class="font-extrabold text-lg">${esc(names(b.name))}</h3>
        ${b.verified ? `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary/10 text-primary">${icon('badgeCheck', 'w-3 h-3')}${t('Verified Buyer')}</span>` : `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-destructive/10 text-destructive">${t('Unverified Buyer')}</span>`}
      </div>
      <p class="text-xs text-muted-foreground mb-3">${esc(sampleText(b.type))} · ${t('Verify the full offer, not just the quoted price')}</p>

      <h4 class="text-xs font-extrabold text-muted-foreground uppercase tracking-wide mb-1">${t('Business &amp; KYC')}</h4>
      <div class="card p-3 mb-3">
        ${verifyRow('Business KYC', k.businessKyc)}
        ${verifyRow('GSTIN Verification', k.gstin, k.gstinNumber)}
        ${verifyRow('PAN Verification', k.pan, k.panNumber)}
        ${verifyRow('FSSAI Licence', k.fssai, k.fssai === 'not_applicable' ? 'Not a food-handling business' : k.fssaiNumber)}
        ${verifyRow('Bank Account Ownership', k.bankAccount, k.bankAccount === 'verified' ? 'Account name matched to business KYC' : 'Could not confirm account holder matches business KYC')}
        ${verifyRow('Registered Business Address', k.address, k.addressText)}
        ${verifyRow('Buyer Capacity Verification', k.capacity, k.capacityNote)}
      </div>

      <h4 class="text-xs font-extrabold text-muted-foreground uppercase tracking-wide mb-1">${t('Track Record')}</h4>
      <div class="card p-3 mb-4 space-y-3">
        <div class="flex items-center justify-between text-sm">
          <span class="text-muted-foreground">${t('Historical Transaction Record')}</span>
          <span class="font-bold">${esc(tf('{n} orders', { n: k.transactions ?? 0 }))} · ${esc(sampleText(k.transactionVolume || '—'))}</span>
        </div>
        <div>
          <div class="flex items-center justify-between text-sm"><span class="text-muted-foreground">${t('Payment-Performance Score')}</span><span class="font-bold">${k.paymentScore ?? '—'}/100</span></div>
          ${scoreBar(k.paymentScore || 0)}
        </div>
        <div>
          <div class="flex items-center justify-between text-sm"><span class="text-muted-foreground">${t('Order-Fulfilment Rate')}</span><span class="font-bold">${k.fulfilmentRate ?? '—'}%</span></div>
          ${scoreBar(k.fulfilmentRate || 0)}
        </div>
        <div class="flex items-center justify-between text-sm">
          <span class="text-muted-foreground">${t('Dispute History')}</span>
          <span class="font-bold ${k.disputes ? 'text-accent-foreground' : 'text-primary'}">${k.disputes ? esc(tf('{raised} raised · {resolved} resolved', { raised: k.disputes, resolved: k.disputesResolved ?? 0 })) : t('None on record')}</span>
        </div>
      </div>
      <button data-close class="w-full border border-border rounded-xl py-2.5 font-semibold">${t('Close')}</button>
    </div>`;
}

export function openBuyerVerification(buyer) {
  if (!buyer) { toast('Verification details unavailable for this buyer.', { tone: 'error' }); return; }
  openModal(buyerVerificationHtml(buyer));
}

/* ---------------- PROFILE ---------------- */

export function prototypeDisclaimerHtml() {
  if (productionMode()) return `
    <div class="relative z-10 px-4 md:px-6 mt-5">
      <div class="rounded-xl border border-dashed border-border bg-card/95 backdrop-blur p-3 flex items-start gap-2 shadow-soft">
        ${icon('alert', 'w-4 h-4 text-muted-foreground shrink-0 mt-0.5')}
        <p class="text-[11px] text-muted-foreground leading-relaxed">${t('Market prices here come from public government data and can be a day or more old. Confirm a price with the buyer before you sell.')}</p>
      </div>
      <button id="feedback-btn" class="mt-2 w-full inline-flex items-center justify-center gap-1.5 bg-card/95 backdrop-blur border border-border text-sm font-bold py-2.5 rounded-xl hover:bg-muted transition shadow-soft">${icon('message', 'w-4 h-4')}${t('Send feedback')}</button>
    </div>`;
  return `
    <div class="relative z-10 px-4 md:px-6 mt-5">
      <div class="rounded-xl border border-dashed border-border bg-card/95 backdrop-blur p-3 flex items-start gap-2 shadow-soft">
        ${icon('alert', 'w-4 h-4 text-muted-foreground shrink-0 mt-0.5')}
        <p class="text-[11px] text-muted-foreground leading-relaxed">${t('Prototype for SIH 2026 (Problem 26132)')} — ${t('Mandi prices, buyers, offers, orders and verification records shown in this app are illustrative mock data for demonstration, not live transactions.')}</p>
      </div>
      <button id="feedback-btn" class="mt-2 w-full inline-flex items-center justify-center gap-1.5 bg-card/95 backdrop-blur border border-border text-sm font-bold py-2.5 rounded-xl hover:bg-muted transition shadow-soft">${icon('message', 'w-4 h-4')}${t('Send feedback')}</button>
    </div>`;
}

// Generic "Edit Profile" modal shared by all three roles — takes {key,label,value} field
// descriptors, saves straight onto store.user via updateUser, and refreshes the page.
export function openEditProfileModal(fields) {
  openModal(`
    <div class="p-5">
      <h3 class="font-extrabold text-lg mb-3">${t('Edit Profile')}</h3>
      ${fields.map((f) => `
        <label class="text-xs font-bold text-muted-foreground" for="ep-${f.key}">${t(f.label)}</label>
        <input id="ep-${f.key}" value="${esc(f.value)}" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3" />
      `).join('')}
      <div class="flex gap-2">
        <button data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
        <button id="save-profile" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Save')}</button>
      </div>
    </div>`, {
    onMount: (m) => m.querySelector('#save-profile').addEventListener('click', () => {
      const patch = {};
      fields.forEach((f) => { patch[f.key] = m.querySelector(`#ep-${f.key}`).value.trim() || f.value; });
      store.updateUser(patch);
      closeModal();
      toast('Profile updated', { tone: 'success', icon: 'checkCircle' });
      navigateTo('#/profile', true);
    }),
  });
}

/* ---------------- FPO OPERATOR: HOME ---------------- */

export function fpoLotStatusTone(status) {
  if (status === 'Sold') return 'bg-secondary/15 text-secondary';
  if (status === 'Pending Pickup') return 'bg-accent/20 text-accent-foreground';
  return 'bg-primary/10 text-primary';
}

/* ---------------- FPO OPERATOR: PROFILE ---------------- */

// Signed in to a server with an account of one's own (the demo accounts and the static copy show samples).
function realAccount() { return isRemote() && !store.get().user?.isDemo; }

export function renderFpoOperatorProfile() {
  const op = currentFpoOperator();
  const F = D.FPO_INFO;
  const st = store.get();
  const html = `<div class="page-photo-bg hero-members"></div>` + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6 pb-2">
      <h1 class="font-display text-2xl md:text-3xl font-extrabold text-white drop-shadow-md">${t('Profile')}</h1>
      <p class="text-white/90 mt-1 drop-shadow">${t('Your FPO account, language &amp; voice preferences')}</p>
    </div>
    <div class="px-4 md:px-6">
      ${card(`
        <div class="flex items-center gap-3">
          <div class="w-16 h-16 rounded-full bg-primary text-primary-foreground flex items-center justify-center text-2xl font-extrabold shrink-0">${initials(names(op.fullName))}</div>
          <div class="flex-1 min-w-0">
            <div class="font-extrabold text-lg">${esc(names(op.fullName))}</div>
            <div class="text-xs text-muted-foreground font-semibold">${esc(sampleText(op.designation))} · ${esc(names(F.name || op.fpo))}</div>
            <div class="text-xs text-muted-foreground">${esc(op.phone)} · ${esc(names(op.location))}</div>
          </div>
          <button id="edit-profile-btn" class="text-xs font-bold text-primary shrink-0 inline-flex items-center gap-1">${icon('edit', 'w-3.5 h-3.5')}${t('Edit Profile')}</button>
        </div>
      `)}
    </div>

    <div class="px-4 md:px-6 mt-5 grid grid-cols-3 gap-3">
      ${[[F.members || '—', 'Members'], [D.FPO_MEMBER_LOTS.reduce((s, m) => s + m.quantity, 0), 'Qtl Pooled'], [F.bargainGain.split(' ')[0] || '—', 'Avg. Gain']].map(([v, l]) => card(`<div class="text-center"><div class="text-lg font-extrabold text-primary">${v}</div><div class="text-[10px] text-muted-foreground font-semibold mt-0.5">${t(l)}</div></div>`)).join('')}
    </div>

    <div class="px-4 md:px-6 mt-6">
      <h3 class="font-extrabold mb-3 flex items-center gap-2 text-white drop-shadow-md">${icon('languages', 'w-4 h-4')}${t('Language')}</h3>
      ${card(`
        <div class="grid grid-cols-3 gap-2">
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

    ${realAccount() ? '<div class="px-4 md:px-6 mt-5" id="kyc-slot"></div>' : ''}

    <div class="px-4 md:px-6 mt-6">
      <button id="logout-btn" class="w-full inline-flex items-center justify-center gap-2 border border-destructive/40 text-destructive font-bold py-3 rounded-xl hover:bg-destructive/10 transition">${icon('logout', 'w-4 h-4')}${t('Log Out')}</button>
    </div>
    <div class="px-4 md:px-6 mt-5" id="privacy-slot"></div>
    ${prototypeDisclaimerHtml()}
  `);

  function mount(root) {
    wireLanguageButtons(root);
    root.querySelector('#voice-toggle').addEventListener('click', () => {
      store.set({ voiceEnabled: st.voiceEnabled === false ? true : false });
      navigateTo('#/profile', true);
    });
    root.querySelector('#edit-profile-btn').addEventListener('click', () => openEditProfileModal([
      { key: 'fullName', label: 'Full Name', value: op.fullName },
      { key: 'designation', label: 'Designation', value: op.designation },
      { key: 'phone', label: 'Phone Number', value: op.phone },
      { key: 'location', label: 'Location', value: op.location },
    ]));
    root.querySelector('#logout-btn').addEventListener('click', async () => {
      await endSession();
      toast('Logged out', { icon: 'logout' });
      navigateTo('#/login', true);
    });
  }

  return { html, mount };
}

/* ---------------- BUYER: PROFILE ---------------- */

export function renderBuyerProfile() {
  const B = currentBuyer();
  const st = store.get();
  const offers = st.offers;
  const accepted = offers.filter((o) => o.status === 'Accepted');
  const volumeSourced = accepted.reduce((sum, o) => sum + (Number(o.quantity) || 0), 0);
  // The demo buyer account maps 1:1 onto a BUYERS entry (same company name) — when it
  // matches, we can show the buyer their own real business type, sourcing crops and the
  // same KYC/verification checklist farmers see when they look this buyer up. A freshly
  // signed-up buyer with no match instead gets a "complete verification" prompt.
  const matched = D.BUYERS.find((b) => b.name === B.company);
  const sourcingCrops = matched ? matched.crops : [...new Set(offers.map((o) => o.crop))];

  const html = `<div class="page-photo-bg hero-buyer-profile"></div>` + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6 pb-2">
      <h1 class="font-display text-2xl md:text-3xl font-extrabold text-white drop-shadow-md">${t('Profile')}</h1>
      <p class="text-white/90 mt-1 drop-shadow">${t('Your business account, language &amp; voice preferences')}</p>
    </div>
    <div class="px-4 md:px-6">
      ${card(`
        <div class="flex items-center gap-3">
          <div class="w-16 h-16 rounded-full bg-primary text-primary-foreground flex items-center justify-center text-2xl font-extrabold shrink-0">${initials(names(B.fullName))}</div>
          <div class="min-w-0 flex-1">
            <div class="font-extrabold text-lg">${esc(names(B.fullName))}</div>
            <div class="text-xs text-muted-foreground font-semibold">${esc(names(B.company))}${matched ? ` · ${esc(sampleText(matched.type))}` : ''}</div>
            <div class="text-xs text-muted-foreground">${esc(B.phone)} · ${esc(names(B.location))}</div>
          </div>
          <div class="flex flex-col items-end gap-1.5 shrink-0">
            ${B.verified && !realAccount() ? `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-1 rounded-full bg-primary/10 text-primary">${icon('badgeCheck', 'w-3 h-3')}${t('Verified')}</span>` : ''}
            <button id="edit-profile-btn" class="text-xs font-bold text-primary inline-flex items-center gap-1">${icon('edit', 'w-3.5 h-3.5')}${t('Edit Profile')}</button>
          </div>
        </div>
        ${sourcingCrops.length ? `<div class="flex gap-1.5 flex-wrap mt-3">${sourcingCrops.map((c) => `<span class="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-muted text-muted-foreground">${t('Sources')} ${esc(t(c))}</span>`).join('')}</div>` : ''}
      `)}
    </div>

    <div class="px-4 md:px-6 mt-5 grid grid-cols-3 gap-3">
      ${[[offers.length, 'Offers Sent'], [accepted.length, 'Lots Won'], [volumeSourced || (matched ? sampleText(matched.volume) : 0), volumeSourced ? 'Qtl Sourced' : 'Volume/Month']].map(([v, l]) => card(`<div class="text-center"><div class="text-lg font-extrabold text-primary">${v}</div><div class="text-[10px] text-muted-foreground font-semibold mt-0.5">${t(l)}</div></div>`)).join('')}
    </div>

    <div class="px-4 md:px-6 mt-6">
      <h3 class="font-extrabold mb-3 flex items-center gap-2 text-white drop-shadow-md">${icon('shield', 'w-4 h-4')}${t('Business Verification')}</h3>
      ${realAccount() ? '<div id="kyc-slot"></div>' : card(matched ? `
        <div class="flex items-center gap-3">
          <div class="w-10 h-10 rounded-full bg-primary/10 flex items-center justify-center shrink-0 text-primary">${icon('badgeCheck', 'w-5 h-5')}</div>
          <div class="flex-1 min-w-0">
            <div class="font-bold text-sm">${t('GSTIN, PAN &amp; business KYC verified')}</div>
            <div class="text-xs text-muted-foreground mt-0.5">${t('Payment score')} ${matched.kyc?.paymentScore ?? '—'}/100 · ${matched.kyc?.transactions ?? 0} ${t('past orders')}</div>
          </div>
          <button id="view-my-verification" class="text-xs font-bold text-primary shrink-0">${t('View')}</button>
        </div>` : `
        <div class="flex items-center gap-3">
          <div class="w-10 h-10 rounded-full bg-accent/20 flex items-center justify-center shrink-0 text-accent-foreground">${icon('alert', 'w-5 h-5')}</div>
          <div class="flex-1 min-w-0">
            <div class="font-bold text-sm">${t('Business verification pending')}</div>
            <div class="text-xs text-muted-foreground mt-0.5">${t('Verified buyers get priority on farmer offers')}</div>
          </div>
          <button id="start-verification" class="text-xs font-bold text-primary shrink-0">${t('Start')}</button>
        </div>`)}
    </div>

    <div class="px-4 md:px-6 mt-6">
      <h3 class="font-extrabold mb-3 flex items-center gap-2 text-white drop-shadow-md">${icon('languages', 'w-4 h-4')}${t('Language')}</h3>
      ${card(`
        <div class="grid grid-cols-3 gap-2">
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

    <div class="px-4 md:px-6 mt-6">
      <button id="logout-btn" class="w-full inline-flex items-center justify-center gap-2 border border-destructive/40 text-destructive font-bold py-3 rounded-xl hover:bg-destructive/10 transition">${icon('logout', 'w-4 h-4')}${t('Log Out')}</button>
    </div>
    <div class="px-4 md:px-6 mt-5" id="privacy-slot"></div>
    ${prototypeDisclaimerHtml()}
  `);

  function mount(root) {
    wireLanguageButtons(root);
    const voiceBtn = root.querySelector('#voice-toggle');
    if (voiceBtn) voiceBtn.addEventListener('click', () => {
      store.set({ voiceEnabled: st.voiceEnabled === false ? true : false });
      navigateTo('#/profile', true);
    });
    const verifyBtn = root.querySelector('#view-my-verification');
    if (verifyBtn) verifyBtn.addEventListener('click', () => openBuyerVerification(matched));
    const startBtn = root.querySelector('#start-verification');
    if (startBtn) startBtn.addEventListener('click', () => toast('Verification request submitted — our team will reach out within 2 business days.', { tone: 'success', icon: 'shield' }));
    root.querySelector('#edit-profile-btn').addEventListener('click', () => openEditProfileModal([
      { key: 'fullName', label: 'Full Name', value: B.fullName },
      { key: 'company', label: 'Company', value: B.company },
      { key: 'phone', label: 'Phone Number', value: B.phone },
      { key: 'location', label: 'Location', value: B.location },
    ]));
    root.querySelector('#logout-btn').addEventListener('click', async () => {
      await endSession();
      toast('Logged out', { icon: 'logout' });
      navigateTo('#/login', true);
    });
  }

  return { html, mount };
}
const LOT_GRADES = ['Premium Quality', 'Grade A', 'Grade B'];

export function validLotDraft(d) {
  return !!d && D.COMMODITIES.some((c) => c.name === d.crop) && LOT_GRADES.includes(d.grade)
    && typeof d.quantity === 'number' && d.quantity > 0 && d.quantity <= 100000;
}

export function grievanceOwner() { return phoneKey(store.get().user?.phone); }
function grievanceReferences() {
  const map = new Map();
  allOrders().forEach((o) => { if (!map.has(o.id)) map.set(o.id, `${o.id} · ${esc(t(o.crop))} · ${esc(names(o.buyer || ''))}`.replace(/ · $/, '')); });
  return [...map];
}

// Shared by the Grievances page and the Orders page's per-order "report a problem" button.
/** @param {{ orderId?: string, onSaved?: (grievance: Grievance) => void }} [options] */
export function openGrievanceModal({ orderId = '', onSaved } = {}) {
  const refs = grievanceReferences();
  openModal(`
    <form class="p-5" id="gr-form" novalidate>
      <h3 class="font-extrabold text-lg mb-3">${t('Raise a Grievance')}</h3>
      <label for="gr-type" class="text-xs font-bold text-muted-foreground">${t('Issue Type')}</label>
      <select id="gr-type" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3">
        ${GRIEVANCE_TYPES.map((x) => `<option value="${esc(x)}">${esc(t(x))}</option>`).join('')}
      </select>
      <label for="gr-ref" class="text-xs font-bold text-muted-foreground">${t('Related order (optional)')}</label>
      <select id="gr-ref" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3">
        <option value="">${t('Not about a specific order')}</option>
        ${refs.map(([id, label]) => `<option value="${esc(id)}" ${id === orderId ? 'selected' : ''}>${esc(label)}</option>`).join('')}
      </select>
      <label for="gr-desc" class="text-xs font-bold text-muted-foreground">${t('Describe the issue')}</label>
      <textarea id="gr-desc" rows="4" maxlength="1000" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1" placeholder="${t('What went wrong? When did it happen?')}"></textarea>
      <div class="flex justify-between text-[11px] text-muted-foreground mt-1 mb-3">
        <span id="gr-error" class="text-destructive font-semibold" role="alert"></span>
        <span id="gr-count">0 / 1000</span>
      </div>
      <div class="flex gap-2">
        <button type="button" data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
        <button type="submit" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Submit')}</button>
      </div>
    </form>`, {
    onMount: (m) => {
      const desc = m.querySelector('#gr-desc');
      desc.addEventListener('input', () => { m.querySelector('#gr-count').textContent = `${desc.value.length} / 1000`; });
      m.querySelector('#gr-form').addEventListener('submit', (e) => {
        e.preventDefault();
        const type = m.querySelector('#gr-type').value;
        const description = desc.value.trim();
        const problem = validateGrievance({ type, description });
        if (problem) { m.querySelector('#gr-error').textContent = problem; desc.focus(); return; }
        const now = new Date().toISOString();
        const g = {
          id: newId('GR'),
          ownerPhone: grievanceOwner(),
          type,
          description,
          ref: m.querySelector('#gr-ref').value,
          status: 'Submitted',
          createdAt: now,
          history: [{ status: 'Submitted', at: now }],
        };
        store.addGrievance(g);
        closeModal();
        toast(tf('Grievance {id} submitted. Track it under Grievances.', { id: g.id }), { tone: 'success', icon: 'shield' });
        if (onSaved) onSaved(g);
      });
    },
  });
}

/* ---------------- REPUTATION (from ratings left after real trades) ---------------- */

// `rep` comes from the server: {count, average, paidOnTimePct, provisional}, or null for someone never rated.
// Forward-contract record, shown beside the star rating. A default is the thing the other side must see.
function contractRecordHtml(rep) {
  const done = Math.trunc(Number(rep?.contractsCompleted)) || 0;
  const failed = Math.trunc(Number(rep?.contractsDefaulted)) || 0;
  return (failed > 0 ? ` <span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-destructive/10 text-destructive">${esc(tf('Defaulted on {n} contracts', { n: failed }))}</span>` : '')
    + (done > 0 ? ` <span class="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-primary/10 text-primary">${esc(tf('{n} contracts completed', { n: done }))}</span>` : '');
}

/** The badge beside a farmer's lot. On a server only one thing about a farmer is ever checked: that the phone number is theirs. The demo's sample lots keep their sample badge. */
export function lotTrustHtml(l) {
  const good = (text) => `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary/10 text-primary">${icon('badgeCheck', 'w-3 h-3')}${t(text)}</span>`;
  if (l.farmerLotId && 'farmerReputation' in l) return l.verified ? good('Phone verified') : '';
  return l.verified ? good('Verified') : `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-destructive/10 text-destructive">${t('Unverified')}</span>`;
}

/** What the farmer asks for a lot; most leave it open and let buyers bid. */
export function askingPriceHtml(l) {
  if (!(Number(l.askingPrice) > 0)) return `<div class="text-xs font-semibold text-muted-foreground">${t('No asking price')}</div>`;
  return `<div class="font-extrabold text-primary">${inr(l.askingPrice)}</div>
            <div class="text-[10px] text-muted-foreground">${t('per quintal')}</div>`;
}

export function reputationChipHtml(rep) {
  const approved = rep?.kycApproved
    ? ` <span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary/10 text-primary" title="${t('An admin reviewed this buyer’s business details')}">${icon('badgeCheck', 'w-3 h-3')}${t('KYC approved')}</span>` : '';
  return starChipHtml(rep) + approved + contractRecordHtml(rep);
}

function starChipHtml(rep) {
  const count = Number(rep?.count);
  if (!rep || !(count > 0) || !Number.isFinite(Number(rep.average))) {
    return `<span class="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-muted text-muted-foreground">${t('New — no ratings yet')}</span>`;
  }
  const paid = Number.isFinite(Number(rep.paidOnTimePct)) && rep.paidOnTimePct !== null ? ` · ${esc(tf('paid on time {pct}%', { pct: Math.round(Number(rep.paidOnTimePct)) }))}` : '';
  const few = rep.provisional ? ` · ${t('only a few ratings')}` : '';
  return `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-accent/20 text-accent-foreground" title="${t('Ratings from completed trades')}">${icon('star', 'w-3 h-3')}${esc(Number(rep.average).toFixed(1))} · ${esc(tf('{n} ratings', { n: count }))}${paid}${few}</span>`;
}

// Rate the other side of a delivered order. The farmer can also say whether payment arrived on time.
export function openRatingModal({ order, asFarmer, onDone }) {
  let stars = 0;
  let onTime = null;
  const askPaid = asFarmer && order.stage === D.ORDER_STAGES.length - 1;
  openModal(`
    <form class="p-5" id="rate-form" novalidate>
      <h3 class="font-extrabold text-lg mb-1">${t(asFarmer ? 'Rate this buyer' : 'Rate this farmer')}</h3>
      <p class="text-xs text-muted-foreground mb-3">${esc(t(order.crop))} · ${esc(order.quantity)} ${esc(t(order.unit))} · ${esc(order.id)}</p>
      <div class="flex gap-1 mb-3" role="radiogroup" aria-label="${t('Rating')}">
        ${[1, 2, 3, 4, 5].map((n) => `<button type="button" role="radio" aria-checked="false" data-star="${n}" aria-label="${n}" class="w-10 h-10 rounded-xl border border-border font-extrabold text-lg text-muted-foreground transition">${n}</button>`).join('')}
      </div>
      ${askPaid ? `
        <div class="text-xs font-bold text-muted-foreground mb-1">${t('Was payment made on time?')}</div>
        <div class="flex gap-2 mb-3">
          <button type="button" data-paid="1" class="flex-1 border border-border rounded-xl py-2 text-sm font-bold">${t('Yes')}</button>
          <button type="button" data-paid="0" class="flex-1 border border-border rounded-xl py-2 text-sm font-bold">${t('No')}</button>
        </div>` : ''}
      <label for="rate-comment" class="text-xs font-bold text-muted-foreground">${t('Comment (optional)')}</label>
      <textarea id="rate-comment" rows="3" maxlength="300" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1"></textarea>
      <p id="rate-error" class="text-xs text-destructive font-semibold min-h-[1rem] mt-1 mb-2" role="alert"></p>
      <div class="flex gap-2">
        <button type="button" data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
        <button type="submit" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Submit')}</button>
      </div>
    </form>`, {
    onMount: (m) => {
      const mark = (selector, picked, isOn) => m.querySelectorAll(selector).forEach((b) => {
        const on = isOn(b);
        b.setAttribute('aria-checked', String(on));
        b.className = b.className.replace(/bg-primary text-primary-foreground border-primary|border-border text-muted-foreground/g, '').trim() + (on ? ' bg-primary text-primary-foreground border-primary' : ' border-border text-muted-foreground');
      });
      m.querySelectorAll('[data-star]').forEach((b) => b.addEventListener('click', () => { stars = Number(b.dataset.star); mark('[data-star]', stars, (x) => Number(x.dataset.star) <= stars); }));
      m.querySelectorAll('[data-paid]').forEach((b) => b.addEventListener('click', () => { onTime = b.dataset.paid === '1'; mark('[data-paid]', onTime, (x) => (x.dataset.paid === '1') === onTime); }));
      m.querySelector('#rate-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const err = m.querySelector('#rate-error');
        if (!stars) { err.textContent = t('Please pick a rating from 1 to 5.'); return; }
        try {
          await api.post(`api/orders/${encodeURIComponent(order.id)}/rating`, { stars, comment: m.querySelector('#rate-comment').value.trim(), ...(askPaid && onTime !== null ? { paidOnTime: onTime } : {}) });
          closeModal();
          toast('Thank you — your rating was saved.', { tone: 'success', icon: 'star' });
          await pullNow();
          if (onDone) onDone();
        } catch (error) { err.textContent = error.message; }
      });
    },
  });
}

/* ---------------- PRICE DISCOVERY: MSP, farmer reports, "is this fair?" ---------------- */

export function mspLineHtml(crop, price = null) {
  const msp = currentMsp(crop);
  if (!msp) {
    return `<div class="text-[11px] text-muted-foreground">${t('No government support price (MSP) for this crop.')}</div>`;
  }
  const gap = mspGap(price, msp);
  const verdict = !gap ? '' : gap.below
    ? `<span class="font-bold text-destructive"> · ${esc(tf('{amount} below MSP', { amount: inr(Math.abs(gap.diff)) }))}</span>`
    : `<span class="font-bold text-primary"> · ${esc(tf('{amount} above MSP', { amount: inr(gap.diff) }))}</span>`;
  return `<div class="text-[11px] text-muted-foreground">${t('Support price (MSP)')}: <b class="text-foreground">${inr(msp.price)}</b>/${t('qtl')} · ${esc(sampleText(msp.season))}${verdict}
    · <a href="${esc(msp.url)}" target="_blank" rel="noopener noreferrer" class="underline">${t('source')}</a></div>`;
}

// What other farmers reported, and how a given price compares. `reports` is the server's aggregate (or null).
export function priceCheckHtml({ crop, price, reports }) {
  const check = priceCheck({ price, reports });
  const o = reports && reports.overall;
  const lines = [];
  if (check.verdict === 'unknown') {
    lines.push(`<p class="text-xs text-muted-foreground">${t(isRemote() ? 'Not enough farmer-reported prices yet to compare. Reports from 3 farmers are needed.' : 'Farmer-reported prices appear when you are connected to the Kisan Mitra server.')}</p>`);
  } else {
    const text = { below: '{pct}% below the typical price farmers reported (₹{ref} per quintal). Other bids may pay more.',
      inline: 'Close to the typical price farmers reported (₹{ref} per quintal).', above: '{pct}% above the typical price farmers reported (₹{ref} per quintal).' }[check.verdict];
    const tone = check.verdict === 'below' ? 'text-destructive' : check.verdict === 'above' ? 'text-primary' : 'text-foreground';
    lines.push(`<p class="text-sm font-semibold ${tone}">${esc(tf(text, { pct: Math.abs(check.gapPct).toFixed(0), ref: Math.round(check.reference).toLocaleString('en-IN') }))}</p>
      <p class="text-[11px] text-muted-foreground">${esc(tf('Median of {n} reports from {r} farmers in the last {d} days.', { n: o.reports, r: o.reporters, d: reports.days }))}</p>`);
  }
  return `<div class="card p-4" id="price-check">
    <div class="flex items-center gap-2 mb-2"><span class="text-primary">${icon('scale', 'w-4 h-4')}</span><h3 class="font-extrabold text-sm">${t('Is this price fair?')}</h3></div>
    ${Number(price) > 0 ? `<div class="text-xs mb-1">${t('Best bid')}: <b>${inr(price)}</b>/${t('qtl')} ${esc(t(crop))}</div>` : ''}
    ${lines.join('')}
    <div class="mt-2">${mspLineHtml(crop, price)}</div>
  </div>`;
}

export function farmerReportsHtml(crop, reports, canReport) {
  const rows = reports && reports.mandis && reports.mandis.length
    ? `<div class="space-y-1.5">${reports.mandis.slice(0, 6).map((m) => `
        <div class="flex items-center justify-between text-sm"><span class="font-semibold">${esc(m.mandi)}</span>
        <span><b>${inr(m.median)}</b> <span class="text-[10px] text-muted-foreground">${esc(tf('{n} reports · {lo}–{hi}', { n: m.reports, lo: inr(m.low), hi: inr(m.high) }))}</span></span></div>`).join('')}</div>`
    : `<p class="text-xs text-muted-foreground">${t(isRemote() ? 'No prices reported yet. Be the first: tell other farmers what you got.' : 'Farmer-reported prices appear when you are connected to the Kisan Mitra server.')}</p>`;
  return `<div class="mt-5 rounded-xl bg-muted p-3" id="farmer-reports">
    <div class="flex items-center justify-between gap-2 mb-2">
      <div class="flex items-center gap-1.5 text-xs font-bold">${icon('users', 'w-3.5 h-3.5')}${t('Prices farmers reported')}</div>
      ${canReport ? `<button type="button" data-report-price class="text-[11px] font-bold text-primary border border-primary/40 rounded-full px-2.5 py-1 hover:bg-primary-light transition">${t('Report my price')}</button>` : ''}
    </div>
    ${rows}
    <p class="text-[10px] text-muted-foreground mt-2">${t('Reported by farmers on Kisan Mitra, last 3 days. Not official data.')}</p>
  </div>`;
}

export function openReportPriceModal(commodity, onDone) {
  openModal(`
    <form class="p-5" id="report-form" novalidate>
      <h3 class="font-extrabold text-lg mb-1">${t('Report the price you got')}</h3>
      <p class="text-xs text-muted-foreground mb-3">${t('Helps other farmers see what buyers really pay. Your name is never shown.')}</p>
      <label for="rp-mandi" class="text-xs font-bold text-muted-foreground">${t('Market')}</label>
      <input id="rp-mandi" list="rp-mandis" maxlength="40" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3" placeholder="${t('e.g. Lasalgaon')}" />
      <datalist id="rp-mandis">${commodity.mandis.map((m) => `<option value="${esc(m.name)}"></option>`).join('')}</datalist>
      <label for="rp-price" class="text-xs font-bold text-muted-foreground">${esc(names(commodity.name))} — ${t('price per quintal (₹)')}</label>
      <input id="rp-price" type="number" inputmode="decimal" min="1" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3" />
      <label for="rp-qty" class="text-xs font-bold text-muted-foreground">${t('Quantity sold (quintals, optional)')}</label>
      <input id="rp-qty" type="number" inputmode="decimal" min="0" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1" />
      <p id="rp-error" class="text-xs text-destructive font-semibold min-h-[1rem] mt-1 mb-2" role="alert"></p>
      <div class="flex gap-2">
        <button type="button" data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
        <button type="submit" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Submit')}</button>
      </div>
    </form>`, {
    onMount: (m) => m.querySelector('#report-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const err = m.querySelector('#rp-error');
      const mandi = m.querySelector('#rp-mandi').value.trim();
      const price = toNumber(m.querySelector('#rp-price').value, 0);
      const qty = toNumber(m.querySelector('#rp-qty').value, 0);
      if (mandi.length < 2) { err.textContent = t('Enter the market name.'); return; }
      if (!(price > 0)) { err.textContent = t('Enter a price above zero.'); return; }
      try {
        await api.post('api/price-reports', { crop: commodity.name, mandi, price, ...(qty > 0 ? { quantity: qty } : {}) });
        closeModal();
        toast('Thank you — your price was added.', { tone: 'success', icon: 'checkCircle' });
        await loadReports(commodity.name, { force: true });
        if (onDone) onDone();
      } catch (error) { err.textContent = error.message; }
    }),
  });
}
