// @ts-check
// The grievances page.
import { api } from '../api.js';
import { t, tf } from '../i18n.js';
import { icon } from '../icons.js';
import { GRIEVANCE_STATUSES, nextGrievanceStatus } from '../logic.js';
import { isRemote } from '../remote.js';
import { store } from '../store.js';
import { toast } from '../ui.js';
import { esc } from '../util.js';
import { card, grievanceOwner, openGrievanceModal, pageWrap, sectionHead } from './shared.js';

/* ---------------- GRIEVANCE CENTRE ---------------- */
// Persisted per account. There is no real support desk in this prototype, so the
// "Under Review" / "Resolved" steps are advanced by a clearly-labelled demo button.

const GRIEVANCE_ICON = { 'Quality dispute': 'scale', 'Payment delay': 'banknote', 'Logistics issue': 'truck', 'Buyer unreachable': 'phone', Other: 'message' };
function myGrievances() {
  const me = grievanceOwner();
  return store.get().grievances.filter((g) => g.ownerPhone === me);
}
function grievanceWhen(iso) {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

export function renderGrievances() {
  const html = pageWrap(`
    ${sectionHead('Grievances', 'Raise an issue with an order, payment or buyer and track it to resolution')}
    <div class="px-4 md:px-6">
      <button id="gr-new" class="w-full md:w-auto inline-flex items-center justify-center gap-2 bg-primary text-primary-foreground font-bold px-5 py-3 rounded-xl hover:opacity-90 transition">${icon('plus', 'w-4 h-4')}${t('Raise a Grievance')}</button>
    </div>
    <div class="px-4 md:px-6 mt-4 grid grid-cols-3 gap-3" id="gr-stats"></div>
    <div class="px-4 md:px-6 mt-4 space-y-3" id="gr-list"></div>
    <p class="px-4 md:px-6 mt-4 text-[11px] text-muted-foreground">${isRemote() && !api.demoMode
      ? t('Grievances are answered by this server’s support admins.')
      : t('Prototype: there is no live support desk. Use “Simulate support response” to see how a grievance moves through Under Review to Resolved.')}</p>
  `);

  function stepper(g) {
    const at = GRIEVANCE_STATUSES.indexOf(g.status);
    return `<ol class="flex items-start mt-3" aria-label="${t('Status')}">${GRIEVANCE_STATUSES.map((s, i) => {
      const done = i <= at;
      const entry = (g.history || []).find((h) => h.status === s);
      return `<li class="flex-1 flex flex-col items-center relative">
        ${i > 0 ? `<div class="absolute right-1/2 top-3 w-full h-0.5 ${done ? 'bg-primary' : 'bg-border'}"></div>` : ''}
        <div class="w-6 h-6 rounded-full flex items-center justify-center text-[10px] font-bold z-10 ${done ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'}">${i < at ? icon('check', 'w-3.5 h-3.5') : i + 1}</div>
        <span class="text-[10px] font-semibold text-center mt-1 ${done ? 'text-foreground' : 'text-muted-foreground'}">${t(s)}</span>
        <span class="text-[9px] text-muted-foreground">${entry ? esc(grievanceWhen(entry.at)) : ''}</span>
      </li>`;
    }).join('')}</ol>`;
  }

  function cardHtml(g) {
    const resolved = g.status === 'Resolved';
    return card(`
      <div class="flex items-start gap-3">
        <div class="w-10 h-10 rounded-full flex items-center justify-center shrink-0 ${resolved ? 'bg-primary/10 text-primary' : 'bg-accent/20 text-accent-foreground'}">${icon(GRIEVANCE_ICON[g.type] || 'alert', 'w-4.5 h-4.5')}</div>
        <div class="flex-1 min-w-0">
          <div class="flex items-center justify-between gap-2">
            <div class="font-bold text-sm">${esc(t(g.type))}</div>
            <span class="text-[10px] font-bold px-2 py-0.5 rounded-full ${resolved ? 'bg-primary/10 text-primary' : 'bg-accent/20 text-accent-foreground'}">${esc(t(g.status))}</span>
          </div>
          <div class="text-[11px] text-muted-foreground">${esc(g.id)}${g.ref ? ` · ${esc(g.ref)}` : ''} · ${esc(grievanceWhen(g.createdAt))}</div>
          <p class="text-sm mt-2 whitespace-pre-wrap break-words">${esc(g.description)}</p>
        </div>
      </div>
      ${stepper(g)}
      ${(g.history || []).filter((h) => h.note).map((h) => `<p class="text-sm mt-2 rounded-lg bg-primary-light px-3 py-2 break-words"><b>${t('Answer from support')}:</b> ${esc(h.note)}</p>`).join('')}
      ${resolved || (isRemote() && !api.demoMode) ? '' : `<button data-advance="${esc(g.id)}" class="mt-3 w-full border border-dashed border-border text-xs font-bold text-muted-foreground py-2 rounded-lg hover:bg-muted transition">${t('Simulate support response')} → ${esc(t(nextGrievanceStatus(g.status)))}</button>`}
    `);
  }

  function mount(root) {
    const list = root.querySelector('#gr-list');
    const stats = root.querySelector('#gr-stats');
    function render() {
      const items = myGrievances();
      const open = items.filter((g) => g.status !== 'Resolved').length;
      const stat = (n, label) => `<div class="card p-3 text-center"><div class="text-xl font-extrabold">${n}</div><div class="text-[10px] font-semibold text-muted-foreground">${t(label)}</div></div>`;
      stats.innerHTML = stat(items.length, 'Raised') + stat(open, 'Open') + stat(items.length - open, 'Resolved');
      list.innerHTML = items.length ? items.map(cardHtml).join('') : card(`
        <div class="text-center py-6">
          <div class="mx-auto w-14 h-14 rounded-full bg-primary-light flex items-center justify-center text-primary mb-3">${icon('shield', 'w-6 h-6')}</div>
          <div class="font-bold">${t('No grievances raised')}</div>
          <p class="text-sm text-muted-foreground mt-1">${t('If a payment is late or a buyer is unreachable, raise it here and track it.')}</p>
        </div>`);
      list.querySelectorAll('[data-advance]').forEach((btn) => btn.addEventListener('click', () => {
        const g = items.find((x) => x.id === btn.dataset.advance);
        const next = g && nextGrievanceStatus(g.status);
        if (!next) return;
        store.updateGrievance(g.id, { status: next, history: [...(g.history || []), { status: next, at: new Date().toISOString() }] });
        toast(`${g.id}: ${t(next)}`, { tone: 'success', icon: 'shield' });
        render();
      }));
    }
    root.querySelector('#gr-new').addEventListener('click', () => openGrievanceModal({ onSaved: render }));
    render();
  }

  return { html, mount };
}
