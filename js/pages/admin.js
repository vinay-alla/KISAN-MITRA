// @ts-check
// The admin panel. The server decides who may use it (every request here is checked there); this only draws it.
import { api, pictureSrc } from '../api.js';
import { t, tf, localDate } from '../i18n.js';
import { icon } from '../icons.js';
import { isRemote } from '../remote.js';
import { closeModal, openModal, toast } from '../ui.js';
import { esc, inr } from '../util.js';
import { adminDocumentsHtml } from './kyc-documents.js';
import { columnChart, barChart } from '../charts.js';
import { asksForSecondStep, askSecondStep, securityHtml, wireSecurity } from './second-factor.js';
import { card, pageWrap, sectionHead } from './shared.js';
import { emptyHtml, errorHtml, loadingHtml } from './states.js';

export const SECTIONS = [
  ['', 'Overview'], ['kyc', 'KYC'], ['grievances', 'Grievances'], ['chats', 'Flagged chats'], ['users', 'Users'], ['log', 'Audit log'],
];

const ROLE = { farmer: 'Farmer', buyer: 'Buyer', fpo_operator: 'FPO Operator' };
const KYC_STATUS = { pending: 'Waiting for review', approved: 'Approved', rejected: 'Not approved' };
const REVIEW = { dismiss: 'Dismissed', warn: 'Warned', suspend: 'Suspended' };
const ALERT_KIND = { price_reached: 'Price reached', forecast_target: 'Forecast reaches target', forecast_rise: 'Forecast rise' };

const when = (iso) => {
  const d = new Date(iso);
  return localDate(d);
};

export function durationText(hours) {
  if (hours === null || hours === undefined) return '—';
  if (hours < 1) return tf('{n} min', { n: Math.round(hours * 60) });
  if (hours < 48) return tf('{n} h', { n: Math.round(hours * 10) / 10 });
  return tf('{n} days', { n: Math.round((hours / 24) * 10) / 10 });
}

const chip = (text, tone = 'bg-muted text-muted-foreground') => `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full whitespace-nowrap ${tone}">${esc(text)}</span>`;
const WARN = 'bg-destructive/10 text-destructive';
const GOOD = 'bg-primary/10 text-primary';
const WAIT = 'bg-accent/20 text-accent-foreground';

const button = (label, attrs, tone = 'border border-border') => `<button type="button" ${attrs} class="text-xs font-bold px-3 py-2 rounded-lg ${tone} hover:opacity-90 transition">${t(label)}</button>`;
const primary = 'bg-primary text-primary-foreground';
const danger = 'border border-destructive/40 text-destructive';
const empty = (text) => emptyHtml(t(text), { iconName: 'checkCircle' });
const detail = (label, value) => (value ? `<div class="text-xs"><span class="text-muted-foreground">${t(label)}:</span> <b class="break-all">${esc(value)}</b></div>` : '');

/* ---------------- overview ---------------- */

const tile = (label, value, note = '', href = '') => {
  const inner = `<div class="text-[11px] font-bold text-muted-foreground">${t(label)}</div>
    <div class="text-xl font-extrabold break-words">${esc(value)}</div>
    ${note ? `<div class="text-[10px] text-muted-foreground">${esc(note)}</div>` : ''}`;
  return href ? `<a href="${href}" class="block">${card(inner)}</a>` : card(inner);
};
const grid = (list) => `<div class="grid grid-cols-2 md:grid-cols-3 gap-3">${list.join('')}</div>`;
const heading = (text) => `<h2 class="font-extrabold mt-5 mb-2">${t(text)}</h2>`;
const recent = (c) => tf('{week} in 7 days · {month} in 30 days', { week: c.last7, month: c.last30 });

const plain = (n) => String(Math.round(Number(n) || 0));
const chartCard = (title, chart) => (chart ? card(`<div class="text-xs font-bold text-muted-foreground mb-2">${t(title)}</div>${chart}`) : '');

// Charts drawn from the same counted numbers: per day for the last two weeks, and the crops people use most.
export function chartsHtml(m) {
  const days = Array.isArray(m.daily) ? m.daily : [];
  const perDay = (key, title) => chartCard(title, columnChart(
    days.map((d) => ({ label: String(Number(d.day.slice(8))), value: d[key], title: `${d.day}: ${d[key]}` })), { label: t(title), format: plain }));
  const crops = (Array.isArray(m.crops) ? m.crops : []).map((c) => {
    const total = c.lots + c.bids + c.alerts;
    return { label: t(c.crop), value: total, title: tf('{lots} lots · {bids} bids · {alerts} alerts', { lots: c.lots, bids: c.bids, alerts: c.alerts }) };
  });
  const popular = chartCard('Popular crops (lots, bids and price alerts together)', barChart(crops, { label: t('Popular crops (lots, bids and price alerts together)'), format: plain }));
  if (!days.length && !crops.length) return '';
  return `${heading('Last 14 days')}<div class="grid md:grid-cols-2 gap-3">${perDay('lots', 'New lots per day')}${perDay('bids', 'New bids per day')}${perDay('users', 'New accounts per day')}${perDay('orders', 'New orders per day')}</div>
    ${heading('Popular crops')}${popular}`;
}

export function overviewHtml({ metrics: m, grievances: g, queues: q }) {
  const roles = Object.entries(m.users.byRole).map(([role, n]) => `${t(ROLE[role] || role)} ${n}`).join(' · ');
  const kinds = Object.entries(m.alertTriggers.byKind).map(([kind, n]) => `${t(ALERT_KIND[kind] || kind)} ${n}`).join(' · ');
  return `
    ${heading('Waiting for you')}
    ${grid([
    tile('KYC to check', String(q.kyc), '', '#/admin/kyc'),
    tile('Open grievances', String(q.grievances), tf('{n} overdue', { n: g.overdue }), '#/admin/grievances'),
    tile('Contract claims', String(q.contractClaims), '', '#/admin/grievances'),
    tile('Flagged chats', String(q.chatReports), '', '#/admin/chats'),
    tile('Suspended accounts', String(q.suspended), '', '#/admin/users'),
  ])}
    ${heading('Use of the app')}
    ${grid([
    tile('Active today', String(m.activeUsers.today), tf('{week} in 7 days · {month} in 30 days', { week: m.activeUsers.last7, month: m.activeUsers.last30 })),
    tile('Accounts', String(m.users.total), roles),
    tile('Lots', String(m.lots.total), recent(m.lots)),
    tile('Bids', String(m.bids.total), recent(m.bids)),
    tile('Orders', String(m.orders.total), `${inr(m.orders.value)} · ${recent(m.orders)}`),
    tile('Average time to first bid', durationText(m.firstBid.averageHours),
      tf('median {median} · lots with bids {with}, without {without}', { median: durationText(m.firstBid.medianHours), with: m.firstBid.lotsWithBids, without: m.firstBid.lotsWithoutBids })),
    tile('Alert triggers', String(m.alertTriggers.total), kinds || recent(m.alertTriggers)),
    ...(m.assistant ? [tile('Assistant requests', String(m.assistant.total), `${recent(m.assistant)} · ${t('Counted, not read: what people ask is not stored here.')}`)] : []),
  ])}
    ${chartsHtml(m)}
    ${heading('Grievance response times')}
    ${grid([
    tile('Average first response', durationText(g.avgFirstResponseHours), tf('over {n} answered', { n: g.answered })),
    tile('Average time to resolve', durationText(g.avgResolutionHours), tf('over {n} resolved', { n: g.resolved })),
    tile('Overdue now', String(g.overdue), tf('no answer after {n} hours', { n: g.targetHours })),
  ])}
    <p class="text-xs text-muted-foreground mt-3">${t('Counted from this server’s database. The shared demo accounts are left out.')}${m.activeUsers.countedSince ? ` ${esc(tf('Active users are counted since {date}.', { date: m.activeUsers.countedSince }))}` : ''}</p>`;
}

/* ---------------- KYC ---------------- */

export function kycHtml(a, status) {
  return card(`
    <div class="flex items-start justify-between gap-2">
      <div class="min-w-0"><b>${esc(a.company || a.fpo || a.name)}</b>
        <div class="text-xs text-muted-foreground">${esc(a.name)} · ${t(ROLE[a.role] || a.role)} · ${esc(a.phone)}${a.location ? ` · ${esc(a.location)}` : ''}</div></div>
      ${chip(t(KYC_STATUS[a.status]), a.status === 'approved' ? GOOD : a.status === 'rejected' ? WARN : WAIT)}
    </div>
    <div class="mt-2 space-y-0.5">
      ${detail('PAN', a.pan)}${detail('GSTIN', a.gstin)}${detail('FSSAI', a.fssai)}${detail('FPO', a.fpo)}${detail('Registration number', a.registration)}
      ${detail('Note', a.note)}
    </div>
    <div class="text-[10px] text-muted-foreground mt-1">${esc(tf('Sent {date}', { date: when(a.submittedAt) }))}</div>
    <div class="flex flex-wrap items-center gap-2 mt-2">
      ${chip(tf('{n} documents', { n: Number(a.documents) || 0 }), a.documents ? GOOD : WARN)}
      ${chip(t(a.phoneVerified ? 'Phone verified' : 'Phone not verified'), a.phoneVerified ? GOOD : WAIT)}
      ${a.documents ? button('View documents', `data-docs="${Number(a.userId)}"`) : ''}
    </div>
    ${status === 'pending' ? `<div class="flex gap-2 mt-3">${button('Approve', `data-kyc="approve" data-id="${Number(a.userId)}"`, primary)}${button('Reject', `data-kyc="reject" data-id="${Number(a.userId)}"`, danger)}</div>` : ''}`, 'mb-3');
}

/* ---------------- grievances and contract claims ---------------- */

export function claimHtml(c) {
  return card(`
    <div class="flex justify-between gap-2"><b>${esc(c.id)} · ${esc(t(c.crop))} · ${esc(c.quantity)} ${t('qtl')}</b>${c.accusedSuspended ? chip(t('Accused is suspended'), WARN) : chip(t('Disputed'), WAIT)}</div>
    <div class="text-xs text-muted-foreground">${esc(tf('{claimant} says {accused} defaulted', { claimant: c.claimant || '—', accused: c.accused || '—' }))} · ${esc(c.windowStart)} – ${esc(c.windowEnd)}${c.orderId ? ` · ${esc(c.orderId)}` : ''}</div>
    <div class="mt-2 text-sm"><span class="text-muted-foreground">${t('Claim')}:</span> ${esc(c.claim)}</div>
    ${c.answer ? `<div class="text-sm"><span class="text-muted-foreground">${t('Answer')}:</span> ${esc(c.answer)}</div>` : ''}
    <div class="flex gap-2 mt-3">${button('Record the default', `data-claim="uphold" data-id="${esc(c.id)}"`, danger)}${button('Reject the claim', `data-claim="reject" data-id="${esc(c.id)}"`)}</div>`, 'mb-3');
}

export function grievanceHtml(g, admins) {
  const open = g.status !== 'Resolved';
  const needsDecision = g.chatReportId || g.contractId;
  const options = `<option value="">${t('Unassigned')}</option>${admins.map((a) => `<option value="${Number(a.id)}"${a.id === g.assigneeId ? ' selected' : ''}>${esc(a.name)}</option>`).join('')}`;
  return card(`
    <div class="flex items-start justify-between gap-2">
      <div class="min-w-0"><b>${esc(t(g.type))}</b>
        <div class="text-xs text-muted-foreground">${esc(g.id)}${g.ref ? ` · ${esc(g.ref)}` : ''} · ${esc(g.user)}${g.demo ? ` · ${t('demo account')}` : ''} · ${esc(when(g.createdAt))}</div></div>
      <div class="flex gap-1 flex-wrap justify-end">
        ${g.escalated ? chip(t('Escalated'), WARN) : ''}${g.overdue ? chip(t('Overdue'), WARN) : ''}${chip(t(g.status), open ? WAIT : GOOD)}
      </div>
    </div>
    <p class="text-sm mt-2 whitespace-pre-wrap break-words">${esc(g.description)}</p>
    ${g.escalationNote ? `<p class="text-xs text-destructive mt-1">${esc(g.escalationNote)}</p>` : ''}
    ${(g.history || []).filter((h) => h.note).map((h) => `<p class="text-xs mt-1"><span class="text-muted-foreground">${t('Answer')}:</span> ${esc(h.note)}</p>`).join('')}
    <div class="text-[11px] text-muted-foreground mt-1">${esc(tf('Open {age} · first response {first} · resolved {resolved}', { age: durationText(g.ageHours), first: durationText(g.firstResponseHours), resolved: durationText(g.resolutionHours) }))}</div>
    ${open ? `
      <label class="flex items-center gap-2 mt-2 text-xs font-bold text-muted-foreground">${t('Assigned to')}
        <select data-assign="${esc(g.id)}" class="flex-1 border border-border rounded-lg px-2 py-1.5 bg-background">${options}</select></label>
      <div class="flex gap-2 mt-2 flex-wrap">
        ${g.escalated ? '' : button('Escalate', `data-escalate="${esc(g.id)}"`, danger)}
        ${g.chatReportId ? `<a href="#/admin/chats" class="text-xs font-bold px-3 py-2 rounded-lg ${primary}">${t('Review the chat')}</a>` : ''}
        ${g.contractId ? `<span class="text-xs text-muted-foreground py-2">${esc(tf('Decide the claim on {id} above', { id: g.contractId }))}</span>` : ''}
        ${needsDecision ? '' : button('Resolve', `data-resolve="${esc(g.id)}"`, primary)}
      </div>` : ''}`, 'mb-3');
}

/* ---------------- flagged chats ---------------- */

export function reportHtml(r) {
  return card(`
    <div class="flex justify-between gap-2">
      <b>${esc(tf('{reporter} reported {reported}', { reporter: r.reporter || '—', reported: r.reported || '—' }))}</b>
      ${r.action ? chip(t(REVIEW[r.action] || r.action), r.action === 'suspend' ? WARN : GOOD) : chip(t('Waiting for review'), WAIT)}
    </div>
    <div class="text-xs text-muted-foreground">${esc(t(r.crop))} · ${esc(r.about)} · ${esc(when(r.createdAt))}</div>
    <p class="text-sm mt-2 break-words">${esc(r.reason)}</p>
    <div class="mt-3">${button('Read the chat', `data-report="${Number(r.id)}"`, primary)}</div>`, 'mb-3');
}

export function transcriptHtml({ report, messages }) {
  const lines = messages.map((m) => `<li class="flex ${m.from === 'reported' ? 'justify-start' : 'justify-end'}">
    <div class="max-w-[85%] rounded-xl px-3 py-2 text-sm ${m.from === 'reported' ? 'bg-muted' : 'bg-primary/10'}">
      <div class="text-[10px] font-bold text-muted-foreground">${esc(m.from === 'reported' ? report.reported : report.reporter)} · ${esc(when(m.at))}</div>
      ${pictureSrc(m.image) ? `<img src="${esc(pictureSrc(m.image))}" alt="${esc(t('Photo'))}" class="rounded-lg max-h-48 my-1" />` : ''}
      <div class="break-words">${esc(m.quick ? t({ price_final: 'Price is final', tomorrow: 'Can deliver tomorrow', send_photo: 'Send photo' }[m.quick] || m.quick) : m.body)}</div>
    </div></li>`).join('');
  return `<div class="p-5">
    <h3 class="font-extrabold text-lg">${t('Reported chat')}</h3>
    <p class="text-xs text-muted-foreground mb-3">${t('Phone numbers are hidden. Opening this chat is written to the audit log.')}</p>
    <ul class="space-y-2">${lines || `<li class="text-sm text-muted-foreground">${t('No messages.')}</li>`}</ul>
    <div class="flex gap-2 mt-4 flex-wrap">
      ${report.action ? '' : `${button('Dismiss', 'data-review="dismiss"')}${button('Warn', 'data-review="warn"', primary)}${button('Suspend', 'data-review="suspend"', danger)}`}
      <button type="button" data-close class="text-xs font-bold px-3 py-2 rounded-lg border border-border">${t('Close')}</button>
    </div>
  </div>`;
}

/* ---------------- users and the audit log ---------------- */

export function userHtml(u) {
  const protectedAccount = u.demo || u.isAdmin;
  return card(`
    <div class="flex items-start justify-between gap-2">
      <div class="min-w-0"><b>${esc(u.company || u.name)}</b>
        <div class="text-xs text-muted-foreground">${esc(u.name)} · ${t(ROLE[u.role] || u.role)} · ${esc(u.phone)}</div></div>
      <div class="flex gap-1 flex-wrap justify-end">
        ${u.isAdmin ? chip(t('Admin'), GOOD) : ''}${u.demo ? chip(t('demo account')) : ''}
        ${u.kyc ? chip(`KYC: ${t(KYC_STATUS[u.kyc] || u.kyc)}`, u.kyc === 'approved' ? GOOD : WAIT) : ''}${u.suspended ? chip(t('Suspended'), WARN) : ''}
      </div>
    </div>
    ${u.suspended ? `<p class="text-xs text-destructive mt-1">${esc(u.suspended.reason)} · ${esc(when(u.suspended.since))}</p>` : ''}
    ${protectedAccount ? '' : `<div class="mt-2">${u.suspended
    ? button('Lift suspension', `data-unsuspend="${Number(u.id)}"`)
    : button('Suspend', `data-suspend="${Number(u.id)}"`, danger)}</div>`}`, 'mb-2');
}

export function logHtml(entries) {
  if (!entries.length) return empty('Nothing has been done yet.');
  return card(`<ul>${entries.map((e) => `<li class="py-2 border-b border-border last:border-0">
    <div class="flex justify-between gap-2 text-sm"><b class="break-all">${esc(e.action)}${e.entityId ? ` · ${esc(e.entity || '')} ${esc(e.entityId)}` : ''}</b>${chip(e.outcome, e.outcome === 'ok' ? GOOD : WARN)}</div>
    <div class="text-[11px] text-muted-foreground">${esc(when(e.at))} · ${esc(e.admin)}${e.note ? ` · ${esc(e.note)}` : ''}</div>
  </li>`).join('')}</ul>`);
}

/* ---------------- the page ---------------- */

// Ask for the words that go with an action, then do it. `send` throws with a readable message to keep the form open.
function askNote({ title, intro, label = 'Note', required = true, submit, tone = primary, send }) {
  openModal(`
    <form class="p-5" id="note-form" novalidate>
      <h3 class="font-extrabold text-lg mb-1">${t(title)}</h3>
      <p class="text-xs text-muted-foreground mb-3">${t(intro)}</p>
      <label for="note-text" class="text-xs font-bold text-muted-foreground">${t(label)}</label>
      <textarea id="note-text" rows="3" maxlength="500" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1"></textarea>
      <p id="note-error" class="text-xs text-destructive font-semibold min-h-[1rem] mt-1 mb-2" role="alert"></p>
      <div class="flex gap-2">
        <button type="button" data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
        <button type="submit" class="flex-1 rounded-xl py-2.5 font-semibold ${tone}">${t(submit)}</button>
      </div>
    </form>`, {
    onMount: (m) => m.querySelector('#note-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const note = m.querySelector('#note-text').value.trim();
      const error = m.querySelector('#note-error');
      if (required && note.length < 5) { error.textContent = t('Write at least 5 characters.'); return; }
      try { await send(note); closeModal(); } catch (err) { if (!stepExpired(err)) error.textContent = t(err.message); }
    }),
  });
}

const done = (message) => toast(message, { tone: 'success', icon: 'checkCircle' });
const failed = (err) => { if (!stepExpired(err)) toast(err.message, { tone: 'error' }); };
// The second step lasts some hours. When it runs out in the middle of something, the page is drawn again and asks for it.
function stepExpired(err) {
  if (!asksForSecondStep(err)) return false;
  closeModal();
  window.dispatchEvent(new Event('hashchange'));
  return true;
}

const VIEWS = {
  async '' (box, _state, reload) {
    const [metrics, second] = await Promise.all([api.get('api/admin/metrics'), api.get('api/admin/2fa')]);
    box.innerHTML = `${overviewHtml(metrics)}<div class="mt-5">${securityHtml(second)}</div>`;
    wireSecurity(box, reload);
  },


  async kyc(box, state, reload) {
    const status = state.kyc || 'pending';
    const { applications } = await api.get(`api/admin/kyc?status=${status}`);
    box.innerHTML = `${filter('kyc', status, [['pending', 'Waiting for review'], ['approved', 'Approved'], ['rejected', 'Not approved']])}
      <p class="text-xs text-muted-foreground mb-3">${t('Only the format of these numbers has been checked. Verify them with the issuing authority before you approve.')}</p>
      ${applications.length ? applications.map((a) => kycHtml(a, status)).join('') : empty('Nothing here.')}`;
    box.querySelectorAll('[data-docs]').forEach((b) => b.addEventListener('click', async () => {
      try {
        const body = await adminDocumentsHtml(b.dataset.docs);
        openModal(`<div class="p-5"><h3 class="font-extrabold text-lg mb-3">${t('Documents')}</h3>${body}
          <button type="button" data-close class="w-full border border-border rounded-xl py-2.5 font-semibold mt-4">${t('Close')}</button></div>`);
      } catch (err) { failed(err); }
    }));
    box.querySelectorAll('[data-kyc]').forEach((b) => b.addEventListener('click', () => {
      const approve = b.dataset.kyc === 'approve';
      const application = applications.find((a) => String(a.userId) === b.dataset.id);
      askNote({
        title: approve ? 'Approve these details' : 'Reject these details', intro: 'The applicant will see this note.', required: !approve,
        submit: approve ? 'Approve' : 'Reject', tone: approve ? primary : 'bg-destructive text-destructive-foreground',
        send: async (note) => {
          await api.post(`api/admin/kyc/${b.dataset.id}/decision`, { decision: b.dataset.kyc, note, version: application.version });
          done(approve ? 'Approved' : 'Rejected'); reload();
        },
      });
    }));
  },

  async grievances(box, state, reload) {
    const status = state.grievances || 'open';
    const [{ grievances, summary, admins }, { claims }] = await Promise.all([api.get(`api/admin/grievances?status=${status}`), api.get('api/admin/contract-claims')]);
    box.innerHTML = `
      ${claims.length ? `${heading('Contract claims')}${claims.map(claimHtml).join('')}` : ''}
      ${heading('Grievances')}
      <p class="text-xs text-muted-foreground mb-2">${esc(tf('Open {open} · unassigned {unassigned} · escalated {escalated} · overdue {overdue} · average first response {first}', { ...summary, first: durationText(summary.avgFirstResponseHours) }))}</p>
      ${filter('grievances', status, [['open', 'Open'], ['resolved', 'Resolved'], ['all', 'All']])}
      ${grievances.length ? grievances.map((g) => grievanceHtml(g, admins)).join('') : empty('Nothing here.')}`;
    const act = (path, body) => api.post(`api/admin/${path}`, body);
    box.querySelectorAll('[data-assign]').forEach((s) => s.addEventListener('change', async () => {
      if (!s.value) { reload(); return; }
      try { await act(`grievances/${s.dataset.assign}/assign`, { adminId: Number(s.value) }); done('Assigned'); } catch (e) { failed(e); }
      reload();
    }));
    box.querySelectorAll('[data-escalate]').forEach((b) => b.addEventListener('click', () => askNote({
      title: 'Escalate', intro: 'Only admins see this note. The person is told their grievance was escalated.', submit: 'Escalate',
      send: async (note) => { await act(`grievances/${b.dataset.escalate}/escalate`, { note }); done('Escalated'); reload(); },
    })));
    box.querySelectorAll('[data-resolve]').forEach((b) => b.addEventListener('click', () => askNote({
      title: 'Resolve', label: 'Answer', intro: 'The person who raised it will see this answer.', submit: 'Resolve',
      send: async (note) => { await act(`grievances/${b.dataset.resolve}/resolve`, { note }); done('Resolved'); reload(); },
    })));
    box.querySelectorAll('[data-claim]').forEach((b) => b.addEventListener('click', () => askNote({
      title: b.dataset.claim === 'uphold' ? 'Record the default' : 'Reject the claim', label: 'Reason',
      intro: b.dataset.claim === 'uphold' ? 'It will show on the accused’s profile. Both sides see this reason.' : 'The contract carries on. Both sides see this reason.',
      submit: 'Confirm', tone: b.dataset.claim === 'uphold' ? 'bg-destructive text-destructive-foreground' : primary,
      send: async (note) => { await act(`contract-claims/${b.dataset.id}/decide`, { decision: b.dataset.claim, note }); done('Decision recorded'); reload(); },
    })));
  },

  async chats(box, state, reload) {
    const status = state.chats || 'open';
    const { reports } = await api.get(`api/admin/chat-reports?status=${status}`);
    box.innerHTML = `${filter('chats', status, [['open', 'Waiting for review'], ['reviewed', 'Reviewed']])}
      ${reports.length ? reports.map(reportHtml).join('') : empty('Nothing here.')}`;
    box.querySelectorAll('[data-report]').forEach((b) => b.addEventListener('click', async () => {
      const id = Number(b.dataset.report);
      let data;
      try { data = await api.get(`api/admin/chat-reports/${id}`); } catch (e) { failed(e); return; }
      openModal(transcriptHtml(data), {
        wide: true,
        onMount: (m) => m.querySelectorAll('[data-review]').forEach((action) => action.addEventListener('click', () => askNote({
          title: { dismiss: 'Dismiss', warn: 'Warn', suspend: 'Suspend' }[action.dataset.review],
          intro: action.dataset.review === 'suspend' ? 'The account is locked and sees this note. So does the person who reported it.'
            : 'The person who reported it sees this note. A warning is also sent to the other person.',
          submit: 'Confirm', tone: action.dataset.review === 'suspend' ? 'bg-destructive text-destructive-foreground' : primary,
          send: async (note) => { await api.post(`api/admin/chat-reports/${id}/review`, { action: action.dataset.review, note }); done('Decision recorded'); reload(); },
        }))),
      });
    }));
  },

  async users(box, state, reload) {
    const q = state.q || '';
    const { users } = await api.get(`api/admin/users${q ? `?q=${encodeURIComponent(q)}` : ''}`);
    box.innerHTML = `
      <form id="user-search" class="flex gap-2 mb-3" role="search">
        <input id="user-q" value="${esc(q)}" maxlength="60" aria-label="${t('Search by name, phone or business')}" placeholder="${t('Search by name, phone or business')}" class="flex-1 min-w-0 border border-border rounded-xl px-3 py-2 bg-background text-sm" />
        <button type="submit" class="text-sm font-bold px-4 rounded-xl ${primary}">${t('Search')}</button>
      </form>
      ${users.length ? users.map(userHtml).join('') : empty('Nobody matches.')}`;
    box.querySelector('#user-search').addEventListener('submit', (e) => {
      e.preventDefault();
      state.q = e.currentTarget.querySelector('#user-q').value.trim();      // `box` is empty by now: see load()
      reload();
    });
    box.querySelectorAll('[data-suspend]').forEach((b) => b.addEventListener('click', () => askNote({
      title: 'Suspend', label: 'Reason', intro: 'The account is signed out, its listings are hidden and it sees this reason when it tries to sign in.',
      submit: 'Suspend', tone: 'bg-destructive text-destructive-foreground',
      send: async (reason) => {
        const left = await api.post(`api/admin/users/${b.dataset.suspend}/suspend`, { reason });
        toast(tf('Suspended. Still open: {orders} orders, {contracts} contracts.', { orders: left.openOrders, contracts: left.openContracts }), { tone: 'success', icon: 'shield' });
        reload();
      },
    })));
    box.querySelectorAll('[data-unsuspend]').forEach((b) => b.addEventListener('click', async () => {
      try { await api.post(`api/admin/users/${b.dataset.unsuspend}/unsuspend`, {}); done('Suspension lifted'); } catch (e) { failed(e); }
      reload();
    }));
  },

  async log(box) { box.innerHTML = logHtml((await api.get('api/admin/audit?limit=100')).entries); },
};

function filter(name, current, options) {
  return `<div class="flex gap-1.5 mb-3 flex-wrap" role="group" aria-label="${t('Filter')}">${options.map(([value, label]) => `<button type="button" data-filter="${name}" data-value="${value}" aria-pressed="${value === current}" class="text-xs font-bold px-3 py-1.5 rounded-full border ${value === current ? 'bg-primary text-primary-foreground border-primary' : 'border-border'}">${t(label)}</button>`).join('')}</div>`;
}

// What each tab was last showing, kept while moving between tabs.
const chosen = {};

export function renderAdmin(section = '') {
  const view = Object.hasOwn(VIEWS, section) ? section : '';
  const tabs = SECTIONS.map(([key, label]) => `<a href="#/admin${key ? `/${key}` : ''}" ${key === view ? 'aria-current="page"' : ''} class="text-xs font-bold px-3 py-2 rounded-lg ${key === view ? 'bg-primary text-primary-foreground' : 'border border-border'}">${t(label)}</a>`).join('');
  const html = pageWrap(`
    ${sectionHead('Admin', 'Checks, complaints and accounts. Everything you do here is logged.')}
    <nav class="px-4 md:px-6 flex flex-wrap gap-1.5" aria-label="${t('Admin sections')}">${tabs}</nav>
    <div class="px-4 md:px-6 mt-2" id="admin-body"></div>
  `);

  function mount(root) {
    const box = root.querySelector('#admin-body');
    const message = (text) => { box.innerHTML = card(`<p class="text-sm text-muted-foreground">${text}</p>`); };
    if (!isRemote()) { message(t('The admin panel needs the Kisan Mitra server.')); return; }
    box.innerHTML = loadingHtml();
    async function load() {
      // draw into a detached node first, so a slow answer never lands on a page the admin has already left
      const next = document.createElement('div');
      try { await VIEWS[view](next, chosen, load); } catch (e) {
        if (!box.isConnected) return;
        if (asksForSecondStep(e)) { askSecondStep(box, e, () => { box.innerHTML = loadingHtml(); load(); }); return; }
        box.innerHTML = errorHtml(t(e.message));
        box.querySelector('[data-retry]')?.addEventListener('click', () => { box.innerHTML = loadingHtml(); load(); });
        return;
      }
      if (!box.isConnected) return;
      box.replaceChildren(...next.childNodes);
    }
    box.addEventListener('click', (e) => {
      const b = /** @type {HTMLElement} */ (e.target).closest?.('[data-filter]');
      if (!(b instanceof HTMLElement)) return;
      chosen[b.dataset.filter] = b.dataset.value;
      load();
    });
    load();
  }

  return { html, mount };
}
