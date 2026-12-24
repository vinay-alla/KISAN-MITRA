// @ts-check
// The home page.
import * as D from '../data.js';
import { t, greet, tf, reasonText, names, dateText, sampleText } from '../i18n.js';
import { icon } from '../icons.js';
import { getOptions, offerCancelWindow } from '../logic.js';
import { productionMode } from '../production.js';
import { allLots, allOrders, hasSynced, isRemote } from '../remote.js';
import { store } from '../store.js';
import { closeModal, openModal, toast } from '../ui.js';
import { esc, inr, toNumber } from '../util.js';
import { badgeTone, card, cropBadge, currentFarmer, effectiveStatus, navigateTo, pageWrap, speakOrToast, wireLocateButton } from './shared.js';
import { emptyHtml, syncedEmptyHtml } from './states.js';

/* ---------------- HOME ---------------- */

function renderHomeEmpty(farmer) {
  const html = `<div class="page-photo-bg"></div>` + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6">
      <h1 class="font-display text-2xl font-extrabold text-white drop-shadow-md">${greet(farmer.name)}</h1>
      <div class="inline-flex items-center gap-1.5 text-white/90 text-sm font-semibold mt-0.5 drop-shadow">${icon('pin', 'w-4 h-4')}${esc(names(farmer.location))}</div>
    </div>
    <div class="px-4 md:px-6 mt-6">
${isRemote() && !hasSynced() ? syncedEmptyHtml('') : card(`
        <div class="text-center py-6" data-state="empty">
          <div class="mx-auto w-14 h-14 rounded-full bg-primary-light flex items-center justify-center text-primary mb-3">${icon('package', 'w-6 h-6')}</div>
          <div class="font-extrabold text-lg">${t('List your first lot')}</div>
          <p class="text-sm text-muted-foreground mt-1">${t('Add what you have harvested to see buyers, prices and your best net return.')}</p>
          <a href="#/lots" class="mt-4 inline-flex items-center justify-center gap-1.5 bg-primary text-primary-foreground font-bold px-5 py-2.5 rounded-xl hover:opacity-90 transition">${icon('plus', 'w-4 h-4')}${t('Create New Lot')}</a>
        </div>`)}
    </div>
    <div class="px-4 md:px-6 mt-6 flex items-center justify-between">
      <h2 class="font-display text-lg font-extrabold text-white drop-shadow-md">${t('🔔 Market Alerts')}</h2>
      <a href="#/market" class="text-xs font-bold text-white bg-primary/70 backdrop-blur px-2.5 py-1 rounded-full">${t('View Market')}</a>
    </div>
    <div class="px-4 md:px-6 mt-2 space-y-3">
      ${D.ALERTS.slice(0, 3).map((a) => card(`<div class="flex-1 min-w-0"><div class="flex items-center gap-2 flex-wrap"><span class="font-bold text-sm">${esc(t(a.title))}</span><span class="text-[10px] font-bold px-2 py-0.5 rounded-full border ${badgeTone(a.level)}">${esc(t(a.level))}</span></div><p class="text-sm text-muted-foreground mt-1">${esc(t(a.desc))}</p></div>`)).join('') || emptyHtml(t('No market alerts right now.'), { iconName: 'bell', always: true })}
    </div>
  `);
  return { html };
}

export function renderHome() {
  const farmer = currentFarmer();
  const lots = allLots();
  const lot = lots.find((l) => l.id === D.LOTS[0]?.id) || lots[0] || null;
  if (!lot) return renderHomeEmpty(farmer);
  const options = getOptions(lot);
  const best = options.find((o) => o.best) || options[0];
  const status = effectiveStatus(lot);
  const alreadyAccepted = !!store.getAcceptedOption(lot.id);
  const acceptedAt = store.getOfferAcceptedAt(lot.id);
  const cancelWin = offerCancelWindow(acceptedAt);
  const canCancelOffer = alreadyAccepted && cancelWin.canCancel;
  const hoursLeft = cancelWin.hours;
  const minsLeft = cancelWin.mins;

  // The best way to sell this lot. There is none without a price to compare: a real server with no recent prices, or a crop it has none for.
  const recommendationHtml = () => `
    <div class="px-4 md:px-6 mt-5">
      <div class="card-feature p-4">
        <div class="relative">
          <span class="ribbon absolute -top-1 -right-1">☀️ ${t('Best Option')}</span>
          <div class="text-xs font-bold text-primary-dark mb-1 font-display tracking-wide">${t("TODAY'S RECOMMENDATION")}</div>
          <div class="flex items-end justify-between gap-3 flex-wrap pr-20">
            <div>
              <div class="text-xl font-extrabold text-primary font-display">${t(alreadyAccepted ? 'OFFER ACCEPTED' : 'SELL NOW')}</div>
              <div class="text-sm font-semibold mt-0.5">${esc(sampleText(best.label))}</div>
              <div class="text-xs text-muted-foreground mt-0.5">${esc(sampleText(best.pickup))}</div>
            </div>
            <div class="text-right">
              <div class="text-[11px] text-muted-foreground font-semibold">${t('Expected Net Return')}</div>
              <div class="text-2xl font-extrabold text-gradient-primary font-display">${inr(best.net)}<span class="text-sm font-bold text-muted-foreground">/${t('qtl')}</span></div>
              <div class="text-[10px] text-muted-foreground">${t('(After all costs)')}</div>
            </div>
          </div>
          <div class="border-t border-primary/20 mt-4 pt-3">
            <div class="text-xs font-bold mb-2">${t('Why this option?')}</div>
            <ul class="space-y-1.5 text-sm">
              ${best.reasons.map((r) => `<li class="flex gap-2">${icon('check', 'w-4 h-4 text-primary shrink-0 mt-0.5')}<span>${esc(reasonText(r))}</span></li>`).join('')}
            </ul>
          </div>
          <a href="#/lots/${lot.id}" class="mt-4 w-full inline-flex items-center justify-center gap-1.5 bg-primary text-primary-foreground font-bold py-2.5 rounded-xl hover:opacity-90 transition shadow-soft">${t('Compare Other Options')} ${icon('chevronRight', 'w-4 h-4')}</a>
          ${canCancelOffer ? `
          <button id="cancel-offer-btn" class="mt-2 w-full inline-flex items-center justify-center gap-1.5 border border-destructive/40 text-destructive font-bold py-2.5 rounded-xl hover:bg-destructive/10 transition">${icon('x', 'w-4 h-4')}${t('Cancel Offer')} <span class="font-normal text-xs">(${hoursLeft}h ${minsLeft}m ${t('left to cancel')})</span></button>` : ''}
        </div>
      </div>
    </div>`;

  const html = `<div class="page-photo-bg"></div>` + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6 flex items-start justify-between">
      <div>
        <h1 class="font-display text-2xl font-extrabold text-white drop-shadow-md">${greet(farmer.name)}</h1>
        <button id="locate-home-btn" class="inline-flex items-center gap-1.5 text-white/90 text-sm font-semibold mt-0.5 drop-shadow">${icon('pin', 'w-4 h-4')}<span id="locate-home-label">${esc(names(farmer.location))}</span> <span class="text-[10px] underline underline-offset-2 opacity-90">${t('(update)')}</span></button>
      </div>
      <div class="text-right bg-white/85 backdrop-blur rounded-xl px-2.5 py-1.5 shadow-soft shrink-0">
        <div class="text-xl font-extrabold text-primary">${farmer.weather == null ? '—' : `${farmer.weather}°C`}</div>
        <div class="text-[10px] text-muted-foreground font-semibold">${t('Live')}</div>
      </div>
    </div>

    <div class="relative z-10 px-4 md:px-6 mt-5">
      <button id="voice-search-btn" class="w-full flex items-center gap-3 bg-card border border-border rounded-2xl px-4 py-3.5 shadow-soft hover:border-primary transition text-left">
        <span class="w-9 h-9 rounded-full bg-primary text-primary-foreground flex items-center justify-center mic-btn shrink-0">${icon('mic', 'w-4 h-4')}</span>
        <span class="text-muted-foreground text-sm font-medium">${t('Tap &amp; Speak — or type your query')}</span>
      </button>
    </div>

    <div class="relative z-10 px-4 md:px-6 mt-6 flex items-center justify-between">
      <h2 class="font-display text-lg font-extrabold text-white drop-shadow-md">${t('🌱 Your Produce')}</h2>
      <button id="edit-lot" class="text-xs font-bold text-white/90 drop-shadow">${t('Edit')}</button>
    </div>
    <div class="px-4 md:px-6 mt-2">
      ${card(`
        <div class="flex items-center gap-3">
          ${cropBadge(lot.crop, 'w-14 h-14', 'w-7 h-7')}
          <div class="min-w-0">
            <div class="font-extrabold text-lg">${esc(t(lot.crop))}</div>
            <div class="text-sm text-muted-foreground">${lot.quantity} ${esc(t(lot.unit))} · ${esc(t(lot.grade))}</div>
            <div class="text-xs text-muted-foreground mt-0.5">${esc(tf('Harvest: {date}', { date: dateText(lot.harvestDate) }))} · ${esc(names(lot.location))}</div>
          </div>
        </div>
      `)}
    </div>

    ${best ? recommendationHtml() : `<div class="px-4 md:px-6 mt-5">
      ${emptyHtml(t('No recommendation yet'), { iconName: 'trending', always: true, detail: t('There is no recent price for this crop here. Bids from buyers appear on the lot’s own page.') })}
      <a href="#/lots/${lot.id}" class="mt-3 w-full inline-flex items-center justify-center gap-1.5 bg-primary text-primary-foreground font-bold py-2.5 rounded-xl">${t('Open this lot')}</a>
    </div>`}

    <div class="px-4 md:px-6 mt-6 grid grid-cols-3 gap-3">
      ${[['package', allLots().length, 'Active Lots'], ['clipboard', allOrders().length, 'Orders'], productionMode() ? ['checkCircle', allOrders().filter((o) => o.stage >= 3).length, 'Completed Sales'] : ['trending', '+9%', 'Avg. Gain (FPO)']].map(([ic, v, l]) => card(`
        <div class="text-center">
          <div class="flex justify-center text-primary mb-1">${icon(ic, 'w-4 h-4')}</div>
          <div class="text-lg font-extrabold">${v}</div>
          <div class="text-[10px] text-muted-foreground font-semibold">${t(l)}</div>
        </div>`)).join('')}
    </div>

    <div class="px-4 md:px-6 mt-6 flex items-center justify-between">
      <h2 class="font-display text-lg font-extrabold text-white drop-shadow-md">${t('🔔 Market Alerts')}</h2>
      <a href="#/market" class="text-xs font-bold text-white bg-primary/70 backdrop-blur px-2.5 py-1 rounded-full">${t('View Market')}</a>
    </div>
    <div class="px-4 md:px-6 mt-2 space-y-3">
      ${D.ALERTS.slice(0, 3).map((a) => card(`
        <div class="flex items-start gap-3">
          ${icon('alert', `w-5 h-5 mt-0.5 ${a.level === 'HIGH' ? 'text-destructive' : a.level === 'MEDIUM' ? 'text-accent' : 'text-muted-foreground'}`)}
          <div class="flex-1 min-w-0">
            <div class="flex items-center gap-2 flex-wrap"><span class="font-bold text-sm">${esc(t(a.title))}</span><span class="text-[10px] font-bold px-2 py-0.5 rounded-full border ${badgeTone(a.level)}">${esc(t(a.level))}</span></div>
            <p class="text-sm text-muted-foreground mt-1">${esc(t(a.desc))}</p>
            <p class="text-xs text-muted-foreground mt-1">${esc(t(a.time))}</p>
          </div>
        </div>`)).join('') || emptyHtml(t('No market alerts right now.'), { iconName: 'bell', always: true })}
    </div>
  `);

  function mount(root) {
    wireLocateButton(root.querySelector('#locate-home-btn'), ({ location, weather }) => {
      store.updateUser({ location, ...(weather != null ? { weather } : {}) });
      navigateTo('#/', true);
    });

    const cancelBtn = root.querySelector('#cancel-offer-btn');
    if (cancelBtn) cancelBtn.addEventListener('click', () => {
      openModal(`
        <div class="p-5">
          <h3 class="font-extrabold text-lg mb-1">${t('Cancel Offer')}</h3>
          <p class="text-sm text-muted-foreground mb-4">${tf('Cancel your accepted offer for {crop}? This is only possible within 24 hours of accepting, before the buyer arranges pickup. The lot will go back to "Recommendation Ready".', { crop: esc(t(lot.crop)) })}</p>
          <div class="flex gap-2">
            <button data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Keep Offer')}</button>
            <button id="confirm-cancel-offer" class="flex-1 bg-destructive text-destructive-foreground rounded-xl py-2.5 font-semibold">${t('Cancel Offer')}</button>
          </div>
        </div>`, {
        onMount: (m) => m.querySelector('#confirm-cancel-offer').addEventListener('click', () => {
          store.cancelOffer(lot.id, 'Recommendation Ready');
          closeModal();
          toast('Offer cancelled — lot is back on the market.', { tone: 'success', icon: 'x' });
          navigateTo('#/', true);
        }),
      });
    });

    const input = { value: '' };
    root.querySelector('#voice-search-btn').addEventListener('click', () => {
      openModal(`
        <div class="p-5">
          <h3 class="font-extrabold text-lg mb-3">${t('Tap &amp; Speak')}</h3>
          <div class="flex items-center gap-2">
            <input id="vq-input" placeholder="${esc(t('Ask e.g. \'When should I sell tomato?\''))}" class="flex-1 border border-border rounded-xl px-3 py-2.5 bg-background" />
            <button id="vq-mic" aria-label="${t('Speak your question')}" class="w-11 h-11 shrink-0 rounded-full bg-primary text-primary-foreground flex items-center justify-center">${icon('mic', 'w-5 h-5')}</button>
          </div>
          <button id="vq-go" class="w-full mt-4 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Ask KisanMitra AI')}</button>
        </div>`, {
        onMount: (m) => {
          const inp = m.querySelector('#vq-input');
          m.querySelector('#vq-mic').addEventListener('click', () => speakOrToast(inp));
          m.querySelector('#vq-go').addEventListener('click', () => {
            const q = inp.value.trim();
            closeModal();
            sessionStorage.setItem('km:pending-query', q);
            navigateTo('#/assistant', true);
          });
        },
      });
    });

    root.querySelector('#edit-lot').addEventListener('click', () => {
      openModal(`
        <div class="p-5">
          <h3 class="font-extrabold text-lg mb-3">${t('Edit Produce Lot')}</h3>
          <label class="text-xs font-bold text-muted-foreground">${esc(tf('Quantity ({unit})', { unit: t(lot.unit) }))}</label>
          <input id="el-qty" type="number" min="1" value="${esc(lot.quantity)}" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3" />
          <label class="text-xs font-bold text-muted-foreground">${t('Grade')}</label>
          <select id="el-grade" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-4">
            <option value="Premium Quality" ${lot.grade === 'Premium Quality' ? 'selected' : ''}>${t('Premium Quality')}</option>
            <option value="Grade A" ${lot.grade === 'Grade A' ? 'selected' : ''}>${t('Grade A')}</option>
            <option value="Grade B" ${lot.grade === 'Grade B' ? 'selected' : ''}>${t('Grade B')}</option>
          </select>
          <p class="text-xs text-destructive font-semibold min-h-[1rem] mb-2" data-form-error role="alert"></p>
          <div class="flex gap-2">
            <button data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
            <button id="save-lot" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Save')}</button>
          </div>
        </div>`, {
        onMount: (m) => m.querySelector('#save-lot').addEventListener('click', () => {
          const qty = toNumber(m.querySelector('#el-qty').value, 0);
          const grade = m.querySelector('#el-grade').value;
          if (!(qty > 0) || qty > 100000) { m.querySelector('[data-form-error]').textContent = t('Enter a quantity between 1 and 100,000 quintals.'); m.querySelector('#el-qty').focus(); return; }
          // Demo lots live in data.js; saving copies the lot into the farmer's own list (which wins in findLot).
          const edited = { ...lot, quantity: qty, grade };
          store.updateLot(edited);
          closeModal();
          toast('Lot updated', { tone: 'success', icon: 'checkCircle' });
          navigateTo('#/', true);
        }),
      });
    });
  }

  return { html, mount };
}
