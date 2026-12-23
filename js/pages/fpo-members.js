// @ts-check
// The fpo members page.
import * as D from '../data.js';
import { t, tf, names, dateText } from '../i18n.js';
import { esc } from '../util.js';
import { card, cropBadge, fpoLotStatusTone, pageWrap } from './shared.js';
import { emptyHtml } from './states.js';

/* ---------------- FPO OPERATOR: MEMBERS & POOLED LOTS ---------------- */

export function renderFpoMembers() {
  const F = D.FPO_INFO;
  const crops = ['All', ...new Set(D.FPO_MEMBER_LOTS.map((m) => m.crop))];
  const totalVolume = D.FPO_MEMBER_LOTS.reduce((s, m) => s + m.quantity, 0);
  const html = `<div class="page-photo-bg" style="background-image:url('./assets/members-hero.jpg')"></div>` + pageWrap(`
    <div class="relative z-10 px-4 md:px-6 pt-6 pb-2">
      <h1 class="font-display text-2xl md:text-3xl font-extrabold text-white drop-shadow-md">${t('Members & Pooled Lots')}</h1>
      <p class="text-white/90 mt-1 drop-shadow">${t('Every member farmer and what they have contributed to this FPO')}</p>
    </div>
    <div class="px-4 md:px-6 grid grid-cols-3 gap-3 mb-4 mt-3">
      ${[[F.members || '—', 'Members'], [totalVolume, 'Total Qtl'], [new Set(D.FPO_MEMBER_LOTS.map((m) => m.farmer)).size, 'Active Contributors']].map(([v, l]) => card(`<div class="text-center"><div class="text-lg font-extrabold text-primary">${v}</div><div class="text-[10px] text-muted-foreground font-semibold mt-0.5">${t(l)}</div></div>`)).join('')}
    </div>
    <div class="px-4 md:px-6 flex gap-2 flex-wrap mb-4">
      ${crops.map((c, i) => `<button data-crop="${c}" class="crop-btn text-xs font-bold px-3 py-1.5 rounded-full border shadow-soft ${i === 0 ? 'bg-primary text-primary-foreground border-primary' : 'bg-white/95 backdrop-blur border-border text-muted-foreground'}">${t(c)}</button>`).join('')}
    </div>
    <div class="px-4 md:px-6 space-y-3" id="members-list"></div>
  `);

  function memberHtml(m) {
    return `
      <div class="card p-4 flex items-center gap-3">
        ${cropBadge(m.crop)}
        <div class="flex-1 min-w-0">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="font-bold">${esc(names(m.farmer))}</span>
            <span class="text-[10px] font-bold px-2 py-0.5 rounded-full ${fpoLotStatusTone(m.status)}">${esc(t(m.status))}</span>
          </div>
          <div class="text-xs text-muted-foreground">${esc(t(m.crop))} · ${m.quantity} ${esc(t(m.unit))} · ${esc(t(m.grade))}</div>
          <div class="text-xs text-muted-foreground">${m.id} · ${esc(tf('Pooled {date}', { date: dateText(m.pooledDate) }))}</div>
        </div>
      </div>`;
  }

  function mount(root) {
    let crop = 'All';
    const list = root.querySelector('#members-list');
    function render() {
      const items = D.FPO_MEMBER_LOTS.filter((m) => crop === 'All' || m.crop === crop);
      list.innerHTML = items.map(memberHtml).join('') || emptyHtml(D.FPO_MEMBER_LOTS.length ? t('No pooled lots for this crop yet.') : t('No member lots have been pooled yet.'), { iconName: 'users', always: true });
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
