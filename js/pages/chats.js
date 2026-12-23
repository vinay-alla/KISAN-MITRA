// @ts-check
// Farmer–buyer chat: the list, one conversation, and the "Chat" buttons other pages use.
import { api, pictureSrc } from '../api.js';
import { t, tf, localDate } from '../i18n.js';
import { icon } from '../icons.js';
import { isRemote, pendingChats, refreshChatUnread } from '../remote.js';
import { store } from '../store.js';
import { closeModal, openModal, toast } from '../ui.js';
import { esc, newId } from '../util.js';
import { card, compactImageDataUrl, navigateTo, pageWrap, sectionHead } from './shared.js';
import { emptyHtml, errorHtml, loader, loadingHtml } from './states.js';

export const QUICK_REPLIES = { price_final: 'Price is final', tomorrow: 'Can deliver tomorrow', send_photo: 'Send photo' };
const IMAGE = /^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/]+=*$/;

// Kept between visits so a page redraw (or a dropped connection) never loses what was on screen or half typed.
const seen = new Map();
const drafts = new Map();

const clock = (iso) => localDate(iso);
const aboutText = (c) => `${t(c.crop)} · ${c.ref}`;

export function previewText(last) {
  if (!last) return t('No messages yet.');
  const text = last.quick ? t(QUICK_REPLIES[last.quick] || '') : last.body || (last.image ? t('Photo') : '');
  return last.mine ? `${t('You')}: ${text}` : text;
}

export function chatRowHtml(c) {
  return `<a href="#/chats/${Number(c.id)}" class="block">${card(`
    <div class="flex items-start justify-between gap-2">
      <div class="min-w-0">
        <div class="font-bold truncate">${esc(c.with)}</div>
        <div class="text-[11px] text-muted-foreground">${esc(aboutText(c))}</div>
        <div class="text-sm text-muted-foreground truncate mt-1 ${c.unread ? 'font-bold text-foreground' : ''}">${esc(previewText(c.last))}</div>
      </div>
      ${c.unread ? `<span class="shrink-0 min-w-[1.5rem] text-center text-xs font-bold bg-destructive text-destructive-foreground rounded-full px-1.5 py-0.5" aria-label="${esc(tf('{n} unread', { n: c.unread }))}">${Number(c.unread)}</span>` : ''}
    </div>`)}</a>`;
}

// One bubble. `m.pending` marks a message still waiting in the outbox.
export function messageHtml(m) {
  const quick = m.quick ? t(QUICK_REPLIES[m.quick] || '') : '';
  const state = m.pending ? t('Waiting to send') : m.mine && m.read ? t('Seen') : '';
  return `<li class="flex ${m.mine ? 'justify-end' : 'justify-start'}">
    <div class="max-w-[82%] rounded-2xl px-3 py-2 ${m.mine ? 'bg-primary text-primary-foreground' : 'bg-muted'} ${m.pending ? 'opacity-70' : ''}">
      ${pictureSrc(m.image) ? `<img src="${esc(pictureSrc(m.image))}" alt="${esc(t('Photo'))}" class="rounded-xl mb-1 max-h-64" />` : ''}
      ${quick ? `<div class="text-sm font-bold">${esc(quick)}</div>` : ''}
      ${m.body ? `<div class="text-sm whitespace-pre-wrap break-words">${esc(m.body)}</div>` : ''}
      <div class="text-[10px] opacity-75 mt-0.5">${esc([m.pending ? '' : clock(m.at), state].filter(Boolean).join(' · '))}</div>
    </div>
  </li>`;
}

// "Chat" button for a lot, bid or order. `target` is {offerId}, {orderId} or {lotId}.
export function chatButtonHtml(target, extra = 'mt-2 w-full') {
  if (!isRemote()) return '';
  const [key, value] = Object.entries(target)[0];
  return `<button type="button" data-chat="${esc(key)}" data-ref="${esc(value)}" class="${extra} flex items-center justify-center gap-1.5 border border-primary text-primary text-sm font-bold py-2 rounded-lg hover:bg-primary-light transition">${icon('message', 'w-4 h-4')}${t('Chat')}</button>`;
}

export function wireChatButtons(root) {
  root.querySelectorAll('[data-chat]').forEach((button) => button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      const { chat } = await api.post('api/chats', { [button.dataset.chat]: button.dataset.ref });
      navigateTo(`#/chats/${chat.id}`);
    } catch (e) {
      toast(e.message, { tone: 'error' });
    } finally {
      button.disabled = false;
    }
  }));
}

export function renderChats() {
  const html = pageWrap(`
    ${sectionHead('Messages', 'Chats about your lots and orders')}
    <div class="px-4 md:px-6 space-y-3" id="chat-list" aria-live="polite"></div>
  `);

  function mount(root) {
    const list = root.querySelector('#chat-list');
    const message = (text) => { list.innerHTML = card(`<p class="text-sm text-muted-foreground text-center py-4">${esc(text)}</p>`); };
    if (!isRemote()) { message(t('Chat needs a connection to the Kisan Mitra server.')); return; }
    const load = loader(list, () => api.get('api/chats'), (data) => {
      refreshChatUnread(data.unread);
      list.innerHTML = data.chats.length ? data.chats.map(chatRowHtml).join('') : emptyHtml(t('No chats yet. Use the Chat button on a bid, lot or order.'), { iconName: 'message' });
    });
    listen(list, () => load({ quiet: true }));
    load();
  }

  return { html, mount };
}

// Re-run `reload` when the live stream or the outbox reports something new, for as long as `node` is on screen.
function listen(node, reload) {
  const handler = (e) => {
    if (!node.isConnected) { window.removeEventListener('km:chat', handler); window.removeEventListener('km:outbox', handler); return; }
    reload(e);
  };
  window.addEventListener('km:chat', handler);
  window.addEventListener('km:outbox', handler);
}

export function renderChat(rawId) {
  const id = Number(rawId);
  const html = pageWrap(`
    <div class="px-4 md:px-6 pt-4">
      <a href="#/chats" class="inline-flex items-center gap-1 text-sm font-bold text-primary">${icon('arrowLeft', 'w-4 h-4')}${t('Messages')}</a>
      <div id="chat-head" class="mt-2"></div>
    </div>
    <ul class="px-4 md:px-6 mt-3 space-y-2" id="chat-thread" aria-live="polite"></ul>
    <div class="px-4 md:px-6 mt-3" id="chat-composer"></div>
  `);

  function mount(root) {
    const head = root.querySelector('#chat-head');
    const thread = root.querySelector('#chat-thread');
    const composer = root.querySelector('#chat-composer');
    const note = (text) => `<h1 class="font-display text-xl font-extrabold">${t('Messages')}</h1><p class="text-sm text-muted-foreground mt-1">${esc(text)}</p>`;
    if (!isRemote() || !Number.isInteger(id) || id <= 0) { head.innerHTML = note(t('Chat needs a connection to the Kisan Mitra server.')); return; }

    const known = () => seen.get(id) || { chat: null, messages: [] };
    let loading = false;
    let again = false;

    function paint({ scroll = false } = {}) {
      const { chat, messages } = known();
      if (!chat) return;
      const waiting = pendingChats(id).filter((p) => !messages.some((m) => m.clientId === p.clientId))
        .map((p) => ({ ...p, mine: true, pending: true }));
      const items = messages.map((m) => ({ ...m, read: m.mine && m.id <= chat.readUpTo })).concat(waiting);
      thread.innerHTML = items.length ? items.map(messageHtml).join('') : `<li class="text-sm text-muted-foreground text-center py-6">${t('No messages yet.')}</li>`;
      if (scroll) thread.lastElementChild?.scrollIntoView({ block: 'nearest' });
    }

    function paintHead() {
      const { chat } = known();
      head.innerHTML = card(`
        <div class="flex items-start justify-between gap-2">
          <div class="min-w-0">
            <h1 class="font-display text-lg font-extrabold break-words">${esc(chat.with)}</h1>
            <div class="text-[11px] text-muted-foreground">${esc(aboutText(chat))}</div>
            <div class="text-xs mt-1">${chat.phone
              ? `<a class="font-bold text-primary" href="tel:${esc(chat.phone.replace(/[^\d+]/g, ''))}">${esc(chat.phone)}</a>`
              : `<span class="text-muted-foreground">${t('Phone numbers are shared once an order is accepted.')}</span>`}</div>
          </div>
          <button type="button" id="chat-report" class="shrink-0 border border-destructive/40 text-destructive text-xs font-bold px-3 py-2 rounded-lg hover:bg-destructive/10 transition">${t('Report or block')}</button>
        </div>`);
      head.querySelector('#chat-report').addEventListener('click', openReport);
      document.title = `${chat.with} · Kisan Mitra`;
    }

    function paintComposer() {
      const { chat } = known();
      if (chat.blocked) {
        composer.innerHTML = card(`<p class="text-sm text-muted-foreground">${t(chat.blockedByMe ? 'You blocked this person.' : "You can't send messages in this chat.")}</p>
          ${chat.blockedByMe ? `<button type="button" id="chat-unblock" class="mt-2 w-full border border-border rounded-lg py-2 text-sm font-bold hover:bg-muted transition">${t('Unblock')}</button>` : ''}`);
        composer.querySelector('#chat-unblock')?.addEventListener('click', async () => {
          try { await api.del(`api/chats/${id}/block`); await load(); } catch (e) { toast(e.message, { tone: 'error' }); }
        });
        return;
      }
      if (composer.querySelector('#chat-form')) return;       // keep what is being typed
      composer.innerHTML = `
        <div class="flex gap-2 flex-wrap mb-2">
          ${Object.entries(QUICK_REPLIES).map(([key, label]) => `<button type="button" data-quick="${key}" class="text-xs font-bold border border-primary text-primary rounded-full px-3 py-1.5 hover:bg-primary-light transition">${t(label)}</button>`).join('')}
        </div>
        <form id="chat-form" class="flex items-end gap-2" novalidate>
          ${store.get().user?.isDemo ? '' : `<label class="shrink-0 w-11 h-11 rounded-xl border border-border flex items-center justify-center cursor-pointer hover:bg-muted" title="${esc(t('Attach a photo'))}">
            ${icon('camera', 'w-5 h-5')}<input id="chat-photo" type="file" accept="image/*" class="sr-only" aria-label="${esc(t('Attach a photo'))}" /></label>`}
          <label for="chat-input" class="sr-only">${t('Your message')}</label>
          <textarea id="chat-input" rows="1" maxlength="1000" class="flex-1 min-w-0 border border-border rounded-xl px-3 py-2.5 bg-background" placeholder="${esc(t('Write a message'))}"></textarea>
          <button type="submit" class="shrink-0 bg-primary text-primary-foreground font-bold px-4 h-11 rounded-xl">${t('Send')}</button>
        </form>`;
      const input = composer.querySelector('#chat-input');
      input.value = drafts.get(id) || '';
      input.addEventListener('input', () => drafts.set(id, input.value));
      input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); composer.querySelector('#chat-form').requestSubmit(); }
      });
      composer.querySelector('#chat-form').addEventListener('submit', (e) => {
        e.preventDefault();
        const body = input.value.trim();
        if (!body) return;
        send({ body });
        input.value = '';
        drafts.delete(id);
      });
      composer.querySelectorAll('[data-quick]').forEach((b) => b.addEventListener('click', () => send({ quick: b.dataset.quick })));
      composer.querySelector('#chat-photo')?.addEventListener('change', async (e) => {
        const file = e.target.files?.[0];
        e.target.value = '';
        if (!file) return;
        const image = await compactImageDataUrl(file, 900, 0.7);
        if (!image || image.length > 450_000 || !IMAGE.test(image)) { toast('This photo could not be made small enough to send.', { tone: 'error' }); return; }
        send({ image });
      });
    }

    function send(message) {
      store.sendChatMessage({ chatId: id, clientId: `${newId('MSG')}-${Date.now().toString(36)}`, ...message });
      paint({ scroll: true });
    }

    function openReport() {
      openModal(`
        <form class="p-5" id="report-form" novalidate>
          <h3 class="font-extrabold text-lg mb-1">${t('Report or block')}</h3>
          <p class="text-xs text-muted-foreground mb-3">${t('A report opens a grievance. A support admin will be able to read this chat to review it.')}</p>
          <label for="report-reason" class="text-xs font-bold text-muted-foreground">${t('What happened?')}</label>
          <textarea id="report-reason" rows="3" maxlength="1000" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1"></textarea>
          <label class="flex items-start gap-2 mt-2 text-sm"><input id="report-block" type="checkbox" class="mt-1" /><span>${t('Also block this person')}</span></label>
          <p id="report-error" class="text-xs text-destructive font-semibold min-h-[1rem] mt-1 mb-2" role="alert"></p>
          <div class="flex gap-2">
            <button type="button" data-close class="flex-1 border border-border rounded-xl py-2.5 font-semibold">${t('Cancel')}</button>
            <button type="submit" class="flex-1 bg-destructive text-destructive-foreground rounded-xl py-2.5 font-semibold">${t('Send report')}</button>
          </div>
          <button type="button" id="block-only" class="w-full mt-2 text-sm font-bold text-muted-foreground underline underline-offset-2">${t('Block without reporting')}</button>
        </form>`, {
        onMount: (m) => {
          const err = m.querySelector('#report-error');
          m.querySelector('#report-form').addEventListener('submit', async (e) => {
            e.preventDefault();
            const reason = m.querySelector('#report-reason').value.trim();
            if (reason.length < 10) { err.textContent = t('Please describe what happened in at least 10 characters.'); return; }
            try {
              const r = await api.post(`api/chats/${id}/report`, { reason, block: m.querySelector('#report-block').checked });
              closeModal();
              if (r.grievanceId) toast('Report sent. You can follow it under Grievances.', { tone: 'success', icon: 'shield' });
              await load();
            } catch (x) { err.textContent = x.message; }
          });
          m.querySelector('#block-only').addEventListener('click', async () => {
            try { await api.post(`api/chats/${id}/block`); closeModal(); await load(); } catch (x) { err.textContent = x.message; }
          });
        },
      });
    }

    // Reads what is new since the last message already held, then marks it read.
    async function load() {
      if (loading) { again = true; return; }
      loading = true;
      try {
        const before = known();
        const lastId = before.messages.length ? before.messages[before.messages.length - 1].id : 0;
        const data = await api.get(`api/chats/${id}?after=${lastId}`);
        // A full page back means there may be a gap: start again from what the server sent.
        const messages = data.messages.length >= 100 ? data.messages : before.messages.concat(data.messages);
        seen.set(id, { chat: data.chat, messages });
        if (!thread.isConnected) return;
        paintHead();
        paintComposer();
        paint({ scroll: data.messages.length > 0 });
        if (data.chat.unread && document.visibilityState === 'visible') {
          const r = await api.post(`api/chats/${id}/read`);
          refreshChatUnread(r.unread);
        }
      } catch (e) {
        if (!thread.isConnected) return;
        if (known().chat) { paintHead(); paintComposer(); paint(); return; }
        thread.innerHTML = `<li>${errorHtml(t(e.message))}</li>`;
        thread.querySelector('[data-retry]')?.addEventListener('click', () => { opening(); load(); });
      } finally {
        loading = false;
        if (again && thread.isConnected) { again = false; load(); }
      }
    }

    listen(thread, (e) => {
      if (e.type === 'km:outbox') { paint({ scroll: true }); return; }
      if (e.detail?.chatId && e.detail.chatId !== id) return;
      load();
    });
    const opening = () => { head.innerHTML = note(''); thread.innerHTML = `<li>${loadingHtml()}</li>`; };
    if (known().chat) { paintHead(); paintComposer(); paint({ scroll: true }); } else opening();
    load();
  }

  return { html, mount };
}

// Signing out must not leave one person's messages in memory for the next.
export function forgetChats() {
  seen.clear();
  drafts.clear();
}
if (typeof window !== 'undefined') window.addEventListener('km:signed-out', forgetChats);
