// @ts-check
// Prices farmers say they got (api/price-reports): cached briefly, fetched only with a backend.
import { api } from './api.js';
import { isRemote } from './remote.js';

const FRESH_MS = 60_000;
/** @type {Map<string, {at: number, data: any}>} */
const cache = new Map();

export const reportsFor = (crop) => cache.get(crop)?.data || null;

export async function loadReports(crop, { force = false } = {}) {
  if (!isRemote()) return null;
  const hit = cache.get(crop);
  if (hit && !force && Date.now() - hit.at < FRESH_MS) return hit.data;
  try {
    const data = await api.get(`api/price-reports?crop=${encodeURIComponent(crop)}`);
    cache.set(crop, { at: Date.now(), data });
    return data;
  } catch {
    return hit ? hit.data : null;     // the last good answer beats nothing
  }
}

export function clearReports() { cache.clear(); }
