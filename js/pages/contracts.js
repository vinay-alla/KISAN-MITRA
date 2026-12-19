// @ts-check
// Forward contracts: a buyer agrees today to buy a future harvest. List, detail, offer form and agreement page.
// The rules live on the server (server/contracts.py); this shows what it allows.
import { api } from '../api.js';
import * as D from '../data.js';
import { t, tf, names } from '../i18n.js';
import { icon } from '../icons.js';
import { isRemote, pull as pullNow } from '../remote.js';
import { store } from '../store.js';
import { closeModal, openModal, toast } from '../ui.js';
import { esc, inr, toNumber } from '../util.js';
import { chatButtonHtml, wireChatButtons } from './chats.js';
import { card, navigateTo, openRatingModal, pageWrap, reputationChipHtml, sectionHead } from './shared.js';

const GRADES = ['Premium Quality', 'Grade A', 'Grade B'];
const STATUS = {
  offered: ['Offered', 'bg-accent/20 text-accent-foreground'], countered: ['New terms proposed', 'bg-accent/20 text-accent-foreground'],
  accepted: ['Accepted', 'bg-primary/10 text-primary'], active: ['Delivery open', 'bg-primary/10 text-primary'],
  completed: ['Completed', 'bg-primary/10 text-primary'], declined: ['Declined', 'bg-muted text-muted-foreground'],
  withdrawn: ['Withdrawn', 'bg-muted text-muted-foreground'], expired: ['Expired', 'bg-muted text-muted-foreground'],
  cancelled: ['Cancelled', 'bg-muted text-muted-foreground'], defaulted: ['Defaulted', 'bg-destructive/10 text-destructive'],
};
const HISTORY = {
  offered: 'Offer made', countered: 'New terms proposed', accepted: 'Accepted', declined: 'Declined', withdrawn: 'Withdrawn',
  expired: 'Expired', opened: 'Delivery window opened and order created', delivered: 'Marked delivered', priced: 'Price fixed',
  completed: 'Paid and completed', cancelled: 'Cancelled', defaulted: 'Recorded as a default', claimed: 'Default claimed', disputed: 'Claim disputed',
  claim_rejected: 'Claim not accepted by support',
};

export const day = (iso) => {
  const d = new Date(String(iso || '').length === 10 ? `${iso}T00:00:00` : iso);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
};
const localDay = (offset) => {
  const d = new Date();
  d.setDate(d.getDate() + offset);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};
const other = (c) => (c.yourSide === 'farmer' ? c.buyer : c.farmer);

// "₹1,800 per quintal" or "Lasalgaon mandi price on delivery day − 2%".
export function priceText(c) {
  if (c.priceType !== 'formula') return tf('{price} per quintal', { price: inr(c.price) });
  const pct = Number(c.pct) || 0;
  const base = tf('{mandi} mandi price on delivery day', { mandi: c.mandi });
  if (!pct) return base;
  return `${base} ${pct < 0 ? '−' : '+'} ${Math.abs(pct)}%`;
}

export function statusChipHtml(status) {
  const [label, tone] = STATUS[status] || STATUS.expired;
  return `<span class="shrink-0 text-[10px] font-bold px-2 py-1 rounded-full ${tone}">${t(label)}</span>`;
}

// The rules both sides agree to, in the words shown on the contract and the printed agreement.
export function rulesText(c) {
  return [
    tf('Either side may cancel free of cost up to and including {date}.', { date: day(c.freeCancelUntil) }),
    t('Cancelling after that date, failing to deliver in the window, or failing to pay is a default.'),
    t('A default is shown on that person’s profile to everyone who deals with them later.'),
    t('If one side says the other defaulted, the other has 7 days to dispute it. A disputed claim goes to support, who decide it; nothing happens automatically.'),
    t('Kisan Mitra does not hold money, collect penalties or guarantee delivery or payment.'),
  ];
}

export function contractRowHtml(c) {
  return `
    <a href="#/contracts/${encodeURIComponent(c.id)}" class="card p-4 block hover:bg-muted/40">
      <div class="flex items-start justify-between gap-2">
        <div class="min-w-0">
          <div class="font-bold">${esc(t(c.crop))} · ${esc(c.quantity)} ${t('qtl')}</div>
          <div class="text-xs text-muted-foreground truncate">${esc(other(c)?.name)} · ${esc(day(c.windowStart))} – ${esc(day(c.windowEnd))}</div>
          <div class="text-sm mt-1">${esc(priceText(c))}</div>
        </div>
        ${statusChipHtml(c.status)}
      </div>
      ${c.yourTurn ? `<div class="mt-2 text-xs font-bold text-primary flex items-center gap-1">${icon('info', 'w-3.5 h-3.5')}${t('Waiting for your answer')}</div>` : ''}
      ${c.claim && c.status === 'active' && c.claim.by === 'them' && !c.claim.disputed ? `<div class="mt-2 text-xs font-bold text-destructive">${t('You are said to have defaulted. Open to answer.')}</div>` : ''}
    </a>`;
}

function termsHtml(c) {
  const row = (label, value) => `<div class="flex justify-between gap-3 py-1.5 border-b border-border last:border-0 text-sm"><span class="text-muted-foreground">${t(label)}</span><b class="text-right">${value}</b></div>`;
  return `
    ${row('Crop', esc(t(c.crop)))}
    ${row('Quantity', `${esc(c.quantity)} ${t('qtl')}`)}
    ${row('Grade', esc(t(c.grade)))}
    ${row('Price', esc(priceText(c)))}
    ${row('Delivery window', `${esc(day(c.windowStart))} – ${esc(day(c.windowEnd))}`)}
    ${c.note ? row('Note', esc(c.note)) : ''}`;
}

function priceNoteHtml(c) {
  if (c.priceType !== 'formula') return '';
  if (c.today) return `<p class="text-xs text-muted-foreground mt-2">${esc(tf('Latest mandi price {modal} on {date} would give {price} per quintal. This is only a guide: the price of the delivery day is what counts.', { modal: inr(c.today.modal), date: day(c.today.priceDate), price: inr(c.today.price) }))}</p>`;
  if (c.provisional) return `<p class="text-xs font-bold text-accent-foreground bg-accent/20 rounded-lg px-3 py-2 mt-2">${t('The price shown on the order is provisional until the delivery day’s mandi price is recorded.')}</p>`;
  return '';
}

// One history entry's terms (the server records them under their column names).
function termsLineHtml(d) {
  if (d?.reason) return ` · ${esc(d.reason)}`;
  if (!d?.price_type) return d?.price ? ` · ${esc(tf('{price} per quintal', { price: inr(d.price) }))}` : '';
  return ` · ${esc(d.quantity)} ${t('qtl')} · ${esc(priceText({ priceType: d.price_type, price: d.price, mandi: d.formula_mandi, pct: d.formula_pct }))}`;
}

export function detailHtml(c) {
  const them = other(c);
  const actions = c.actions || [];
  const button = (action, label, style) => (actions.includes(action) ? `<button type="button" data-action="${action}" class="flex-1 min-w-[8rem] text-sm font-bold py-2.5 rounded-xl ${style}">${t(label)}</button>` : '');
  const primary = 'bg-primary text-primary-foreground';
  const plain = 'border border-border';
  const danger = 'border border-destructive/40 text-destructive';
  let outcome = '';
  if (c.status === 'cancelled') outcome = c.cancelledBy === 'you' ? t('You cancelled this contract in time.') : t('The other side cancelled this contract in time.');
  if (c.status === 'defaulted') outcome = c.defaultedBy === 'you' ? t('This is recorded as your default and shows on your profile.') : t('This is recorded as the other side’s default.');
  let claim = '';
  if (c.claim && c.status === 'active') {
    claim = card(`
      <div class="font-bold text-destructive text-sm">${c.claim.by === 'you' ? t('You have claimed that the other side defaulted.') : t('You are said to have defaulted.')}</div>
      <p class="text-sm mt-1">${esc(c.claim.reason)}</p>
      <p class="text-xs text-muted-foreground mt-1">${c.claim.disputed ? t('Disputed: a grievance has been opened and nothing happens automatically.') : esc(tf('If it is not disputed by {date}, it is recorded as a default.', { date: day(c.claim.answerBy) }))}</p>`, 'mt-3 border border-destructive/30');
  }
  return `
    ${card(`
      <div class="flex items-start justify-between gap-2 mb-2">
        <div class="min-w-0">
          <div class="text-xs text-muted-foreground">${esc(c.id)} · ${c.yourSide === 'farmer' ? t('Buyer') : t('Farmer')}</div>
          <div class="font-extrabold text-lg break-words">${esc(names(them?.name))}</div>
          <div class="mt-1">${reputationChipHtml(them?.reputation)}</div>
        </div>
        ${statusChipHtml(c.status)}
      </div>
      ${termsHtml(c)}
      ${priceNoteHtml(c)}
      ${c.yourTurn ? `<p class="text-xs font-bold text-primary mt-2">${esc(tf('Waiting for your answer. The offer lapses on {date}.', { date: day(c.expiresAt) }))}</p>` : ''}
      ${!c.yourTurn && c.expiresAt ? `<p class="text-xs text-muted-foreground mt-2">${esc(tf('Waiting for the other side. The offer lapses on {date}.', { date: day(c.expiresAt) }))}</p>` : ''}
      ${outcome ? `<p class="text-sm font-bold mt-2">${outcome}</p>` : ''}
    `)}
    ${c.orderId ? card(`
      <div class="text-sm font-bold">${t('Order')} ${esc(c.orderId)} · ${esc(t(D.ORDER_STAGES[c.orderStage] || ''))}</div>
      <div class="text-sm">${esc(tf('{price} per quintal', { price: inr(c.orderRate) }))} · ${esc(inr(c.orderAmount))}${c.provisional ? ` <span class="text-xs font-bold text-accent-foreground">(${t('provisional')})</span>` : ''}</div>
      ${c.yourSide === 'farmer' ? `<a href="#/orders" class="inline-block mt-2 text-sm font-bold text-primary">${t('Update the order')}</a>` : ''}
      ${c.yourSide === 'buyer' && c.orderStage >= 3 && !store.get().remote.ratedOrders.includes(c.orderId) ? `<button type="button" data-action="rate" class="mt-2 w-full border border-accent text-accent-foreground text-sm font-bold py-2 rounded-lg">${t('Rate this farmer')}</button>` : ''}
      ${chatButtonHtml({ orderId: c.orderId }, 'mt-2 w-full')}`, 'mt-3') : ''}
    ${claim}
    <div class="flex gap-2 flex-wrap mt-3">
      ${button('accept', 'Accept', primary)}
      ${button('counter', 'Counter-offer', plain)}
      ${button('decline', 'Decline', danger)}
      ${button('withdraw', 'Withdraw offer', plain)}
      ${button('claim-default', 'Claim default', danger)}
      ${button('dispute', 'Dispute the claim', primary)}
      ${button('cancel', 'Cancel contract', danger)}
    </div>
    ${card(`
      <h2 class="font-bold mb-1">${t('Cancellation and default')}</h2>
      <ul class="space-y-1">${rulesText(c).map((x) => `<li class="flex gap-2 text-sm"><span class="text-primary">•</span><span>${esc(x)}</span></li>`).join('')}</ul>`, 'mt-3')}
    <a href="#/contracts/${encodeURIComponent(c.id)}/agreement" class="mt-3 w-full flex items-center justify-center gap-1.5 bg-primary/10 text-primary text-sm font-bold py-2.5 rounded-xl">${icon('receipt', 'w-4 h-4')}${t('Printable agreement')}</a>
    ${card(`
      <h2 class="font-bold mb-1">${t('Status history')}</h2>
      <ol>${(c.history || []).map((h) => `<li class="py-1.5 border-b border-border last:border-0">
        <div class="text-sm font-semibold">${t(HISTORY[h.action] || h.action)}${h.by ? ` · ${h.by === 'farmer' ? t('Farmer') : t('Buyer')}` : ''}</div>
        <div class="text-xs text-muted-foreground">${esc(day(h.at))}${termsLineHtml(h.detail)}</div>
      </li>`).join('')}</ol>`, 'mt-3')}`;
}

/* ---------------- offer / counter-offer form ---------------- */

export function termsFormHtml(c, { title, submit, intro }) {
  const formula = c.priceType === 'formula';
  const field = 'w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3';
  const label = 'text-xs font-bold text-muted-foreground';
  return `
    <form class="p-5 max-h-[85vh] overflow-y-auto" id="terms-form" novalidate>
      <h3 class="font-extrabold text-lg mb-1">${t(title)}</h3>
      <p class="text-sm text-muted-foreground mb-3">${esc(intro)}</p>
      <label class="${label}" for="ct-qty">${t('Quantity (quintals)')}</label>
      <input id="ct-qty" type="number" min="1" value="${esc(c.quantity)}" class="${field}" />
      <label class="${label}" for="ct-grade">${t('Grade')}</label>
      <select id="ct-grade" class="${field}">${GRADES.map((g) => `<option value="${esc(g)}"${g === c.grade ? ' selected' : ''}>${esc(t(g))}</option>`).join('')}</select>
      <label class="${label}" for="ct-type">${t('How the price is set')}</label>
      <select id="ct-type" class="${field}">
        <option value="fixed"${formula ? '' : ' selected'}>${t('A fixed price')}</option>
        <option value="formula"${formula ? ' selected' : ''}>${t('From a mandi price on delivery day')}</option>
      </select>
      <div data-when="fixed" class="${formula ? 'hidden' : ''}">
        <label class="${label}" for="ct-price">${t('Price per quintal (₹)')}</label>
        <input id="ct-price" type="number" min="1" value="${esc(c.price ?? '')}" class="${field}" />
      </div>
      <div data-when="formula" class="${formula ? '' : 'hidden'}">
        <label class="${label}" for="ct-mandi">${t('Mandi')}</label>
        <select id="ct-mandi" class="${field}">${c.mandi ? `<option value="${esc(c.mandi)}">${esc(c.mandi)}</option>` : ''}</select>
        <label class="${label}" for="ct-pct">${t('Plus or minus (%). Use −2 for 2% below.')}</label>
        <input id="ct-pct" type="number" min="-50" max="50" step="0.5" value="${esc(c.pct ?? 0)}" class="${field}" />
      </div>
      <div class="grid grid-cols-2 gap-2">
        <div><label class="${label}" for="ct-start">${t('Delivery from')}</label><input id="ct-start" type="date" min="${localDay(8)}" max="${localDay(270)}" value="${esc(c.windowStart)}" class="${field}" /></div>
        <div><label class="${label}" for="ct-end">${t('Delivery until')}</label><input id="ct-end" type="date" min="${localDay(8)}" max="${localDay(300)}" value="${esc(c.windowEnd)}" class="${field}" /></div>
      </div>
      <label class="${label}" for="ct-note">${t('Note (optional)')}</label>
      <textarea id="ct-note" rows="2" maxlength="300" class="${field}">${esc(c.note || '')}</textarea>
      <p id="ct-error" class="text-xs text-destructive font-semibold min-h-[1rem] mb-2" role="alert"></p>
      <div class="flex gap-2">
        <button type="button" data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
        <button type="submit" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t(submit)}</button>
      </div>
    </form>`;
}

// What the form holds, in the shape the server expects; or {error}.
export function readTerms(m) {
  const value = (id) => m.querySelector(`#${id}`).value.trim();
  const out = {
    quantity: toNumber(value('ct-qty'), 0), grade: value('ct-grade'), priceType: value('ct-type'),
    windowStart: value('ct-start'), windowEnd: value('ct-end'), note: value('ct-note'),
  };
  if (!(out.quantity >= 1)) return { error: t('Enter the quantity in quintals.') };
  if (out.priceType === 'fixed') {
    out.price = toNumber(value('ct-price'), 0);
    if (!(out.price >= 1)) return { error: t('Enter a price above zero.') };
  } else {
    out.mandi = value('ct-mandi');
    out.pct = Number(value('ct-pct') || 0);
    if (!out.mandi) return { error: t('Choose the mandi whose price sets the rate.') };
    if (!(Math.abs(out.pct) <= 50)) return { error: t('The percentage must be between −50 and 50.') };
  }
  if (!out.windowStart || !out.windowEnd || out.windowEnd < out.windowStart) return { error: t('Choose the first and last day of delivery.') };
  return { terms: out };
}

function openTermsForm(values, crop, options, send) {
  openModal(termsFormHtml(values, options), {
    onMount: (m) => {
      const type = m.querySelector('#ct-type');
      const mandi = m.querySelector('#ct-mandi');
      const error = m.querySelector('#ct-error');
      let loaded = false;
      async function loadMarkets() {
        if (loaded) return;
        loaded = true;
        try {
          const { markets } = await api.get(`api/contract-markets?crop=${encodeURIComponent(crop)}`);
          if (!mandi.isConnected) return;
          mandi.innerHTML = markets.map((x) => `<option value="${esc(x.mandi)}"${x.mandi === values.mandi ? ' selected' : ''}>${esc(x.mandi)} · ${esc(inr(x.price))} (${esc(day(x.priceDate))})</option>`).join('');
          if (!markets.length) error.textContent = t('This server has no mandi price for this crop, so use a fixed price.');
        } catch (e) { loaded = false; error.textContent = t(e.message); }
      }
      const sync = () => {
        m.querySelectorAll('[data-when]').forEach((x) => x.classList.toggle('hidden', x.dataset.when !== type.value));
        if (type.value === 'formula') loadMarkets();
      };
      type.addEventListener('change', sync);
      sync();
      m.querySelector('#terms-form').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const { terms, error: problem } = readTerms(m);
        if (problem) { error.textContent = problem; return; }
        const submit = m.querySelector('[type="submit"]');
        submit.disabled = true;
        try { await send(terms); } catch (e) { error.textContent = t(e.message); submit.disabled = false; }
      });
    },
  });
}

// The "Offer forward contract" button on a marketplace lot.
export function openContractOffer(lot) {
  const values = { quantity: lot.quantity, grade: lot.grade, priceType: 'fixed', price: lot.askingPrice || '', windowStart: localDay(30), windowEnd: localDay(40) };
  openTermsForm(values, lot.crop, {
    title: 'Offer a forward contract', submit: 'Send offer',
    intro: tf('Agree now to buy {crop} that {name} will deliver later.', { crop: t(lot.crop), name: lot.farmer }),
  }, async (terms) => {
    const { contract } = await api.post('api/contracts', { lotId: lot.farmerLotId, ...terms });
    closeModal();
    toast('Contract offer sent', { tone: 'success', icon: 'checkCircle' });
    pullNow().catch(() => {});
    navigateTo(`#/contracts/${contract.id}`, true);
  });
}

/* ---------------- pages ---------------- */

const needsServer = () => card(`<p class="text-sm text-muted-foreground">${t('Forward contracts need the Kisan Mitra server. This copy of the app is a demo without one.')}</p>`);

export function renderContracts() {
  const html = pageWrap(`
    ${sectionHead('Forward Contracts', 'Agree today on a harvest to be delivered later')}
    <div class="px-4 md:px-6 space-y-3" id="contract-list"></div>
  `);
  function mount(root) {
    const list = root.querySelector('#contract-list');
    function draw(contracts) {
      if (!list.isConnected) return;
      const hint = store.get().user?.role === 'buyer'
        ? t('No contracts yet. Open Browse Lots and choose “Offer forward contract” on a farmer’s lot.')
        : t('No contracts yet. Buyers who see your lots can offer one, and you will be notified.');
      list.innerHTML = contracts.length ? contracts.map(contractRowHtml).join('') : `<p class="text-center text-muted-foreground py-10">${hint}</p>`;
    }
    if (!isRemote()) { list.innerHTML = needsServer(); return; }
    draw(store.get().remote.contracts || []);
    api.get('api/contracts').then((r) => draw(r.contracts)).catch(() => {});
  }
  return { html, mount };
}

const ASK = {
  cancel: ['Cancel contract', 'Why are you cancelling? (optional)', 0],
  'claim-default': ['Claim default', 'What did the other side fail to do?', 10],
  dispute: ['Dispute the claim', 'Why do you dispute it?', 10],
};

export function renderContract(rest) {
  const [id, sub] = String(rest).split('/');
  if (sub === 'agreement') return renderAgreement(id);
  const html = pageWrap(`
    ${sectionHead('Forward Contract')}
    <div class="px-4 md:px-6" id="contract-detail"></div>
  `);

  function mount(root) {
    const box = root.querySelector('#contract-detail');
    if (!isRemote()) { box.innerHTML = needsServer(); return; }
    let current = null;
    const url = `api/contracts/${encodeURIComponent(id)}`;

    function draw(contract) {
      current = contract;
      if (!box.isConnected) return;
      box.innerHTML = detailHtml(contract);
      wireChatButtons(box);
      box.querySelectorAll('[data-action]').forEach((b) => b.addEventListener('click', () => act(b.dataset.action)));
    }
    async function load() {
      try { draw((await api.get(url)).contract); } catch (e) { if (box.isConnected) box.innerHTML = card(`<p class="text-sm font-semibold text-destructive">${esc(t(e.message))}</p>`); }
    }
    async function send(action, body, done) {
      const { contract } = await api.post(`${url}/${action}`, body);
      closeModal();
      draw(contract);
      toast(done, { tone: 'success', icon: 'checkCircle' });
      pullNow().catch(() => {});
    }
    const failed = (e) => { toast(e.message, { tone: 'error', icon: 'alert' }); load(); };

    function act(action) {
      const c = current;
      if (action === 'rate') {
        openRatingModal({ order: { id: c.orderId, crop: c.crop, quantity: c.quantity, unit: 'Quintals', stage: c.orderStage }, asFarmer: false, onDone: load });
        return;
      }
      if (action === 'counter') {
        openTermsForm(c, c.crop, { title: 'Counter-offer', submit: 'Send new terms', intro: tf('Your terms replace theirs. {name} can accept, change them or decline.', { name: other(c).name }) },
          (terms) => send('counter', { version: c.version, ...terms }, 'New terms sent'));
        return;
      }
      if (action === 'accept') {
        if (!window.confirm(`${t('Accept these terms? This is a commitment.')}\n${priceText(c)}\n${day(c.windowStart)} – ${day(c.windowEnd)}\n${rulesText(c)[0]}`)) return;
        send('accept', { version: c.version }, 'Contract accepted').catch(failed);
        return;
      }
      if (action === 'decline' || action === 'withdraw') {
        if (!window.confirm(action === 'decline' ? t('Decline this offer?') : t('Withdraw this offer?'))) return;
        send(action, {}, action === 'decline' ? 'Offer declined' : 'Offer withdrawn').catch(failed);
        return;
      }
      const [title, question, minimum] = ASK[action];
      const late = action === 'cancel' && c.lateCancel;
      openModal(`
        <form class="p-5" id="reason-form" novalidate>
          <h3 class="font-extrabold text-lg mb-2">${t(title)}</h3>
          ${late ? `<p class="text-sm font-bold text-destructive bg-destructive/10 rounded-xl px-3 py-2 mb-3">${t('Free cancellation has ended. If you cancel now it is recorded as your default and shown on your profile.')}</p>` : ''}
          <label class="text-xs font-bold text-muted-foreground" for="ct-reason">${t(question)}</label>
          <textarea id="ct-reason" rows="3" maxlength="300" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1"></textarea>
          <p id="reason-error" class="text-xs text-destructive font-semibold min-h-[1rem] mt-1 mb-2" role="alert"></p>
          <div class="flex gap-2">
            <button type="button" data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Back')}</button>
            <button type="submit" class="flex-1 rounded-xl py-2.5 font-semibold ${action === 'dispute' ? 'bg-primary text-primary-foreground' : 'bg-destructive text-destructive-foreground'}">${late ? t('Cancel and accept the default') : t(title)}</button>
          </div>
        </form>`, {
        onMount: (m) => m.querySelector('#reason-form').addEventListener('submit', async (ev) => {
          ev.preventDefault();
          const reason = m.querySelector('#ct-reason').value.trim();
          const error = m.querySelector('#reason-error');
          if (reason.length < minimum) { error.textContent = t('Please write at least a few words.'); return; }
          try {
            await send(action, { reason, ...(late ? { acceptDefault: true } : {}) }, action === 'cancel' ? 'Contract cancelled' : action === 'dispute' ? 'Dispute sent' : 'Claim sent');
          } catch (e) { error.textContent = t(e.message); }
        }),
      });
    }
    load();
  }
  return { html, mount };
}

export function agreementHtml(c, printedOn = new Date()) {
  const party = (label, p) => `<div class="border border-border rounded-xl p-3"><div class="text-xs text-muted-foreground">${t(label)}</div><div class="font-bold">${esc(names(p?.name))}</div><div class="text-xs">${esc(names(p?.location))}</div></div>`;
  const binding = ['accepted', 'active', 'completed'].includes(c.status);
  return card(`
    <h2 class="font-extrabold text-xl">${t('Forward sale agreement')}</h2>
    <div class="text-xs text-muted-foreground mb-3">${esc(c.id)} · ${t('Status')}: ${t((STATUS[c.status] || STATUS.expired)[0])} · ${t('Printed')}: ${esc(day(printedOn.toISOString()))}</div>
    ${binding ? '' : `<p class="text-sm font-bold text-destructive border border-destructive rounded-lg px-3 py-2 mb-3">${t('Not in force: this contract is not accepted, or it has ended.')}</p>`}
    <div class="grid grid-cols-2 gap-2 mb-3">${party('Seller (farmer)', c.farmer)}${party('Buyer', c.buyer)}</div>
    ${termsHtml(c)}
    <h3 class="font-bold mt-4 mb-1">${t('Cancellation and default')}</h3>
    <ol class="list-decimal pl-5 text-sm space-y-1">${rulesText(c).map((x) => `<li>${esc(x)}</li>`).join('')}</ol>
    <div class="grid grid-cols-2 gap-6 mt-10 text-xs"><div class="border-t border-foreground pt-1">${t('Signature of farmer')}</div><div class="border-t border-foreground pt-1">${t('Signature of buyer')}</div></div>
    <p class="text-[11px] text-muted-foreground mt-4">${t('This is a record of what both sides agreed in the app. It is not legal advice and has not been checked by a lawyer. For a large sale, have it reviewed and follow your state’s contract farming rules.')}</p>`);
}

function renderAgreement(id) {
  const html = pageWrap(`
    <div class="px-4 md:px-6 pt-6 pb-2 flex gap-2 no-print">
      <a href="#/contracts/${encodeURIComponent(id)}" class="flex-1 text-center border border-border rounded-xl py-2.5 text-sm font-bold">${t('Back')}</a>
      <button type="button" id="print-agreement" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 text-sm font-bold">${t('Print')}</button>
    </div>
    <div class="px-4 md:px-6" id="agreement"></div>
  `);
  function mount(root) {
    const box = root.querySelector('#agreement');
    root.querySelector('#print-agreement').addEventListener('click', () => window.print());
    if (!isRemote()) { box.innerHTML = needsServer(); return; }
    api.get(`api/contracts/${encodeURIComponent(id)}`)
      .then((r) => { if (box.isConnected) box.innerHTML = agreementHtml(r.contract); })
      .catch((e) => { if (box.isConnected) box.innerHTML = card(`<p class="text-sm font-semibold text-destructive">${esc(t(e.message))}</p>`); });
  }
  return { html, mount };
}
