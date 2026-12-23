// @ts-check
// The assistant page.
import { api } from '../api.js';
import { REPLIES, mentions } from '../assistant-replies.js';
import * as D from '../data.js';
import { currentLangCode, t, tf } from '../i18n.js';
import { icon } from '../icons.js';
import { isRemote } from '../remote.js';
import { listenError, stopSpeaking } from '../speech.js';
import { store } from '../store.js';
import { toast } from '../ui.js';
import { esc } from '../util.js';
import { SPEECH_LOCALE, navigateTo, pageWrap, speak, validLotDraft } from './shared.js';
import { productionMode } from '../production.js';

/* ---------------- AI ASSISTANT ---------------- */

// The reply in the app's current language, so that replies, not just the screen around them, are read and
// spoken in it. `id` finds the Bengali, Telugu and Tamil texts; English is the last resort.
function pick(id, en, hi, mr) {
  const code = currentLangCode();
  if (code === 'hi') return hi;
  if (code === 'mr') return mr;
  const other = REPLIES[id]?.[code];
  return typeof other === 'function' ? other(D.LOTS[0]) : other || en;
}

function botReplyBuyer(text) {
  if (mentions(text, 'fpo'))
    return pick(
      'buyer.fpo',
      "Nashik Valley Farmers FPO pools 1,240+ quintals weekly across Tomato, Onion and Wheat — the most reliable option for consistent bulk volume. Open Verified Farmers & FPOs to view their lots.",
      `नाशिक वैली फार्मर्स एफपीओ हर हफ़्ते टमाटर, प्याज और गेहूँ में 1,240+ क्विंटल जुटाता है — लगातार थोक मात्रा के लिए सबसे भरोसेमंद विकल्प। उनके लॉट देखने के लिए "सत्यापित किसान और एफपीओ" खोलें।`,
      `नाशिक व्हॅली फार्मर्स एफपीओ दर आठवड्याला टोमॅटो, कांदा आणि गहू मिळून 1,240+ क्विंटल एकत्र करते — सातत्यपूर्ण मोठ्या प्रमाणासाठी सर्वात विश्वासार्ह पर्याय. त्यांचे लॉट पाहण्यासाठी "सत्यापित शेतकरी आणि एफपीओ" उघडा.`,
    );
  if (mentions(text, 'supply'))
    return pick(
      'buyer.supply',
      `Ramesh Patil and Suresh Jadhav both have Premium Quality Tomato lots available near Nashik (30–40 Quintals, verified). Nashik Valley Farmers FPO can also aggregate larger volumes. Open Browse Lots to make an offer.`,
      `रमेश पाटिल और सुरेश जाधव दोनों के पास नाशिक के पास प्रीमियम क्वालिटी टमाटर के लॉट उपलब्ध हैं (30–40 क्विंटल, सत्यापित)। नाशिक वैली फार्मर्स एफपीओ बड़ी मात्रा भी जुटा सकता है। ऑफ़र देने के लिए "लॉट ब्राउज़ करें" खोलें।`,
      `रमेश पाटील आणि सुरेश जाधव या दोघांकडे नाशिकजवळ प्रीमियम दर्जाचे टोमॅटो लॉट उपलब्ध आहेत (30–40 क्विंटल, सत्यापित). नाशिक व्हॅली फार्मर्स एफपीओ मोठ्या प्रमाणात एकत्रीकरण करू शकते. ऑफर देण्यासाठी "लॉट ब्राउझ करा" उघडा.`,
    );
  if (mentions(text, 'price'))
    return pick(
      'buyer.price',
      "Tomato is trending up (+4-6% expected over 3 days) at Nashik APMC and Lasalgaon Mandi. Onion is trending down on higher arrivals — a good time to source at lower cost. Open Market Intelligence for the full breakdown.",
      `नाशिक एपीएमसी और लासलगांव मंडी में टमाटर की कीमत बढ़ रही है (3 दिनों में +4-6% अनुमानित)। प्याज की कीमत ज़्यादा आवक के कारण घट रही है — कम कीमत पर खरीदने का अच्छा समय है। पूरी जानकारी के लिए "बाज़ार जानकारी" खोलें।`,
      `नाशिक एपीएमसी आणि लासलगाव मंडईत टोमॅटोच्या किमती वाढत आहेत (3 दिवसांत +4-6% अपेक्षित). कांद्याची किंमत जास्त आवकमुळे घटत आहे — कमी किमतीत खरेदीसाठी चांगली वेळ आहे. संपूर्ण माहितीसाठी "बाजार माहिती" उघडा.`,
    );
  if (mentions(text, 'offer'))
    return pick(
      'buyer.offer',
      "Open My Offers to see the status of every offer you've sent — Pending, Accepted or Declined, with the farmer and amount for each.",
      `आपके भेजे गए हर ऑफ़र की स्थिति देखने के लिए "मेरे ऑफ़र" खोलें — लंबित, स्वीकृत या अस्वीकृत, हर एक के साथ किसान और राशि।`,
      `तुम्ही पाठवलेल्या प्रत्येक ऑफरची स्थिती पाहण्यासाठी "माझे ऑफर" उघडा — प्रलंबित, स्वीकृत किंवा नाकारलेले, प्रत्येकासह शेतकरी आणि रक्कम.`,
    );
  if (mentions(text, 'quality'))
    return pick(
      'buyer.quality',
      "Each lot lists its AI-assessed grade (Premium / Grade A / Grade B) so you can match your specification before making an offer.",
      `हर लॉट का एआई-मूल्यांकित ग्रेड (प्रीमियम / ग्रेड ए / ग्रेड बी) दिखाया जाता है, ताकि आप ऑफ़र करने से पहले अपनी ज़रूरत से मिला सकें।`,
      `प्रत्येक लॉटचा एआय-मूल्यांकित ग्रेड (प्रीमियम / ग्रेड ए / ग्रेड बी) दाखवला जातो, जेणेकरून ऑफर करण्यापूर्वी तुम्ही तुमच्या गरजेशी जुळवू शकता.`,
    );
  if (mentions(text, 'hello'))
    return pick(
      'buyer.hello',
      "Namaste! Ask me which farmers have your crop available, today's mandi prices, or your offer status — I'll help you source reliably.",
      `नमस्ते! मुझसे पूछें किस किसान के पास आपकी फ़सल उपलब्ध है, आज के मंडी भाव, या आपके ऑफ़र की स्थिति — मैं आपको भरोसे से खरीदने में मदद करूँगा।`,
      `नमस्कार! मला विचारा कोणत्या शेतकऱ्याकडे तुमचे पीक उपलब्ध आहे, आजचे बाजार भाव, किंवा तुमच्या ऑफरची स्थिती — मी तुम्हाला विश्वासाने खरेदी करण्यास मदत करेन.`,
    );
  return pick(
    'buyer.other',
    "I can help you find verified farmers/FPOs, check mandi prices, and track your offers. Try asking a specific question, or tap one of the suggestions below.",
    `मैं आपको सत्यापित किसान/एफपीओ खोजने, मंडी भाव देखने और आपके ऑफ़र ट्रैक करने में मदद कर सकता हूँ। कोई खास सवाल पूछें, या नीचे दिए सुझावों में से किसी पर टैप करें।`,
    `मी तुम्हाला सत्यापित शेतकरी/एफपीओ शोधण्यास, बाजार भाव पाहण्यास आणि तुमचे ऑफर ट्रॅक करण्यास मदत करू शकतो. एखादा विशिष्ट प्रश्न विचारा, किंवा खालील सूचनांपैकी एकावर टॅप करा.`,
  );
}

function botReply(text) {
  // The built-in replies quote the sample catalogue. On a real server they would be invented prices and buyers.
  if (productionMode()) {
    return api.ai ? t('The assistant could not answer just now. Please try again in a few minutes.')
      : t('The assistant is switched off on this server. Prices are under Market Intelligence, and buyers’ bids are on each lot’s page.');
  }
  if (store.get().user?.role === 'buyer') return botReplyBuyer(text);
  if (mentions(text, 'tomato') || (mentions(text, 'when') && mentions(text, 'sell')))
    return pick(
      'farmer.lot',
      `Your Tomato lot (${D.LOTS[0].quantity} Quintals) is ready to sell now — the FPO Combined Lot option gives the best net return at ₹1,520/qtl after transport & commission. Prices are rising, so selling within 2 days is recommended. Check My Lots → ${D.LOTS[0].id} to accept the offer.`,
      `आपका टमाटर लॉट (${D.LOTS[0].quantity} क्विंटल) अभी बेचने के लिए तैयार है — एफपीओ संयुक्त लॉट विकल्प परिवहन और कमीशन के बाद ₹1,520/क्विंटल का सबसे अच्छा शुद्ध रिटर्न देता है। कीमतें बढ़ रही हैं, इसलिए 2 दिनों के भीतर बेचना बेहतर होगा। ऑफ़र स्वीकार करने के लिए "मेरे लॉट" → ${D.LOTS[0].id} देखें।`,
      `तुमचा टोमॅटो लॉट (${D.LOTS[0].quantity} क्विंटल) आता विकण्यासाठी तयार आहे — एफपीओ संयुक्त लॉट पर्याय वाहतूक आणि कमिशननंतर ₹1,520/क्विंटल हा सर्वोत्तम निव्वळ परतावा देतो. किमती वाढत आहेत, त्यामुळे 2 दिवसांत विकणे योग्य ठरेल. ऑफर स्वीकारण्यासाठी "माझे लॉट" → ${D.LOTS[0].id} पहा.`,
    );
  if (mentions(text, 'buyers'))
    return pick(
      'farmer.buyers',
      "AgroFresh Exports Pvt Ltd (4.8★, verified, 8 km away) and Nashik Valley Farmers FPO (4.9★) are your top-matched verified buyers. Open Verified Buyers to request a quote.",
      `एग्रोफ्रेश एक्सपोर्ट्स प्रा. लि. (4.8★, सत्यापित, 8 किमी दूर) और नाशिक वैली फार्मर्स एफपीओ (4.9★) आपके लिए सबसे उपयुक्त सत्यापित खरीदार हैं। कोटेशन माँगने के लिए "सत्यापित खरीदार" खोलें।`,
      `अ‍ॅग्रोफ्रेश एक्सपोर्ट्स प्रा. लि. (4.8★, सत्यापित, 8 किमी दूर) आणि नाशिक व्हॅली फार्मर्स एफपीओ (4.9★) हे तुमच्यासाठी सर्वोत्तम जुळणारे सत्यापित खरेदीदार आहेत. कोटेशन मागवण्यासाठी "सत्यापित खरेदीदार" उघडा.`,
    );
  if (mentions(text, 'net'))
    return pick(
      'farmer.net',
      "Net return = base price − transport cost − commission − storage cost. For your Tomato lot, the best option nets ₹1,520/qtl versus ₹1,450/qtl at the local mandi — a ₹70/qtl improvement from smarter buyer matching.",
      `शुद्ध रिटर्न = आधार कीमत − परिवहन लागत − कमीशन − भंडारण लागत। आपके टमाटर लॉट के लिए, सबसे अच्छा विकल्प स्थानीय मंडी के ₹1,450/क्विंटल की तुलना में ₹1,520/क्विंटल देता है — बेहतर खरीदार मिलान से ₹70/क्विंटल का सुधार।`,
      `निव्वळ परतावा = मूळ किंमत − वाहतूक खर्च − कमिशन − साठवणूक खर्च. तुमच्या टोमॅटो लॉटसाठी, सर्वोत्तम पर्याय स्थानिक मंडईतील ₹1,450/क्विंटलच्या तुलनेत ₹1,520/क्विंटल देतो — चांगल्या खरेदीदार जुळणीमुळे ₹70/क्विंटलची सुधारणा.`,
    );
  if (mentions(text, 'fpo'))
    return pick(
      'farmer.fpo',
      "Joining the FPO Combined Lot typically improves your price by about 9% versus selling individually, since pooled volume gives stronger bargaining power with bulk buyers. Open FPO Aggregation to join.",
      `एफपीओ संयुक्त लॉट में शामिल होने से आमतौर पर अकेले बेचने की तुलना में कीमत में लगभग 9% सुधार होता है, क्योंकि इकट्ठी मात्रा से थोक खरीदारों के साथ बेहतर सौदेबाज़ी होती है। शामिल होने के लिए "एफपीओ एकत्रीकरण" खोलें।`,
      `एफपीओ संयुक्त लॉटमध्ये सामील झाल्यास सहसा एकट्याने विकण्याच्या तुलनेत किंमतीत सुमारे 9% सुधारणा होते, कारण एकत्रित प्रमाणामुळे मोठ्या खरेदीदारांशी अधिक चांगली सौदेबाजी होते. सामील होण्यासाठी "एफपीओ एकत्रीकरण" उघडा.`,
    );
  if (mentions(text, 'price'))
    return pick(
      'farmer.price',
      "Tomato is trending up (+4-6% expected over 3 days), Onion is trending down on higher arrivals, and Wheat is stable. Open Market Intelligence for the full mandi-wise breakdown.",
      `टमाटर की कीमत बढ़ रही है (3 दिनों में +4-6% अनुमानित), प्याज की कीमत ज़्यादा आवक से घट रही है, और गेहूँ स्थिर है। पूरी मंडी-वार जानकारी के लिए "बाज़ार जानकारी" खोलें।`,
      `टोमॅटोची किंमत वाढत आहे (3 दिवसांत +4-6% अपेक्षित), कांद्याची किंमत जास्त आवकमुळे घटत आहे, आणि गहू स्थिर आहे. संपूर्ण मंडईनिहाय माहितीसाठी "बाजार माहिती" उघडा.`,
    );
  if (mentions(text, 'quality'))
    return pick(
      'farmer.quality',
      "Upload a photo in Quality Grading to get an instant AI grade (Premium / Grade A / Grade B). Higher grades match you with premium exporters and better net prices.",
      `तुरंत एआई ग्रेड (प्रीमियम / ग्रेड ए / ग्रेड बी) पाने के लिए "गुणवत्ता ग्रेडिंग" में फ़ोटो अपलोड करें। ऊँचा ग्रेड आपको प्रीमियम निर्यातकों और बेहतर शुद्ध कीमतों से जोड़ता है।`,
      `त्वरित एआय ग्रेड (प्रीमियम / ग्रेड ए / ग्रेड बी) मिळवण्यासाठी "गुणवत्ता ग्रेडिंग" मध्ये फोटो अपलोड करा. उच्च ग्रेड तुम्हाला प्रीमियम निर्यातदार आणि चांगल्या निव्वळ किमतींशी जोडतो.`,
    );
  if (mentions(text, 'logistics'))
    return pick(
      'farmer.logistics',
      "Once you accept an offer, logistics coordination and pickup scheduling happen automatically — track status under Orders. You can also book transport or reserve storage anytime from Transport & Storage.",
      `ऑफ़र स्वीकार करते ही, लॉजिस्टिक्स समन्वय और पिकअप शेड्यूलिंग अपने आप हो जाती है — स्थिति "ऑर्डर" में देखें। आप कभी भी "परिवहन और भंडारण" से ट्रांसपोर्ट बुक या भंडारण आरक्षित कर सकते हैं।`,
      `ऑफर स्वीकारताच, लॉजिस्टिक्स समन्वय आणि पिकअप वेळापत्रक आपोआप होते — स्थिती "ऑर्डर" मध्ये पहा. तुम्ही कधीही "वाहतूक आणि साठवण" मधून वाहतूक बुक किंवा साठवण आरक्षित करू शकता.`,
    );
  if (mentions(text, 'hello'))
    return pick(
      'farmer.hello',
      "Namaste! Ask me when to sell, which buyers are verified, or what your expected net return is — I'll help you get the best price for your produce.",
      `नमस्ते! मुझसे पूछें कब बेचें, कौन से खरीदार सत्यापित हैं, या आपका अपेक्षित शुद्ध रिटर्न क्या है — मैं आपकी उपज के लिए सबसे अच्छी कीमत दिलाने में मदद करूँगा।`,
      `नमस्कार! मला विचारा कधी विकायचे, कोणते खरेदीदार सत्यापित आहेत, किंवा तुमचा अपेक्षित निव्वळ परतावा किती आहे — मी तुमच्या उत्पादनासाठी सर्वोत्तम किंमत मिळवण्यास मदत करेन.`,
    );
  return pick(
    'farmer.other',
    "I can help with price discovery, buyer matching, net-return calculations, FPO aggregation and quality grading. Try asking a specific question, or tap one of the suggestions below.",
    `मैं कीमत जानकारी, खरीदार मिलान, शुद्ध रिटर्न गणना, एफपीओ एकत्रीकरण और गुणवत्ता ग्रेडिंग में मदद कर सकता हूँ। कोई खास सवाल पूछें, या नीचे दिए सुझावों में से किसी पर टैप करें।`,
    `मी किंमत माहिती, खरेदीदार जुळणी, निव्वळ परतावा गणना, एफपीओ एकत्रीकरण आणि गुणवत्ता ग्रेडिंगमध्ये मदत करू शकतो. एखादा विशिष्ट प्रश्न विचारा, किंवा खालील सूचनांपैकी एकावर टॅप करा.`,
  );
}

// What the assistant did to answer, a draft lot to confirm, and the notes it cited. All of this comes back
// from local storage, so it is validated and escaped like any other untrusted data.
const TOOL_LABELS = {
  get_mandi_prices: 'Checked prices', get_forecast: 'Checked the forecast', compare_net_returns: 'Compared {count} ways to sell',
  get_weather: 'Checked the weather', list_my_lots: 'Looked at your lots', draft_lot: 'Prepared a draft lot', search_schemes: 'Read scheme notes',
};

export function agentExtrasHtml(msg) {
  const steps = [...new Set((Array.isArray(msg.tools) ? msg.tools : [])
    .filter((x) => x && Object.hasOwn(TOOL_LABELS, x.name))
    .map((x) => tf(TOOL_LABELS[x.name], { count: Number(x.count) || 0 })))];
  const draft = (Array.isArray(msg.drafts) ? msg.drafts : []).find(validLotDraft);
  const sources = (Array.isArray(msg.sources) ? msg.sources : []).filter((s) => s && typeof s.url === 'string' && s.url.startsWith('https://'));
  return `
    ${steps.length ? `<div class="mt-2 flex flex-wrap gap-1" aria-label="${t('What the assistant checked')}">${steps.map((x) => `<span class="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-card border border-border text-muted-foreground">${esc(x)}</span>`).join('')}</div>` : ''}
    ${draft ? `
      <div class="mt-2 rounded-xl border border-primary/40 bg-card p-2.5">
        <div class="text-[11px] font-bold text-muted-foreground">${t('Draft lot — not created yet')}</div>
        <div class="font-bold text-sm">${esc(t(draft.crop))} · ${esc(draft.quantity)} ${t('qtl')} · ${esc(t(draft.grade))}</div>
        <button type="button" data-draft="${esc(JSON.stringify({ crop: draft.crop, quantity: draft.quantity, grade: draft.grade }))}" class="mt-2 w-full bg-primary text-primary-foreground text-xs font-bold py-2 rounded-lg hover:opacity-90 transition">${t('Review and create')}</button>
      </div>` : ''}
    ${sources.length ? `<div class="mt-2 text-[10px] text-muted-foreground">${t('Sources')}: ${sources.map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer" class="underline">${esc(s.title || s.url)}</a>`).join(' · ')}</div>` : ''}`;
}

export function renderAssistant() {
  const isBuyer = store.get().user?.role === 'buyer';
  const suggestions = isBuyer ? D.BUYER_ASSISTANT_SUGGESTIONS : D.ASSISTANT_SUGGESTIONS;
  const html = pageWrap(`
    <div class="px-4 md:px-6 pt-4 pb-2 flex items-center gap-3">
      <div class="w-11 h-11 rounded-full bg-primary text-primary-foreground flex items-center justify-center">${icon('leaf', 'w-6 h-6')}</div>
      <div class="flex-1 min-w-0">
        <h1 class="font-extrabold text-lg">${t('Kisan Mitra AI')}</h1>
        <div class="text-xs text-primary font-semibold flex items-center gap-1"><span class="w-1.5 h-1.5 rounded-full bg-primary inline-block"></span>${t('Online · Voice-first, local languages')}</div>
      </div>
      <button id="voice-mute-toggle" role="switch" aria-label="${esc(t('Spoken replies'))}" class="w-10 h-10 rounded-full border border-border flex items-center justify-center hover:bg-muted transition shrink-0" title="${esc(t('Toggle spoken replies'))}"></button>
    </div>
    <div id="chat-log" role="log" aria-live="polite" aria-label="${esc(t('Conversation'))}" class="px-4 md:px-6 py-3 space-y-3 min-h-[40vh]"></div>
    <div class="px-4 md:px-6" id="suggestions-wrap">
      <p class="text-xs font-bold text-muted-foreground mb-2">${t('Suggested questions:')}</p>
      <div class="flex flex-col gap-2 mb-3" id="suggestions">
        ${suggestions.map((q) => `<button data-suggest="${esc(t(q))}" class="text-left text-sm border border-border rounded-xl px-3 py-2.5 hover:bg-muted transition">${t(q)}</button>`).join('')}
      </div>
    </div>
    <div class="sticky bottom-16 md:bottom-0 bg-background px-4 md:px-6 py-3 border-t border-border mt-2">
      <form id="chat-form" class="flex items-center gap-2">
        <input id="chat-input" aria-label="${t('Ask when, where, or whom to sell to...')}" autocomplete="off" placeholder="${t('Ask when, where, or whom to sell to...')}" class="flex-1 border border-border rounded-full px-4 py-3 bg-card" />
        <button type="button" id="mic-btn" aria-label="${t('Speak your question')}" class="w-11 h-11 shrink-0 rounded-full bg-primary text-primary-foreground flex items-center justify-center">${icon('mic', 'w-5 h-5')}</button>
        <button type="submit" aria-label="${t('Send')}" class="w-11 h-11 shrink-0 rounded-full bg-primary text-primary-foreground flex items-center justify-center">${icon('send', 'w-4 h-4')}</button>
      </form>
    </div>
  `);

  function bubble(msg) {
    const isBot = msg.role === 'bot';
    return `<div class="chat-bubble-in flex ${isBot ? 'justify-start' : 'justify-end'}">
      <div class="max-w-[85%] sm:max-w-[70%] rounded-2xl px-4 py-2.5 text-sm ${isBot ? 'bg-primary-light text-foreground rounded-tl-sm' : 'bg-primary text-primary-foreground rounded-tr-sm'}">${esc(msg.text).replace(/\n/g, '<br>')}${msg.ai ? `<div class="mt-1.5 inline-flex items-center gap-1 text-[10px] font-bold text-primary/80">${icon('zap', 'w-3 h-3')}AI</div>${agentExtrasHtml(msg)}` : ''}</div>
    </div>`;
  }

  function mount(root) {
    const log = root.querySelector('#chat-log');
    const form = root.querySelector('#chat-form');
    const input = root.querySelector('#chat-input');
    const suggestionsWrap = root.querySelector('#suggestions-wrap');
    const muteBtn = root.querySelector('#voice-mute-toggle');

    const history = store.get().chat;
    const initialText = isBuyer
      ? pick(
          'buyer.welcome',
          "🙏 Namaste! I'm Kisan Mitra AI. Ask me which verified farmers or FPOs have your crop available, today's mandi prices, or your offer status.",
          `🙏 नमस्ते! मैं किसान मित्र एआई हूँ। मुझसे पूछें किस सत्यापित किसान या एफपीओ के पास आपकी फ़सल उपलब्ध है, आज के मंडी भाव, या आपके ऑफ़र की स्थिति।`,
          `🙏 नमस्कार! मी किसान मित्र एआय आहे. मला विचारा कोणत्या सत्यापित शेतकऱ्याकडे किंवा एफपीओकडे तुमचे पीक उपलब्ध आहे, आजचे बाजार भाव, किंवा तुमच्या ऑफरची स्थिती.`,
        )
      : pick(
          'farmer.welcome',
          "🙏 Namaste! I'm Kisan Mitra AI. Ask me when, where, or whom to sell your produce to — I'll factor in prices, transport, commission and buyer reliability to find your best net return.",
          `🙏 नमस्ते! मैं किसान मित्र एआई हूँ। मुझसे पूछें कब, कहाँ, या किसे अपनी उपज बेचें — मैं कीमत, परिवहन, कमीशन और खरीदार की विश्वसनीयता को ध्यान में रखकर आपका सबसे अच्छा शुद्ध रिटर्न निकालूँगा।`,
          `🙏 नमस्कार! मी किसान मित्र एआय आहे. मला विचारा कधी, कुठे, किंवा कोणाला तुमचे उत्पादन विकायचे — मी किंमत, वाहतूक, कमिशन आणि खरेदीदाराची विश्वासार्हता लक्षात घेऊन तुमचा सर्वोत्तम निव्वळ परतावा शोधेन.`,
        );
    const initial = { role: 'bot', text: initialText };
    log.innerHTML = [initial, ...history].map(bubble).join('');
    if (history.length) suggestionsWrap.classList.add('hidden');
    log.scrollTop = log.scrollHeight;

    function styleMuteBtn() {
      const muted = store.get().voiceEnabled === false;
      muteBtn.setAttribute('aria-checked', String(!muted));
      muteBtn.innerHTML = icon(muted ? 'volumeOff' : 'volume', 'w-5 h-5');
      muteBtn.className = `w-10 h-10 rounded-full border flex items-center justify-center transition shrink-0 ${muted ? 'border-border text-muted-foreground' : 'border-primary/40 text-primary bg-primary-light'}`;
    }
    muteBtn.addEventListener('click', () => {
      const next = store.get().voiceEnabled === false;
      store.set({ voiceEnabled: next });
      if (!next) stopSpeaking();
      styleMuteBtn();
      toast(next ? 'Spoken replies on' : 'Spoken replies off', { icon: next ? 'volume' : 'volumeOff' });
    });
    styleMuteBtn();

    if (!history.length) speak(initialText);

    function send(text) {
      if (!text.trim()) return;
      const userMsg = { role: 'user', text };
      store.addChat(userMsg);
      log.insertAdjacentHTML('beforeend', bubble(userMsg));
      suggestionsWrap.classList.add('hidden');
      input.value = '';
      log.scrollTop = log.scrollHeight;
      const typingId = 'typing-' + Date.now();
      log.insertAdjacentHTML('beforeend', `<div id="${typingId}" class="chat-bubble-in flex justify-start"><div class="bg-primary-light rounded-2xl rounded-tl-sm px-4 py-3 text-sm flex gap-1"><span class="w-1.5 h-1.5 bg-primary/60 rounded-full animate-bounce"></span><span class="w-1.5 h-1.5 bg-primary/60 rounded-full animate-bounce" style="animation-delay:.15s"></span><span class="w-1.5 h-1.5 bg-primary/60 rounded-full animate-bounce" style="animation-delay:.3s"></span></div></div>`);
      log.scrollTop = log.scrollHeight;
      const deliver = (replyText, ai = false, extras = {}) => {
        document.getElementById(typingId)?.remove();
        const botMsg = { role: 'bot', text: replyText, ...(ai ? { ai: true, ...extras } : {}) };
        store.addChat(botMsg);
        log.insertAdjacentHTML('beforeend', bubble(botMsg));
        log.scrollTop = log.scrollHeight;
        speak(replyText);
      };
      if (isRemote() && api.ai) {
        // Real answers from Claude, grounded in the user's own lots and the market data on the server.
        const history = store.get().chat.slice(-9, -1).map((m) => ({ role: m.role === 'bot' ? 'assistant' : 'user', text: m.text }));
        api.post('api/ai/chat', { message: text.slice(0, 800), history })
          .then((r) => deliver(r.reply, true, { tools: r.tools, drafts: r.drafts, sources: r.sources }))
          .catch((e) => {
            if (e.code === 'ai_quota') toast(e.message, { tone: 'error', icon: 'alert' });
            deliver(botReply(text));   // never leave the user without an answer
          });
      } else {
        setTimeout(() => deliver(botReply(text)), 900);
      }
    }

    const pending = sessionStorage.getItem('km:pending-query');
    if (pending) { sessionStorage.removeItem('km:pending-query'); if (pending.trim()) send(pending); }

    form.addEventListener('submit', (e) => { e.preventDefault(); send(input.value); });
    // A draft only pre-fills the "new lot" form: nothing is created until the farmer presses Create there.
    log.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-draft]');
      if (!btn) return;
      sessionStorage.setItem('km:draft-lot', btn.dataset.draft);
      navigateTo('#/lots', true);
    });
    root.querySelectorAll('[data-suggest]').forEach((btn) => btn.addEventListener('click', () => send(btn.dataset.suggest)));

    // Hands-free voice loop: tap mic, speak your question, it's sent automatically and the
    // spoken reply comes back — not just "speech fills a text box you still have to submit".
    root.querySelector('#mic-btn').addEventListener('click', () => {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) { toast('Voice input not supported in this browser', { tone: 'error', icon: 'mic' }); return; }
      try {
        stopSpeaking();
        const rec = new SR();
        rec.lang = SPEECH_LOCALE[currentLangCode()] || 'en-IN';
        rec.interimResults = false;
        rec.maxAlternatives = 1;
        toast('Listening… speak now', { icon: 'mic' });
        rec.onresult = (e) => send(e.results[0][0].transcript);
        rec.onerror = (e) => { const message = listenError(e?.error); if (message) toast(message, { tone: 'error', icon: 'mic' }); };
        rec.start();
      } catch (e) {
        toast('Voice input unavailable right now.', { tone: 'error', icon: 'mic' });
      }
    });
  }

  return { html, mount };
}
