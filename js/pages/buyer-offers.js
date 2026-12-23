// @ts-check
// The buyer offers page.
import * as D from '../data.js';
import { api } from '../api.js';
import { t, tf, names, dateText } from '../i18n.js';
import { icon } from '../icons.js';
import { isRemote, pull as pullNow } from '../remote.js';
import { store } from '../store.js';
import { toast } from '../ui.js';
import { esc, inr } from '../util.js';
import { advanceDue, payAdvance } from '../payments.js';
import { chatButtonHtml, wireChatButtons } from './chats.js';
import { openRatingModal, pageWrap, sectionHead } from './shared.js';
import { syncedEmptyHtml } from './states.js';

/* ---------------- BUYER: MY OFFERS ---------------- */

function offerStatusTone(status) {
  if (status === 'Accepted') return 'bg-primary/10 text-primary';
  if (status === 'Declined') return 'bg-destructive/10 text-destructive';
  return 'bg-accent/20 text-accent-foreground';
}

export function renderMyOffers() {
  const html = pageWrap(`
    ${sectionHead('My Offers', 'Track offers you have sent to farmers &amp; FPOs')}
    <div class="px-4 md:px-6 space-y-3" id="offers-list"></div>
  `);

  const orderFor = (o) => store.get().orders.find((x) => x.offerId === o.id);
  // The advance the buyer owes on an accepted bid: a button to pay it online, or what has been paid.
  function advanceHtml(order) {
    const a = order.advance;
    if (!a) return '';
    if (a.status === 'paid') return `<div class="mt-2 text-xs font-bold text-primary flex items-center gap-1">${icon('check', 'w-3.5 h-3.5')}${esc(tf('Advance of {amount} paid', { amount: inr(a.amount) }))}</div>`;
    if (!api.payments) return `<div class="mt-2 text-xs font-bold text-accent-foreground">${esc(tf('Advance of {amount} due: pay it to start pickup', { amount: inr(a.amount) }))}</div>`;
    return `<button data-pay-advance="${esc(order.id)}" class="mt-2 w-full flex items-center justify-center gap-1.5 bg-primary text-primary-foreground text-sm font-bold py-2.5 rounded-lg hover:opacity-90 transition">${icon('receipt', 'w-4 h-4')}${esc(tf('Pay advance {amount}', { amount: inr(a.amount) }))}</button>`;
  }
  function rateFarmerHtml(o) {
    const order = orderFor(o);
    if (!isRemote() || !order) return '';
    const stages = `<div class="text-xs text-muted-foreground mt-2">${t('Order')} ${esc(order.id)} · ${esc(t(D.ORDER_STAGES[order.stage]) || '')}</div>${advanceHtml(order)}`;
    if (order.stage < 3) return stages;
    if (store.get().remote.ratedOrders.includes(order.id)) return `${stages}<div class="mt-2 text-xs font-bold text-primary flex items-center gap-1">${icon('check', 'w-3.5 h-3.5')}${t('You rated this farmer')}</div>`;
    return `${stages}<button data-rate-farmer="${esc(order.id)}" class="mt-2 w-full flex items-center justify-center gap-1.5 border border-accent text-accent-foreground text-sm font-bold py-2.5 rounded-lg hover:bg-accent/10 transition">${icon('star', 'w-4 h-4')}${t('Rate this farmer')}</button>`;
  }

  function offerHtml(o) {
    return `
      <div class="card p-4">
        <div class="flex items-center justify-between">
          <div>
            <div class="font-bold">${esc(t(o.crop))} · ${o.quantity} ${esc(t(o.unit))}</div>
            <div class="text-xs text-muted-foreground">${o.id} · ${esc(names(o.farmer))} · ${esc(dateText(o.date))}</div>
          </div>
          <span class="text-[10px] font-bold px-2 py-1 rounded-full ${offerStatusTone(o.status)}">${esc(t(o.status))}</span>
        </div>
        <div class="flex items-center justify-between text-sm mt-2">
          <span class="text-muted-foreground">${t('Offer:')} <b class="text-foreground">${inr(o.price)}/${t('qtl')}</b></span>
          <span class="font-extrabold text-primary">${inr(o.amount)}</span>
        </div>
        ${rateFarmerHtml(o)}
        ${o.farmerLotId ? chatButtonHtml(orderFor(o) ? { orderId: orderFor(o).id } : { offerId: o.id }, 'mt-3 w-full') : ''}
        ${o.status === 'Pending' ? (isRemote()
          ? `<div class="flex gap-2 mt-3"><button data-refresh class="flex-1 border border-primary text-primary text-sm font-bold py-2 rounded-lg hover:bg-primary-light transition">${t('Refresh status')}</button><button data-withdraw="${o.id}" class="flex-1 border border-border text-sm font-bold py-2 rounded-lg hover:bg-muted transition">${t('Withdraw offer')}</button></div>`
          : `<button data-check="${o.id}" class="w-full mt-3 border border-primary text-primary text-sm font-bold py-2 rounded-lg hover:bg-primary-light transition">${t('Simulate farmer response')}</button>`) : ''}
      </div>`;
  }

  function mount(root) {
    const list = root.querySelector('#offers-list');
    function render() {
      const offers = store.get().offers;
      list.innerHTML = offers.length ? offers.map(offerHtml).join('') : syncedEmptyHtml(t('No offers sent yet. Browse Lots to make your first offer.'));
      wireChatButtons(list);
      list.querySelectorAll('[data-rate-farmer]').forEach((btn) => btn.addEventListener('click', () => {
        openRatingModal({ order: store.get().orders.find((x) => x.id === btn.dataset.rateFarmer), asFarmer: false, onDone: render });
      }));
      list.querySelectorAll('[data-pay-advance]').forEach((btn) => btn.addEventListener('click', async () => {
        if (!advanceDue(store.get().orders.find((x) => x.id === btn.dataset.payAdvance) || {})) return;
        btn.disabled = true;
        try {
          const result = await payAdvance(btn.dataset.payAdvance);
          if (result === 'paid') { await pullNow(); toast('Payment received. Thank you.', { tone: 'success', icon: 'checkCircle' }); }
          else toast('Payment window closed. You can pay again any time.', { icon: 'info' });
        } catch (e) {
          toast(e && e.status ? e.message : 'Could not open the payment window. Check your connection and try again.', { tone: 'error' });
        }
        render();
      }));
      list.querySelectorAll('[data-refresh]').forEach((btn) => btn.addEventListener('click', async () => {
        try { await pullNow(); toast('Status refreshed', { icon: 'checkCircle' }); } catch (e) { toast(e.message || 'Could not refresh.', { tone: 'error' }); }
        render();
      }));
      list.querySelectorAll('[data-withdraw]').forEach((btn) => btn.addEventListener('click', () => {
        store.withdrawOffer(btn.dataset.withdraw);
        toast('Offer withdrawn', { icon: 'x' });
        render();
      }));
      list.querySelectorAll('[data-check]').forEach((btn) => btn.addEventListener('click', () => {
        const accepted = Math.random() > 0.3;
        store.updateOfferStatus(btn.dataset.check, accepted ? 'Accepted' : 'Declined');
        toast(accepted ? 'Offer accepted by farmer!' : 'Farmer declined this offer.', { tone: accepted ? 'success' : 'error', icon: accepted ? 'checkCircle' : 'alert' });
        render();
      }));
    }
    render();
  }

  return { html, mount };
}
