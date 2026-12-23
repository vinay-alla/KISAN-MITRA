// @ts-check
// The buyer browse page.
import * as D from '../data.js';
import { t, tf, names, dateText, sampleText } from '../i18n.js';
import { icon } from '../icons.js';
import { isRemote, marketLots } from '../remote.js';
import { store } from '../store.js';
import { closeModal, openModal, toast } from '../ui.js';
import { esc, inr, newId, toNumber } from '../util.js';
import { chatButtonHtml, wireChatButtons } from './chats.js';
import { openContractOffer } from './contracts.js';
import { cropBadge, currentBuyer, navigateTo, pageWrap, reputationChipHtml, sectionHead } from './shared.js';
import { emptyHtml, syncedEmptyHtml } from './states.js';

/* ---------------- BUYER: BROWSE LOTS ---------------- */

export function renderBrowseLots() {
  const crops = ['All', ...new Set(marketLots().map((l) => l.crop))];
  const filterFarmer = sessionStorage.getItem('km:browse-farmer');
  sessionStorage.removeItem('km:browse-farmer');

  const html = pageWrap(`
    ${sectionHead('Browse Lots', 'Produce lots available from verified farmers &amp; FPOs')}
    <div class="px-4 md:px-6 flex gap-2 flex-wrap mb-4">
      ${crops.map((c, i) => `<button data-crop="${c}" class="crop-btn text-xs font-bold px-3 py-1.5 rounded-full border ${i === 0 ? 'bg-primary text-primary-foreground border-primary' : 'border-border text-muted-foreground'}">${t(c)}</button>`).join('')}
    </div>
    ${filterFarmer ? `<div class="px-4 md:px-6 mb-3"><span class="text-xs font-bold px-3 py-1.5 rounded-full bg-primary-light text-primary">Filtered by: ${filterFarmer} <button id="clear-farmer-filter" class="ml-1 font-bold">&times;</button></span></div>` : ''}
    <div class="px-4 md:px-6 space-y-3" id="lots-browse-list"></div>
  `);

  function lotHtml(l) {
    return `
      <div class="card p-4">
        <div class="flex items-start justify-between gap-2">
          <div class="flex items-center gap-3">
            ${cropBadge(l.crop)}
            <div>
              <div class="flex items-center gap-2 flex-wrap">
                <span class="font-bold">${esc(t(l.crop))}</span>
                ${l.verified ? `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary/10 text-primary">${icon('badgeCheck', 'w-3 h-3')}${t('Verified')}</span>` : `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-destructive/10 text-destructive">${t('Unverified')}</span>`}
              </div>
              <div class="text-xs text-muted-foreground">${esc(names(l.farmer))}${l.fpo ? ` · ${esc(names(l.fpo))}` : ''}</div>
              ${l.farmerLotId && 'farmerReputation' in l ? `<div class="mt-1">${reputationChipHtml(l.farmerReputation)}</div>` : ''}
            </div>
          </div>
          <div class="text-right shrink-0">
            <div class="font-extrabold text-primary">${inr(l.askingPrice)}</div>
            <div class="text-[10px] text-muted-foreground">${t('per quintal')}</div>
          </div>
        </div>
        <div class="grid grid-cols-3 gap-2 mt-3 text-center text-xs">
          <div class="bg-muted rounded-lg p-2"><div class="text-[9px] text-muted-foreground">${t('Quantity')}</div><div class="font-bold">${l.quantity} ${esc(t(l.unit))}</div></div>
          <div class="bg-muted rounded-lg p-2"><div class="text-[9px] text-muted-foreground">${t('Grade')}</div><div class="font-bold">${esc(t(l.grade))}</div></div>
          <div class="bg-muted rounded-lg p-2"><div class="text-[9px] text-muted-foreground">${t('Distance')}</div><div class="font-bold">${esc(sampleText(l.distance))}</div></div>
        </div>
        <div class="text-xs text-muted-foreground mt-2">${esc(names(l.location))} · ${esc(tf('Harvest {date}', { date: dateText(l.harvestDate) }))}</div>
        ${l.farmerLotId ? `<div class="text-[10px] font-semibold text-sky mt-1.5">${icon('trending', 'w-3 h-3 inline mr-0.5')}${t('Open for bidding — other buyers may be competing')}</div>` : ''}
        <button data-offer="${l.id}" class="w-full mt-3 bg-primary text-primary-foreground text-sm font-bold py-2.5 rounded-xl hover:opacity-90 transition">${l.farmerLotId ? t('Place Bid') : t('Make Offer')}</button>
        ${l.farmerLotId && isRemote() ? `<button data-contract="${esc(l.id)}" class="w-full mt-2 border border-primary text-primary text-sm font-bold py-2 rounded-lg hover:bg-primary-light transition">${t('Offer forward contract')}</button>` : ''}
        ${l.farmerLotId ? chatButtonHtml({ lotId: l.farmerLotId }) : ''}
      </div>`;
  }

  function mount(root) {
    let crop = 'All';
    let farmerFilter = filterFarmer;
    const list = root.querySelector('#lots-browse-list');
    function render() {
      const items = marketLots().filter((l) => (crop === 'All' || l.crop === crop) && (!farmerFilter || l.farmer === farmerFilter || l.fpo === farmerFilter));
      list.innerHTML = items.map(lotHtml).join('') || (marketLots().length ? emptyHtml(t('No lots match your filters.')) : syncedEmptyHtml(t('No lots are listed right now.'), { detail: t('New lots from farmers appear here.') }));
      wireChatButtons(list);
      list.querySelectorAll('[data-contract]').forEach((btn) => btn.addEventListener('click', () => openContractOffer(marketLots().find((x) => x.id === btn.dataset.contract))));
      list.querySelectorAll('[data-offer]').forEach((btn) => btn.addEventListener('click', () => {
        const lot = marketLots().find((x) => x.id === btn.dataset.offer);
        const bidding = !!lot.farmerLotId;
        openModal(`
          <div class="p-5">
            <h3 class="font-extrabold text-lg mb-1">${bidding ? 'Place a Bid' : 'Make an Offer'}</h3>
            <p class="text-sm text-muted-foreground mb-4">${esc(t(lot.crop))} · ${lot.quantity} ${esc(t(lot.unit))} ${esc(tf('from {name}', { name: lot.farmer }))}${bidding ? ` — ${t('visible to the farmer alongside other buyers’ bids')}` : ''}</p>
            <label class="text-xs font-bold text-muted-foreground">${bidding ? 'Your Bid Price (per quintal)' : 'Your Offer Price (per quintal)'}</label>
            <input id="offer-price" type="number" min="1" value="${esc(lot.askingPrice)}" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3" />
            <label class="text-xs font-bold text-muted-foreground">${esc(tf('Quantity Required ({unit})', { unit: t(lot.unit) }))}</label>
            <input id="offer-qty" type="number" min="1" value="${esc(lot.quantity)}" max="${esc(lot.quantity)}" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-2" />
            <p class="text-xs text-destructive font-semibold min-h-[1rem] mb-2" data-form-error role="alert"></p>
            <div class="flex gap-2">
              <button data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
              <button id="send-offer" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${bidding ? 'Submit Bid' : 'Send Offer'}</button>
            </div>
          </div>`, {
          onMount: (m) => m.querySelector('#send-offer').addEventListener('click', () => {
            const price = toNumber(m.querySelector('#offer-price').value, 0);
            const qty = toNumber(m.querySelector('#offer-qty').value, 0);
            const errEl = m.querySelector('[data-form-error]');
            if (!(price > 0)) { errEl.textContent = 'Enter a price above zero.'; m.querySelector('#offer-price').focus(); return; }
            if (!(qty > 0) || qty > lot.quantity) { errEl.textContent = tf('Enter a quantity between 1 and {max} {unit}.', { max: lot.quantity, unit: t(lot.unit) }); m.querySelector('#offer-qty').focus(); return; }
            store.addOffer({
              id: newId('OFR'),
              lotId: lot.id, farmerLotId: lot.farmerLotId || null, crop: lot.crop, farmer: lot.farmer, quantity: qty, unit: lot.unit,
              price, amount: price * qty, status: 'Pending', date: new Date().toDateString().slice(4),
              buyer: currentBuyer().company, buyerId: D.BUYERS.find((b) => b.name === currentBuyer().company)?.id || null,
            });
            closeModal();
            toast(bidding ? tf("Bid submitted on {name}'s lot", { name: lot.farmer }) : tf('Offer sent to {name}', { name: lot.farmer }), { tone: 'success', icon: 'checkCircle' });
            navigateTo('#/offers', true);
          }),
        });
      }));
    }
    root.querySelectorAll('.crop-btn').forEach((b) => b.addEventListener('click', () => {
      crop = b.dataset.crop;
      root.querySelectorAll('.crop-btn').forEach((x) => x.className = `crop-btn text-xs font-bold px-3 py-1.5 rounded-full border ${x === b ? 'bg-primary text-primary-foreground border-primary' : 'border-border text-muted-foreground'}`);
      render();
    }));
    const clearBtn = root.querySelector('#clear-farmer-filter');
    if (clearBtn) clearBtn.addEventListener('click', () => { farmerFilter = null; navigateTo('#/browse', true); });
    render();
  }

  return { html, mount };
}
