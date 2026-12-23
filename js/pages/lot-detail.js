// @ts-check
// The lot detail page.
import { loadReports, reportsFor } from '../reports.js';
import { isRemote } from '../remote.js';
import * as D from '../data.js';
import { t, tf, reasonText, names, dateText, sampleText } from '../i18n.js';
import { icon } from '../icons.js';
import { getOptions } from '../logic.js';
import { store } from '../store.js';
import { closeModal, openModal, toast } from '../ui.js';
import { esc, inr, newId } from '../util.js';
import { chatButtonHtml, wireChatButtons } from './chats.js';
import { effectiveStatus, findLot, mspLineHtml, navigateTo, openBuyerVerification, pageWrap, priceCheckHtml, reputationChipHtml, sellHoldCardHtml, stars, statusTone } from './shared.js';

/* ---------------- LOT DETAIL / COMPARE OPTIONS ---------------- */

export function renderLotDetail(id) {
  const lot = findLot(id);
  if (!lot) return { html: pageWrap(`<div class="px-4 md:px-6 py-10 text-center text-muted-foreground">${t('Lot not found.')} <a href="#/lots" class="text-primary font-bold">${t('Back to My Lots')}</a></div>`) };

  const status = effectiveStatus(lot);
  const options = getOptions(lot);
  const acceptedId = store.getAcceptedOption(lot.id);
  const commodity = D.COMMODITIES.find((c) => c.name.toLowerCase() === lot.crop.toLowerCase());
  const showSellHold = commodity && !['Sold', 'Payment Received'].includes(status);

  // Reverse bidding: mock "seed" bids give the auction a realistic multi-buyer feel from the
  // first view, and live bids are real offers a buyer placed against this exact lot (matched
  // via farmerLotId) — both share the same accept/rank flow so it reads as one live auction.
  const liveBids = store.get().offers.filter((o) => o.farmerLotId === lot.id && o.status !== 'Declined');
  const bids = [
    ...((isRemote() ? [] : D.SEED_BIDS[lot.id]) || []).map((s) => ({ ...s, quantity: lot.quantity, unit: lot.unit, live: false })),
    ...liveBids.map((o) => ({ id: o.id, buyerId: o.buyerId, buyer: o.buyer || o.farmer, price: o.price, quantity: o.quantity, unit: o.unit, time: dateText(o.date), live: true, rep: o.buyerReputation, repKnown: isRemote() })),
  ].sort((a, b) => b.price - a.price);

  function bidCard(bid, idx) {
    const accepted = acceptedId === bid.id;
    const buyer = bid.buyerId ? D.BUYERS.find((b) => b.id === bid.buyerId) : null;
    return `
      <div class="card p-4 ${idx === 0 ? 'border-primary/50' : ''} ${accepted ? 'ring-2 ring-primary' : ''}">
        <div class="flex items-start justify-between gap-2">
          <div>
            <div class="flex items-center gap-2 flex-wrap">
              <span class="font-bold">${esc(names(bid.buyer))}</span>
              ${idx === 0 ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary text-primary-foreground">${t('Best Bid')}</span>` : ''}
              ${bid.live ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-sky/15 text-sky">${t('Live')}</span>` : ''}
              ${bid.repKnown ? reputationChipHtml(bid.rep) : ''}
            </div>
            <div class="text-xs text-muted-foreground mt-1">${bid.quantity} ${esc(t(bid.unit))} · ${esc(t(bid.time))}</div>
          </div>
          <div class="text-right shrink-0">
            <div class="text-[10px] text-muted-foreground font-semibold">${t('Bid Price')}</div>
            <div class="text-xl font-extrabold text-primary">${inr(bid.price)}<span class="text-xs font-semibold text-muted-foreground">/${t('qtl')}</span></div>
          </div>
        </div>
        <div class="mt-2">${mspLineHtml(lot.crop, bid.price)}</div>
        ${buyer ? `<button data-verify-offer="${buyer.id}" class="mt-3 inline-flex items-center gap-1 text-xs font-bold text-primary">${icon('shield', 'w-3.5 h-3.5')}${t('View buyer verification')}</button>` : ''}
        ${accepted
          ? `<div class="mt-3 w-full text-center bg-primary/10 text-primary font-bold py-2.5 rounded-xl flex items-center justify-center gap-1.5">${icon('checkCircle', 'w-4 h-4')}${t('Offer Accepted')}</div>`
          : acceptedId
          ? ''
          : `<button data-accept-bid="${bid.id}" class="mt-3 w-full bg-primary text-primary-foreground font-bold py-2.5 rounded-xl hover:opacity-90 transition">${t('Accept This Bid')}</button>`}
        ${bid.live ? chatButtonHtml({ offerId: bid.id }) : ''}
      </div>`;
  }

  function optionCard(o) {
    const accepted = acceptedId === o.id;
    const buyer = o.buyerId ? D.BUYERS.find((b) => b.id === o.buyerId) : null;
    const isProcessor = buyer && buyer.type === 'Processor';
    return `
      <div class="card p-4 ${o.best ? 'border-primary/50' : ''} ${accepted ? 'ring-2 ring-primary' : ''}">
        <div class="flex items-start justify-between gap-2">
          <div>
            <div class="flex items-center gap-2 flex-wrap">
              <span class="font-bold">${esc(sampleText(o.label))}</span>
              ${o.best ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary text-primary-foreground">${t('BEST')}</span>` : ''}
              ${o.verified ? `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary/10 text-primary">${icon('badgeCheck', 'w-3 h-3')}${t('Verified')}</span>` : `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-destructive/10 text-destructive">${t('Unverified')}</span>`}
            </div>
            <div class="text-xs text-muted-foreground mt-1">${esc(sampleText(o.buyer))} · ${esc(sampleText(o.distance))} · ${esc(sampleText(o.pickup))}</div>
            <div class="mt-1">${stars(o.reliability)}</div>
          </div>
          <div class="text-right shrink-0">
            <div class="text-[10px] text-muted-foreground font-semibold">${t('Net Return')}</div>
            <div class="text-xl font-extrabold text-primary">${inr(o.net)}</div>
          </div>
        </div>
        <div class="grid grid-cols-4 gap-1.5 mt-3 text-center text-xs">
          <div class="bg-muted rounded-lg p-1.5"><div class="text-[9px] text-muted-foreground">${t('Base')}</div><div class="font-bold">${inr(o.basePrice)}</div></div>
          <div class="bg-muted rounded-lg p-1.5"><div class="text-[9px] text-muted-foreground">${t('Transport')}</div><div class="font-bold text-destructive">-${inr(o.transport)}</div></div>
          <div class="bg-muted rounded-lg p-1.5"><div class="text-[9px] text-muted-foreground">${t('Commission')}</div><div class="font-bold text-destructive">-${inr(o.commission)}</div></div>
          <div class="bg-primary-light rounded-lg p-1.5"><div class="text-[9px] text-primary">${t('Net/qtl')}</div><div class="font-bold text-primary">${inr(o.net)}</div></div>
        </div>
        <ul class="mt-3 space-y-1 text-xs text-muted-foreground">
          ${o.reasons.map((r) => `<li class="flex gap-1.5">${icon('check', 'w-3.5 h-3.5 text-primary shrink-0 mt-0.5')}${esc(reasonText(r))}</li>`).join('')}
        </ul>
        ${isProcessor ? `
        <div class="mt-3 rounded-xl border border-sky/30 bg-sky-light/60 p-3">
          <div class="flex items-center gap-1.5 text-xs font-bold text-sky">${icon('shield', 'w-3.5 h-3.5 shrink-0')}${t('Processor offer — don\'t judge on price alone')}</div>
          <p class="text-[11px] text-muted-foreground mt-1">${t('This offer\'s GSTIN, PAN, FSSAI licence, bank account &amp; processing capacity were checked before it was shown to you.')}</p>
          <button data-verify-offer="${buyer.id}" class="mt-2 inline-flex items-center gap-1 text-xs font-bold text-primary">${icon('chevronRight', 'w-3.5 h-3.5')}${t('View full offer verification')}</button>
        </div>` : buyer ? `
        <button data-verify-offer="${buyer.id}" class="mt-3 inline-flex items-center gap-1 text-xs font-bold text-primary">${icon('shield', 'w-3.5 h-3.5')}${t('View buyer verification')}</button>` : ''}
        ${accepted
          ? `<div class="mt-3 w-full text-center bg-primary/10 text-primary font-bold py-2.5 rounded-xl flex items-center justify-center gap-1.5">${icon('checkCircle', 'w-4 h-4')}${t('Offer Accepted')}</div>`
          : acceptedId
          ? ''
          : `<button data-accept="${o.id}" class="mt-3 w-full bg-primary text-primary-foreground font-bold py-2.5 rounded-xl hover:opacity-90 transition">${t('Accept Offer')}</button>`}
      </div>`;
  }

  const heroImage = D.LOT_HERO_IMAGES[lot.crop];
  const hasHero = !!heroImage;
  const html = (hasHero ? `<div class="page-photo-bg" style="background-image:url('${heroImage}')"></div>` : '') + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6 pb-2 flex items-center gap-2">
      <a href="#/lots" class="w-8 h-8 rounded-full ${hasHero ? 'bg-white/90 backdrop-blur' : 'border border-border'} flex items-center justify-center shrink-0">${icon('arrowLeft', 'w-4 h-4')}</a>
      <div>
        <h1 class="text-xl font-extrabold ${hasHero ? 'text-white drop-shadow-md' : ''}">${esc(t(lot.crop))} · ${lot.id}</h1>
        <p class="text-sm ${hasHero ? 'text-white/90 drop-shadow' : 'text-muted-foreground'}">${lot.quantity} ${esc(t(lot.unit))} · ${esc(t(lot.grade))} · ${esc(tf('Harvest {date}', { date: dateText(lot.harvestDate) }))}</p>
      </div>
      <span class="ml-auto text-[10px] font-bold px-2 py-1 rounded-full shrink-0 ${hasHero ? 'bg-white/90 backdrop-blur text-foreground' : statusTone(status)}">${esc(t(status))}</span>
    </div>
    ${showSellHold ? `<div class="px-4 md:px-6 mt-3">${sellHoldCardHtml(commodity, lot)}</div>` : ''}
    ${commodity ? `<div class="px-4 md:px-6 mt-3" id="price-check-slot">${priceCheckHtml({ crop: lot.crop, price: bids[0]?.price, reports: reportsFor(lot.crop) })}</div>` : ''}
    ${bids.length ? `
    <div class="px-4 md:px-6 mt-3">
      <h3 class="font-extrabold mb-1 ${hasHero ? 'text-white drop-shadow-md' : ''}">${t('Live Bids from Buyers')}</h3>
      <p class="text-xs mb-3 ${hasHero ? 'text-white/90 drop-shadow' : 'text-muted-foreground'}">${t('This lot is listed on Browse Lots — buyers can bid directly. Accept the best bid, or compare the recommended options below.')}</p>
      <div class="space-y-3" id="bids-list">
        ${bids.map(bidCard).join('')}
      </div>
    </div>` : ''}
    <div class="px-4 md:px-6 mt-6">
      <h3 class="font-extrabold mb-3 ${hasHero ? 'text-white drop-shadow-md' : ''}">${t('Compare Options — Where to Sell?')}</h3>
      <div class="space-y-3" id="options-list">
        ${options.length ? options.map(optionCard).join('') : `<p class="text-center text-muted-foreground py-8">${t('No live options for this crop yet.')}</p>`}
      </div>
    </div>
  `);

  function mount(root) {
    loadReports(lot.crop).then((reports) => {
      const slot = root.querySelector('#price-check-slot');
      if (reports && slot) slot.innerHTML = priceCheckHtml({ crop: lot.crop, price: bids[0]?.price, reports });
    });
    wireChatButtons(root);
    root.querySelectorAll('[data-verify-offer]').forEach((btn) => btn.addEventListener('click', () => openBuyerVerification(D.BUYERS.find((b) => b.id === btn.dataset.verifyOffer))));
    root.querySelectorAll('[data-accept-bid]').forEach((btn) => btn.addEventListener('click', () => {
      const bid = bids.find((b) => b.id === btn.dataset.acceptBid);
      openModal(`
        <div class="p-5">
          <h3 class="font-extrabold text-lg mb-1">${t('Accept This Bid')}</h3>
          <p class="text-sm text-muted-foreground mb-4">${tf('Accept {buyer}\'s bid for {crop} at <b class="text-foreground">{price}/qtl</b> for {qty} {unit}? Other bids on this lot will be declined.', { buyer: esc(names(bid.buyer)), crop: esc(t(lot.crop)), price: inr(bid.price), qty: esc(Math.min(Number(bid.quantity) || lot.quantity, lot.quantity)), unit: esc(t(lot.unit)) })}</p>
          <div class="flex gap-2">
            <button data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
            <button id="confirm-accept-bid" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Confirm')}</button>
          </div>
        </div>`, {
        onMount: (m) => m.querySelector('#confirm-accept-bid').addEventListener('click', () => {
          // A bid may be for only part of the lot: the order is for what was bid (the server does the same).
          const quantity = Math.min(Number(bid.quantity) || lot.quantity, lot.quantity);
          store.acceptOption(lot.id, bid.id);
          store.setLotStatus(lot.id, 'Offer Accepted');
          liveBids.forEach((o) => { if (o.id !== bid.id) store.updateOfferStatus(o.id, 'Declined'); });
          if (bid.live) store.updateOfferStatus(bid.id, 'Accepted');
          store.addOrder({
            id: newId('ORD'),
            lotId: lot.id, crop: lot.crop, quantity, unit: lot.unit,
            buyer: bid.buyer, rate: bid.price, amount: bid.price * quantity,
            stage: 0, date: new Date().toDateString().slice(4),
          });
          closeModal();
          toast(tf('Bid accepted! {buyer} will arrange pickup.', { buyer: bid.buyer }), { tone: 'success', icon: 'checkCircle' });
          navigateTo('#/orders', true);
        }),
      });
    }));
    root.querySelectorAll('[data-accept]').forEach((btn) => btn.addEventListener('click', () => {
      const opt = options.find((o) => o.id === btn.dataset.accept);
      openModal(`
        <div class="p-5">
          <h3 class="font-extrabold text-lg mb-1">${t('Confirm Offer')}</h3>
          <p class="text-sm text-muted-foreground mb-4">${tf('Accept {buyer}\'s offer for {crop} at <b class="text-foreground">{net}/qtl</b> net (after transport &amp; commission)?', { buyer: esc(names(opt.buyer)), crop: esc(t(lot.crop)), net: inr(opt.net) })}</p>
          <div class="flex gap-2">
            <button data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
            <button id="confirm-accept" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Confirm')}</button>
          </div>
        </div>`, {
        onMount: (m) => m.querySelector('#confirm-accept').addEventListener('click', () => {
          store.acceptOption(lot.id, opt.id);
          store.setLotStatus(lot.id, 'Offer Accepted');
          store.addOrder({
            id: newId('ORD'),
            lotId: lot.id, crop: lot.crop, quantity: lot.quantity, unit: lot.unit,
            buyer: opt.buyer, rate: opt.net, amount: opt.net * lot.quantity,
            stage: 0, date: new Date().toDateString().slice(4),
          });
          closeModal();
          toast(tf('Offer accepted! {buyer} will arrange pickup.', { buyer: opt.buyer }), { tone: 'success', icon: 'checkCircle' });
          navigateTo('#/orders', true);
        }),
      });
    }));
  }

  return { html, mount };
}
