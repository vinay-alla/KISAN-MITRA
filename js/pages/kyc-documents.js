// @ts-check
// The photos and scans attached to a KYC application: the applicant's own list with an upload box, and the admin's viewer.
import { api } from '../api.js';
import { t, tf } from '../i18n.js';
import { toast } from '../ui.js';
import { esc } from '../util.js';

export const KINDS = [['pan', 'PAN card'], ['gstin', 'GST certificate'], ['fssai', 'FSSAI licence'], ['registration', 'FPO registration certificate'], ['other', 'Other document']];
export const kindLabel = (kind) => (KINDS.find(([k]) => k === kind) || [kind, kind])[1];
const kb = (bytes) => `${Math.max(1, Math.round(bytes / 1000))} KB`;

/** The list of what has been attached, and the box for attaching more. `locked`: the application is approved, so documents stay as they are. */
export function documentsHtml(docs, { maxBytes = 1_000_000, maxDocuments = 6 } = {}, locked = false) {
  const list = docs.length
    ? `<ul class="mt-2 space-y-1">${docs.map((d) => `
        <li class="flex items-center justify-between gap-2 text-xs bg-muted rounded-lg px-3 py-2">
          <span class="min-w-0 truncate"><b>${esc(t(kindLabel(d.kind)))}</b> · ${esc(d.filename)} · ${kb(d.size)}</span>
          ${locked ? '' : `<button type="button" data-doc-remove="${Number(d.id)}" class="font-bold text-destructive shrink-0">${t('Remove')}</button>`}
        </li>`).join('')}</ul>`
    : `<p class="text-xs text-muted-foreground mt-2">${t('No documents attached yet.')}</p>`;
  const room = !locked && docs.length < maxDocuments;
  return `<div id="kyc-docs-box" class="mt-3 pt-3 border-t border-border">
    <b class="text-sm">${t('Documents')}</b>
    <p class="text-xs text-muted-foreground mt-1">${esc(tf('Attach a clear photo or scan (JPEG, PNG or PDF, up to {kb} KB each). Only admins can see it.', { kb: Math.round(maxBytes / 1000) }))}</p>
    ${list}
    ${room ? `<div class="flex gap-2 mt-2">
      <select id="kyc-doc-kind" aria-label="${esc(t('Document type'))}" class="border border-border rounded-xl px-2 py-2 bg-background text-xs">${KINDS.map(([k, label]) => `<option value="${k}">${esc(t(label))}</option>`).join('')}</select>
      <label class="flex-1 text-center text-xs font-bold bg-primary/10 text-primary rounded-xl py-2 cursor-pointer">${t('Attach a file')}
        <input id="kyc-doc-file" type="file" accept="image/jpeg,image/png,application/pdf" class="sr-only" /></label>
    </div>` : ''}
    <p id="kyc-doc-error" class="text-xs text-destructive font-semibold min-h-[1rem] mt-1" role="alert"></p>
  </div>`;
}

/** A photo from a phone camera is several MB; shrink it until it fits (a PDF cannot be shrunk here). Resolves to base64 and a name, or throws a message. */
export async function prepareFile(file, maxBytes) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  if (bytes.length <= maxBytes) return { filename: file.name, data: toBase64(bytes) };
  if (!/^image\/(jpeg|png)$/.test(file.type)) throw new Error(tf('This file is larger than {kb} KB. Scan it at a lower quality.', { kb: Math.round(maxBytes / 1000) }));
  const bitmap = await createImageBitmap(file);
  let scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
  for (let quality = 0.85; quality >= 0.4; quality -= 0.15, scale *= 0.8) {
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality));
    if (blob && blob.size <= maxBytes) return { filename: file.name.replace(/\.\w+$/, '') + '.jpg', data: toBase64(new Uint8Array(await blob.arrayBuffer())) };
  }
  throw new Error(tf('This file is larger than {kb} KB. Scan it at a lower quality.', { kb: Math.round(maxBytes / 1000) }));
}

function toBase64(bytes) {
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

/** Draws the box into `slot` and wires it. `locked()` says whether the application is approved. */
export async function mountDocuments(slot, locked = () => false) {
  let state = { documents: [], maxBytes: 1_000_000, maxDocuments: 6 };
  async function load() {
    try { state = await api.get('api/kyc/documents'); } catch (err) { slot.innerHTML = `<p class="text-xs text-muted-foreground mt-2">${esc(t(err.message))}</p>`; return false; }
    return true;
  }
  async function draw() {
    if (!slot.isConnected) return;
    slot.innerHTML = documentsHtml(state.documents, state, locked());
    const error = slot.querySelector('#kyc-doc-error');
    slot.querySelectorAll('[data-doc-remove]').forEach((b) => b.addEventListener('click', async () => {
      try { await api.del(`api/kyc/documents/${b.dataset.docRemove}`); if (await load()) draw(); } catch (err) { error.textContent = t(err.message); }
    }));
    slot.querySelector('#kyc-doc-file')?.addEventListener('change', async (e) => {
      const input = /** @type {HTMLInputElement} */ (e.currentTarget);
      const file = input.files?.[0];
      if (!file) return;
      error.textContent = '';
      try {
        const { filename, data } = await prepareFile(file, state.maxBytes);
        await api.post('api/kyc/documents', { kind: slot.querySelector('#kyc-doc-kind').value, filename, data });
        toast('Document attached', { tone: 'success', icon: 'shield' });
        if (await load()) draw();
      } catch (err) { error.textContent = t(err.message); input.value = ''; }
    });
  }
  if (await load()) draw();
  return { reload: async () => { if (await load()) draw(); } };
}

/** For an admin: the documents of one application, fetched one at a time (each look is written to the audit log). */
export async function adminDocumentsHtml(userId) {
  const { documents } = await api.get(`api/admin/kyc/${Number(userId)}/documents`);
  if (!documents.length) return `<p class="text-sm text-muted-foreground">${t('No documents attached yet.')}</p>`;
  const parts = [];
  for (const d of documents) {
    const { data } = await api.get(`api/admin/kyc/documents/${Number(d.id)}`);
    const src = `data:${d.contentType};base64,${data}`;
    const heading = `<div class="text-xs font-bold mb-1">${esc(t(kindLabel(d.kind)))} · ${esc(d.filename)} · ${kb(d.size)}</div>`;
    parts.push(d.contentType === 'application/pdf'
      ? `${heading}<a href="${src}" download="${esc(d.filename)}" class="text-xs font-bold text-primary underline">${t('Download the PDF')}</a>`
      : `${heading}<img src="${src}" alt="${esc(kindLabel(d.kind))}" class="w-full rounded-lg border border-border" />`);
  }
  return `<div class="space-y-4">${parts.join('')}</div>`;
}
