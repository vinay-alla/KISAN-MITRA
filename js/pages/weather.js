// @ts-check
// The weather page.
import * as D from '../data.js';
import { t, tf } from '../i18n.js';
import { esc } from '../util.js';
import { icon } from '../icons.js';
import { productionMode } from '../production.js';
import { toast } from '../ui.js';
import { badgeTone, card, fetchFullWeather, pageWrap, sectionHead, wireLocateButton } from './shared.js';
import { emptyHtml, errorHtml, loadingHtml } from './states.js';

/* ---------------- WEATHER FORECAST ---------------- */

export function renderWeather() {
  const html = pageWrap(`
    ${sectionHead('Weather Forecast', 'Live temperature, rainfall and farming-specific weather alerts')}
    <div class="px-4 md:px-6 mb-4">
      <button id="weather-locate" class="w-full flex items-center justify-center gap-1.5 text-sm font-bold text-primary border border-primary/30 rounded-xl py-2.5 hover:bg-primary-light transition">${icon('pin', 'w-4 h-4')}${t('Use my current location')}</button>
    </div>
    <div class="px-4 md:px-6" id="weather-body"></div>
  `);

  const num = (v, unit) => (v == null ? '—' : `${v}${unit}`);

  function body(w) {
    return `
      ${card(`
        <div class="flex items-center justify-between">
          <div>
            <div class="text-4xl font-extrabold text-gradient-primary font-display">${num(w.temp, '°C')}</div>
            <div class="text-sm font-semibold text-muted-foreground mt-1">${esc(t(w.condition))}</div>
            <div class="text-xs text-muted-foreground mt-0.5">${esc(tf('Feels like {value}', { value: num(w.feelsLike, '°C') }))}</div>
          </div>
          <div class="text-primary">${icon(w.conditionIcon, 'w-16 h-16')}</div>
        </div>
        <div class="grid grid-cols-3 gap-2 mt-4">
          <div class="bg-muted rounded-xl p-2.5 text-center"><div class="text-[10px] text-muted-foreground font-semibold">${t('Humidity')}</div><div class="font-bold text-sm mt-0.5">${num(w.humidity, '%')}</div></div>
          <div class="bg-muted rounded-xl p-2.5 text-center"><div class="text-[10px] text-muted-foreground font-semibold">${t('Wind')}</div><div class="font-bold text-sm mt-0.5">${num(w.wind, ` ${t('km/h')}`)}</div></div>
          <div class="bg-sky-light rounded-xl p-2.5 text-center"><div class="text-[10px] text-sky font-semibold">${t('Rain Chance')}</div><div class="font-bold text-sm mt-0.5 text-sky">${num(w.rainChance, '%')}</div></div>
        </div>
      `)}

      <h3 class="font-extrabold mt-6 mb-3">${t('5-Day Forecast')}</h3>
      <div class="flex gap-2 overflow-x-auto pb-1 -mx-4 px-4 md:mx-0 md:px-0">
        ${w.daily.map((d) => `
          <div class="card p-3 text-center shrink-0 w-[92px]">
            <div class="text-xs font-bold">${t(d.day)}</div>
            <div class="text-primary flex justify-center my-1.5">${icon(d.icon, 'w-6 h-6')}</div>
            <div class="text-sm font-extrabold">${d.max}°</div>
            <div class="text-xs text-muted-foreground">${d.min}°</div>
            <div class="text-[10px] text-sky font-semibold mt-1">${icon('droplet', 'w-3 h-3 inline')} ${d.rain}%</div>
          </div>`).join('')}
      </div>

      ${(w.alerts || D.WEATHER_FALLBACK.alerts).length ? `<h3 class="font-extrabold mt-6 mb-3">${t('Weather Alerts')}</h3>` : ''}
      <div class="space-y-2">
        ${(w.alerts || D.WEATHER_FALLBACK.alerts).map((a) => card(`
          <div class="flex items-start gap-2.5">
            ${icon('alert', `w-4 h-4 mt-0.5 shrink-0 ${a.level === 'HIGH' ? 'text-destructive' : 'text-accent'}`)}
            <div>
              <div class="flex items-center gap-2 flex-wrap"><span class="font-bold text-sm">${esc(t(a.title))}</span><span class="text-[10px] font-bold px-2 py-0.5 rounded-full border ${badgeTone(a.level)}">${esc(t(a.level))}</span></div>
              <p class="text-xs text-muted-foreground mt-1">${esc(t(a.desc))}</p>
            </div>
          </div>`, 'p-3')).join('')}
      </div>

      ${D.WEATHER_FALLBACK.tips.length ? `<h3 class="font-extrabold mt-6 mb-3">${t('🌾 Farming Tips')}</h3>` : ''}
      <div class="space-y-2">
        ${D.WEATHER_FALLBACK.tips.map((tp) => card(`
          <div class="flex items-start gap-3">
            <span class="text-xl shrink-0">${tp.icon}</span>
            <div><div class="font-bold text-sm">${esc(t(tp.title))}</div><p class="text-xs text-muted-foreground mt-0.5">${esc(t(tp.desc))}</p></div>
          </div>`, 'p-3')).join('')}
      </div>
    `;
  }

  function mount(root) {
    const bodyEl = root.querySelector('#weather-body');
    // Real server, demo mode off: no sample forecast. The page stays empty until a real one is loaded for the farmer's location.
    const start = () => { bodyEl.innerHTML = productionMode() ? emptyHtml(t('Weather is shown for your location. Use the location button above to load it.'), { iconName: 'cloud' }) : body(D.WEATHER_FALLBACK); };
    async function load(lat, lon) {
      bodyEl.innerHTML = loadingHtml();
      try {
        const w = await fetchFullWeather(lat, lon);
        bodyEl.innerHTML = body({ ...w, alerts: D.WEATHER_FALLBACK.alerts });
      } catch {
        start();
        if (!productionMode()) { toast('Could not load live weather — showing default forecast.', { tone: 'error', icon: 'cloud' }); return; }
        bodyEl.innerHTML = errorHtml(t('Could not load live weather.'));
        bodyEl.querySelector('[data-retry]')?.addEventListener('click', () => load(lat, lon));
      }
    }
    start();
    wireLocateButton(root.querySelector('#weather-locate'), ({ lat, lon }) => load(lat, lon));
  }

  return { html, mount };
}
