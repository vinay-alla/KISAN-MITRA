// @ts-check
// Price alerts: create, pause, delete, see what has fired, and turn on push notifications.
import { api } from '../api.js';
import * as D from '../data.js';
import { t, tf, names } from '../i18n.js';
import { icon } from '../icons.js';
import { currentSubscription, disablePush, enablePush, pushSupported } from '../push.js';
import { isRemote } from '../remote.js';
import { toast } from '../ui.js';
import { esc, inr, toNumber } from '../util.js';
import { card, pageWrap, sectionHead } from './shared.js';

const CROPS = D.COMMODITIES.map((c) => c.name);
const day = (value) => (typeof value === 'string' ? value.slice(0, 10) : '');
// The phone's own date and time, not UTC.
const localTime = (iso) => (Number.isNaN(Date.parse(iso)) ? '' : new Date(iso).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }));
const field = 'w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1';
const labelClass = 'block text-xs font-bold text-muted-foreground mt-3';

function whereText(a) {
  if (a.mandi) return esc(a.mandi);
  return esc(tf('any market within {km} km of {place}', { km: a.radiusKm, place: a.near || t('your location') }));
}

export function alertHtml(a) {
  const paused = a.status === 'paused';
  const watching = [
    a.targetPrice ? esc(tf('at or above {price} per quintal', { price: inr(a.targetPrice) })) : '',
    a.watchRise ? esc(t('forecast rise above 8% in 7 days')) : '',
  ].filter(Boolean).join(' · ');
  const latest = a.latest
    ? esc(tf('Latest: {price} at {mandi} ({date})', { price: inr(a.latest.price), mandi: a.latest.mandi, date: day(a.latest.date) }))
    : esc(t('No recent price for this yet.'));
  return card(`
    <div class="flex items-start justify-between gap-2">
      <div class="min-w-0">
        <div class="font-bold">${esc(t(a.crop))} · ${whereText(a)}</div>
        <div class="text-xs text-muted-foreground mt-0.5">${watching}</div>
        <div class="text-xs text-muted-foreground mt-0.5">${latest}</div>
      </div>
      <span class="text-[10px] font-bold px-2 py-1 rounded-full shrink-0 ${paused ? 'bg-muted text-muted-foreground' : 'bg-primary/10 text-primary'}">${esc(t(paused ? 'Paused' : 'Watching'))}</span>
    </div>
    <div class="flex gap-2 mt-3">
      <button data-toggle="${esc(a.id)}" data-status="${paused ? 'active' : 'paused'}" class="flex-1 border border-border rounded-lg py-2 text-sm font-bold hover:bg-muted transition">${esc(t(paused ? 'Resume' : 'Pause'))}</button>
      <button data-delete="${esc(a.id)}" class="flex-1 border border-destructive/40 text-destructive rounded-lg py-2 text-sm font-bold hover:bg-destructive/10 transition">${esc(t('Delete'))}</button>
    </div>`);
}

// One triggered alert. Forecasts are always worded as forecasts.
export function historyHtml(h) {
  const params = { crop: t(h.crop), price: inr(h.price), mandi: h.mandi, date: day(h.date), pct: h.risePct };
  const text = h.kind === 'price_reached'
    ? tf('{crop} reached {price} at {mandi} on {date}', params)
    : h.kind === 'forecast_target'
      ? tf('Forecast: {crop} may reach {price} at {mandi} by {date}', params)
      : tf('Forecast: {crop} up {pct}% to about {price} at {mandi} by {date}', params);
  return `<li class="flex gap-2 py-2 border-b border-border last:border-0">${icon(h.kind === 'price_reached' ? 'checkCircle' : 'trending', 'w-4 h-4 text-primary shrink-0 mt-0.5')}
    <div class="min-w-0"><div class="text-sm font-semibold">${esc(text)}</div><div class="text-[10px] text-muted-foreground">${esc(localTime(h.at))}</div></div></li>`;
}

export function statusNotesHtml(data) {
  const notes = [];
  if (!data.prices?.liveFeed) notes.push(t('This server has no live price feed, so price alerts only fire when prices are loaded by its operator.'));
  if (!data.forecast?.current) notes.push(t('The price forecast is out of date, so forecast alerts are waiting for a new one.'));
  return notes.map((n) => `<p class="text-xs bg-accent/20 text-accent-foreground rounded-xl px-3 py-2 mb-2 flex gap-1.5">${icon('info', 'w-3.5 h-3.5 shrink-0 mt-0.5')}${esc(n)}</p>`).join('');
}

export function renderAlerts() {
  const html = pageWrap(`
    ${sectionHead('Price Alerts', 'Be told when your price arrives')}
    <div class="px-4 md:px-6" id="alert-notes"></div>
    <div class="px-4 md:px-6" id="push-box"></div>
    <div class="px-4 md:px-6 mt-3" id="alert-form-box"></div>
    <div class="px-4 md:px-6 mt-4 space-y-3" id="alert-list" aria-live="polite"></div>
    <div class="px-4 md:px-6 mt-5" id="alert-history"></div>
  `);

  function mount(root) {
    const list = root.querySelector('#alert-list');
    const message = (text) => { list.innerHTML = card(`<p class="text-sm text-muted-foreground text-center py-4">${esc(text)}</p>`); };
    if (!isRemote()) { message(t('Price alerts need a connection to the Kisan Mitra server.')); return; }
    let places = [];

    async function load() {
      let data;
      try { data = await api.get('api/alerts'); } catch (e) { message(e.message); return; }
      if (!list.isConnected) return;      // the user has moved to another page
      root.querySelector('#alert-notes').innerHTML = statusNotesHtml(data);
      list.innerHTML = data.alerts.length ? data.alerts.map(alertHtml).join('') : card(`<p class="text-sm text-muted-foreground text-center py-4">${esc(t('No alerts yet. Set one above.'))}</p>`);
      root.querySelector('#alert-history').innerHTML = `<h2 class="font-extrabold mb-2">${esc(t('Alerts that have fired'))}</h2>${card(data.history.length
        ? `<ul>${data.history.map(historyHtml).join('')}</ul>`
        : `<p class="text-sm text-muted-foreground">${esc(t('Nothing yet.'))}</p>`)}`;
      list.querySelectorAll('[data-toggle]').forEach((b) => b.addEventListener('click', async () => {
        try { await api.patch(`api/alerts/${encodeURIComponent(b.dataset.toggle)}`, { status: b.dataset.status }); await load(); } catch (e) { toast(e.message, { tone: 'error' }); }
      }));
      list.querySelectorAll('[data-delete]').forEach((b) => b.addEventListener('click', async () => {
        if (!window.confirm(t('Delete this alert?'))) return;
        try { await api.del(`api/alerts/${encodeURIComponent(b.dataset.delete)}`); await load(); } catch (e) { toast(e.message, { tone: 'error' }); }
      }));
    }

    function drawForm() {
      let chosen = '';
      try { chosen = sessionStorage.getItem('km:alert-crop') || ''; sessionStorage.removeItem('km:alert-crop'); } catch { /* storage blocked */ }
      const located = places.filter((p) => p.lat != null);
      root.querySelector('#alert-form-box').innerHTML = card(`
        <form id="alert-form" novalidate>
          <h2 class="font-extrabold">${esc(t('New alert'))}</h2>
          <label for="al-crop" class="${labelClass}">${t('Crop')}</label>
          <select id="al-crop" class="${field}">${CROPS.map((c) => `<option value="${esc(c)}"${c === chosen ? ' selected' : ''}>${esc(t(c))}</option>`).join('')}</select>
          <label for="al-where" class="${labelClass}">${t('Where')}</label>
          <select id="al-where" class="${field}"><option value="mandi">${esc(t('One market'))}</option><option value="radius">${esc(t('Any market within a distance'))}</option></select>
          <div id="al-mandi-box">
            <label for="al-mandi" class="${labelClass}">${t('Market')}</label>
            <select id="al-mandi" class="${field}">${places.map((p) => `<option value="${esc(p.name)}">${esc(names(p.name))}</option>`).join('')}</select>
          </div>
          <div id="al-radius-box" class="hidden">
            <div class="grid grid-cols-2 gap-3">
              <div><label for="al-km" class="${labelClass}">${t('Distance (km)')}</label><input id="al-km" type="number" inputmode="numeric" min="1" max="500" value="50" class="${field}" /></div>
              <div><label for="al-near" class="${labelClass}">${t('Measured from')}</label>
                <select id="al-near" class="${field}">${located.map((p) => `<option value="${esc(p.name)}">${esc(names(p.name))}</option>`).join('')}<option value="@me">${esc(t('My current location'))}</option></select></div>
            </div>
          </div>
          <label for="al-price" class="${labelClass}">${t('Tell me at or above (₹ per quintal)')}</label>
          <input id="al-price" type="number" inputmode="decimal" min="1" class="${field}" />
          <label class="flex items-start gap-2 mt-3 text-sm"><input id="al-rise" type="checkbox" checked class="mt-1" /><span>${esc(t('Also tell me when the forecast expects a rise above 8% in the next 7 days'))}</span></label>
          <p id="al-error" class="text-xs text-destructive font-semibold min-h-[1rem] mt-1 mb-2" role="alert"></p>
          <button type="submit" class="w-full bg-primary text-primary-foreground font-bold py-3 rounded-xl hover:opacity-90 transition">${t('Create alert')}</button>
        </form>`);
      const form = root.querySelector('#alert-form');
      const where = form.querySelector('#al-where');
      where.addEventListener('change', () => {
        form.querySelector('#al-mandi-box').classList.toggle('hidden', where.value !== 'mandi');
        form.querySelector('#al-radius-box').classList.toggle('hidden', where.value !== 'radius');
      });
      form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const err = form.querySelector('#al-error');
        err.textContent = '';
        const target = toNumber(form.querySelector('#al-price').value, 0);
        /** @type {Record<string, any>} */
        const body = { crop: form.querySelector('#al-crop').value, watchRise: form.querySelector('#al-rise').checked, ...(target > 0 ? { targetPrice: target } : {}) };
        if (!(target > 0) && !body.watchRise) { err.textContent = t('Enter a price, or ask to be told about a forecast rise.'); return; }
        if (where.value === 'mandi') body.mandi = form.querySelector('#al-mandi').value;
        else {
          body.radiusKm = toNumber(form.querySelector('#al-km').value, 0);
          if (!(body.radiusKm >= 1 && body.radiusKm <= 500)) { err.textContent = t('Enter a distance from 1 to 500 km.'); return; }
          const near = form.querySelector('#al-near').value;
          if (near === '@me') {
            const here = await new Promise((resolve) => {
              if (!navigator.geolocation) resolve(null);
              else navigator.geolocation.getCurrentPosition((p) => resolve(p.coords), () => resolve(null), { timeout: 8000 });
            });
            if (!here) { err.textContent = t('Your location is not available. Pick a town instead.'); return; }
            // rounded before it leaves the phone: about a kilometre is enough
            body.lat = Math.round(here.latitude * 100) / 100;
            body.lon = Math.round(here.longitude * 100) / 100;
          } else {
            const p = located.find((x) => x.name === near);
            Object.assign(body, { lat: p?.lat, lon: p?.lon, near });
          }
        }
        try {
          const r = await api.post('api/alerts', body);
          toast(r.triggered ? 'Alert saved. It has already fired: see below.' : 'Alert saved.', { tone: 'success', icon: 'checkCircle' });
          form.querySelector('#al-price').value = '';
          await load();
        } catch (error) { err.textContent = error.message; }
      });
    }

    async function drawPush() {
      const box = root.querySelector('#push-box');
      let server = { enabled: false };
      try { server = await api.get('api/push/key'); } catch { /* treated as off */ }
      const sub = server.enabled ? await currentSubscription() : null;
      if (!box.isConnected) return;
      const why = !server.enabled ? t('Push notifications are not set up on this server. Alerts still appear inside the app.')
        : !pushSupported() ? t('Notifications are not available in this browser.')
          : sub ? t('This phone will be notified even when the app is closed.') : t('Get a notification on this phone even when the app is closed.');
      box.innerHTML = card(`
        <div class="flex items-center justify-between gap-3">
          <p class="text-sm min-w-0">${esc(why)}</p>
          ${server.enabled && pushSupported() ? `<button id="push-toggle" class="shrink-0 border border-primary text-primary font-bold text-sm rounded-lg px-3 py-2 hover:bg-primary-light transition">${esc(t(sub ? 'Turn off' : 'Turn on'))}</button>` : ''}
        </div>`);
      box.querySelector('#push-toggle')?.addEventListener('click', async () => {
        try {
          if (sub) await disablePush(); else await enablePush();
          toast(sub ? 'Notifications turned off on this phone.' : 'Notifications turned on.', { tone: 'success', icon: 'bell' });
        } catch (e) { toast(e.message, { tone: 'error' }); }
        drawPush();
      });
    }

    const refresh = () => { if (!list.isConnected) { window.removeEventListener('km:unread', refresh); return; } load(); };
    window.addEventListener('km:unread', refresh);
    message(t('Loading…'));
    api.get('api/alerts/places').then((r) => { places = r.places || []; if (list.isConnected) drawForm(); }).catch((e) => message(e.message));
    drawPush();
    load();
  }

  return { html, mount };
}
