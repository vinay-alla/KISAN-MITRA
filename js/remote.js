// @ts-check
// Backend sync: mirrors the signed-in user's data between the local store and the server.
//
// Local-first: every action updates the store immediately (so the UI never waits), then this
// module sends it to the API in order. After each batch it pulls the authoritative state back,
// so server-side rules (seat limits, pool capacity, who won a bid) always win. With no backend
// — or a session that was never signed in to one — none of this runs and the app is purely local.
import { api, ApiError } from './api.js';
import { store, onStoreAction } from './store.js';
import { toast } from './ui.js';
import * as D from './data.js';
import { disablePush } from './push.js';
import { applyProductionMode } from './production.js';

const POLL_MS = 60000;   // safety net only: the live stream below is the primary channel
const FIRST_PAINT_MS = 500;      // how long the first page waits for the account's data before it opens without it
let pullTimer = null;
let pollTimer = null;
let started = false;

// "Remote mode" = a backend is reachable AND this session belongs to a server account.
export const isRemote = () => api.online && !!api.token && !!store.get().user;

/* ---------- data accessors that respect the mode (server data replaces the built-in samples) ---------- */

function dedupe(list) {
  const seen = new Set();
  return list.filter((x) => x && !seen.has(x.id) && seen.add(x.id));
}
export function allLots() {
  const mine = store.get().lots || [];
  return isRemote() ? mine : dedupe([...mine, ...D.LOTS]);
}
export function allOrders() {
  const mine = store.get().orders || [];
  return isRemote() ? dedupe(mine) : dedupe([...mine, ...D.ORDERS]);
}
// Lots buyers can bid on: the built-in samples plus every real farmer's open lots.
export function marketLots() {
  return isRemote() ? [...D.AVAILABLE_LOTS, ...(store.get().remote.marketLots || [])] : D.AVAILABLE_LOTS;
}
// Pools / trips with the live totals other people's actions have produced.
export function livePools() {
  const others = store.get().remote.poolOthers || {};
  return D.POOLS.map((p) => (isRemote() && others[p.id] != null ? { ...p, pooledQty: others[p.id] } : p));
}
export function liveTrips() {
  const others = store.get().remote.tripOthers || {};
  return D.SHARED_TRIPS.map((t) => (isRemote() && others[t.id] != null ? { ...t, bookedQtl: others[t.id] } : t));
}

/* ---------- pulling ---------- */

// notify=true is for background polls: if someone else's action changed what we show, tell the app to
// re-render. Pulls that follow our own writes stay quiet — the page already shows the optimistic result.
export async function pull({ notify = false } = {}) {
  if (!isRemote()) return;
  if (busy()) {                           // never let the server's older view overwrite changes it has not seen yet
    if (!synced && !flushing) setPhase('error');
    return;
  }
  const before = signature();
  if (phase === 'idle') setPhase('loading');      // a retry in the background leaves "could not load" standing until it succeeds
  const who = store.get().user?.id;
  let snap;
  for (let tries = 0; ; tries += 1) {
    const changes = api.changes;
    try { snap = await api.get('api/sync'); } catch (e) { if (store.get().user?.id === who) setPhase('error'); throw e; }
    if (store.get().user?.id !== who) return;           // someone else signed in while this was on its way
    if (busy()) { schedulePull(1500); return; }         // a change was made meanwhile and is still being sent
    if (api.changes === changes || tries === 2) break;  // something was saved after the server read its copy: ask again
  }
  const unreadBefore = store.get().remote.unreadChats;
  store.applyServerState(snap);
  if (store.get().remote.unreadChats !== unreadBefore) emit('km:unread');
  setPhase('ready');
  if (notify && signature() !== before) emit('km:synced');
}

// Has this account's data arrived since the page opened? Screens say "loading", "nothing here" or "could not load" from this.
/** @typedef {'idle' | 'loading' | 'ready' | 'error'} SyncPhase */
/** @type {SyncPhase} */
let phase = 'idle';
let synced = false;
export const syncPhase = () => phase;
export const hasSynced = () => synced;
/** @param {SyncPhase} next */
function setPhase(next) {
  if (next === phase) return;
  const first = !synced;            // what the screens show changes only until the first copy is here
  phase = next;
  if (next === 'ready') synced = true;
  if (next === 'idle') synced = false;
  emit('km:sync-state', { phase, first });
}

// What a page could be showing that someone else's action may have changed.
function signature() {
  const s = store.get();
  return JSON.stringify([s.offers, s.orders, s.grievances, s.lotStatus, s.remote, s.sharedTripBookings, s.poolContributions, s.lots]);
}

function schedulePull(delay = 150) {
  clearTimeout(pullTimer);
  pullTimer = setTimeout(() => { if (!busy()) pull().catch(() => {}); else schedulePull(1500); }, delay);
}

/* ---------- pushing ---------- */

const PROFILE_FIELDS = ['fullName', 'location', 'company', 'fpo', 'language', 'weather', 'designation'];

const HANDLERS = {
  'grievance:add': (g) => api.post('api/grievances', { id: g.id, type: g.type, description: g.description, ref: g.ref || '' }),
  'grievance:update': ({ id, patch }) => (patch.status ? api.post(`api/grievances/${id}/advance`) : null),
  'pool:set': ({ poolId, qty }) => api.put(`api/pools/${poolId}/contribution`, { qty }),
  'pool:clear': ({ poolId }) => api.del(`api/pools/${poolId}/contribution`),
  'trip:set': ({ tripId, booking }) => api.post(`api/trips/${tripId}/book`, { qty: booking.qty }),
  'trip:clear': ({ tripId }) => api.del(`api/trips/${tripId}/book`),
  'booking:add': (b) => api.post('api/bookings', { type: b.type, name: b.name }),
  'lot:create': (l) => api.post('api/lots', { id: l.id, crop: l.crop, quantity: l.quantity, grade: l.grade, harvestDate: l.harvestDate, location: l.location, photo: l.userPhoto }),
  'lot:update': (l) => api.patch(`api/lots/${l.id}`, { quantity: l.quantity, grade: l.grade }),
  'offer:add': (o) => api.post('api/offers', { id: o.id, lotId: o.lotId, farmerLotId: o.farmerLotId, price: o.price, quantity: o.quantity }),
  'offer:withdraw': ({ id }) => api.post(`api/offers/${id}/withdraw`),
  'offer:cancel': ({ lotId, revertStatus }) => api.post(`api/lots/${lotId}/cancel-accept`, { revertStatus }),
  'order:add': ({ order, optionId, offerId }) => api.post(`api/lots/${order.lotId}/accept`, {
    optionId: String(optionId || 'option'), offerId, orderId: order.id, buyer: order.buyer, rate: order.rate,
  }),
  'order:stage': ({ id, stage }) => api.post(`api/orders/${id}/stage`, { stage }),
  'chat:send': async ({ chatId, ...message }) => {
    const sent = await api.post(`api/chats/${chatId}/messages`, message);
    if (sent.masked) notice('Phone numbers are hidden until an order is accepted.', { icon: 'info' });
    emit('km:chat', { chatId });
    return sent;
  },
  'user:update': (patch) => {
    const body = Object.fromEntries(Object.entries(patch).filter(([k, v]) => PROFILE_FIELDS.includes(k) && v != null));
    return Object.keys(body).length ? api.patch('api/me', body) : null;
  },
};

// Entities that only exist in the built-in samples (never on the server) 404 harmlessly.
const QUIET_404 = new Set(['order:stage', 'lot:update', 'offer:cancel']);
// Creating something twice is harmless: the client chose the id, so "id already taken" means the first try
// got through and only the reply was lost.
const CREATE_TYPES = new Set(['lot:create', 'offer:add', 'grievance:add', 'order:add']);

/* ---------- the outbox: changes made on the phone that the server has not confirmed yet ---------- */
// Rural connections drop. Every change is written to local storage first and removed only once the server
// has answered, so nothing is lost while offline, and nothing is overwritten by a later sync.

const OUTBOX_KEY = 'kisanmitra:outbox:';
const MAX_SERVER_TRIES = 5;
/** @type {{type: string, payload: any, at: number, tries?: number}[]} */
let outbox = [];
let flushing = false;
let retryTimer2 = null;
let retryDelay2 = 4000;
let offlineTold = false;

const emit = (name, detail) => { if (typeof window !== 'undefined' && typeof CustomEvent === 'function') window.dispatchEvent(new CustomEvent(name, { detail })); };
const notice = (message, opts) => { if (typeof document !== 'undefined') toast(message, opts); };
const outboxKey = () => OUTBOX_KEY + (store.get().user?.id ?? 'anon');
const busy = () => flushing || outbox.length > 0;
export const outboxSize = () => outbox.length;

// False when the phone could not store it (storage full or blocked): it is then only held in memory.
function saveOutbox() {
  let saved = true;
  try { if (outbox.length) localStorage.setItem(outboxKey(), JSON.stringify(outbox)); else localStorage.removeItem(outboxKey()); } catch { saved = false; }
  emit('km:outbox', outbox.length);
  return saved;
}

// Chat messages for one conversation that the server has not confirmed yet.
export const pendingChats = (chatId) => outbox.filter((x) => x.type === 'chat:send' && x.payload.chatId === chatId)
  .map((x) => ({ clientId: x.payload.clientId, body: x.payload.body || '', quick: x.payload.quick || null, image: x.payload.image || null }));

export function refreshChatUnread(count) {
  if (store.get().remote.unreadChats === count) return;
  store.set({ remote: { ...store.get().remote, unreadChats: count } });
  emit('km:unread');
}

// Called when a user signs in or the page loads: pick up what an earlier visit did not manage to send.
export function loadOutbox() {
  try {
    const saved = JSON.parse(localStorage.getItem(outboxKey()) || '[]');
    outbox = Array.isArray(saved) ? saved.filter((x) => x && typeof x.type === 'string' && HANDLERS[x.type]) : [];
  } catch { outbox = []; }
  emit('km:outbox', outbox.length);
}

function enqueue(type, payload) {
  if (!HANDLERS[type]) return;
  outbox.push({ type, payload, at: Date.now() });
  if (!saveOutbox() && type === 'chat:send') notice('This phone is out of space: keep the app open until the message is sent.', { tone: 'error' });
  flushOutbox();
}

function retryLater() {
  clearTimeout(retryTimer2);
  retryTimer2 = setTimeout(() => flushOutbox(), retryDelay2);
  retryDelay2 = Math.min(retryDelay2 * 2, 60000);
}

// Sends the outbox in order. Stops (keeping everything) when the network or server is unavailable.
export async function flushOutbox() {
  if (flushing || !isRemote()) return;
  flushing = true;
  try {
    while (outbox.length) {
      const item = outbox[0];
      try {
        await HANDLERS[item.type](item.payload);
      } catch (err) {
        if (!(err instanceof ApiError)) {
          console.error('dropping an action that failed unexpectedly', item.type, err);
        } else if (err.status === 0) {                                  // offline: keep everything, try again later
          if (!offlineTold) { notice('You are offline. Your changes are saved on this phone and will be sent when the connection is back.', { icon: 'cloud' }); offlineTold = true; }
          retryLater();
          return;
        } else if (err.code === 'invalid_token' || err.code === 'unauthenticated') {
          return;                                                        // the session hook deals with it; keep the changes
        } else if (err.status === 429 && err.code === 'rate_limited') {   // many queued messages: wait, then carry on
          retryLater();
          return;
        } else if (err.status >= 500) {                                  // a server hiccup: a few more tries, then give up on this one
          item.tries = (item.tries || 0) + 1;
          if (item.tries < MAX_SERVER_TRIES) { saveOutbox(); retryLater(); return; }
          notice(err.message, { tone: 'error' });
        } else if (err.status === 409 && err.code === 'id_taken' && CREATE_TYPES.has(item.type)) {
          /* already applied */
        } else if (!(err.status === 404 && QUIET_404.has(item.type))) {
          notice(err.message, { tone: 'error' });                        // the server refused it: tell the user, move on
        }
      }
      outbox.shift();
      saveOutbox();
      retryDelay2 = 4000;
      offlineTold = false;
    }
  } finally {
    flushing = false;
  }
  schedulePull();      // everything is confirmed: pick up what the server decided
}

/* ---------- live stream (Server-Sent Events) ---------- */

let source = null;
let retryTimer = null;
let retryDelay = 2000;
let live = false;
let lastEventId = '';     // newest event this tab has seen; sent when reconnecting so the server can replay what was missed
export const isLive = () => live;
/** A different account (or none) must not ask for the previous one's missed events. */
export function resetLive() { lastEventId = ''; }

function setLive(on) {
  if (live === on) return;
  live = on;
  window.dispatchEvent(new CustomEvent('km:live', { detail: on }));
}

export async function connectLive() {
  disconnectLive();
  if (!isRemote() || typeof EventSource !== 'function') return;
  try {
    const { ticket } = await api.post('api/stream/ticket', {});
    // Relative URL, like every other API call (works at a domain root or behind a sub-path proxy).
    const base = (() => { try { return localStorage.getItem('kisanmitra:apiBase') || ''; } catch { return ''; } })().replace(/\/+$/, '');
    const resume = lastEventId ? `&last=${encodeURIComponent(lastEventId)}` : '';
    source = new EventSource(`${base ? base + '/' : './'}api/stream?ticket=${encodeURIComponent(ticket)}${resume}`);
  } catch {
    scheduleReconnect();
    return;
  }
  const remember = (e) => { if (e.lastEventId) lastEventId = e.lastEventId; };
  for (const type of ['market', 'pools', 'trips', 'contracts', 'resync', 'notification', 'chat']) source.addEventListener(type, remember);
  source.addEventListener('hello', () => { setLive(true); retryDelay = 2000; schedulePullNotify(0); emit('km:chat', {}); });
  // Anything another person did that we might be showing: re-read, and re-render if it changed.
  for (const type of ['market', 'pools', 'trips', 'contracts', 'resync']) source.addEventListener(type, () => schedulePullNotify());
  source.addEventListener('notification', (e) => {
    try {
      const n = JSON.parse(e.data);
      if (!(n.kind === 'chat' && n.link === location.hash)) toast(n.title, { icon: 'bell' });   // not for the chat on screen
    } catch { /* ignore malformed event */ }
    store.set({ remote: { ...store.get().remote, unread: (store.get().remote.unread || 0) + 1 } });
    window.dispatchEvent(new CustomEvent('km:unread'));
    schedulePullNotify();
  });
  // The event only says which chat changed; the page asks the server for the messages.
  source.addEventListener('chat', (e) => {
    try { emit('km:chat', { chatId: JSON.parse(e.data).chatId }); } catch { /* ignore malformed event */ }
    schedulePullNotify();
  });
  source.addEventListener('resync', () => emit('km:chat', {}));
  // EventSource retries by itself, but our one-minute ticket would be stale: reconnect with a fresh one.
  source.onerror = () => { setLive(false); disconnectLive(false); scheduleReconnect(); };
}

export function disconnectLive(clearRetry = true) {
  if (source) { source.close(); source = null; }
  if (clearRetry) clearTimeout(retryTimer);
  setLive(false);
}

function scheduleReconnect() {
  clearTimeout(retryTimer);
  retryTimer = setTimeout(() => { if (isRemote()) connectLive(); }, retryDelay);
  retryDelay = Math.min(retryDelay * 2, 30000);
}

let notifyTimer = null;
function schedulePullNotify(delay = 250) {
  clearTimeout(notifyTimer);
  notifyTimer = setTimeout(() => { if (!busy()) pull({ notify: true }).catch(() => {}); else schedulePullNotify(1500); }, delay);
}

/* ---------- lifecycle ---------- */

// Mirror store actions to the server (and the outbox). Safe to call more than once.
export function attachStore() {
  onStoreAction((type, payload) => { if (isRemote()) enqueue(type, payload); });
}

export async function initRemote() {
  if (started) return;
  started = true;
  attachStore();
  // several requests can fail at once: sign out (and say why) only while there is still a session to end
  api.onUnauthorized((err) => { if (api.token) endSession(err.code === 'account_suspended' ? 'suspended' : true); });
  await api.detect();
  applyProductionMode();     // a real server with demo mode off: no sample data on screen
  if (isRemote()) {
    connectLive();
    loadOutbox();
    const first = flushOutbox().then(() => pull()).catch((e) => { if (!(e instanceof ApiError) || e.status !== 401) console.error('initial sync failed', e); });
    // On a slow connection the page opens with what this phone already has, and says that the rest is on its way.
    await Promise.race([first, new Promise((r) => setTimeout(r, FIRST_PAINT_MS))]);
  } else if (api.online && store.get().user && !api.token) {
    // Signed in locally from an earlier offline session, but a backend is available now: keep working locally.
  }
  const tick = () => { if (document.visibilityState === 'visible' && isRemote() && !busy()) pull({ notify: true }).catch(() => {}); };
  clearInterval(pollTimer);
  pollTimer = setInterval(tick, POLL_MS);
  window.addEventListener('focus', tick);
  window.addEventListener('online', () => { retryDelay2 = 4000; flushOutbox(); });
  document.addEventListener('visibilitychange', tick);
}

// Sign-in through the API. Returns the server user; throws ApiError (message is user-ready).
export async function remoteLogin({ phone, password, role }) {
  return startSession(await api.post('api/auth/login', { phone, password, role, ...api.sessionRequest() }, { auth: false }));
}

// Sign-in with a code sent to the phone (the code was asked for with purpose 'login').
export async function remoteLoginWithCode({ phone, code, role, channel }) {
  return startSession(await api.post('api/auth/otp/verify', { phone, code, role, purpose: 'login', ...(channel === 'email' ? { channel } : {}), ...api.sessionRequest() }, { auth: false }));
}

// `proof` comes from a verified sign-up code when the server requires one.
export async function remoteRegister(fields) {
  return startSession(await api.post('api/auth/register', { ...fields, ...api.sessionRequest() }, { auth: false }));
}

async function startSession(answer) {
  api.keepSession(answer);
  const { user } = answer;
  store.clearUserData();
  store.login(user);
  loadOutbox();
  setPhase('idle');
  const first = flushOutbox().then(() => pull()).catch((e) => console.error('first sync failed', e));      // signed in all the same: the page says what is missing
  await Promise.race([first, new Promise((r) => setTimeout(r, FIRST_PAINT_MS))]);
  resetLive();
  connectLive();
  return user;
}

let ending = null;

// Sign-out, session expiry or suspension. Best-effort revoke on the server, then wipe local copies of server data.
// Only one at a time: the clean-up itself calls the server, which may refuse it and ask to sign out again.
/** @param {boolean | 'suspended'} [expired] */
export function endSession(expired = false) {
  ending ||= signOut(expired).finally(() => { ending = null; });
  return ending;
}

/** @param {boolean | 'suspended'} expired */
async function signOut(expired) {
  const hadToken = !!api.token;
  disconnectLive();
  resetLive();
  // This phone must stop receiving the signed-out account's alerts. Never let that hold up signing out.
  if (hadToken) await Promise.race([disablePush().catch(() => {}), new Promise((r) => setTimeout(r, 1500))]);
  if (hadToken && !expired) { try { await api.post('api/auth/logout'); } catch { /* already gone */ } }
  api.setToken(null);
  setPhase('idle');
  emit('km:signed-out');
  if (hadToken) store.clearUserData(); else store.logout();
  if (expired) {
    toast(expired === 'suspended' ? 'This account has been suspended. Sign in to see the reason.' : 'Your session expired. Please sign in again.', { tone: 'error' });
    location.hash = '#/login';
  }
}

export async function fetchNotifications() {
  return api.get('api/notifications');
}
export async function markNotificationsRead() {
  await api.post('api/notifications/read', {});
  store.set({ remote: { ...store.get().remote, unread: 0 } });
}
