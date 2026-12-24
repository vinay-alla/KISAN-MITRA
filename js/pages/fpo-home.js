// @ts-check
// The fpo home page.
import * as D from '../data.js';
import { greet, t, names, sampleText } from '../i18n.js';
import { icon } from '../icons.js';
import { esc } from '../util.js';
import { card, cropBadge, currentFpoOperator, fpoLotStatusTone, pageWrap } from './shared.js';
import { emptyHtml } from './states.js';

export function renderFpoOperatorHome() {
  const op = currentFpoOperator();
  const F = D.FPO_INFO;
  const memberLots = D.FPO_MEMBER_LOTS;
  const pooledVolume = memberLots.filter((m) => m.status !== 'Sold').reduce((s, m) => s + m.quantity, 0);
  const html = `<div class="page-photo-bg"></div>` + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6 flex items-start justify-between">
      <div>
        <h1 class="font-display text-2xl font-extrabold text-white drop-shadow-md">${greet(op.name)}</h1>
        <div class="text-xs text-white/90 font-semibold mt-0.5 drop-shadow">${esc(sampleText(op.designation))} · ${esc(names(F.name || op.fpo))}</div>
        <div class="inline-flex items-center gap-1.5 text-white/90 text-sm font-semibold mt-1 drop-shadow">${icon('pin', 'w-4 h-4')}${esc(names(op.location))}</div>
      </div>
      <div class="text-right bg-white/85 backdrop-blur rounded-xl px-2.5 py-1.5 shadow-soft shrink-0">
        <div class="text-xl font-extrabold text-primary">${op.weather == null ? '—' : `${op.weather}°C`}</div>
        <div class="text-[10px] text-muted-foreground font-semibold">${t('Live')}</div>
      </div>
    </div>

    <div class="px-4 md:px-6 mt-6 grid grid-cols-3 gap-3">
      ${[['users', F.members || '—', 'Members'], ['package', pooledVolume, 'Qtl Pooled Now'], ['trending', F.bargainGain.split(' ')[0] || '—', 'Avg. FPO Gain']].map(([ic, v, l]) => card(`
        <div class="text-center">
          <div class="flex justify-center text-primary mb-1">${icon(ic, 'w-4 h-4')}</div>
          <div class="text-lg font-extrabold">${v}</div>
          <div class="text-[10px] text-muted-foreground font-semibold">${t(l)}</div>
        </div>`)).join('')}
    </div>

    <div class="px-4 md:px-6 mt-6">
      <a href="#/buyers" class="w-full flex items-center gap-3 bg-card border border-border rounded-2xl px-4 py-3.5 shadow-soft hover:border-primary transition">
        <span class="w-9 h-9 rounded-full bg-primary text-primary-foreground flex items-center justify-center shrink-0">${icon('users', 'w-4 h-4')}</span>
        <span class="text-muted-foreground text-sm font-medium flex-1">${t('Find buyers for pooled lots')}</span>
        ${icon('chevronRight', 'w-4 h-4 text-muted-foreground')}
      </a>
    </div>

    <div class="px-4 md:px-6 mt-6 flex items-center justify-between">
      <h2 class="font-display text-lg font-extrabold text-white drop-shadow-md">${t('Recently Pooled Lots')}</h2>
      <a href="#/fpo-members" class="text-xs font-bold text-white bg-primary/70 backdrop-blur px-2.5 py-1 rounded-full">${t('View All')}</a>
    </div>
    <div class="px-4 md:px-6 mt-2 space-y-3">
      ${memberLots.slice(0, 4).map((m) => `
        <div class="card p-4 flex items-center gap-3">
          ${cropBadge(m.crop)}
          <div class="flex-1 min-w-0">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="font-bold">${esc(names(m.farmer))}</span>
              <span class="text-[10px] font-bold px-2 py-0.5 rounded-full ${fpoLotStatusTone(m.status)}">${esc(t(m.status))}</span>
            </div>
            <div class="text-xs text-muted-foreground">${esc(t(m.crop))} · ${m.quantity} ${esc(t(m.unit))} · ${esc(t(m.grade))}</div>
          </div>
        </div>`).join('') || emptyHtml(t('No member lots have been pooled yet.'), { iconName: 'users', always: true })}
    </div>

    <div class="px-4 md:px-6 mt-6">
      <h2 class="font-display text-lg font-extrabold text-white drop-shadow-md mb-2">${t('🔔 Market Alerts')}</h2>
      <div class="space-y-3">
        ${D.ALERTS.slice(0, 2).map((a) => card(`
          <div class="flex items-start gap-3">
            ${icon('alert', `w-5 h-5 mt-0.5 ${a.level === 'HIGH' ? 'text-destructive' : a.level === 'MEDIUM' ? 'text-accent' : 'text-muted-foreground'}`)}
            <div class="flex-1 min-w-0">
              <div class="font-bold text-sm">${esc(t(a.title))}</div>
              <p class="text-sm text-muted-foreground mt-1">${esc(t(a.desc))}</p>
            </div>
          </div>`)).join('') || emptyHtml(t('No market alerts right now.'), { iconName: 'bell', always: true })}
      </div>
    </div>
  `);

  return { html };
}
