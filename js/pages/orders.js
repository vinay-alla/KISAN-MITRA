// @ts-check
// The orders page.
import * as D from '../data.js';
import { t, tf, names, dateText } from '../i18n.js';
import { advanceDue } from '../payments.js';
import { icon } from '../icons.js';
import { allOrders, isRemote } from '../remote.js';
import { store } from '../store.js';
import { openModal, toast } from '../ui.js';
import { esc, inr } from '../util.js';
import { chatButtonHtml, wireChatButtons } from './chats.js';
import { currentFarmer, openGrievanceModal, openPrintableReceipt, openRatingModal, pageWrap, receiptModalHtml } from './shared.js';
import { syncedEmptyHtml } from './states.js';

/* ---------------- ORDERS ---------------- */

export function renderOrders() {
  const html = `<div class="page-photo-bg hero-orders"></div>` + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6 pb-2">
      <h1 class="font-display text-2xl md:text-3xl font-extrabold text-white drop-shadow-md">${t('Orders')}</h1>
      <p class="text-white/90 mt-1 drop-shadow">${t('Track offers from acceptance to payment')}</p>
    </div>
    <div class="px-4 md:px-6 space-y-4" id="orders-list"></div>
  `);

  const contractFor = (o) => (store.get().remote.contracts || []).find((c) => c.orderId === o.id);
  // Only orders with a registered buyer (a bid or a forward contract) can be rated, once, after delivery.
  const withBuyer = (o) => !!(o.offerId || contractFor(o));
  function contractLinkHtml(o) {
    const c = contractFor(o);
    if (!c) return '';
    return `<a href="#/contracts/${encodeURIComponent(c.id)}" class="mt-3 flex items-center gap-1.5 text-xs font-bold text-primary">${icon('receipt', 'w-3.5 h-3.5')}${t('Forward contract')} ${esc(c.id)}${c.provisional ? ` · ${t('provisional')}` : ''}</a>`;
  }
  function rateButtonHtml(o) {
    if (!isRemote() || !withBuyer(o) || o.stage < 3) return '';
    if (store.get().remote.ratedOrders.includes(o.id)) return `<div class="mt-3 text-xs font-bold text-primary flex items-center gap-1">${icon('check', 'w-3.5 h-3.5')}${t('You rated this buyer')}</div>`;
    return `<button data-rate="${esc(o.id)}" class="mt-3 w-full flex items-center justify-center gap-1.5 border border-accent text-accent-foreground text-sm font-bold py-2.5 rounded-lg hover:bg-accent/10 transition">${icon('star', 'w-4 h-4')}${t('Rate this buyer')}</button>`;
  }

  // What the farmer needs to know about the advance, and whether pickup may start yet.
  function advanceNoteHtml(o) {
    if (!isRemote() || !o.advance) return '';
    return o.advance.status === 'paid'
      ? `<div class="mt-3 text-xs font-bold text-primary flex items-center gap-1">${icon('check', 'w-3.5 h-3.5')}${esc(tf('Advance of {amount} paid', { amount: inr(o.advance.amount) }))} · ${t('Advance received. Pickup can start.')}</div>`
      : `<div class="mt-3 text-xs font-bold text-accent-foreground">${esc(tf('Advance of {amount} due from the buyer', { amount: inr(o.advance.amount) }))} · ${t("Waiting for the buyer's advance")}</div>`;
  }

  function orderHtml(o) {
    const stage = o.stage;
    const waiting = stage === 0 && !!advanceDue(o) && isRemote();
    return `
      <div class="card p-4">
        <div class="flex items-center justify-between">
          <div>
            <div class="font-bold">${esc(t(o.crop))} · ${o.quantity} ${esc(t(o.unit))}</div>
            <div class="text-xs text-muted-foreground">${o.id} · ${o.lotId} · ${esc(dateText(o.date))}</div>
          </div>
          <div class="text-right">
            <div class="font-extrabold text-primary">${inr(o.amount)}</div>
            <div class="text-[10px] text-muted-foreground">${inr(o.rate)}/${t('qtl')} · ${esc(names(o.buyer))}</div>
          </div>
        </div>
        <div class="flex items-center mt-4 mb-1">
          ${D.ORDER_STAGES.map((s, i) => `
            <div class="flex-1 min-w-0 flex flex-col items-center relative">
              ${i > 0 ? `<div class="absolute right-1/2 top-3 w-full h-0.5 ${i <= stage ? 'bg-primary' : 'bg-border'} -left-1/2"></div>` : ''}
              <div class="w-6 h-6 rounded-full flex items-center justify-center text-[10px] font-bold z-10 ${i <= stage ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'}">${i < stage ? icon('check', 'w-3.5 h-3.5') : i + 1}</div>
              <span class="text-[9px] font-semibold text-center mt-1 w-full break-words px-0.5 ${i <= stage ? 'text-foreground' : 'text-muted-foreground'}">${esc(t(s))}</span>
            </div>`).join('')}
        </div>
        ${stage === 0 ? `<a href="#/logistics" class="mt-3 flex items-center gap-1.5 text-xs font-bold text-primary">${icon('truck', 'w-3.5 h-3.5')}${t('Arrange transport or storage')}</a>` : ''}
        ${advanceNoteHtml(o)}
        ${contractLinkHtml(o)}
        ${rateButtonHtml(o)}
        ${withBuyer(o) ? chatButtonHtml({ orderId: o.id }, 'mt-3 w-full') : ''}
        ${stage === D.ORDER_STAGES.length - 1 ? `<button data-receipt="${o.id}" class="mt-3 w-full flex items-center justify-center gap-1.5 bg-primary/10 text-primary text-sm font-bold py-2.5 rounded-lg hover:bg-primary/15 transition">${icon('receipt', 'w-4 h-4')}${t('View Payment Receipt')}</button>` : ''}
        <div class="flex gap-2 mt-4">
          ${stage < D.ORDER_STAGES.length - 1 ? `<button data-advance="${o.id}" data-stage="${stage + 1}" ${waiting ? `disabled title="${esc(t('Pickup cannot start until the buyer pays the advance.'))}"` : ''} class="flex-1 bg-primary text-primary-foreground text-sm font-bold py-2 rounded-lg hover:opacity-90 transition disabled:opacity-40 disabled:cursor-not-allowed">${esc(tf('Mark "{stage}"', { stage: t(D.ORDER_STAGES[stage + 1]) }))}</button>` : `<span class="flex-1 text-center bg-primary/10 text-primary text-sm font-bold py-2 rounded-lg">${t('Completed ✓')}</span>`}
          <button data-record="${o.id}" aria-label="${esc(t('View transaction record'))}" title="${esc(t('View transaction record'))}" class="border border-border text-sm font-bold px-3 py-2 rounded-lg hover:bg-muted transition">${icon('clipboard', 'w-4 h-4')}</button>
          <button data-dispute="${o.id}" aria-label="${t('Raise a Grievance')}" title="${t('Raise a Grievance')}" class="border border-destructive/40 text-destructive text-sm font-bold px-3 py-2 rounded-lg hover:bg-destructive/10 transition">${icon('alert', 'w-4 h-4')}</button>
        </div>
      </div>`;
  }

  function mount(root) {
    const list = root.querySelector('#orders-list');
    function render() {
      const orders = allOrders();
      list.innerHTML = orders.length ? orders.map(orderHtml).join('') : syncedEmptyHtml(t('No orders yet. Accept an offer from a lot to see it here.'), { iconName: 'truck' });
      wireChatButtons(list);
      list.querySelectorAll('[data-rate]').forEach((btn) => btn.addEventListener('click', () => {
        openRatingModal({ order: orders.find((x) => x.id === btn.dataset.rate), asFarmer: true, onDone: render });
      }));
      list.querySelectorAll('[data-advance]').forEach((btn) => btn.addEventListener('click', () => {
        store.updateOrderStage(btn.dataset.advance, Number(btn.dataset.stage));
        toast(tf('Order updated: {stage}', { stage: t(D.ORDER_STAGES[Number(btn.dataset.stage)]) }), { tone: 'success', icon: 'truck' });
        render();
      }));
      list.querySelectorAll('[data-receipt]').forEach((btn) => btn.addEventListener('click', () => {
        const o = orders.find((x) => x.id === btn.dataset.receipt);
        openModal(receiptModalHtml(o, currentFarmer()), {
          onMount: (m) => m.querySelector('#print-receipt').addEventListener('click', () => openPrintableReceipt(o, currentFarmer())),
        });
      }));
      list.querySelectorAll('[data-record]').forEach((btn) => btn.addEventListener('click', () => {
        const o = orders.find((x) => x.id === btn.dataset.record);
        const text = [
          [t('Order ID'), o.id], [t('Lot'), o.lotId], [t('Crop'), `${t(o.crop)} (${o.quantity} ${t(o.unit)})`], [t('Buyer'), names(o.buyer)],
          [t('Rate'), `${inr(o.rate)}/${t('qtl')}`], [t('Amount'), inr(o.amount)], [t('Order Date'), dateText(o.date)],
        ].map(([label, value]) => `${label}: ${value}`).join('\n');
        openModal(`
          <div class="p-5">
            <h3 class="font-extrabold text-lg mb-3">${t('Digital Transaction Record')}</h3>
            <pre class="text-xs bg-muted rounded-xl p-3 whitespace-pre-wrap font-sans">${esc(text)}</pre>
            <div class="flex gap-2 mt-4">
              <button data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Close')}</button>
              <button id="copy-record" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Copy')}</button>
            </div>
          </div>`, {
          onMount: (m) => m.querySelector('#copy-record').addEventListener('click', async () => {
            try { await navigator.clipboard.writeText(text); toast('Record copied', { tone: 'success', icon: 'copy' }); } catch { toast('Could not copy', { tone: 'error' }); }
          }),
        });
      }));
      list.querySelectorAll('[data-dispute]').forEach((btn) => btn.addEventListener('click', () => openGrievanceModal({ orderId: btn.dataset.dispute })));
    }
    render();
  }

  return { html, mount };
}
