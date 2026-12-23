// @ts-check
// The crop suggestions page.
import * as D from '../data.js';
import { t, names, sampleText } from '../i18n.js';
import { icon } from '../icons.js';
import { store } from '../store.js';
import { esc, inr } from '../util.js';
import { card, cropBadge, currentFarmer, navigateTo, pageWrap, sectionHead, trendBadge, wireLocateButton } from './shared.js';
import { emptyHtml } from './states.js';

/* ---------------- NEXT-SEASON CROP SUGGESTIONS (soil + location) ---------------- */

export function renderCropSuggestions() {
  const farmer = currentFarmer();
  const currentSeason = D.currentCropSeason();
  const nextSeason = D.CROP_SEASONS[currentSeason].next;
  const soil = D.soilForLocation(farmer.location);
  const suggestions = D.CROP_PLAN[nextSeason] || [];

  function suggestionCard(s) {
    const bestMatch = s.soils.includes(soil.type);
    const commodity = D.COMMODITIES.find((c) => c.name === s.name);
    return `
      <div class="card p-4 ${bestMatch ? 'border-primary/50' : ''}">
        <div class="flex items-center gap-3">
          ${cropBadge(s.name, 'w-12 h-12', 'w-6 h-6')}
          <div class="flex-1 min-w-0">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="font-bold">${esc(t(s.name))}</span>
              ${bestMatch
                ? `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary text-primary-foreground">${icon('badgeCheck', 'w-3 h-3')}${t('Best Match for Your Soil')}</span>`
                : `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-muted text-muted-foreground">${t('Also Suitable')}</span>`}
            </div>
            <p class="text-xs text-muted-foreground mt-1">${esc(sampleText(s.note))}</p>
          </div>
        </div>
        ${commodity?.mandis.length ? `
        <div class="flex items-center justify-between mt-3 bg-primary-light rounded-xl p-2.5">
          <div class="text-xs">
            <div class="text-muted-foreground">${t('Current market price')}</div>
            <div class="font-extrabold text-primary">${inr(commodity.mandis[0].price)}/${t(commodity.unit)}</div>
          </div>
          ${trendBadge(commodity.forecast)}
        </div>` : ''}
        ${commodity ? `
        <a href="#/market/${commodity.id}" class="mt-2 inline-flex items-center gap-1 text-xs font-bold text-primary">${icon('chevronRight', 'w-3.5 h-3.5')}${t('View market details')}</a>` : ''}
      </div>`;
  }

  const html = pageWrap(`
    ${sectionHead('Suggested Crops for Next Season', 'Based on your soil type, location and the coming season, with live market context')}
    <div class="px-4 md:px-6">
      ${card(`
        <div class="flex items-start justify-between gap-3 flex-wrap">
          <div class="flex items-start gap-2">
            ${icon('pin', 'w-4 h-4 text-primary mt-0.5')}
            <div>
              <div class="font-bold text-sm" id="csug-location">${esc(names(farmer.location))}</div>
              <div class="text-xs text-primary font-semibold" id="csug-soil">${esc(sampleText(soil.type))}</div>
            </div>
          </div>
          <button id="csug-locate" class="text-xs font-bold text-primary shrink-0">${t('Update Location')}</button>
        </div>
        <p class="text-xs text-muted-foreground mt-2" id="csug-soil-note">${esc(sampleText(soil.note))}</p>
      `)}
    </div>
    <div class="px-4 md:px-6 mt-4">
      <div class="bg-primary-light rounded-xl p-3 flex items-center gap-2">
        ${icon('calendar', 'w-4 h-4 text-primary shrink-0')}
        <div class="text-sm"><b class="text-primary">${t('Next Season')}: ${esc(t(nextSeason))}</b> <span class="text-muted-foreground">(${esc(t(D.CROP_SEASONS[nextSeason].months))})</span></div>
      </div>
    </div>
    <div class="px-4 md:px-6 mt-4 space-y-3" id="csug-list">
      ${suggestions.length ? suggestions.map(suggestionCard).join('') : emptyHtml(t('No suggestions available for this season yet.'))}
    </div>
  `);

  function mount(root) {
    wireLocateButton(root.querySelector('#csug-locate'), ({ location }) => {
      store.updateUser({ location });
      navigateTo('#/crop-suggestions', true);
    });
  }

  return { html, mount };
}
