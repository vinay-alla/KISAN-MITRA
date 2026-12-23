// @ts-check
// The buyers page.
import * as D from '../data.js';
import { t, tf, names, sampleText } from '../i18n.js';
import { icon } from '../icons.js';
import { toast } from '../ui.js';
import { esc } from '../util.js';
import { openBuyerVerification, pageWrap, stars } from './shared.js';
import { emptyHtml } from './states.js';

/* ---------------- VERIFIED BUYERS ---------------- */

export function renderBuyers() {
  const crops = ['All', ...new Set(D.COMMODITIES.map((c) => c.name))];
  const html = `<div class="page-photo-bg" style="background-image:url('./assets/buyers-hero.jpg')"></div>` + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6 pb-2">
      <h1 class="font-display text-2xl md:text-3xl font-extrabold text-white drop-shadow-md">${t('Verified Buyers')}</h1>
      <p class="text-white/90 mt-1 drop-shadow">${t('Reliable buyers matched to your crops, with trust scores')}</p>
    </div>
    <div class="px-4 md:px-6 flex gap-2 flex-wrap mb-4">
      ${crops.map((c, i) => `<button data-crop="${c}" class="crop-btn text-xs font-bold px-3 py-1.5 rounded-full border shadow-soft ${i === 0 ? 'bg-primary text-primary-foreground border-primary' : 'bg-white/95 backdrop-blur border-border text-muted-foreground'}">${t(c)}</button>`).join('')}
    </div>
    <div class="px-4 md:px-6 space-y-3" id="buyers-list"></div>
  `);

  function buyerHtml(b) {
    return `
      <div class="card p-4">
        <div class="flex items-start justify-between gap-2">
          <div>
            <div class="flex items-center gap-2 flex-wrap">
              <span class="font-bold">${esc(names(b.name))}</span>
              ${b.verified ? `<span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary/10 text-primary">${icon('badgeCheck', 'w-3 h-3')}${t('Verified')}</span>` : `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-destructive/10 text-destructive">${t('Unverified')}</span>`}
            </div>
            <div class="text-xs text-muted-foreground mt-0.5">${esc(sampleText(b.type))} · ${esc(sampleText(b.distance))}</div>
            <div class="mt-1">${stars(b.reliability)} <span class="text-xs text-muted-foreground">${t('reliability')}</span></div>
          </div>
          <span class="text-[10px] font-bold px-2 py-1 rounded-full bg-accent/20 text-accent-foreground shrink-0">${esc(sampleText(b.tag))}</span>
        </div>
        <div class="flex gap-1.5 flex-wrap mt-2">${b.crops.map((c) => `<span class="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-muted text-muted-foreground">${esc(t(c))}</span>`).join('')}</div>
        <div class="flex items-center justify-between text-xs text-muted-foreground mt-2">
          <span>${t('Volume:')} <b class="text-foreground">${esc(sampleText(b.volume))}</b></span>
          <span>${t('Payment:')} <b class="text-foreground">${esc(sampleText(b.payment))}</b></span>
        </div>
        ${b.type === 'Processor' ? `
        <div class="flex items-center gap-1.5 text-[11px] font-semibold text-sky mt-2">
          ${icon('shield', 'w-3.5 h-3.5 shrink-0')}${t('Processor — full offer verified, not just quoted price')}
        </div>` : ''}
        <div class="flex gap-2 mt-3">
          <button data-verify="${b.id}" class="flex-1 border border-border text-sm font-bold py-2 rounded-lg hover:bg-muted transition">${t('View Verification')}</button>
          <button data-quote="${esc(b.name)}" class="flex-1 bg-primary text-primary-foreground text-sm font-bold py-2 rounded-lg hover:opacity-90 transition">${t('Request Quote')}</button>
        </div>
      </div>`;
  }

  function mount(root) {
    let crop = 'All';
    const list = root.querySelector('#buyers-list');
    function render() {
      const items = D.BUYERS.filter((b) => crop === 'All' || b.crops.includes(crop));
      list.innerHTML = items.map(buyerHtml).join('') || emptyHtml(D.BUYERS.length ? t('No buyers for this crop yet.') : t('No verified buyers are listed yet.'), { iconName: 'users', always: true });
      list.querySelectorAll('[data-quote]').forEach((btn) => btn.addEventListener('click', () => toast(tf('Quote request sent to {name}', { name: names(btn.dataset.quote) }), { tone: 'success', icon: 'checkCircle' })));
      list.querySelectorAll('[data-verify]').forEach((btn) => btn.addEventListener('click', () => openBuyerVerification(D.BUYERS.find((b) => b.id === btn.dataset.verify))));
    }
    root.querySelectorAll('.crop-btn').forEach((b) => b.addEventListener('click', () => {
      crop = b.dataset.crop;
      root.querySelectorAll('.crop-btn').forEach((x) => x.className = `crop-btn text-xs font-bold px-3 py-1.5 rounded-full border shadow-soft ${x === b ? 'bg-primary text-primary-foreground border-primary' : 'bg-white/95 backdrop-blur border-border text-muted-foreground'}`);
      render();
    }));
    render();
  }

  return { html, mount };
}
