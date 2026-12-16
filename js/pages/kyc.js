// @ts-check
// The form a buyer or FPO operator fills in to be checked by an admin (profile page, with a server).
import { api } from '../api.js';
import { t } from '../i18n.js';
import { toast } from '../ui.js';
import { esc } from '../util.js';
import { mountDocuments } from './kyc-documents.js';
import { card } from './shared.js';

const FIELDS = {
  buyer: [['pan', 'PAN', 'ABCDE1234F', true], ['gstin', 'GSTIN', '27ABCDE1234F1Z5', true], ['fssai', 'FSSAI number (optional)', '', false]],
  fpo_operator: [['registration', 'FPO registration number', '', true]],
};

const STATUS = {
  pending: ['Waiting for review', 'bg-accent/20 text-accent-foreground'],
  approved: ['Approved', 'bg-primary/10 text-primary'],
  rejected: ['Not approved', 'bg-destructive/10 text-destructive'],
};

export function kycFormHtml(role, application) {
  return `<form id="kyc-form" class="mt-2" novalidate>
    ${FIELDS[role].map(([key, label, example]) => `
      <label for="kyc-${key}" class="text-xs font-bold text-muted-foreground">${t(label)}</label>
      <input id="kyc-${key}" name="${key}" maxlength="40" autocomplete="off" value="${esc(application?.[key] || '')}" placeholder="${example}" class="w-full border border-border rounded-xl px-3 py-2 bg-background mt-1 mb-2 uppercase" />`).join('')}
    <p id="kyc-error" class="text-xs text-destructive font-semibold min-h-[1rem] mb-1" role="alert"></p>
    <button type="submit" class="w-full bg-primary text-primary-foreground font-bold py-2.5 rounded-xl">${t('Send for review')}</button>
  </form>`;
}

export function kycCardHtml(role, application, editing = false) {
  const [label, tone] = STATUS[application?.status] || ['Not sent yet', 'bg-muted text-muted-foreground'];
  const open = editing || !application || application.status === 'rejected';
  return card(`
    <div class="flex items-center justify-between gap-2">
      <b class="text-sm">${t(role === 'buyer' ? 'Business verification' : 'FPO verification')}</b>
      <span class="text-[10px] font-bold px-2 py-0.5 rounded-full ${tone}">${t(label)}</span>
    </div>
    ${application?.note ? `<p class="text-xs mt-1"><span class="text-muted-foreground">${t('Note')}:</span> ${esc(application.note)}</p>` : ''}
    <p class="text-xs text-muted-foreground mt-1">${t('Only admins see these numbers. The app checks their format; an admin decides. Nothing is looked up in government records automatically.')}</p>
    ${open ? kycFormHtml(role, application) : `
      <div class="mt-2 text-xs space-y-0.5">${FIELDS[role].filter(([key]) => application[key]).map(([key, name]) => `<div><span class="text-muted-foreground">${t(name)}:</span> <b>${esc(application[key])}</b></div>`).join('')}</div>
      <button type="button" id="kyc-edit" class="mt-2 text-xs font-bold text-primary">${t('Change details')}</button>`}`);
}

export async function mountKyc(slot, role) {
  let application = null;
  function draw(editing = false) {
    slot.innerHTML = kycCardHtml(role, application, editing);
    const docs = document.createElement('div');                       // the card is a string; the documents box has its own life
    slot.appendChild(docs);
    mountDocuments(docs, () => application?.status === 'approved');
    slot.querySelector('#kyc-edit')?.addEventListener('click', () => draw(true));
    slot.querySelector('#kyc-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const form = e.currentTarget;
      const body = Object.fromEntries(FIELDS[role].map(([key]) => [key, form.querySelector(`#kyc-${key}`).value.trim()]));
      const missing = FIELDS[role].find(([key, , , required]) => required && !body[key]);
      const error = form.querySelector('#kyc-error');
      if (missing) { error.textContent = `${t(missing[1])}: ${t('required')}`; return; }
      try {
        ({ application } = await api.put('api/kyc', body));
        toast('Sent for review', { tone: 'success', icon: 'shield' });
        draw();
      } catch (err) { error.textContent = t(err.message); }
    });
  }
  try { ({ application } = await api.get('api/kyc')); } catch (err) { slot.innerHTML = card(`<p class="text-sm text-muted-foreground">${esc(t(err.message))}</p>`); return; }
  if (slot.isConnected) draw();
}
