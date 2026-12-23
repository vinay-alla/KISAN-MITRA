// @ts-check
// The fpo page.
import * as D from '../data.js';
import { t, tf, names } from '../i18n.js';
import { icon } from '../icons.js';
import { poolStatus } from '../logic.js';
import { allLots, livePools } from '../remote.js';
import { store } from '../store.js';
import { toast } from '../ui.js';
import { clamp, esc, inr, money, toNumber } from '../util.js';
import { card, cropBadge, effectiveStatus, navigateTo, pageWrap } from './shared.js';
import { emptyHtml } from './states.js';

/* ---------------- FPO AGGREGATION ---------------- */

/* ---------------- DYNAMIC FPO POOLING ---------------- */
// Open rounds where members pool quintals toward a buyer's bulk threshold. Crossing a
// volume tier raises the price for everyone in the pool — that is the bargaining-power effect.

// Quintals of `crop` the farmer still has on offer (their own lots, minus anything already sold).
const CLOSED_LOT_STATUSES = ['Offer Accepted', 'Pending Pickup', 'Payment Received', 'Sold'];
function poolableQty(crop) {
  const lots = allLots();
  const seen = new Set();
  let total = 0;
  for (const l of lots) {
    if (!l || seen.has(l.id) || l.crop !== crop || CLOSED_LOT_STATUSES.includes(effectiveStatus(l))) continue;
    seen.add(l.id);
    total += Math.max(0, Number(l.quantity) || 0);
  }
  return total;
}

function poolCardHtml(pool, joinedFpo) {
  const mine = Math.max(0, Number(store.get().poolContributions[pool.id]) || 0);
  const st = poolStatus(pool, mine);
  const available = poolableQty(pool.crop);
  const tierMarks = pool.tiers.map((tr) => `<span class="absolute top-0 h-full w-0.5 bg-card/90" style="left:${clamp((tr.minQty / pool.targetQty) * 100, 0, 100)}%"></span>`).join('');
  const nextLine = st.filled
    ? `<span class="text-primary font-bold">${t('Pool is full — best price unlocked.')}</span>`
    : st.next
      ? tf('Add <b>{qty} qtl</b> more to unlock <b class="text-primary">+{uplift}/qtl</b> for everyone.', { qty: st.toNext, uplift: money(st.next.uplift) })
      : '';
  let action;
  if (!joinedFpo) {
    action = `<p class="text-xs text-muted-foreground mt-3">${t('Join the FPO above to contribute to pools.')}</p>`;
  } else if (available <= 0 && !mine) {
    action = `<a href="#/lots" class="mt-3 flex items-center justify-center gap-1.5 border border-border text-sm font-bold py-2 rounded-lg hover:bg-muted transition">${icon('package', 'w-4 h-4')}${esc(tf('List a {crop} lot to join', { crop: t(pool.crop) }))}</a>`;
  } else {
    action = `
      <div class="mt-3 flex gap-2 items-end">
        <div class="flex-1"><label for="pool-qty-${esc(pool.id)}" class="text-[11px] font-bold text-muted-foreground">${t('Your quantity (quintals)')} · ${esc(tf('max {n}', { n: available || mine }))}</label>
          <input id="pool-qty-${esc(pool.id)}" data-pool-qty type="number" inputmode="decimal" min="1" max="${available || mine}" step="1" value="${mine || Math.min(available, 20) || ''}" class="w-full border border-border rounded-xl px-3 py-2 bg-background mt-1"></div>
        <button data-pool-save="${esc(pool.id)}" class="bg-primary text-primary-foreground text-sm font-bold px-4 py-2.5 rounded-xl hover:opacity-90 transition">${mine ? t('Update') : t('Join pool')}</button>
        ${mine ? `<button data-pool-leave="${esc(pool.id)}" class="border border-border text-sm font-bold px-3 py-2.5 rounded-xl hover:bg-muted transition">${t('Leave')}</button>` : ''}
      </div>
      <p class="text-xs text-destructive font-semibold mt-1 min-h-[1rem]" data-pool-error role="alert"></p>`;
  }
  return `
    <div class="card p-4" data-pool="${esc(pool.id)}">
      <div class="flex items-start gap-3">
        ${cropBadge(pool.crop, 'w-12 h-12', 'w-6 h-6')}
        <div class="flex-1 min-w-0">
          <div class="flex items-center justify-between gap-2"><div class="font-bold">${esc(t(pool.crop))} · ${esc(t(pool.grade))}</div><span class="text-[10px] font-bold text-muted-foreground shrink-0">${esc(tf('Closes {date}', { date: t(pool.closes) }))}</span></div>
          <div class="text-xs text-muted-foreground truncate">${esc(names(pool.buyer))}</div>
        </div>
      </div>
      <div class="flex items-end justify-between mt-3">
        <div><div class="text-[10px] font-semibold text-muted-foreground">${t('Pool price')}</div>
          <div class="text-xl font-extrabold text-primary">${money(st.pricePerQtl)}<span class="text-xs font-bold text-muted-foreground">/${t('qtl')}</span></div></div>
        <div class="text-right"><div class="text-[10px] font-semibold text-muted-foreground">${esc(tf('Base {price}', { price: money(pool.basePrice) }))}</div>
          <div class="text-xs font-bold ${st.uplift ? 'text-primary' : 'text-muted-foreground'}">${st.uplift ? `+${money(st.uplift)} ${t('tier bonus')}` : t('No bonus yet')}</div></div>
      </div>
      <div class="relative mt-3 h-3 rounded-full bg-muted overflow-hidden" role="progressbar" aria-valuemin="0" aria-valuemax="${pool.targetQty}" aria-valuenow="${Math.min(st.total, pool.targetQty)}" aria-label="${t('Pool filled')}">
        <div class="h-full bg-primary rounded-full" style="width:${st.progressPct}%"></div>${tierMarks}
      </div>
      <div class="flex justify-between text-[10px] text-muted-foreground mt-1"><span>${st.total} / ${pool.targetQty} ${t('qtl')}</span><span>${pool.tiers.map((tr) => `${tr.minQty} ${t('qtl')}: +${money(tr.uplift)}`).join(' · ')}</span></div>
      <p class="text-xs mt-2">${nextLine}</p>
      ${mine ? `<div class="mt-2 rounded-xl bg-primary/10 text-primary p-2.5 text-xs font-semibold">${tf('You have pooled {qty} qtl', { qty: mine })}${st.myExtraEarnings > 0 ? ` · ${tf('worth <b>{amount}</b> extra vs the base price', { amount: inr(st.myExtraEarnings) })}` : ''}${st.upliftUnlockedByMe > 0 ? ` · ${tf('your quantity unlocked the +{uplift}/qtl tier for the whole pool', { uplift: money(st.upliftUnlockedByMe) })}` : ''}.</div>` : ''}
      ${action}
    </div>`;
}

const poolListHtml = (joinedFpo) => livePools().map((pl) => poolCardHtml(pl, joinedFpo)).join('')
  || emptyHtml(t('No pooling rounds are open right now.'), { iconName: 'users', always: true });

function poolsSectionHtml(joinedFpo) {
  return `
    <h3 class="font-extrabold mb-1 text-white drop-shadow-md">${t('Open pooling rounds')}</h3>
    <p class="text-xs text-white/90 drop-shadow mb-3">${t('The more quintals pooled, the higher the price the buyer pays — for every member.')}</p>
    <div class="space-y-3" id="pools-list">${poolListHtml(joinedFpo)}</div>`;
}

function wirePools(root, joinedFpo) {
  const listEl = root.querySelector('#pools-list');
  if (!listEl) return;
  const rerender = () => { listEl.innerHTML = poolListHtml(joinedFpo); wirePools(root, joinedFpo); };
  listEl.querySelectorAll('[data-pool]').forEach((cardEl) => {
    const pool = livePools().find((x) => x.id === cardEl.dataset.pool);
    const errEl = cardEl.querySelector('[data-pool-error]');
    cardEl.querySelector('[data-pool-save]')?.addEventListener('click', () => {
      const qty = toNumber(cardEl.querySelector('[data-pool-qty]').value, 0);
      const mine = Math.max(0, Number(store.get().poolContributions[pool.id]) || 0);
      const max = poolableQty(pool.crop) || mine;
      if (!(qty > 0)) { errEl.textContent = t('Enter a quantity above zero.'); return; }
      if (qty > max) { errEl.textContent = tf('You only have {qty} qtl of {crop} listed.', { qty: max, crop: t(pool.crop) }); return; }
      store.setPoolContribution(pool.id, qty);
      toast(tf('{qty} qtl pooled for {crop}', { qty, crop: t(pool.crop) }), { tone: 'success', icon: 'users' });
      rerender();
    });
    cardEl.querySelector('[data-pool-leave]')?.addEventListener('click', () => {
      store.clearPoolContribution(pool.id);
      toast(tf('Left the {crop} pool', { crop: t(pool.crop) }), { icon: 'users' });
      rerender();
    });
  });
}

export function renderFPO() {
  const F = D.FPO_INFO;
  const joined = store.get().fpoJoined;
  const html = `<div class="page-photo-bg" style="background-image:url('./assets/fpo-agg-hero.jpg')"></div>` + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6 pb-2">
      <h1 class="font-display text-2xl md:text-3xl font-extrabold text-white drop-shadow-md">${t('FPO Aggregation')}</h1>
      <p class="text-white/90 mt-1 drop-shadow">${t('Pool your lot with nearby farmers for stronger bargaining power')}</p>
    </div>
    <div class="px-4 md:px-6">
      ${!F.name ? emptyHtml(t('No FPO is set up here yet.'), { iconName: 'users', always: true }) : card(`
        <div class="flex items-center gap-3 mb-3">
          <div class="w-12 h-12 rounded-xl bg-primary text-primary-foreground flex items-center justify-center shrink-0">${icon('users', 'w-6 h-6')}</div>
          <div>
            <div class="font-extrabold">${esc(names(F.name))}</div>
            <div class="text-xs text-muted-foreground">${esc(tf('{n} members', { n: F.members }))}</div>
          </div>
        </div>
        <div class="grid grid-cols-2 gap-3 mb-3">
          <div class="bg-muted rounded-xl p-3 text-center"><div class="text-[10px] text-muted-foreground font-semibold">${t('Pooled This Week')}</div><div class="font-bold text-sm mt-1">${esc(t(F.pooled))}</div></div>
          <div class="bg-primary-light rounded-xl p-3 text-center"><div class="text-[10px] text-primary font-semibold">${t('Bargain Gain')}</div><div class="font-bold text-sm mt-1 text-primary">${esc(t(F.bargainGain))}</div></div>
        </div>
        <button id="fpo-toggle" class="w-full font-bold py-2.5 rounded-xl transition ${joined ? 'bg-primary/10 text-primary' : 'bg-primary text-primary-foreground'}">${t(joined ? '✓ You are a member' : 'Join this FPO')}</button>
      `)}
    </div>
    <div class="px-4 md:px-6 mt-6" id="pools-section">${poolsSectionHtml(joined)}</div>
    <div class="px-4 md:px-6 mt-6">
      <h3 class="font-extrabold mb-3 text-white drop-shadow-md">${t('Why aggregate with an FPO?')}</h3>
      <div class="space-y-2">
        ${F.benefits.map((b) => card(`<div class="flex gap-2 text-sm">${icon('check', 'w-4 h-4 text-primary shrink-0 mt-0.5')}${t(b)}</div>`, 'p-3')).join('')}
      </div>
    </div>
  `);

  function mount(root) {
    root.querySelector('#fpo-toggle')?.addEventListener('click', () => {
      const next = !store.get().fpoJoined;
      store.set({ fpoJoined: next });
      toast(next ? tf('Joined {name}', { name: F.name }) : 'Left the FPO', { tone: 'success', icon: 'users' });
      navigateTo('#/fpo', true);
    });
    wirePools(root.querySelector('#pools-section'), store.get().fpoJoined);
  }

  return { html, mount };
}
