// @ts-check
// The demand board: buyers say what they want; farmers see it and offer a lot.
import * as D from '../data.js';
import { api } from '../api.js';
import { t, tf, names } from '../i18n.js';
import { icon } from '../icons.js';
import { isRemote } from '../remote.js';
import { store } from '../store.js';
import { closeModal, openModal, toast } from '../ui.js';
import { esc, inr, toNumber } from '../util.js';
import { card, pageWrap, reputationChipHtml, sectionHead } from './shared.js';

const GRADES = ['Any', 'Premium Quality', 'Grade A', 'Grade B'];
const dateText = (iso) => (typeof iso === 'string' && /^\d{4}-\d{2}-\d{2}/.test(iso) ? iso.slice(0, 10) : '');

// One demand, as a farmer sees it. `d` comes from the server, so everything is escaped.
export function farmerDemandHtml(d) {
  const lots = Array.isArray(d.myLots) ? d.myLots : [];
  const done = new Set(Array.isArray(d.respondedLots) ? d.respondedLots : []);
  const open = lots.filter((l) => !done.has(l.id));
  const action = open.length
    ? `<button data-supply="${esc(d.id)}" class="mt-3 w-full bg-primary text-primary-foreground text-sm font-bold py-2.5 rounded-lg hover:opacity-90 transition">${t('I can supply this')}</button>`
    : done.size
      ? `<div class="mt-3 text-xs font-bold text-primary flex items-center gap-1">${icon('check', 'w-3.5 h-3.5')}${t('You offered a lot for this demand')}</div>`
      : `<a href="#/lots" class="mt-3 flex items-center justify-center gap-1.5 border border-border text-sm font-bold py-2.5 rounded-lg hover:bg-muted transition">${icon('plus', 'w-4 h-4')}${esc(tf('List {crop} to respond', { crop: t(d.crop) }))}</a>`;
  return card(`
    <div class="flex items-start justify-between gap-2">
      <div>
        <div class="font-bold">${esc(t(d.crop))} · ${esc(d.quantity)} ${t('qtl')}${d.grade && d.grade !== 'Any' ? ` · ${esc(t(d.grade))}` : ''}</div>
        <div class="text-xs text-muted-foreground mt-0.5">${esc(names(d.buyer))} ${reputationChipHtml(d.buyerReputation)}</div>
      </div>
      <div class="text-right shrink-0"><div class="text-[10px] text-muted-foreground font-semibold">${t('Will pay up to')}</div><div class="font-extrabold text-primary">${inr(d.price)}<span class="text-xs font-semibold text-muted-foreground">/${t('qtl')}</span></div></div>
    </div>
    ${dateText(d.neededBy) ? `<div class="text-xs text-muted-foreground mt-2">${t('Needed by')} ${esc(dateText(d.neededBy))}</div>` : ''}
    ${d.note ? `<p class="text-sm mt-2 whitespace-pre-wrap break-words">${esc(d.note)}</p>` : ''}
    ${action}`);
}

// One demand, as the buyer who posted it sees it.
export function buyerDemandHtml(d) {
  return card(`
    <div class="flex items-start justify-between gap-2">
      <div>
        <div class="font-bold">${esc(t(d.crop))} · ${esc(d.quantity)} ${t('qtl')}${d.grade && d.grade !== 'Any' ? ` · ${esc(t(d.grade))}` : ''}</div>
        <div class="text-xs text-muted-foreground mt-0.5">${esc(tf('up to {price} per quintal', { price: inr(d.price) }))}${dateText(d.neededBy) ? ` · ${esc(t('needed by'))} ${esc(dateText(d.neededBy))}` : ''}</div>
      </div>
      <button data-close-demand="${esc(d.id)}" class="text-xs font-bold border border-border rounded-lg px-2.5 py-1.5 hover:bg-muted transition shrink-0">${t('Close')}</button>
    </div>
    <div class="mt-2 text-xs font-semibold ${Number(d.responses) ? 'text-primary' : 'text-muted-foreground'}">${esc(tf(Number(d.responses) === 1 ? '{n} farmer can supply' : '{n} farmers can supply', { n: Number(d.responses) || 0 }))}</div>
    ${Number(d.responses) ? `<a href="#/browse" class="mt-2 inline-flex items-center gap-1 text-xs font-bold text-primary">${t('Open Browse Lots to bid')}${icon('chevronRight', 'w-3.5 h-3.5')}</a>` : ''}`);
}

export function renderDemands() {
  const role = store.get().user?.role;
  const isBuyer = role === 'buyer';
  const html = pageWrap(`
    ${sectionHead('Demand Board', isBuyer ? 'Tell farmers what you need and what you will pay' : 'See what buyers are looking for and offer your lot')}
    ${isBuyer ? `<div class="px-4 md:px-6"><button id="new-demand" class="w-full md:w-auto inline-flex items-center justify-center gap-2 bg-primary text-primary-foreground font-bold px-5 py-3 rounded-xl hover:opacity-90 transition">${icon('plus', 'w-4 h-4')}${t('Post a demand')}</button></div>` : ''}
    <div class="px-4 md:px-6 mt-4 space-y-3" id="demand-list"></div>
  `);

  function mount(root) {
    const list = root.querySelector('#demand-list');
    let demands = [];

    function draw(message) {
      if (message) { list.innerHTML = card(`<p class="text-sm text-muted-foreground text-center py-4">${esc(message)}</p>`); return; }
      list.innerHTML = demands.length
        ? demands.map(isBuyer ? buyerDemandHtml : farmerDemandHtml).join('')
        : card(`<div class="text-center py-6"><div class="mx-auto w-14 h-14 rounded-full bg-primary-light flex items-center justify-center text-primary mb-3">${icon('trending', 'w-6 h-6')}</div>
            <div class="font-bold">${t(isBuyer ? 'You have no open demands' : 'No open demands right now')}</div>
            <p class="text-sm text-muted-foreground mt-1">${t(isBuyer ? 'Post what you need: farmers growing it are told straight away.' : 'When a buyer posts one for a crop you grow, you will be notified.')}</p></div>`);
      list.querySelectorAll('[data-close-demand]').forEach((b) => b.addEventListener('click', async () => {
        try { await api.post(`api/demands/${encodeURIComponent(b.dataset.closeDemand)}/close`); toast('Demand closed', { icon: 'check' }); await load(); } catch (e) { toast(e.message, { tone: 'error' }); }
      }));
      list.querySelectorAll('[data-supply]').forEach((b) => b.addEventListener('click', () => openSupplyModal(demands.find((d) => d.id === b.dataset.supply))));
    }

    async function load() {
      if (!isRemote()) { draw(t('The demand board needs a connection to the Kisan Mitra server.')); return; }
      try { demands = (await api.get('api/demands')).demands || []; draw(); } catch (e) { draw(e.message); }
    }

    function openSupplyModal(d) {
      if (!d) return;
      const done = new Set(d.respondedLots || []);
      const lots = (d.myLots || []).filter((l) => !done.has(l.id));
      openModal(`
        <form class="p-5" id="supply-form">
          <h3 class="font-extrabold text-lg mb-1">${t('Offer a lot for this demand')}</h3>
          <p class="text-xs text-muted-foreground mb-3">${esc(names(d.buyer))} · ${esc(t(d.crop))} ${esc(d.quantity)} ${t('qtl')} · ${t('up to')} ${inr(d.price)}/${t('qtl')}. ${t('The buyer is told about your lot and can bid on it. Nothing is sold until you accept a bid.')}</p>
          <label for="sd-lot" class="text-xs font-bold text-muted-foreground">${t('Your lot')}</label>
          <select id="sd-lot" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-2">${lots.map((l) => `<option value="${esc(l.id)}">${esc(l.id)} · ${esc(l.quantity)} ${esc(t(l.unit))} · ${esc(t(l.grade))}</option>`).join('')}</select>
          <p id="sd-error" class="text-xs text-destructive font-semibold min-h-[1rem] mb-2" role="alert"></p>
          <div class="flex gap-2"><button type="button" data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
          <button type="submit" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Send')}</button></div>
        </form>`, {
        onMount: (m) => m.querySelector('#supply-form').addEventListener('submit', async (e) => {
          e.preventDefault();
          try {
            await api.post(`api/demands/${encodeURIComponent(d.id)}/respond`, { lotId: m.querySelector('#sd-lot').value });
            closeModal();
            toast('The buyer has been told about your lot.', { tone: 'success', icon: 'checkCircle' });
            await load();
          } catch (error) { m.querySelector('#sd-error').textContent = error.message; }
        }),
      });
    }

    function openPostModal() {
      openModal(`
        <form class="p-5" id="demand-form" novalidate>
          <h3 class="font-extrabold text-lg mb-3">${t('Post a demand')}</h3>
          <div class="grid grid-cols-2 gap-3">
            <div><label for="dm-crop" class="text-xs font-bold text-muted-foreground">${t('Crop')}</label>
              <select id="dm-crop" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1">${D.COMMODITIES.map((c) => `<option value="${esc(c.name)}">${esc(t(c.name))}</option>`).join('')}</select></div>
            <div><label for="dm-qty" class="text-xs font-bold text-muted-foreground">${t('Quantity (quintals)')}</label>
              <input id="dm-qty" type="number" inputmode="decimal" min="1" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1" /></div>
            <div><label for="dm-price" class="text-xs font-bold text-muted-foreground">${t('Highest price per quintal (₹)')}</label>
              <input id="dm-price" type="number" inputmode="decimal" min="1" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1" /></div>
            <div><label for="dm-grade" class="text-xs font-bold text-muted-foreground">${t('Grade')}</label>
              <select id="dm-grade" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1">${GRADES.map((g) => `<option value="${esc(g)}">${esc(g === 'Any' ? t('Any grade') : g)}</option>`).join('')}</select></div>
          </div>
          <label for="dm-date" class="block text-xs font-bold text-muted-foreground mt-3">${t('Needed by (optional)')}</label>
          <input id="dm-date" type="date" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1" />
          <label for="dm-note" class="block text-xs font-bold text-muted-foreground mt-3">${t('Note for farmers (optional)')}</label>
          <textarea id="dm-note" rows="2" maxlength="200" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1"></textarea>
          <p id="dm-error" class="text-xs text-destructive font-semibold min-h-[1rem] mt-1 mb-2" role="alert"></p>
          <div class="flex gap-2"><button type="button" data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
          <button type="submit" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Post')}</button></div>
        </form>`, {
        onMount: (m) => m.querySelector('#demand-form').addEventListener('submit', async (e) => {
          e.preventDefault();
          const err = m.querySelector('#dm-error');
          const quantity = toNumber(m.querySelector('#dm-qty').value, 0);
          const price = toNumber(m.querySelector('#dm-price').value, 0);
          if (!(quantity > 0)) { err.textContent = t('Enter a quantity above zero.'); return; }
          if (!(price > 0)) { err.textContent = t('Enter a price above zero.'); return; }
          try {
            await api.post('api/demands', { crop: m.querySelector('#dm-crop').value, quantity, price, grade: m.querySelector('#dm-grade').value,
              neededBy: m.querySelector('#dm-date').value || null, note: m.querySelector('#dm-note').value.trim() });
            closeModal();
            toast('Demand posted. Farmers growing it have been told.', { tone: 'success', icon: 'checkCircle' });
            await load();
          } catch (error) { err.textContent = error.message; }
        }),
      });
    }

    root.querySelector('#new-demand')?.addEventListener('click', () => {
      if (!isRemote()) { toast('Posting a demand needs a connection to the Kisan Mitra server.', { icon: 'info' }); return; }
      openPostModal();
    });
    // a farmer responding (or a buyer posting) arrives as a live notification: refresh while this page is open
    const refresh = () => { if (!list.isConnected) { window.removeEventListener('km:unread', refresh); return; } load(); };
    window.addEventListener('km:unread', refresh);
    draw(t('Loading…'));
    load();
  }

  return { html, mount };
}
