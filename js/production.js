// @ts-check
// A real server with demo mode off (GET /api/health says demoMode: false) shows only real things.
// The built-in sample catalogue in data.js (prices, listings, providers, buyers, pools, trips, a sample FPO,
// sample weather and alerts, the sample sign-in people) is emptied in place, so every page that reads it shows an
// empty state ("no recent data") instead of an invented figure. The GitHub Pages demo has no server, and a demo
// server says demoMode: true; neither is touched.
import { api } from './api.js';
import * as D from './data.js';

/** True when a Kisan Mitra server answered and it is not in demo mode. */
export function productionMode() {
  return api.online && !api.demoMode;
}

const EMPTY_LISTS = ['AVAILABLE_LOTS', 'POOLS', 'SHARED_TRIPS', 'STORAGE_FACILITIES', 'TRANSPORT_PROVIDERS', 'BUYERS', 'FARMER_SUPPLIERS',
  'FPO_MEMBER_LOTS', 'ALERTS', 'LOTS', 'ORDERS'];

let applied = false;

/** Empties the sample catalogue. Safe to call more than once. Returns whether it changed anything. */
export function applyProductionMode() {
  if (!productionMode() || applied) return false;
  applied = true;
  const d = /** @type {Record<string, any>} */ (D);
  for (const name of EMPTY_LISTS) if (Array.isArray(d[name])) d[name].length = 0;
  // Crop names and units are structure, not data; their prices, trend and outlook are samples.
  for (const c of d.COMMODITIES) Object.assign(c, { trend: [], days: [], mandis: [], forecast: null, forecastNote: '', bestWindow: '' });
  // The sample FPO: a name, a member count and a "+9% gain" that no one measured.
  Object.assign(d.FPO_INFO, { name: '', members: 0, pooled: '', bargainGain: '', benefits: d.FPO_INFO.benefits });
  // Sample weather and its alerts: shown only before a real forecast loads, and a made-up forecast is worse than none.
  Object.assign(d.WEATHER_FALLBACK, { temp: null, condition: '', humidity: null, wind: null, rainChance: null, feelsLike: null, daily: [], alerts: [], tips: [] });
  for (const samples of [d.SEED_BIDS, d.LOT_OPTIONS]) for (const key of Object.keys(samples || {})) delete samples[key];
  // The stand-in people the app fills a profile from when a field is missing: a made-up phone number, FPO or temperature is not the user's.
  const blank = { name: '', fullName: '', location: '', weather: null, phone: '', memberSince: '' };
  Object.assign(d.DEFAULT_FARMER, blank, { fpo: '' });
  Object.assign(d.DEFAULT_BUYER, blank, { company: '', verified: false, reliability: 0 });
  Object.assign(d.DEFAULT_FPO_OPERATOR, blank, { fpo: '', designation: '' });
  return true;
}
