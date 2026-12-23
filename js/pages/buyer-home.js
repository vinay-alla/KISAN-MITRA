// @ts-check
// The buyer home page.
import * as D from '../data.js';
import { greet, t, names, sampleText } from '../i18n.js';
import { icon } from '../icons.js';
import { marketLots } from '../remote.js';
import { store } from '../store.js';
import { esc, inr } from '../util.js';
import { card, cropBadge, currentBuyer, navigateTo, pageWrap, wireLocateButton } from './shared.js';
import { emptyHtml, syncedEmptyHtml } from './states.js';

/* ---------------- BUYER: HOME ---------------- */

export function renderBuyerHome() {
  const buyer = currentBuyer();
  const myOffers = store.get().offers;
  const topLots = marketLots().slice(0, 3);
  const html = `<div class="page-photo-bg"></div>` + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6 flex items-start justify-between">
      <div>
        <h1 class="font-display text-2xl font-extrabold text-white drop-shadow-md">${greet(buyer.name)}</h1>
        <button id="locate-home-btn" class="inline-flex items-center gap-1.5 text-white/90 text-sm font-semibold mt-0.5 drop-shadow">${icon('pin', 'w-4 h-4')}<span id="locate-home-label">${esc(names(buyer.location))}</span> <span class="text-[10px] underline underline-offset-2 opacity-90">${t('(update)')}</span></button>
        <div class="text-xs text-white/80 font-semibold mt-0.5 drop-shadow">${esc(names(buyer.company))}</div>
      </div>
      <div class="text-right bg-white/85 backdrop-blur rounded-xl px-2.5 py-1.5 shadow-soft shrink-0">
        <div class="text-xl font-extrabold text-primary">${buyer.weather == null ? '—' : `${buyer.weather}°C`}</div>
        <div class="text-[10px] text-muted-foreground font-semibold">${t('Live')}</div>
      </div>
    </div>

    <div class="relative z-10 px-4 md:px-6 mt-5">
      <a href="#/browse" class="w-full flex items-center gap-3 bg-card border border-border rounded-2xl px-4 py-3.5 shadow-soft hover:border-primary transition">
        <span class="w-9 h-9 rounded-full bg-primary text-primary-foreground flex items-center justify-center shrink-0">${icon('package', 'w-4 h-4')}</span>
        <span class="text-muted-foreground text-sm font-medium flex-1">${t('Browse Lots')}</span>
        ${icon('chevronRight', 'w-4 h-4 text-muted-foreground')}
      </a>
    </div>

    <div class="px-4 md:px-6 mt-6 grid grid-cols-3 gap-3">
      ${[['package', marketLots().length, 'Lots Available'], ['clipboard', myOffers.length, 'Offers Sent'], ['star', buyer.reliability || '—', 'Your Rating']].map(([ic, v, l]) => card(`
        <div class="text-center">
          <div class="flex justify-center text-primary mb-1">${icon(ic, 'w-4 h-4')}</div>
          <div class="text-lg font-extrabold">${v}</div>
          <div class="text-[10px] text-muted-foreground font-semibold">${t(l)}</div>
        </div>`)).join('')}
    </div>

    <div class="px-4 md:px-6 mt-6 flex items-center justify-between">
      <h2 class="font-display text-lg font-extrabold text-white drop-shadow-md">${t('Recommended Lots')}</h2>
      <a href="#/browse" class="text-xs font-bold text-white bg-primary/70 backdrop-blur px-2.5 py-1 rounded-full">${t('Browse All')}</a>
    </div>
    <div class="px-4 md:px-6 mt-2 space-y-3">
      ${topLots.map((l) => `
        <div class="card p-4 flex items-center gap-3">
          ${cropBadge(l.crop)}
          <div class="flex-1 min-w-0">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="font-bold">${esc(t(l.crop))}</span>
              ${l.verified ? `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary/10 text-primary">${icon('badgeCheck', 'w-3 h-3')}${t('Verified')}</span>` : ''}
            </div>
            <div class="text-xs text-muted-foreground">${esc(names(l.farmer))}${l.fpo ? ` · ${esc(names(l.fpo))}` : ''}</div>
            <div class="text-xs text-muted-foreground">${l.quantity} ${esc(t(l.unit))} · ${esc(t(l.grade))} · ${esc(sampleText(l.distance))}</div>
          </div>
          <div class="text-right shrink-0">
            <div class="font-extrabold text-primary">${inr(l.askingPrice)}</div>
            <div class="text-[10px] text-muted-foreground">/${t('qtl')}</div>
          </div>
        </div>`).join('') || syncedEmptyHtml(t('No lots are listed right now.'), { detail: t('New lots from farmers appear here.') })}
    </div>

    <div class="px-4 md:px-6 mt-6">
      <h2 class="font-display text-lg font-extrabold text-white drop-shadow-md mb-2">${t('🔔 Market Alerts')}</h2>
      <div class="space-y-3">
        ${D.ALERTS.slice(0, 2).map((a) => card(`
          <div class="flex items-start gap-3">
            ${icon('alert', `w-5 h-5 mt-0.5 ${a.level === 'HIGH' ? 'text-destructive' : a.level === 'MEDIUM' ? 'text-accent' : 'text-muted-foreground'}`)}
            <div class="flex-1 min-w-0">
              <div class="font-bold text-sm">${esc(t(a.title))}</div>
              <p class="text-sm text-muted-foreground mt-1">${esc(t(a.desc))}</p>
            </div>
          </div>`)).join('') || emptyHtml(t('No market alerts right now.'), { iconName: 'bell', always: true })}
      </div>
    </div>
  `);

  function mount(root) {
    wireLocateButton(root.querySelector('#locate-home-btn'), ({ location, weather }) => {
      store.updateUser({ location, ...(weather != null ? { weather } : {}) });
      navigateTo('#/', true);
    });
  }

  return { html, mount };
}
