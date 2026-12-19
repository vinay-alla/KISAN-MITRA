// @ts-check
// "Speak to create a lot": say or type a sentence, check what was understood, then save.
import { api } from '../api.js';
import * as D from '../data.js';
import { currentLangCode, t, tf, names } from '../i18n.js';
import { icon } from '../icons.js';
import { LANGS } from '../langs.js';
import { listenError, stopSpeaking } from '../speech.js';
import { isRemote } from '../remote.js';
import { store } from '../store.js';
import { closeModal, openModal, toast } from '../ui.js';
import { esc, newId, toNumber } from '../util.js';
import { parseLot, toQuintals } from '../voice-lot.js';
import { currentFarmer, findLot, SPEECH_LOCALE } from './shared.js';

const GRADES = ['Premium Quality', 'Grade A', 'Grade B'];
const LANGUAGES = LANGS.map((l) => [l.code, l.name]);
const UNIT_NAMES = { kg: 'kg', tonne: 'tonnes' };
const field = 'w-full border rounded-xl px-3 py-2.5 bg-background mt-1';
const labelClass = 'block text-xs font-bold text-muted-foreground mt-3';

// Today where the phone is, as YYYY-MM-DD (not UTC: at 1 a.m. in India it is already tomorrow).
export const localDay = (now = new Date()) => `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;

const usesClaude = () => isRemote() && api.ai;

// Claude when the server has a key, otherwise (or if that fails) the rules on this phone.
export async function readLot(sentence, today = localDay()) {
  if (usesClaude()) {
    try {
      const r = await api.post('api/ai/parse-lot', { text: sentence });
      return { fields: r.fields, source: 'claude', failed: false };
    } catch {
      return { fields: parseLot(sentence, today), source: 'rules', failed: true };
    }
  }
  return { fields: parseLot(sentence, today), source: 'rules', failed: false };
}

// The editable check screen. Anything not understood is left empty and marked, never filled with a guess.
export function confirmHtml(heard, result, profileLocation = '') {
  const f = result.fields;
  const quintals = f.quantity ? toQuintals(f.quantity, f.unit || 'quintal') : '';
  const border = (found) => (found ? 'border-border' : 'border-accent border-2');
  const source = result.source === 'claude' ? t('Read by Claude AI. Check every field before saving.')
    : result.failed ? t('Claude could not be reached, so simple rules on this phone read this. Check every field.')
      : t('Read on this phone with simple rules. Check every field.');
  return `
    <p class="text-xs text-muted-foreground">${esc(tf('Heard: "{text}"', { text: heard }))}</p>
    <p class="text-xs font-semibold mt-1">${source}</p>
    ${!f.crop || !f.quantity || !f.grade ? `<p class="text-xs bg-accent/20 text-accent-foreground rounded-xl px-3 py-2 mt-2">${t('Fill in the marked fields: they were not understood.')}</p>` : ''}
    <label for="vc-crop" class="${labelClass}">${t('Crop')}</label>
    <select id="vc-crop" class="${field} ${border(f.crop)}"><option value="">${t('Choose')}</option>${D.COMMODITIES.map((c) => `<option value="${esc(c.name)}"${c.name === f.crop ? ' selected' : ''}>${esc(t(c.name))}</option>`).join('')}</select>
    <label for="vc-qty" class="${labelClass}">${t('Quantity (Quintals)')}</label>
    <input id="vc-qty" type="number" inputmode="decimal" min="0" step="any" value="${esc(quintals)}" class="${field} ${border(f.quantity)}" />
    ${f.quantity && UNIT_NAMES[f.unit] ? `<p class="text-[10px] text-muted-foreground mt-1">${esc(tf('You said {quantity} {unit}, which is {quintals} quintals.', { quantity: f.quantity, unit: t(UNIT_NAMES[f.unit]), quintals }))}</p>` : ''}
    <label for="vc-grade" class="${labelClass}">${t('Grade')}</label>
    <select id="vc-grade" class="${field} ${border(f.grade)}"><option value="">${t('Choose')}</option>${GRADES.map((g) => `<option value="${g}"${g === f.grade ? ' selected' : ''}>${esc(t(g))}</option>`).join('')}</select>
    <label for="vc-date" class="${labelClass}">${t('Ready date')}</label>
    <input id="vc-date" type="date" value="${/^\d{4}-\d{2}-\d{2}$/.test(f.readyDate || '') ? f.readyDate : ''}" class="${field} border-border" />
    <label for="vc-location" class="${labelClass}">${t('Location')}</label>
    <input id="vc-location" maxlength="80" value="${esc(f.location || profileLocation)}" class="${field} border-border" />
    <p id="vc-error" class="text-xs text-destructive font-semibold min-h-[1rem] mt-1 mb-2" role="alert"></p>
    <div class="flex gap-2">
      <button type="button" id="vc-back" class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Back')}</button>
      <button type="submit" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Save lot')}</button>
    </div>`;
}

/** @param {{ onSaved?: () => void }} [options] */
export function openVoiceLot({ onSaved } = {}) {
  const Recognition = typeof window !== 'undefined' && (window.SpeechRecognition || window.webkitSpeechRecognition);
  const current = currentLangCode();
  let recognition = null;
  const stop = () => { try { recognition?.abort(); } catch { /* already stopped */ } recognition = null; };

  openModal(`
    <div class="p-5">
      <h3 class="font-extrabold text-lg mb-1">${t('Speak to create a lot')}</h3>
      <form id="vl-say" novalidate>
        <p class="text-xs text-muted-foreground">${t('For example: "50 quintal onion, grade A, ready on Monday, Lasalgaon"')}</p>
        <label for="vl-lang" class="${labelClass}">${t('Language you will speak')}</label>
        <select id="vl-lang" class="${field} border-border">${LANGUAGES.map(([code, name]) => `<option value="${code}"${code === current ? ' selected' : ''}>${name}</option>`).join('')}</select>
        ${Recognition
    ? `<button type="button" id="vl-mic" class="mt-3 w-full flex items-center justify-center gap-2 bg-primary/10 text-primary font-bold py-3 rounded-xl">${icon('mic', 'w-5 h-5')}<span id="vl-mic-label">${t('Tap and speak')}</span></button>`
    : `<p class="text-xs bg-accent/20 text-accent-foreground rounded-xl px-3 py-2 mt-3">${t('This browser cannot listen. Type the sentence instead.')}</p>`}
        <label for="vl-text" class="${labelClass}">${t('Your sentence')}</label>
        <textarea id="vl-text" rows="3" maxlength="300" class="${field} border-border"></textarea>
        <p class="text-[10px] text-muted-foreground mt-1">${Recognition ? t('Your browser may send the audio to its maker to turn it into text.') : ''} ${usesClaude() ? t('The words are sent to Claude to read the details. Do not say names or phone numbers.') : t('The words are read on this phone.')}</p>
        <p id="vl-error" class="text-xs text-destructive font-semibold min-h-[1rem] mt-1 mb-2" role="alert"></p>
        <div class="flex gap-2">
          <button type="button" data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
          <button type="submit" class="flex-1 bg-primary text-primary-foreground rounded-xl py-2.5 font-semibold">${t('Read details')}</button>
        </div>
      </form>
      <form id="vl-confirm" class="hidden" novalidate></form>
    </div>`, {
    onMount: (m) => {
      const say = m.querySelector('#vl-say');
      const confirm = m.querySelector('#vl-confirm');
      const input = m.querySelector('#vl-text');
      const error = m.querySelector('#vl-error');
      const micLabel = m.querySelector('#vl-mic-label');
      m.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', stop));

      m.querySelector('#vl-mic')?.addEventListener('click', () => {
        stop();
        stopSpeaking();
        error.textContent = '';
        const rec = new Recognition();
        recognition = rec;
        rec.lang = SPEECH_LOCALE[m.querySelector('#vl-lang').value] || 'en-IN';
        rec.interimResults = true;
        rec.maxAlternatives = 1;
        rec.onresult = (e) => { input.value = Array.from(e.results, (r) => r[0].transcript).join(' ').slice(0, 300); };
        rec.onerror = (e) => {
          const message = e.error === 'no-speech' ? 'Could not hear that. Try again, or type it.' : listenError(e.error);
          if (message) error.textContent = t(message);
        };
        rec.onend = () => { micLabel.textContent = t('Tap and speak'); };
        try { rec.start(); micLabel.textContent = t('Listening… speak now'); } catch { error.textContent = t('Could not hear that. Try again, or type it.'); }
      });

      say.addEventListener('submit', async (e) => {
        e.preventDefault();
        stop();
        const heard = input.value.trim();
        if (heard.length < 3) { error.textContent = t('Say or type what you want to sell.'); return; }
        const button = say.querySelector('button[type="submit"]');
        button.disabled = true;
        const result = await readLot(heard);
        button.disabled = false;
        if (!confirm.isConnected) return;       // the dialog was closed while waiting
        confirm.innerHTML = confirmHtml(heard, result, currentFarmer().location);
        say.classList.add('hidden');
        confirm.classList.remove('hidden');
        confirm.querySelector('#vc-back').addEventListener('click', () => { confirm.classList.add('hidden'); say.classList.remove('hidden'); });
      });

      confirm.addEventListener('submit', (e) => {
        e.preventDefault();
        const err = confirm.querySelector('#vc-error');
        const crop = confirm.querySelector('#vc-crop').value;
        const quantity = toNumber(confirm.querySelector('#vc-qty').value, 0);
        const grade = confirm.querySelector('#vc-grade').value;
        const date = confirm.querySelector('#vc-date').value;
        if (!crop) { err.textContent = t('Choose the crop.'); return; }
        if (!(quantity > 0) || quantity > 100000) { err.textContent = t('Enter a quantity between 1 and 100,000 quintals.'); return; }
        if (!grade) { err.textContent = t('Choose the grade.'); return; }
        let id;
        do { id = newId('LOT'); } while (findLot(id));
        store.createLot({
          id, crop, quantity, unit: 'Quintals', grade,
          location: confirm.querySelector('#vc-location').value.trim().slice(0, 80) || currentFarmer().location,
          harvestDate: date ? new Date(date).toDateString().slice(4) : 'Not set',
          status: 'Recommendation Ready',
        });
        closeModal();
        toast('Lot created! Analyzing best market options…', { tone: 'success', icon: 'package' });
        onSaved?.();
      });
    },
  });
}
