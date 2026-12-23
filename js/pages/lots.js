// @ts-check
// The lots page.
import * as D from '../data.js';
import { t, tf, names, dateText } from '../i18n.js';
import { icon } from '../icons.js';
import { allLots } from '../remote.js';
import { store } from '../store.js';
import { closeModal, openModal, toast } from '../ui.js';
import { esc, newId, toNumber } from '../util.js';
import { openVoiceLot } from './voice-lot.js';
import { compactImageDataUrl, cropBadge, currentFarmer, effectiveStatus, findLot, pageWrap, statusTone, validLotDraft } from './shared.js';
import { syncedEmptyHtml } from './states.js';

export function renderLots() {
  const html = `<div class="page-photo-bg" style="background-image:url('./assets/lots-hero.jpg')"></div>` + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6 pb-2">
      <h1 class="font-display text-2xl md:text-3xl font-extrabold text-white drop-shadow-md">${t('My Lots')}</h1>
      <p class="text-white/90 mt-1 drop-shadow">${t('Manage your produce lots and sale recommendations')}</p>
    </div>
    <div class="px-4 md:px-6 mt-4 mb-4">
      <button id="new-lot" class="w-full inline-flex items-center justify-center gap-1.5 bg-primary text-primary-foreground font-bold py-3 rounded-xl hover:opacity-90 transition shadow-soft">${icon('plus', 'w-4 h-4')}${t('Create New Lot')}</button>
      <button id="voice-lot" class="mt-2 w-full inline-flex items-center justify-center gap-1.5 bg-card border border-primary text-primary font-bold py-3 rounded-xl hover:bg-primary-light transition">${icon('mic', 'w-4 h-4')}${t('Speak to create a lot')}</button>
    </div>
    <div class="px-4 md:px-6 space-y-3" id="lots-list"></div>
  `);

  function lotHtml(lot) {
    const status = effectiveStatus(lot);
    return `
      <a href="#/lots/${lot.id}" class="card p-4 flex items-center gap-3 hover:border-primary transition">
        ${cropBadge(lot.crop, 'w-12 h-12', 'w-6 h-6', lot.userPhoto)}
        <div class="flex-1 min-w-0">
          <div class="flex items-center justify-between gap-2">
            <span class="font-bold">${esc(t(lot.crop))}</span>
            <span class="text-[10px] font-bold px-2 py-1 rounded-full ${statusTone(status)}">${esc(t(status))}</span>
          </div>
          <div class="text-xs text-muted-foreground">${lot.quantity} ${esc(t(lot.unit))} · ${esc(t(lot.grade))}</div>
          <div class="text-xs text-muted-foreground">${lot.id} · ${esc(tf('Harvest {date}', { date: dateText(lot.harvestDate) }))}</div>
        </div>
        ${icon('chevronRight', 'w-4 h-4 text-muted-foreground shrink-0')}
      </a>`;
  }

  function mount(root) {
    const list = root.querySelector('#lots-list');
    function render() {
      const all = allLots();
      list.innerHTML = all.map(lotHtml).join('') || syncedEmptyHtml(t('You have no lots yet.'), { detail: t('Add what you have harvested to see buyers, prices and your best net return.') });
    }
    render();

    // A draft from the assistant: open the form pre-filled. (Deferred: the router closes dialogs after mounting.)
    let draft = null;
    try { draft = JSON.parse(sessionStorage.getItem('km:draft-lot') || 'null'); } catch { /* ignore a malformed draft */ }
    sessionStorage.removeItem('km:draft-lot');
    if (validLotDraft(draft)) {
      setTimeout(() => {
        root.querySelector('#new-lot')?.click();
        const set = (id, value) => { const field = document.querySelector(id); if (field) field.value = value; };
        set('#nl-crop', draft.crop);
        set('#nl-qty', draft.quantity);
        set('#nl-grade', draft.grade);
        toast(t('Draft from the assistant — check it, then press Create Lot.'), { icon: 'message' });
      }, 0);
    }
    root.querySelector('#voice-lot').addEventListener('click', () => openVoiceLot({ onSaved: render }));
    root.querySelector('#new-lot').addEventListener('click', () => {
      openModal(`
        <div class="p-5">
          <h3 class="font-extrabold text-lg mb-3">${t('Create New Lot')}</h3>
          <label class="text-xs font-bold text-muted-foreground">${t('Crop')}</label>
          <select id="nl-crop" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3">
            ${D.COMMODITIES.map((c) => `<option value="${esc(c.name)}">${esc(t(c.name))}</option>`).join('')}
          </select>
          <label class="text-xs font-bold text-muted-foreground">${t('Quantity (Quintals)')}</label>
          <input id="nl-qty" type="number" value="10" min="1" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3" />
          <label class="text-xs font-bold text-muted-foreground">${t('Grade')}</label>
          <select id="nl-grade" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3">
            <option value="Premium Quality">${t('Premium Quality')}</option><option value="Grade A">${t('Grade A')}</option><option value="Grade B">${t('Grade B')}</option>
          </select>
          <label class="text-xs font-bold text-muted-foreground">${t('Harvest Date')}</label>
          <input id="nl-date" type="date" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3" />
          <label class="text-xs font-bold text-muted-foreground">${t('Location')}</label>
          <input id="nl-location" value="${esc(currentFarmer().location)}" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1 mb-3" />
          <label class="text-xs font-bold text-muted-foreground">${t('Photo (optional)')}</label>
          <div class="mt-1 mb-4">
            <button type="button" id="nl-photo-btn" class="w-full flex items-center justify-center gap-1.5 border border-dashed border-border rounded-xl py-3 text-sm font-bold text-muted-foreground hover:border-primary hover:text-primary transition">${icon('camera', 'w-4 h-4')}${t('Add a photo of the produce')}</button>
            <input type="file" accept="image/*" id="nl-photo-input" class="hidden" />
            <img id="nl-photo-preview" class="hidden w-full max-h-32 object-cover rounded-xl mt-2" />
          </div>
          <p class="text-xs text-destructive font-semibold min-h-[1rem] mb-2" data-form-error role="alert"></p>
          <div class="flex gap-2">
            <button data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
            <button id="create-lot-submit" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Create Lot')}</button>
          </div>
        </div>`, {
        onMount: (m) => {
          let photoUrl = null;
          const photoBtn = m.querySelector('#nl-photo-btn');
          const photoInput = m.querySelector('#nl-photo-input');
          const photoPreview = m.querySelector('#nl-photo-preview');
          photoBtn.addEventListener('click', () => photoInput.click());
          photoInput.addEventListener('change', async () => {
            const file = photoInput.files[0];
            if (!file) return;
            if (!file.type.startsWith('image/')) { toast('Please choose an image file.', { tone: 'error', icon: 'camera' }); return; }
            const compact = await compactImageDataUrl(file);
            if (!compact) { toast('That photo is too large to store. Try a smaller one.', { tone: 'error', icon: 'camera' }); return; }
            photoUrl = compact;
            photoPreview.src = photoUrl;
            photoPreview.classList.remove('hidden');
            photoBtn.innerHTML = `${icon('checkCircle', 'w-4 h-4')}${t('Photo added')}`;
          });

          m.querySelector('#create-lot-submit').addEventListener('click', () => {
            const crop = m.querySelector('#nl-crop').value;
            const qty = toNumber(m.querySelector('#nl-qty').value, 0);
            const grade = m.querySelector('#nl-grade').value;
            const date = m.querySelector('#nl-date').value;
            const location = m.querySelector('#nl-location').value.trim().slice(0, 80) || currentFarmer().location;
            if (!(qty > 0) || qty > 100000) { m.querySelector('[data-form-error]').textContent = t('Enter a quantity between 1 and 100,000 quintals.'); m.querySelector('#nl-qty').focus(); return; }
            let id;
            do { id = newId('LOT'); } while (findLot(id));
            const newLot = {
              id, crop, quantity: qty, unit: 'Quintals', grade, location,
              harvestDate: date ? new Date(date).toDateString().slice(4) : 'Not set',
              status: 'Recommendation Ready',
              ...(photoUrl ? { userPhoto: photoUrl } : {}),
            };
            store.createLot(newLot);
            closeModal();
            toast('Lot created! Analyzing best market options…', { tone: 'success', icon: 'package' });
            render();
          });
        },
      });
    });
  }

  return { html, mount };
}
