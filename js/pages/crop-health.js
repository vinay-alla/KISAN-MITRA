// @ts-check
// Check crop health: send a leaf or plant photo, see what might be wrong and what to do first.
import { api } from '../api.js';
import * as D from '../data.js';
import { t } from '../i18n.js';
import { icon } from '../icons.js';
import { isRemote } from '../remote.js';
import { toast } from '../ui.js';
import { esc } from '../util.js';
import { card, compactImageDataUrl, pageWrap, sectionHead, uploadBox, wireUpload } from './shared.js';

const CROPS = D.COMMODITIES.map((c) => c.name);
const IMAGE = /^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/]+=*$/;
const KCC_PHONE = '18001801551';               // Kisan Call Centre (toll free)
const KVK_PORTAL = 'https://kvk.icar.gov.in/'; // ICAR directory of Krishi Vigyan Kendras
const CONFIDENCE = { low: 'Low confidence', medium: 'Medium confidence', high: 'High confidence' };
const day = (iso) => (Number.isNaN(Date.parse(iso)) ? '' : new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }));

// The example used when there is no server at all (the static demo).
export function demoCheck(crop) {
  return {
    crop, source: 'demo', thumbnail: null,
    result: {
      issueId: 'unsure', issue: t('Example only: your photo was not analysed'), confidence: 'low',
      symptoms: [t('Brown spots on older leaves (an example, not from your photo)')],
      firstSteps: [t('Remove badly affected leaves and show a sample to your Krishi Vigyan Kendra before spraying anything.')],
      kvk: t('Contact your Krishi Vigyan Kendra if it spreads, covers much of the field, or before using any chemical.'),
    },
  };
}

const list = (items) => `<ul class="mt-1 space-y-1">${(items || []).map((x) => `<li class="flex gap-2 text-sm"><span class="text-primary">•</span><span>${esc(x)}</span></li>`).join('')}</ul>`;
const heading = (text) => `<h3 class="text-xs font-bold text-muted-foreground uppercase mt-3">${t(text)}</h3>`;

// One result. The "not a diagnosis" note is part of it, so it can never be shown without it.
export function resultHtml(check) {
  const r = check.result || {};
  const demo = check.source !== 'claude';
  return card(`
    ${demo ? `<p class="text-xs font-bold bg-destructive/10 text-destructive rounded-xl px-3 py-2 mb-3">${t('Demo result: AI is not set up here, so this is an example and says nothing about your plant.')}</p>` : ''}
    <div class="flex items-start justify-between gap-2">
      <div class="min-w-0">
        <div class="text-xs text-muted-foreground">${esc(t(check.crop))} · ${t('Likely issue')}</div>
        <div class="font-extrabold text-lg break-words">${esc(r.issue)}</div>
      </div>
      <span class="shrink-0 text-[10px] font-bold px-2 py-1 rounded-full bg-accent/30 text-accent-foreground">${t(CONFIDENCE[r.confidence] || CONFIDENCE.low)}</span>
    </div>
    ${heading('What can be seen')}${list(r.symptoms)}
    ${heading('Low-cost first steps')}${list(r.firstSteps)}
    ${heading('When to contact a Krishi Vigyan Kendra')}
    <p class="text-sm mt-1">${esc(r.kvk)}</p>
    <div class="flex gap-2 mt-3">
      <a href="tel:${KCC_PHONE}" class="flex-1 text-center border border-primary text-primary text-sm font-bold py-2 rounded-lg">${t('Kisan Call Centre 1800-180-1551')}</a>
      <a href="${KVK_PORTAL}" target="_blank" rel="noopener noreferrer" class="flex-1 text-center border border-border text-sm font-bold py-2 rounded-lg">${t('Find your KVK')}</a>
    </div>
    <p class="text-xs bg-muted rounded-xl px-3 py-2 mt-3 flex gap-1.5">${icon('info', 'w-3.5 h-3.5 shrink-0 mt-0.5')}<span>${t('This is not a diagnosis. One photo cannot confirm a disease or pest. Do not buy or spray any chemical on the strength of this alone.')}</span></p>`);
}

export function historyItemHtml(check) {
  return `<li class="border-b border-border last:border-0 py-2">
    <div class="flex items-center gap-3">
      ${check.thumbnail && IMAGE.test(check.thumbnail) ? `<img src="${check.thumbnail}" alt="" class="w-12 h-12 rounded-lg object-cover shrink-0" />` : `<span class="w-12 h-12 rounded-lg bg-muted flex items-center justify-center shrink-0">${icon('leaf', 'w-5 h-5 text-muted-foreground')}</span>`}
      <button type="button" data-open="${Number(check.id)}" class="flex-1 min-w-0 text-left">
        <div class="text-sm font-bold truncate">${esc(check.result?.issue)}</div>
        <div class="text-[10px] text-muted-foreground">${esc(t(check.crop))} · ${esc(day(check.at))}${check.source !== 'claude' ? ` · ${t('Demo')}` : ''}</div>
      </button>
      <button type="button" data-remove="${Number(check.id)}" aria-label="${esc(t('Delete'))}" class="shrink-0 text-destructive p-2">${icon('x', 'w-4 h-4')}</button>
    </div>
  </li>`;
}

export function renderCropHealth() {
  const html = pageWrap(`
    ${sectionHead('Check Crop Health', 'A photo of a leaf or plant: what might be wrong and what to do first')}
    <div class="px-4 md:px-6">
      <label for="ch-crop" class="block text-xs font-bold text-muted-foreground">${t('Crop')}</label>
      <select id="ch-crop" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3">${CROPS.map((c) => `<option value="${esc(c)}">${esc(t(c))}</option>`).join('')}</select>
      <div id="ch-upload">${uploadBox('ch-file', t('Photo of the affected leaf or plant'), t('Take it close up, in daylight, with the problem in the middle.'))}</div>
      <p class="text-[10px] text-muted-foreground mt-2" id="ch-privacy"></p>
    </div>
    <div class="px-4 md:px-6 mt-4" id="ch-result" aria-live="polite"></div>
    <div class="px-4 md:px-6 mt-5" id="ch-history"></div>
  `);

  function mount(root) {
    const resultBox = root.querySelector('#ch-result');
    const historyBox = root.querySelector('#ch-history');
    root.querySelector('#ch-privacy').textContent = isRemote() && api.ai
      ? t('The photo is sent to Claude to be looked at and is not kept; a small copy is saved in your history. Keep faces and name boards out of it.')
      : '';
    let checks = [];

    function drawHistory() {
      if (!isRemote()) { historyBox.innerHTML = `<p class="text-xs text-muted-foreground">${t('History is saved when the app is connected to the Kisan Mitra server.')}</p>`; return; }
      historyBox.innerHTML = `<h2 class="font-extrabold mb-2">${t('Your earlier checks')}</h2>${card(checks.length
        ? `<ul>${checks.map(historyItemHtml).join('')}</ul>`
        : `<p class="text-sm text-muted-foreground">${t('Nothing yet.')}</p>`)}`;
      historyBox.querySelectorAll('[data-open]').forEach((b) => b.addEventListener('click', () => {
        const check = checks.find((c) => c.id === Number(b.dataset.open));
        if (!check) return;
        resultBox.innerHTML = resultHtml(check);
        resultBox.scrollIntoView({ block: 'start' });
      }));
      historyBox.querySelectorAll('[data-remove]').forEach((b) => b.addEventListener('click', async () => {
        if (!window.confirm(t('Delete this check?'))) return;
        try { await api.del(`api/crop-health/${Number(b.dataset.remove)}`); await load(); } catch (e) { toast(e.message, { tone: 'error' }); }
      }));
    }

    async function load() {
      if (isRemote()) {
        try { checks = (await api.get('api/crop-health')).checks; } catch { /* keep what we have */ }
      }
      if (historyBox.isConnected) drawHistory();
    }

    const input = wireUpload(root.querySelector('#ch-upload'), 'ch-file');
    input.addEventListener('change', async () => {
      const file = input.files?.[0];
      input.value = '';
      if (!file) return;
      if (!file.type.startsWith('image/')) { toast('Please choose an image file.', { tone: 'error', icon: 'camera' }); return; }
      const crop = root.querySelector('#ch-crop').value;
      resultBox.innerHTML = card(`<div class="flex items-center gap-2 text-primary font-semibold text-sm"><span class="spinner inline-block w-4 h-4 border-2 border-primary border-t-transparent rounded-full"></span>${t('Looking at the photo…')}</div>`);
      if (!isRemote()) { resultBox.innerHTML = resultHtml(demoCheck(crop)); return; }
      try {
        // Redrawn through a canvas: smaller, and without the location data phone photos carry.
        const image = await compactImageDataUrl(file, 1000, 0.8);
        const thumbnail = await compactImageDataUrl(file, 160, 0.6);
        if (!image?.startsWith('data:image/jpeg') || !thumbnail?.startsWith('data:image/jpeg')) throw new Error(t('This photo could not be read. Try another one.'));
        const { check } = await api.post('api/crop-health', { crop, image, thumbnail });
        if (resultBox.isConnected) resultBox.innerHTML = resultHtml(check);
        await load();
      } catch (e) {
        if (resultBox.isConnected) resultBox.innerHTML = card(`<p class="text-sm font-semibold text-destructive">${esc(t(e.message))}</p>`);
      }
    });

    drawHistory();
    load();
  }

  return { html, mount };
}
