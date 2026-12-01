// @ts-check
// Price forecasts from the backend (precomputed by ml/, served at api/forecast).
//
// Without a backend, with no forecast file, or with data that has gone stale, forecastFor() returns
// null and the app uses its rule-of-thumb advice instead.
import { api } from './api.js';

// When a crop has several mandis, prefer the ones closest to the app's home region (Nashik).
const MANDI_ORDER = ['Nashik APMC', 'Lasalgaon Mandi', 'Pimpalgaon Market', 'Niphad Mandi', 'Pune Market Yard', 'Malegaon Mandi', 'Amravati Mandi'];

let current = null;   // usable for advice
let outdated = null;  // old data: may be shown, clearly labelled, but never drives advice

export function setForecasts(doc) {
  const readable = doc && doc.available && Array.isArray(doc.series) ? doc : null;
  current = readable && !readable.stale ? readable : null;
  outdated = readable && readable.stale ? readable : null;
}

export async function loadForecasts() {
  if (!api.online) { setForecasts(null); return false; }   // stale forecasts are fetched too, to be shown as such
  try { setForecasts(await api.get('api/forecast', { auth: false })); } catch { setForecasts(null); }
  return current !== null || outdated !== null;
}

const rank = (mandi) => { const i = MANDI_ORDER.indexOf(mandi); return i < 0 ? MANDI_ORDER.length : i; };

// The series to show for a crop: one where the model beat the simple guesses, if any, else a baseline.
function pick(doc, cropName) {
  if (!doc) return null;
  const mine = doc.series.filter((s) => s.crop === cropName && Array.isArray(s.points) && s.points.length);
  if (!mine.length) return null;
  mine.sort((a, b) => (a.method === 'model' ? 0 : 1) - (b.method === 'model' ? 0 : 1) || rank(a.mandi) - rank(b.mandi));
  return { ...mine[0], dataThrough: doc.dataThrough, source: doc.source };
}

export const forecastFor = (cropName) => pick(current, cropName);
export const outdatedForecastFor = (cropName) => pick(outdated, cropName);
