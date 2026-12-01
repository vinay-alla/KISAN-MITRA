// Price forecasts from the backend (precomputed by ml/, served at api/forecast).
//
// Without a backend, with no forecast file, or with data that has gone stale, forecastFor() returns
// null and the app uses its rule-of-thumb advice instead.
import { api } from './api.js';

// When a crop has several mandis, prefer the ones closest to the app's home region (Nashik).
const MANDI_ORDER = ['Nashik APMC', 'Lasalgaon Mandi', 'Pimpalgaon Market', 'Niphad Mandi', 'Pune Market Yard', 'Malegaon Mandi', 'Amravati Mandi'];

let current = null;

export function setForecasts(doc) {
  current = doc && doc.available && !doc.stale && Array.isArray(doc.series) ? doc : null;
}

export async function loadForecasts() {
  if (!api.online || !api.forecast) { setForecasts(null); return false; }
  try { setForecasts(await api.get('api/forecast', { auth: false })); } catch { setForecasts(null); }
  return current !== null;
}

const rank = (mandi) => { const i = MANDI_ORDER.indexOf(mandi); return i < 0 ? MANDI_ORDER.length : i; };

// The series to show for a crop: one where the model beat the simple guesses, if any, else a baseline.
export function forecastFor(cropName) {
  if (!current) return null;
  const mine = current.series.filter((s) => s.crop === cropName && Array.isArray(s.points) && s.points.length);
  if (!mine.length) return null;
  mine.sort((a, b) => (a.method === 'model' ? 0 : 1) - (b.method === 'model' ? 0 : 1) || rank(a.mandi) - rank(b.mandi));
  return { ...mine[0], dataThrough: current.dataThrough, source: current.source };
}
