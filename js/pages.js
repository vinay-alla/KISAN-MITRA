// @ts-check
// The route table. Each page lives in its own module under ./pages/ and is fetched when it is first opened (the service worker has
// all of them in its cache soon after the first visit, so this costs a moment once, and nothing offline).
import { currentLangCode } from './i18n.js';
import { store } from './store.js';

/** @typedef {{ html: string, mount?: (root: any) => void }} Page */

/** @type {Record<string, () => Promise<Record<string, any>>>} */
const FILES = {
  'admin': () => import('./pages/admin.js'),
  'alerts': () => import('./pages/alerts.js'),
  'assistant': () => import('./pages/assistant.js'),
  'buyer-browse': () => import('./pages/buyer-browse.js'),
  'buyer-home': () => import('./pages/buyer-home.js'),
  'buyer-offers': () => import('./pages/buyer-offers.js'),
  'buyer-suppliers': () => import('./pages/buyer-suppliers.js'),
  'buyers': () => import('./pages/buyers.js'),
  'chats': () => import('./pages/chats.js'),
  'contracts': () => import('./pages/contracts.js'),
  'crop-health': () => import('./pages/crop-health.js'),
  'crop-suggestions': () => import('./pages/crop-suggestions.js'),
  'demands': () => import('./pages/demands.js'),
  'earnings': () => import('./pages/earnings.js'),
  'fpo': () => import('./pages/fpo.js'),
  'fpo-home': () => import('./pages/fpo-home.js'),
  'fpo-members': () => import('./pages/fpo-members.js'),
  'grievances': () => import('./pages/grievances.js'),
  'history': () => import('./pages/history.js'),
  'home': () => import('./pages/home.js'),
  'legal': () => import('./pages/legal.js'),
  'login': () => import('./pages/login.js'),
  'logistics': () => import('./pages/logistics.js'),
  'lot-detail': () => import('./pages/lot-detail.js'),
  'lots': () => import('./pages/lots.js'),
  'market': () => import('./pages/market.js'),
  'orders': () => import('./pages/orders.js'),
  'profile': () => import('./pages/profile.js'),
  'quality': () => import('./pages/quality.js'),
  'weather': () => import('./pages/weather.js'),
  'welcome': () => import('./pages/welcome.js'),
};
/** @type {Record<string, Record<string, any>>} */
const loaded = {};

/** A page: the module it is in, and the function that draws it. */
const page = (/** @type {string} */ file, /** @type {string} */ render) => ({ file, render });
const HOME = { buyer: page('buyer-home', 'renderBuyerHome'), fpo_operator: page('fpo-home', 'renderFpoOperatorHome'), farmer: page('home', 'renderHome') };

/** @type {Record<string, { file: string, render: string } | (() => { file: string, render: string })>} */
const TABLE = {
  '/': () => HOME[/** @type {keyof typeof HOME} */ (store.get().user?.role)] || HOME.farmer,
  '/login': page('login', 'renderLogin'),
  '/welcome': page('welcome', 'renderWelcome'),
  '/privacy': page('legal', 'renderPrivacy'),
  '/terms': page('legal', 'renderTerms'),
  '/market': page('market', 'renderMarket'),
  '/lots': page('lots', 'renderLots'),
  '/orders': page('orders', 'renderOrders'),
  '/profile': page('profile', 'renderProfile'),
  '/buyers': page('buyers', 'renderBuyers'),
  '/fpo': page('fpo', 'renderFPO'),
  '/quality-check': page('quality', 'renderQualityCheck'),
  '/assistant': page('assistant', 'renderAssistant'),
  '/browse': page('buyer-browse', 'renderBrowseLots'),
  '/offers': page('buyer-offers', 'renderMyOffers'),
  '/farmers': page('buyer-suppliers', 'renderFarmerSuppliers'),
  '/logistics': page('logistics', 'renderLogistics'),
  '/weather': page('weather', 'renderWeather'),
  '/history': page('history', 'renderHistory'),
  '/crop-suggestions': page('crop-suggestions', 'renderCropSuggestions'),
  '/fpo-members': page('fpo-members', 'renderFpoMembers'),
  '/grievances': page('grievances', 'renderGrievances'),
  '/demands': page('demands', 'renderDemands'),
  '/alerts': page('alerts', 'renderAlerts'),
  '/chats': page('chats', 'renderChats'),
  '/contracts': page('contracts', 'renderContracts'),
  '/earnings': page('earnings', 'renderEarnings'),
  '/crop-health': page('crop-health', 'renderCropHealth'),
  '/admin': page('admin', 'renderAdmin'),
};

// Pages with something in the address after them: '/lots/LOT-1042'.
/** @type {Record<string, { file: string, render: string }>} */
const DETAIL = {
  '/admin/': page('admin', 'renderAdmin'),
  '/contracts/': page('contracts', 'renderContract'),
  '/chats/': page('chats', 'renderChat'),
  '/lots/': page('lot-detail', 'renderLotDetail'),
  '/market/': page('market', 'renderMarket'),
};

const detailPrefix = (/** @type {string} */ path) => Object.keys(DETAIL).find((p) => path.startsWith(p));
/** @returns {{ file: string, render: string } | null} */
function pageOf(/** @type {string} */ path) {
  const entry = TABLE[path];
  if (entry) return typeof entry === 'function' ? entry() : entry;
  const prefix = detailPrefix(path);
  return prefix ? DETAIL[prefix] : null;
}

/** False while something this address needs has still to be fetched. */
export function pageReady(/** @type {string} */ path) {
  const file = pageOf(path)?.file;
  if (!file) return true;                        // an unknown address: the router sends it to the home page
  return Boolean(loaded[file]) && (loaded[file].textReady?.(currentLangCode()) ?? true);
}

/** Fetches what this address needs. Rejects when it cannot be fetched (no connection). */
export async function loadPage(/** @type {string} */ path) {
  const file = pageOf(path)?.file;
  if (!file) return;
  const module = loaded[file] || await FILES[file]();
  await module.loadText?.(currentLangCode());
  loaded[file] = module;
}

/** @type {Record<string, () => Page>} Path to page, for addresses that are fixed. Call loadPage(path) first. */
export const ROUTES = Object.fromEntries(Object.keys(TABLE).map((path) => [path, () => {
  const { file, render } = /** @type {{ file: string, render: string }} */ (pageOf(path));
  return loaded[file][render]();
}]));

/** @returns {Page | null} */
export function renderDynamic(/** @type {string} */ path) {
  const prefix = detailPrefix(path);
  if (!prefix) return null;
  return loaded[DETAIL[prefix].file][DETAIL[prefix].render](path.slice(prefix.length));
}
