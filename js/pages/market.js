// @ts-check
// The market page.
import { api } from '../api.js';
import { store } from '../store.js';
import { isRemote } from '../remote.js';
import { productionMode } from '../production.js';
import { loadReports, reportsFor } from '../reports.js';
import * as D from '../data.js';
import { forecastFor, outdatedForecastFor } from '../forecast.js';
import { dateText, t, tf, names, sampleText } from '../i18n.js';
import { icon } from '../icons.js';
import { esc, inr, stateFromLocation } from '../util.js';
import { cropBadge, cropThumb, currentFarmer, farmerReportsHtml, fetchLiveMandiPrices, fetchLiveTrend, fetchStoredPrices, mspLineHtml, openReportPriceModal, pageWrap, sellHoldCardHtml, sparkline, trendBadge } from './shared.js';
import { emptyHtml, errorHtml, loadingHtml } from './states.js';

/* ---------------- MARKET INTELLIGENCE ---------------- */

const canReport = () => isRemote() && ['farmer', 'fpo_operator'].includes(store.get().user?.role);

export function mandiRowHtml(m, i) {
  return `
    <div class="card p-3 flex items-center justify-between ${i === 0 ? 'border-primary/40' : ''}">
      <div>
        <div class="font-bold text-sm flex items-center gap-2">${esc(names(m.name))} ${i === 0 ? `<span class="text-[9px] font-bold px-1.5 py-0.5 rounded-full bg-primary/10 text-primary">${t('TOP')}</span>` : ''}</div>
        <div class="text-xs text-muted-foreground">${esc(sampleText(m.arrivals))} · ${esc(sampleText(m.distance))}</div>
      </div>
      <div class="text-right">
        <div class="font-extrabold">${inr(m.price)}</div>
        ${m.trend ? trendBadge(m.trend) : ''}
      </div>
    </div>`;
}

function liveBadgeHtml(state) {
  if (state === 'loading') return `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-1 rounded-full bg-muted text-muted-foreground"><span class="spinner inline-block w-2.5 h-2.5 border-2 border-current border-t-transparent rounded-full"></span>${t('Checking eNAM…')}</span>`;
  if (state === 'live') return `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-1 rounded-full bg-primary/10 text-primary"><span class="relative flex w-1.5 h-1.5"><span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-primary opacity-75"></span><span class="relative inline-flex rounded-full w-1.5 h-1.5 bg-primary"></span></span>${t('LIVE · eNAM/Agmarknet')}</span>`;
  return `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-1 rounded-full bg-muted text-muted-foreground">${icon('clipboard', 'w-3 h-3')}${t('Recent mandi data')}</span>`;
}

/* ---------------- PRICE FORECAST ---------------- */
// Line = forecast, shaded area = the 80% likely range, dot = latest reported price.
function forecastChartSvg(f) {
  const points = [{ date: f.lastDate, price: f.lastPrice, low: f.lastPrice, high: f.lastPrice }, ...f.points];
  const W = 320;
  const H = 110;
  const min = Math.min(...points.map((p) => p.low));
  const max = Math.max(...points.map((p) => p.high));
  const x = (i) => 6 + (i * (W - 12)) / (points.length - 1);
  const y = (v) => H - 8 - ((v - min) / (max - min || 1)) * (H - 16);
  const at = (i, v) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`;
  const band = [...points.map((p, i) => at(i, p.high)), ...points.map((p, i) => at(i, p.low)).reverse()].join(' ');
  const end = points[points.length - 1];
  return `
    <svg viewBox="0 0 ${W} ${H}" class="block w-full max-w-lg mx-auto h-auto text-primary" role="img" aria-label="${esc(`${names(f.mandi)}: ${inr(f.lastPrice)} → ${inr(end.price)} (${inr(end.low)}–${inr(end.high)})`)}">
      <polygon points="${band}" fill="currentColor" opacity="0.15"></polygon>
      <polyline points="${points.map((p, i) => at(i, p.price)).join(' ')}" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"></polyline>
      <circle cx="${x(0).toFixed(1)}" cy="${y(f.lastPrice).toFixed(1)}" r="3.5" fill="currentColor"></circle>
    </svg>
    <div class="flex justify-between text-[10px] text-muted-foreground"><span>${esc(dateText(f.lastDate))} · ${inr(f.lastPrice)}</span><span>${esc(dateText(end.date))} · ${inr(end.price)}</span></div>`;
}

function outdatedPanelHtml(f) {
  return `
    <div class="bg-muted rounded-xl p-3 mt-3">
      <div class="flex items-center gap-1.5 text-xs font-bold text-muted-foreground">${icon('clock', 'w-3.5 h-3.5')}${t('Past forecast — out of date')}</div>
      <p class="text-[11px] text-muted-foreground mt-0.5 mb-2">${esc(tf('{mandi} · prices up to {date}', { mandi: names(f.mandi), date: dateText(f.dataThrough) }))}. ${t('Too old to base a decision on; shown for reference only.')}</p>
      ${forecastChartSvg(f)}
      <p class="text-[10px] text-muted-foreground mt-1">${t('Prices from')}: ${esc(t(f.source || ''))}</p>
    </div>`;
}

function forecastPanelHtml(commodity) {
  const f = forecastFor(commodity.name);
  if (!f) {
    const old = outdatedForecastFor(commodity.name);
    if (productionMode()) return old ? outdatedPanelHtml(old) : '';     // the sample outlook text is not data
    return `
      <div class="bg-muted rounded-xl p-3 mt-5">
        <div class="flex items-center gap-1.5 text-xs font-bold text-muted-foreground mb-1">${icon('info', 'w-3.5 h-3.5')}${t('Sample outlook (not from a model)')}</div>
        <p class="text-xs text-foreground/80">${esc(t(commodity.forecastNote))}</p>
      </div>${old ? outdatedPanelHtml(old) : ''}`;
  }
  return `
    <div class="bg-primary-light rounded-xl p-3 mt-5">
      <div class="flex items-center justify-between gap-2 flex-wrap mb-1">
        <div class="flex items-center gap-1.5 text-xs font-bold text-primary">${icon('zap', 'w-3.5 h-3.5')}${t('Price forecast')}</div>
        <span class="text-[10px] font-semibold text-muted-foreground">${esc(tf('{mandi} · prices up to {date}', { mandi: names(f.mandi), date: dateText(f.dataThrough) }))}</span>
      </div>
      ${forecastChartSvg(f)}
      <p class="text-[10px] text-muted-foreground mt-1">${t('Shaded area: 80% likely range')} · ${t('Prices from')}: ${esc(t(f.source || ''))}</p>
      ${f.method === 'model' ? '' : `<p class="text-[11px] font-semibold mt-1">${t('No model beat the simple estimate for this market in testing, so the simple estimate is shown.')}</p>`}
    </div>`;
}

export function renderMarket(initialId) {
  const selected = D.COMMODITIES.find((c) => c.id === initialId) || D.COMMODITIES[0];

  function body(commodity) {
    const todayPrice = commodity.mandis.reduce((max, m) => Math.max(max, m.price), 0);
    const real = productionMode();      // no sample figures at all: the lists below fill from stored prices or say "no recent data"
    return `
      <div class="flex items-center gap-2 mb-4">
        ${cropBadge(commodity.name, 'w-11 h-11', 'w-6 h-6')}
        <div>
          <div class="font-extrabold text-lg">${esc(t(commodity.name))}</div>
          <div class="text-xs text-muted-foreground">${t('Best price today:')} <b class="text-foreground" id="today-price">${real ? '—' : inr(todayPrice)}</b>/${t(commodity.unit)}</div>
        </div>
        <div class="ml-auto">${forecastFor(commodity.name) ? '' : trendBadge(commodity.forecast)}</div>
      </div>
      <div id="trend-chart">${sparkline(commodity.trend, commodity.days)}</div>
      <p id="trend-note" class="text-[10px] text-muted-foreground mt-1">${real ? '' : t('Sample 7-day prices (illustrative)')}</p>
      ${store.get().user?.role === 'farmer' ? `<a href="#/alerts" id="set-alert" class="mt-3 flex items-center justify-center gap-1.5 border border-primary text-primary text-sm font-bold py-2.5 rounded-lg hover:bg-primary-light transition">${icon('bell', 'w-4 h-4')}${t('Set a price alert')}</a>` : ''}
      ${forecastPanelHtml(commodity)}
      <div class="mt-3">${sellHoldCardHtml(commodity)}</div>
      <div id="reports-slot">${farmerReportsHtml(commodity.name, reportsFor(commodity.name), canReport())}</div>
      <div class="mt-3">${mspLineHtml(commodity.name)}</div>
      <div class="flex items-center justify-between mt-6 mb-3">
        <h3 class="font-extrabold">${t('Mandi-wise Prices &amp; Arrivals')}</h3>
        <div class="flex items-center gap-1.5">
          <span id="live-badge">${real ? liveBadgeHtml('loading') : liveBadgeHtml('fallback')}</span>
          <button id="mandi-refresh" title="${esc(t('Refresh live prices'))}" aria-label="${esc(t('Refresh live prices'))}" class="w-6 h-6 rounded-full border border-border flex items-center justify-center hover:bg-muted transition">${icon('trending', 'w-3 h-3')}</button>
        </div>
      </div>
      <div class="space-y-2" id="mandi-list">
        ${[...commodity.mandis].sort((a, b) => b.price - a.price).map(mandiRowHtml).join('')}
      </div>
      <p id="live-note" class="text-[10px] text-muted-foreground mt-2"></p>
      <a href="#/lots" id="create-lot-cta" class="mt-5 w-full inline-flex items-center justify-center gap-1.5 bg-primary text-primary-foreground font-bold py-3 rounded-xl hover:opacity-90 transition">${icon('plus', 'w-4 h-4')}${tf('Create Lot for {crop}', { crop: esc(t(commodity.name)) })}</a>
    `;
  }

  const html = `<div class="page-photo-bg hero-market"></div>` + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6 pb-2">
      <h1 class="font-display text-2xl md:text-3xl font-extrabold text-white drop-shadow-md">${t('Market Intelligence')}</h1>
      <p class="text-white/90 mt-1 drop-shadow">${t('Mandi prices, price outlook &amp; the best time to sell')}</p>
    </div>
    <div class="px-4 md:px-6 flex gap-2 flex-wrap mb-4" id="commodity-chips">
      ${D.COMMODITIES.map((c) => `<button data-c="${c.id}" class="commodity-btn inline-flex items-center gap-1.5 text-xs font-bold px-3 py-1.5 rounded-full border shadow-soft ${c.id === selected.id ? 'bg-primary text-primary-foreground border-primary' : 'bg-white/95 backdrop-blur border-border text-muted-foreground'}">${cropThumb(c.name)}${esc(t(c.name))}</button>`).join('')}
    </div>
    <div class="px-4 md:px-6">
      <div class="card p-4" id="market-body">${body(selected)}</div>
    </div>
  `);

  function mount(root) {
    const bodyEl = root.querySelector('#market-body');
    let current = selected;

    // The alert form opens with the crop being looked at.
    bodyEl.addEventListener('click', (e) => {
      if (!(/** @type {Element} */ (e.target)).closest('#set-alert')) return;
      try { sessionStorage.setItem('km:alert-crop', current.name); } catch { /* storage blocked */ }
    });

    // Real server, demo mode off: the prices the scheduled ingestion stored, or "no recent data". Nothing else is ever shown.
    async function loadStored(commodity) {
      const badge = bodyEl.querySelector('#live-badge');
      const note = bodyEl.querySelector('#live-note');
      const list = bodyEl.querySelector('#mandi-list');
      const chart = bodyEl.querySelector('#trend-chart');
      const trendNote = bodyEl.querySelector('#trend-note');
      if (!badge || !list || !note || !chart || !trendNote) return;
      const none = (newest) => {
        list.innerHTML = `<div data-no-data>${emptyHtml(t('No recent data'), { iconName: 'trending', detail: newest ? tf('The latest price we have is from {date}.', { date: dateText(newest) }) : '' })}</div>`;
        badge.innerHTML = liveBadgeHtml('fallback');
        chart.innerHTML = '';
        trendNote.textContent = '';
        note.textContent = '';
      };
      list.innerHTML = loadingHtml();
      badge.innerHTML = liveBadgeHtml('loading');
      try {
        const stored = await fetchStoredPrices(commodity.name);
        if (current !== commodity) return;
        if (!stored.available) return none(stored.newest);
        list.innerHTML = stored.mandis.map(mandiRowHtml).join('');
        badge.innerHTML = liveBadgeHtml('live');
        const best = bodyEl.querySelector('#today-price');
        if (best) best.textContent = inr(Math.max(...stored.mandis.map((m) => m.price)));
        note.textContent = tf('Prices as of {date}. Source: Agmarknet via data.gov.in.', { date: stored.asOf });
        if (stored.days.length >= 3) {
          const today = new Date().toISOString().slice(0, 10);
          chart.innerHTML = sparkline(stored.days.map((d) => d.price), stored.days.map((d) => (d.date === today ? 'Today' : ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][new Date(`${d.date}T12:00:00Z`).getUTCDay()])));
          trendNote.textContent = tf('Median price per day across markets, up to {date}. Source: Agmarknet via data.gov.in.', { date: stored.days[stored.days.length - 1].date });
        } else chart.innerHTML = '';
      } catch {
        if (current !== commodity) return;
        none(null);
        list.innerHTML = errorHtml(t('Prices could not be loaded.'));
        list.querySelector('[data-retry]')?.addEventListener('click', () => loadStored(commodity));
      }
    }

    // The 7-day chart: live when the server has a data.gov.in key, otherwise the labelled sample chart stays.
    async function loadTrend(commodity) {
      const chart = bodyEl.querySelector('#trend-chart');
      const note = bodyEl.querySelector('#trend-note');
      if (!chart || !note) return;
      try {
        if (!api.liveMandi) throw new Error('No live feed here');      // asking would only leave an error in the console
        const live = await fetchLiveTrend(commodity.name, stateFromLocation(currentFarmer().location));
        if (current !== commodity) return;
        chart.innerHTML = sparkline(live.prices, live.labels);
        note.textContent = tf('Live prices: median reported each day across {state} mandis, up to {date}. Source: Agmarknet via data.gov.in.', { state: live.state, date: live.through });
      } catch {
        if (current !== commodity) return;
        note.textContent = t('Sample 7-day prices (illustrative)');
      }
    }

    async function loadLive(commodity) {
      const badge = bodyEl.querySelector('#live-badge');
      const note = bodyEl.querySelector('#live-note');
      const list = bodyEl.querySelector('#mandi-list');
      if (!badge || !list) return;
      badge.innerHTML = liveBadgeHtml('loading');
      try {
        if (!api.liveMandi) throw new Error('No live feed here');
        const state = stateFromLocation(currentFarmer().location);
        const liveMandis = await fetchLiveMandiPrices(commodity.name, state);
        if (current !== commodity) return; // user switched crops while this was in flight
        list.innerHTML = [...liveMandis].sort((a, b) => b.price - a.price).map(mandiRowHtml).join('');
        badge.innerHTML = liveBadgeHtml('live');
        const best = bodyEl.querySelector('#today-price');
        if (best) best.textContent = inr(Math.max(...liveMandis.map((m) => m.price)));
        note.textContent = tf('Prices as of {date}. Source: Agmarknet via data.gov.in.', { date: liveMandis[0]?.arrivalDate || t('Today') });
      } catch (e) {
        if (current !== commodity) return;
        badge.innerHTML = liveBadgeHtml('fallback');
        note.textContent = t('Live eNAM feed unavailable right now — showing recent mandi trend.');
      }
    }

    // Farmer-reported prices: show what is cached, then refresh from the server.
    async function loadFarmerReports(commodity) {
      const slot = () => bodyEl.querySelector('#reports-slot');
      const draw = () => {
        if (current !== commodity || !slot()) return;
        slot().innerHTML = farmerReportsHtml(commodity.name, reportsFor(commodity.name), canReport());
        slot().querySelector('[data-report-price]')?.addEventListener('click', () => openReportPriceModal(commodity, draw));
      };
      draw();
      await loadReports(commodity.name);
      draw();
    }

    root.querySelectorAll('.commodity-btn').forEach((b) => b.addEventListener('click', () => {
      const c = D.COMMODITIES.find((x) => x.id === b.dataset.c);
      current = c;
      root.querySelectorAll('.commodity-btn').forEach((x) => x.className = `commodity-btn inline-flex items-center gap-1.5 text-xs font-bold px-3 py-1.5 rounded-full border shadow-soft ${x === b ? 'bg-primary text-primary-foreground border-primary' : 'bg-white/95 backdrop-blur border-border text-muted-foreground'}`);
      bodyEl.innerHTML = body(c);
      bodyEl.querySelector('#mandi-refresh').addEventListener('click', () => reload(current));
      reload(c);
      loadFarmerReports(c);
    }));

    const reload = (c) => { if (productionMode()) loadStored(c); else { loadLive(c); loadTrend(c); } };
    bodyEl.querySelector('#mandi-refresh').addEventListener('click', () => reload(current));
    reload(current);
    loadFarmerReports(current);
  }

  return { html, mount };
}
