// @ts-check
// "My earnings": a farmer's sales against the market, a buyer's spend, or an FPO's member totals.
// The sums are done on the server (server/earnings.py); this draws them and exports them.
import { api } from '../api.js';
import { aboveBelowChart, barChart, columnChart } from '../charts.js';
import * as D from '../data.js';
import { t, tf, names, localDate } from '../i18n.js';
import { icon } from '../icons.js';
import { isRemote } from '../remote.js';
import { store } from '../store.js';
import { toast } from '../ui.js';
import { esc, inr } from '../util.js';
import { card, pageWrap, sectionHead } from './shared.js';
import { emptyHtml, loader } from './states.js';

const TITLES = {
  farmer: ['My Earnings', 'What you sold, what you were paid and how it compares'],
  buyer: ['My Spend', 'What you bought, from whom and what is still to be paid'],
  fpo_operator: ['FPO Earnings', 'Totals for members who chose to share them'],
};

const monthName = (m, withYear = true) => {
  const d = new Date(`${m}-01T00:00:00`);
  return localDate(d, withYear ? { month: 'short', year: 'numeric' } : { month: 'short' }) || m;
};
const qtl = (v) => `${Number(v || 0).toLocaleString('en-IN')} ${t('qtl')}`;

/* ---------------- CSV ---------------- */

// Text starting like a formula is quoted off so a spreadsheet shows it instead of running it. Numbers stay numbers.
function cell(value) {
  if (value === null || value === undefined) return '';
  let s = String(value);
  if (typeof value !== 'number' && /^[=+\-@\t\r]/.test(s)) s = `'${s}`;
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function toCsv(header, rows) {
  return [header, ...rows].map((r) => r.map(cell).join(',')).join('\r\n') + '\r\n';
}

export function csvFor(e) {
  if (e.role === 'fpo_operator') {
    return toCsv(['Member', 'Paid sales', 'Quantity (qtl)', 'Amount (INR)', 'Average rate', 'Pooled (qtl)', 'Expected pool premium (INR)'],
      e.members.map((m) => [m.name, m.sales, m.quantity, m.amount, m.averageRate, m.pooledQty, m.expectedPremium]));
  }
  const farmer = e.role === 'farmer';
  const header = ['Order', 'Agreed on', 'Paid on', 'Status', 'Crop', 'Quantity (qtl)', 'Rate (INR/qtl)', 'Amount (INR)', farmer ? 'Buyer' : 'Farmer'];
  if (farmer) header.push('Mandi average that day (INR/qtl)', 'Markets averaged');
  return toCsv(header, e.sales.map((s) => {
    const row = [s.id, s.agreedOn, s.paidOn, s.paid ? 'Paid' : s.provisional ? 'Pending (provisional price)' : 'Pending', s.crop, s.quantity, s.rate, s.amount, s.party];
    if (farmer) row.push(s.mandiAverage, s.markets || '');
    return row;
  }));
}

function download(name, content) {
  // the byte-order mark makes spreadsheet programs read Hindi and Marathi names correctly
  const url = URL.createObjectURL(new Blob(['﻿', content], { type: 'text/csv;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/* ---------------- pieces ---------------- */

const tile = (label, value, note = '') => card(`
  <div class="text-[11px] font-bold text-muted-foreground">${t(label)}</div>
  <div class="text-xl font-extrabold break-words">${esc(value)}</div>
  ${note ? `<div class="text-[10px] text-muted-foreground">${esc(note)}</div>` : ''}`);

const tiles = (list) => `<div class="grid grid-cols-2 gap-3">${list.join('')}</div>`;
const heading = (text) => `<h2 class="font-extrabold mb-2">${t(text)}</h2>`;
const note = (text) => `<p class="text-xs text-muted-foreground mt-2">${text}</p>`;

function table(header, rows) {
  const align = (i) => (i ? 'text-right' : 'text-left');
  return `<details class="mt-3"><summary class="text-xs font-bold text-primary cursor-pointer">${t('Show as a table')}</summary>
    <div class="overflow-x-auto mt-2"><table class="w-full text-xs">
      <thead><tr>${header.map((h, i) => `<th scope="col" class="py-1 px-1 ${align(i)} text-muted-foreground">${t(h)}</th>`).join('')}</tr></thead>
      <tbody>${rows.map((r) => `<tr class="border-t border-border">${r.map((v, i) => `<td class="py-1 px-1 ${align(i)}">${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody>
    </table></div></details>`;
}

// A chart card: the drawing, then the same numbers as a table.
function chartCard(title, drawing, header, rows, footnote = '') {
  return card(`${heading(title)}${drawing}${footnote ? note(footnote) : ''}${table(header, rows)}`, 'mt-3');
}

function monthsCard(e, title) {
  if (!e.byMonth.length) return '';
  // under a column only the month fits; the year is in the hover text and the table
  const items = e.byMonth.map((m) => ({ label: monthName(m.month, false), value: m.amount, title: `${monthName(m.month)}: ${inr(m.amount)} · ${qtl(m.quantity)}` }));
  return chartCard(title, columnChart(items, { label: t(title) }), ['Month', 'Quantity', 'Amount'],
    e.byMonth.map((m) => [monthName(m.month), qtl(m.quantity), inr(m.amount)]));
}

function groupCard(title, groups, key, nameOf) {
  if (!groups.length) return '';
  const items = groups.map((g) => ({ label: nameOf(g[key]), value: g.amount, title: `${nameOf(g[key])}: ${inr(g.amount)} · ${qtl(g.quantity)}` }));
  return chartCard(title, barChart(items, { label: t(title) }), ['Name', 'Quantity', 'Average rate', 'Amount'],
    groups.map((g) => [nameOf(g[key]), qtl(g.quantity), g.averageRate === null ? '—' : inr(g.averageRate), inr(g.amount)]));
}

function pendingCard(pending, title) {
  const stage = (s) => t(D.ORDER_STAGES[s.stage] || '');
  return card(`${heading(title)}
    ${pending.items.length ? `<div class="text-sm font-bold mb-1">${esc(inr(pending.amount))}</div><ul>${pending.items.map((s) => `
      <li class="py-1.5 border-b border-border last:border-0 flex justify-between gap-2 text-sm">
        <span class="min-w-0"><b>${esc(t(s.crop))}</b> · ${esc(qtl(s.quantity))} · ${esc(names(s.party))}<span class="block text-[10px] text-muted-foreground">${esc(s.id)} · ${esc(stage(s))}${s.provisional ? ` · ${t('provisional')}` : ''}</span></span>
        <b class="shrink-0">${esc(inr(s.amount))}</b>
      </li>`).join('')}</ul>` : `<p class="text-sm text-muted-foreground">${t('Nothing is waiting for payment.')}</p>`}`, 'mt-3');
}

/* ---------------- farmer ---------------- */

export function marketCard(m) {
  if (!m.compared) {
    return card(`${heading('Did I beat the market?')}<p class="text-sm text-muted-foreground">${t('Not enough data: none of your sales has a mandi price reported for the same day yet.')}</p>`, 'mt-3');
  }
  const verdict = m.diffPct > 0 ? tf('Yes: {pct}% above the mandi average', { pct: m.diffPct })
    : m.diffPct < 0 ? tf('No: {pct}% below the mandi average', { pct: Math.abs(m.diffPct) })
      : t('You matched the mandi average');
  const items = m.byCrop.map((c) => ({ label: t(c.crop), value: c.diffPct, title: `${t(c.crop)}: ${inr(c.received)} / ${inr(c.mandiAverage)}` }));
  return card(`
    ${heading('Did I beat the market?')}
    <div class="text-lg font-extrabold">${esc(verdict)}</div>
    <p class="text-sm">${esc(tf('You got {received} a quintal on average; the mandis averaged {market}. Over {qty} that is {difference}.', {
    received: inr(m.received), market: inr(m.mandiAverage), qty: qtl(m.quantity), difference: `${m.difference >= 0 ? '+' : '−'}${inr(Math.abs(m.difference))}`,
  }))}</p>
    <div class="mt-3">${aboveBelowChart(items, { label: t('Did I beat the market?') })}</div>
    ${note(esc(tf('Compared {n} of {total} sales: only those with a mandi price reported on the day the price was agreed. Mandi prices are before transport and commission.', { n: m.compared, total: m.of })))}
    ${table(['Crop', 'You got', 'Mandi average', 'Difference'], m.byCrop.map((c) => [t(c.crop), inr(c.received), inr(c.mandiAverage), `${c.diffPct > 0 ? '+' : ''}${c.diffPct}%`]))}`, 'mt-3');
}

export function savingsCard(s) {
  const signed = (v) => `${v < 0 ? '−' : '+'}${inr(Math.abs(v))}`;
  return card(`
    ${heading('Savings from your net-return choices')}
    ${s.count ? `<div class="text-lg font-extrabold">${esc(signed(s.total))}</div>
      <ul>${s.items.map((i) => `<li class="py-1.5 border-b border-border last:border-0 flex justify-between gap-2 text-sm">
        <span class="min-w-0">${esc(t(i.crop))} · ${esc(i.choice)}<span class="block text-[10px] text-muted-foreground">${esc(tf('instead of {mandi}', { mandi: i.baseline }))} · ${esc(qtl(i.quantity))}</span></span>
        <b class="shrink-0">${esc(signed(i.amount))}</b></li>`).join('')}</ul>`
    : `<p class="text-sm text-muted-foreground">${t('Nothing yet. This counts sales you pick from “Compare Options” on a lot.')}</p>`}
    ${note(t('An estimate, not money measured: it uses the sample prices, distances and commission the app showed when you chose, against the nearest mandi.'))}`, 'mt-3');
}

function shareCard(share) {
  if (!share.fpo) return '';
  return card(`<label class="flex items-start gap-3 text-sm">
    <input type="checkbox" id="fpo-share" class="mt-1 w-4 h-4"${share.shared ? ' checked' : ''} />
    <span><b>${esc(tf('Share my totals with {fpo}', { fpo: share.fpo }))}</b>
    <span class="block text-xs text-muted-foreground">${t('Its verified operator can see your name, paid sales totals and pooled quantity. Not your phone number or single sales. You can turn this off any time.')}</span></span>
  </label>`, 'mt-3');
}

function farmerHtml(e) {
  return `
    ${tiles([
    tile('Received', inr(e.totals.amount), tf('Paid sales: {n}', { n: e.totals.sales })),
    tile('Quantity sold', qtl(e.totals.quantity)),
    tile('Average rate', e.totals.averageRate === null ? '—' : inr(e.totals.averageRate), t('per quintal')),
    tile('Pending payments', inr(e.pending.amount), tf('Orders: {n}', { n: e.pending.sales })),
  ])}
    ${marketCard(e.market)}
    ${monthsCard(e, 'Received each month')}
    ${groupCard('Sold by crop', e.byCrop, 'crop', t)}
    ${savingsCard(e.savings)}
    ${pendingCard(e.pending, 'Pending payments')}
    ${shareCard(e.share)}`;
}

/* ---------------- buyer ---------------- */

function buyerHtml(e) {
  return `
    ${tiles([
    tile('Spent', inr(e.totals.amount), tf('Paid orders: {n}', { n: e.totals.sales })),
    tile('Quantity bought', qtl(e.totals.quantity)),
    tile('Average rate', e.totals.averageRate === null ? '—' : inr(e.totals.averageRate), t('per quintal')),
    tile('Still to pay', inr(e.pending.amount), tf('Orders: {n}', { n: e.pending.sales })),
  ])}
    ${monthsCard(e, 'Spent each month')}
    ${groupCard('Spend by crop', e.byCrop, 'crop', t)}
    ${groupCard('Spend by supplier', e.bySupplier, 'supplier', (x) => x)}
    ${pendingCard(e.pending, 'Still to pay')}`;
}

/* ---------------- FPO operator ---------------- */

export function fpoHtml(e) {
  if (!e.verified) {
    return card(`<p class="text-sm">${e.fpo
      ? t('Member totals are private. They appear here after an administrator has verified that you run this FPO.')
      : t('Add the name of your FPO to your profile first.')}</p>`);
  }
  const members = e.members.map((m) => `<li class="py-2 border-b border-border last:border-0 flex justify-between gap-2 text-sm">
    <span class="min-w-0"><b>${esc(names(m.name))}</b><span class="block text-[10px] text-muted-foreground">${esc(tf('Paid sales: {n}', { n: m.sales }))} · ${esc(qtl(m.quantity))}${m.pooledQty ? ` · ${esc(tf('pooled {qty}', { qty: qtl(m.pooledQty) }))}` : ''}</span></span>
    <b class="shrink-0 text-right">${esc(inr(m.amount))}${m.expectedPremium ? `<span class="block text-[10px] text-primary">+${esc(inr(m.expectedPremium))} ${t('expected')}</span>` : ''}</b></li>`).join('');
  const pools = e.pools.map((p) => `<li class="py-2 border-b border-border last:border-0 flex justify-between gap-2 text-sm">
    <span class="min-w-0"><b>${esc(t(p.crop))}</b> · ${esc(names(p.buyer))}<span class="block text-[10px] text-muted-foreground">${esc(tf('members {mine} of {all} pooled', { mine: qtl(p.memberQty), all: qtl(p.pooledQty) }))} · +${esc(inr(p.uplift))}/${t('qtl')}</span></span>
    <b class="shrink-0">+${esc(inr(p.expectedPremium))}</b></li>`).join('');
  return `
    ${tiles([
    tile('Members sharing', String(e.members.length), e.fpo),
    tile('Members received', inr(e.totals.amount), tf('Paid sales: {n}', { n: e.totals.sales })),
    tile('Quantity sold', qtl(e.totals.quantity)),
    tile('Expected pool premium', inr(e.expectedPremium), t('not yet earned')),
  ])}
    ${groupCard('Member sales by crop', e.byCrop, 'crop', t)}
    ${card(`${heading('Member totals')}${members ? `<ul>${members}</ul>` : `<p class="text-sm text-muted-foreground">${t('No member has chosen to share totals yet. Farmers turn this on under My Earnings.')}</p>`}`, 'mt-3')}
    ${card(`${heading('Pooled-lot premiums')}${pools ? `<ul>${pools}</ul>` : `<p class="text-sm text-muted-foreground">${t('No member has quantity in a pool.')}</p>`}
      ${note(t('Expected, from the price tier each pool has reached today. It is earned only if the pooled sale goes through.'))}`, 'mt-3')}`;
}

export function earningsHtml(e) {
  const body = e.role === 'buyer' ? buyerHtml(e) : e.role === 'fpo_operator' ? fpoHtml(e) : farmerHtml(e);
  const something = e.role === 'fpo_operator' ? (e.members || []).length : e.sales.length;
  const empty = something ? '' : e.role === 'fpo_operator' ? emptyHtml(t('No member sales to show yet.'), { iconName: 'users' })
    : emptyHtml(e.role === 'buyer' ? t('No paid orders yet. What you spend appears here.') : t('No paid sales yet. What you earn appears here.'), { iconName: 'clipboard' });
  return `${empty ? `<div class="mb-3">${empty}</div>` : ''}${body}${something ? `<button type="button" id="export-csv" class="mt-3 w-full flex items-center justify-center gap-1.5 border border-primary text-primary text-sm font-bold py-2.5 rounded-xl">${icon('clipboard', 'w-4 h-4')}${t('Export CSV')}</button>` : ''}`;
}

export function renderEarnings() {
  const [title, subtitle] = TITLES[store.get().user?.role] || TITLES.farmer;
  const html = pageWrap(`
    ${sectionHead(title, subtitle)}
    <div class="px-4 md:px-6" id="earnings"></div>
  `);

  function mount(root) {
    const box = root.querySelector('#earnings');
    const message = (text) => { box.innerHTML = card(`<p class="text-sm text-muted-foreground">${text}</p>`); };
    if (!isRemote()) { message(t('Earnings are worked out by the Kisan Mitra server. This copy of the app is a demo without one.')); return; }

    const load = loader(box, () => api.get('api/earnings'), (data) => {
      box.innerHTML = earningsHtml(data);
      box.querySelector('#export-csv')?.addEventListener('click', () => download(`kisan-mitra-${data.role}-${new Date().toISOString().slice(0, 10)}.csv`, csvFor(data)));
      const share = box.querySelector('#fpo-share');
      share?.addEventListener('change', async () => {
        share.disabled = true;
        try {
          await api.put('api/earnings/fpo-share', { share: share.checked });
          toast(share.checked ? 'Your totals are now shared' : 'Your totals are no longer shared', { tone: 'success', icon: 'checkCircle' });
        } catch (e) { share.checked = !share.checked; toast(e.message, { tone: 'error' }); }
        share.disabled = false;
      });
    });
    load();
  }

  return { html, mount };
}
