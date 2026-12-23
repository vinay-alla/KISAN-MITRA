// @ts-check
// The buyer suppliers page.
import * as D from '../data.js';
import { t, names, sampleText } from '../i18n.js';
import { icon } from '../icons.js';
import { esc } from '../util.js';
import { navigateTo, pageWrap, sectionHead, stars } from './shared.js';
import { emptyHtml } from './states.js';

/* ---------------- BUYER: VERIFIED FARMERS & FPOS ---------------- */

export function renderFarmerSuppliers() {
  const html = pageWrap(`
    ${sectionHead('Verified Farmers & FPOs', 'Reliable sources matched to what you source')}
    <div class="px-4 md:px-6 space-y-3" id="suppliers-list">
      ${D.FARMER_SUPPLIERS.map((s) => `
        <div class="card p-4">
          <div class="flex items-start justify-between gap-2">
            <div>
              <div class="flex items-center gap-2 flex-wrap">
                <span class="font-bold">${esc(names(s.name))}</span>
                ${s.verified ? `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary/10 text-primary">${icon('badgeCheck', 'w-3 h-3')}${t('Verified')}</span>` : `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-destructive/10 text-destructive">${t('Unverified')}</span>`}
              </div>
              <div class="text-xs text-muted-foreground mt-0.5">${esc(sampleText(s.type))}${s.members ? ` · ${esc(sampleText(`${s.members} members`))}` : ''}</div>
              <div class="mt-1">${stars(s.reliability)} <span class="text-xs text-muted-foreground">${t('reliability')}</span></div>
            </div>
          </div>
          <div class="flex gap-1.5 flex-wrap mt-2">${s.crops.map((c) => `<span class="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-muted text-muted-foreground">${esc(t(c))}</span>`).join('')}</div>
          <div class="text-xs text-muted-foreground mt-2">${t('Volume:')} <b class="text-foreground">${esc(sampleText(s.volume))}</b></div>
          <button data-view="${esc(s.name)}" class="w-full mt-3 border border-primary text-primary text-sm font-bold py-2 rounded-lg hover:bg-primary-light transition">${t('View Their Lots')}</button>
        </div>`).join('') || emptyHtml(t('No verified farmers or FPOs are listed yet.'), { iconName: 'users', always: true, detail: t('Farmers’ lots are under Browse Lots.') })}
    </div>
  `);

  function mount(root) {
    root.querySelectorAll('[data-view]').forEach((btn) => btn.addEventListener('click', () => {
      sessionStorage.setItem('km:browse-farmer', btn.dataset.view);
      navigateTo('#/browse', true);
    }));
  }

  return { html, mount };
}
