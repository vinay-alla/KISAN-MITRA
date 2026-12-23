// @ts-check
// The app is many small scripts, and it does not start if one of them fails to download. This file is loaded first and on its own:
// when that happens it reloads the page twice, then says so with a button. Nothing here may import anything.
(() => {
  const KEY = 'kisanmitra:reloads';
  /** @type {Record<string, [string, string]>} */
  const TEXT = {
    English: ['The app could not be loaded. Check your connection.', 'Try again'],
    हिंदी: ['ऐप लोड नहीं हो सका। अपना कनेक्शन जाँचें।', 'फिर कोशिश करें'],
    मराठी: ['अॅप लोड होऊ शकले नाही. तुमचे कनेक्शन तपासा.', 'पुन्हा प्रयत्न करा'],
    বাংলা: ['অ্যাপ লোড করা যায়নি। আপনার সংযোগ দেখুন।', 'আবার চেষ্টা করুন'],
    తెలుగు: ['యాప్ లోడ్ కాలేదు. మీ కనెక్షన్‌ను చూసుకోండి.', 'మళ్లీ ప్రయత్నించండి'],
    தமிழ்: ['ஆப்பை ஏற்ற முடியவில்லை. உங்கள் இணைப்பைச் சரிபார்க்கவும்.', 'மீண்டும் முயலவும்'],
  };
  const read = (/** @type {() => any} */ f) => { try { return f(); } catch { return null; } };
  const tries = () => Number(read(() => sessionStorage.getItem(KEY))) || 0;
  const count = (/** @type {number} */ n) => read(() => (n ? sessionStorage.setItem(KEY, String(n)) : sessionStorage.removeItem(KEY)));

  // Two things the app needs that it would otherwise ask for only once all its scripts are here: the chosen language, and whether there
  // is a server behind this page (js/api.js takes the answer).
  const LANGUAGE = /** @type {Record<string, string>} */ ({ हिंदी: 'hi', मराठी: 'mr', বাংলা: 'bn', తెలుగు: 'te', தமிழ்: 'ta' });
  const chosen = read(() => JSON.parse(localStorage.getItem('kisanmitra:state:v3') || '{}').language);
  if (LANGUAGE[chosen]) {
    const link = document.createElement('link');
    link.rel = 'modulepreload';
    link.href = `./js/lang/${LANGUAGE[chosen]}.js`;
    document.head.append(link);
  }
  /** @type {any} */ (window).kmHealth = fetch('./api/health', { cache: 'no-store' });
  /** @type {any} */ (window).kmHealth.catch(() => {});

  window.addEventListener('km:started', () => count(0));
  window.addEventListener('error', (e) => {
    const failed = /** @type {any} */ (e.target);
    if (!(failed instanceof HTMLScriptElement) || !/\/app\.js/.test(failed.src)) return;
    const n = tries();
    // Without session storage there is no telling how often this has happened, so never reload by itself.
    if (n < 2 && read(() => { sessionStorage.setItem(KEY, String(n + 1)); return true; })) { setTimeout(() => location.reload(), 800 * (n + 1)); return; }
    const [message, again] = TEXT[chosen] || TEXT.English;
    const main = document.getElementById('app-main');
    if (!main) return;
    const box = document.createElement('div');
    box.className = 'card p-6 m-4 text-center';
    box.setAttribute('role', 'alert');
    box.dataset.state = 'error';
    const text = document.createElement('p');
    text.className = 'font-bold';
    text.textContent = message;
    const button = document.createElement('button');
    button.className = 'mt-4 bg-primary text-primary-foreground font-bold px-5 py-2.5 rounded-xl';
    button.textContent = again;
    button.addEventListener('click', () => { count(0); location.reload(); });
    box.append(text, button);
    main.replaceChildren(box);
  }, true);
})();
