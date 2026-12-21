// @ts-check
// Thin client for the Kisan Mitra REST API (server/ — see docs/API.md).
//
// The app is local-first: when no backend answers (e.g. on GitHub Pages) everything keeps
// working against localStorage. detect() decides which mode we're in at start-up.

const TOKEN_KEY = 'kisanmitra:token';
const BASE_KEY = 'kisanmitra:apiBase';   // optional: backend on another origin (needs KM_CORS_ORIGIN there)
// What is kept in place of a token when the browser holds the session in a cookie the page cannot read (server/sessions.py).
export const COOKIE_SESSION = 'cookie-session';
const CSRF_COOKIE = 'km_csrf';

export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

const mode = { online: false, demoMode: false, liveMandi: false, ai: false, forecast: false, otp: false, otpRequired: false, emailCodes: false, cookieSessions: false, payments: false, storage: false, policyVersion: '', policyRequired: false };
let onUnauthorized = null;

function safeGet(key) { try { return localStorage.getItem(key); } catch { return null; } }
function readCookie(name) {
  try {
    const hit = document.cookie.split('; ').find((c) => c.startsWith(`${name}=`));
    return hit ? decodeURIComponent(hit.slice(name.length + 1)) : '';
  } catch { return ''; }
}
function safeSet(key, value) { try { if (value == null) localStorage.removeItem(key); else localStorage.setItem(key, value); } catch { /* storage blocked */ } }

const base = () => (safeGet(BASE_KEY) || '').replace(/\/+$/, '');
// Relative on purpose: works at a domain root and behind a reverse proxy under a sub-path.
const url = (path) => (base() ? `${base()}/${path}` : `./${path}`);

const DATA_IMAGE = /^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/]+=*$/;
const SERVED_PICTURE = /^api\/files\/[A-Za-z0-9_-]{1,64}\?e=\d{1,12}&s=[0-9a-f]{32}$/;
/**
 * What an <img> may load for a picture value from the server: an inline data URL (a server with no object storage, or the
 * offline copy) or a signed address like `api/files/<id>?e=..&s=..` (made absolute against the API base, which may be another
 * origin). Anything else is refused, so a value from the server can never point a page at some other address.
 * @param {unknown} value
 * @returns {string} '' when the value is not a picture we know how to show
 */
export function pictureSrc(value) {
  if (typeof value !== 'string') return '';
  if (DATA_IMAGE.test(value)) return value;
  return SERVED_PICTURE.test(value) ? url(value) : '';
}

export const api = {
  get online() { return mode.online; },
  get demoMode() { return mode.demoMode; },
  get liveMandi() { return mode.liveMandi; },
  get ai() { return mode.ai; },
  get forecast() { return mode.forecast; },
  get otp() { return mode.otp; },                         // the server can send phone codes
  get otpRequired() { return mode.otpRequired; },         // and sign-up needs one
  get emailCodes() { return mode.emailCodes; },           // ... or send a sign-in code by email, as a fallback
  get payments() { return mode.payments; },               // buyers can pay the advance on an order online (Razorpay)
  get policyVersion() { return mode.policyVersion; },     // the privacy notice and terms in force
  get policyRequired() { return mode.policyRequired; },   // sign-up and further use need them accepted
  get storage() { return mode.storage; },                 // pictures are kept in object storage and served by signed address
  // A browser on the server's own origin keeps its session in an HttpOnly cookie. A page on another origin
  // (GitHub Pages pointed at a backend) and scripts use the signed token instead.
  get cookieSessions() { return mode.cookieSessions && !base(); },
  /** Added to a sign-in or sign-up request: asks the server to keep the session in a cookie and not hand the page a token. */
  sessionRequest() { return this.cookieSessions ? { session: 'cookie' } : {}; },
  /** Remembers a sign-in's answer: the token it carried, or the cookie marker when it carried none. */
  keepSession(answer) { this.setToken(answer?.token || (this.cookieSessions ? COOKIE_SESSION : null)); },
  get token() { return safeGet(TOKEN_KEY); },
  setToken(token) { safeSet(TOKEN_KEY, token || null); },
  onUnauthorized(fn) { onUnauthorized = fn; },

  // Is there a Kisan Mitra backend here? A static host answers /api/health with a 404 page or
  // an HTML fallback, neither of which parses as our JSON, so that counts as "offline".
  async detect(timeoutMs = 1500) {
    const ctl = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = ctl ? setTimeout(() => ctl.abort(), timeoutMs) : null;
    try {
      const res = await fetch(url('api/health'),{ signal: ctl?.signal, cache: 'no-store' });
      const body = res.ok ? await res.json() : null;
      mode.online = !!body && body.status === 'ok';
      mode.demoMode = !!body?.demoMode;
      mode.liveMandi = !!body?.liveMandi;
      mode.ai = !!body?.ai;
      mode.forecast = !!body?.forecast;
      mode.otp = !!body?.features?.otp;
      mode.otpRequired = !!body?.features?.otpRequired;
      mode.emailCodes = !!body?.features?.emailCodes;
      mode.cookieSessions = !!body?.features?.cookieSessions;
      mode.payments = !!body?.features?.payments;
      mode.storage = !!body?.features?.storage;
      mode.policyVersion = typeof body?.policy?.version === 'string' ? body.policy.version : '';
      mode.policyRequired = !!body?.policy?.required;
    } catch {
      mode.online = false;
    } finally {
      if (timer) clearTimeout(timer);
    }
    return mode.online;
  },

  async request(method, path, body, { auth = true } = {}) {
    const headers = { Accept: 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    const token = this.token;
    if (auth && token === COOKIE_SESSION) {
      const csrf = readCookie(CSRF_COOKIE);          // every change must carry the token the server put in the cookie it let us read
      if (csrf && method !== 'GET') headers['X-CSRF-Token'] = csrf;
    } else if (auth && token) headers.Authorization = `Bearer ${token}`;
    let res;
    try {
      res = await fetch(url(path), { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    } catch {
      throw new ApiError(0, 'network', 'Could not reach the server. Check your connection.');
    }
    let data = null;
    try { data = await res.json(); } catch { /* empty or non-JSON body */ }
    if (!res.ok) {
      const e = data?.error || {};
      const err = new ApiError(res.status, e.code || 'error', e.message || `Request failed (${res.status}).`, e.details);
      const signedOut = (res.status === 401 && ['invalid_token', 'unauthenticated'].includes(err.code))
        || (res.status === 403 && err.code === 'account_suspended');
      if (auth && token && signedOut && onUnauthorized) onUnauthorized(err);
      if (res.status === 403 && err.code === 'policy_not_accepted' && typeof window !== 'undefined') window.dispatchEvent(new Event('km:policy'));      // the page asks the person to accept
      throw err;
    }
    return data;
  },

  get(path, opts) { return this.request('GET', path, undefined, opts); },
  post(path, body = {}, opts) { return this.request('POST', path, body, opts); },
  put(path, body = {}, opts) { return this.request('PUT', path, body, opts); },
  patch(path, body = {}, opts) { return this.request('PATCH', path, body, opts); },
  del(path, body, opts) { return this.request('DELETE', path, body, opts); },
};
