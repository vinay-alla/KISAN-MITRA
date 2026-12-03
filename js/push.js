// @ts-check
// Web Push: ask permission, subscribe this browser and tell the server. The service worker (sw.js) shows
// the message, which is why it arrives even when the app is closed.
import { api } from './api.js';
import { t } from './i18n.js';

export function pushSupported() {
  return typeof navigator !== 'undefined' && 'serviceWorker' in navigator && typeof window !== 'undefined' && 'PushManager' in window && 'Notification' in window;
}

// base64url -> bytes, the form pushManager.subscribe() wants the server key in.
export function keyBytes(b64url) {
  const text = atob(String(b64url).replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (String(b64url).length % 4)) % 4));
  return Uint8Array.from(text, (c) => c.charCodeAt(0));
}

// serviceWorker.ready never settles if registration failed, so do not wait for ever.
async function registration(timeoutMs = 4000) {
  return Promise.race([
    navigator.serviceWorker.ready,
    new Promise((_, reject) => setTimeout(() => reject(new Error(t('Notifications are not available in this browser.'))), timeoutMs)),
  ]);
}

export async function currentSubscription() {
  if (!pushSupported()) return null;
  try { return await (await registration()).pushManager.getSubscription(); } catch { return null; }
}

export async function enablePush() {
  if (!pushSupported()) throw new Error(t('Notifications are not available in this browser.'));
  const { enabled, publicKey } = await api.get('api/push/key');
  if (!enabled) throw new Error(t('Push notifications are not set up on this server.'));
  if ((await Notification.requestPermission()) !== 'granted') throw new Error(t('Notifications are blocked. Allow them in your browser settings.'));
  const reg = await registration();
  const sub = (await reg.pushManager.getSubscription())
    || (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(publicKey) }));
  await api.post('api/push/subscription', sub.toJSON());
  return sub;
}

// Turning it off, or signing out: a phone that changes hands must stop receiving the old owner's alerts.
export async function disablePush() {
  const sub = await currentSubscription();
  if (!sub) return;
  try { await api.del('api/push/subscription', { endpoint: sub.endpoint }); } catch { /* the browser side below still stops delivery */ }
  try { await sub.unsubscribe(); } catch { /* already gone */ }
}
