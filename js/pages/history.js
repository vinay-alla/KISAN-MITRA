// @ts-check
// The history page.
import * as D from '../data.js';
import { t, tf, names, dateText } from '../i18n.js';
import { icon } from '../icons.js';
import { allLots, allOrders } from '../remote.js';
import { store } from '../store.js';
import { esc, inr } from '../util.js';
import { card, pageWrap, sectionHead } from './shared.js';
import { syncedEmptyHtml } from './states.js';

/* ---------------- DIGITAL TRANSACTION HISTORY ---------------- */

export function renderHistory() {
  const isBuyer = store.get().user?.role === 'buyer';
  const html = pageWrap(`
    ${sectionHead('Transaction History', 'Every lot, offer, order and payment in one digital record')}
    <div class="px-4 md:px-6 space-y-3" id="history-list"></div>
  `);

  function row(iconName, tone, title, subtitle, right, rightSub) {
    return card(`
      <div class="flex items-center gap-3">
        <div class="w-10 h-10 rounded-full flex items-center justify-center shrink-0 ${tone}">${icon(iconName, 'w-4.5 h-4.5')}</div>
        <div class="flex-1 min-w-0">
          <div class="font-bold text-sm truncate">${title}</div>
          <div class="text-xs text-muted-foreground truncate">${subtitle}</div>
        </div>
        <div class="text-right shrink-0">
          <div class="font-extrabold text-sm">${right}</div>
          <div class="text-[10px] text-muted-foreground">${rightSub}</div>
        </div>
      </div>`, 'p-3');
  }

  function mount(root) {
    const list = root.querySelector('#history-list');
    const entries = [];

    if (isBuyer) {
      store.get().offers.forEach((o) => entries.push({ sort: 3, html: row('package', 'bg-primary/10 text-primary', `${t('Offer:')} ${esc(t(o.crop))}`, `${o.lotId} · ${t(o.status)}`, inr(o.amount), dateText(o.date)) }));
      allOrders().forEach((o) => entries.push({ sort: 2, html: row('truck', 'bg-accent/20 text-accent-foreground', `${esc(t(o.crop))} · ${o.quantity} ${esc(t(o.unit))}`, `${o.id} · ${t(D.ORDER_STAGES[o.stage])}`, inr(o.amount), dateText(o.date)) }));
    } else {
      allLots().forEach((l) => entries.push({ sort: 1, html: row('package', 'bg-primary/10 text-primary', tf('{crop} Lot Created', { crop: t(l.crop) }), `${l.id} · ${l.quantity} ${esc(t(l.unit))} · ${esc(t(l.grade))}`, '', dateText(l.harvestDate)) }));
      allOrders().forEach((o) => {
        const paid = o.stage >= D.ORDER_STAGES.length - 1;
        entries.push({ sort: 3, html: row(paid ? 'checkCircle' : 'truck', paid ? 'bg-primary/10 text-primary' : 'bg-accent/20 text-accent-foreground', `${esc(t(o.crop))} · ${o.quantity} ${esc(t(o.unit))}`, `${o.id} · ${esc(names(o.buyer))}`, inr(o.amount), t(D.ORDER_STAGES[o.stage])) });
      });
    }

    list.innerHTML = entries.length
      ? entries.map((e) => e.html).join('')
      : syncedEmptyHtml(t('No history yet.'), { iconName: 'clipboard' });
  }

  return { html, mount };
}
