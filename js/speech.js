// @ts-check
// Listening and speaking in the app's languages, using what the browser and device provide. Which
// languages actually work depends on them, so every failure is reported instead of passing silently.
import { LANGS } from './langs.js';

export const SPEECH_LOCALE = Object.fromEntries(LANGS.map((l) => [l.code, l.locale]));

/**
 * The language a piece of text is written in, so that a matching voice reads it.
 * Hindi and Marathi share a script: the app's language decides between them.
 * @param {string} text
 * @param {string} appCode
 */
export function languageOfText(text, appCode) {
  if (/[ঀ-৿]/.test(text)) return 'bn';
  if (/[ఀ-౿]/.test(text)) return 'te';
  if (/[஀-௿]/.test(text)) return 'ta';
  if (/[ऀ-ॣ०-ॿ]/.test(text)) return appCode === 'mr' ? 'mr' : 'hi';
  return 'en';
}

/**
 * An installed voice that can read this language, or null. A Hindi voice can read Marathi.
 * @param {Array<{ lang: string, default?: boolean, localService?: boolean }>} voices
 * @param {string} code
 */
export function pickVoice(voices, code) {
  const tag = (v) => String(v.lang).toLowerCase().replace('_', '-');
  for (const language of code === 'mr' ? ['mr', 'hi'] : [code]) {
    const same = voices.filter((v) => tag(v) === language || tag(v).startsWith(`${language}-`));
    const best = same.find((v) => tag(v) === `${language}-in` && v.localService) || same.find((v) => tag(v) === `${language}-in`) || same[0];
    if (best) return best;
  }
  return null;
}

/**
 * Some browsers stop a long utterance part way, so text is spoken sentence by sentence.
 * @param {string} text
 */
export function speechChunks(text, max = 160) {
  const out = [];
  for (const sentence of text.split(/(?<=[.!?।])\s+|\n+/)) {
    let rest = sentence.trim();
    while (rest.length > max) {
      const space = rest.lastIndexOf(' ', max);
      const cut = space > 0 ? space : max;
      out.push(rest.slice(0, cut).trim());
      rest = rest.slice(cut).trim();
    }
    if (rest) out.push(rest);
  }
  return out;
}

/** The message (an English key for t()) for a speech recognition error, or null when nothing needs saying. */
export function listenError(code) {
  if (code === 'aborted') return null;
  if (code === 'not-allowed' || code === 'service-not-allowed') return 'Microphone permission was refused. Type the sentence instead.';
  if (code === 'language-not-supported') return 'This browser cannot listen in this language. Type instead.';
  if (code === 'network') return 'Voice recognition needs an internet connection.';
  if (code === 'audio-capture') return 'No microphone was found.';
  return 'Could not hear you clearly. Try again.';
}

let waiting = 0;   // only the newest request to speak may speak, once the voices have loaded

/**
 * @param {string} text
 * @param {{ appCode: string, onNoVoice?: (code: string) => void }} options
 */
export function sayAloud(text, { appCode, onNoVoice }) {
  const synth = window.speechSynthesis;
  if (!synth) return;
  const ticket = ++waiting;
  synth.cancel();
  const clean = text.replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/gu, '').trim();
  if (!clean) return;
  const code = languageOfText(clean, appCode);
  const run = () => {
    if (ticket !== waiting) return;
    const voices = synth.getVoices?.() || [];
    const voice = pickVoice(voices, code);
    // With a list of voices and none for this language, speaking would give silence or nonsense.
    if (!voice && voices.length && code !== 'en') { onNoVoice?.(code); return; }
    for (const part of speechChunks(clean)) {
      const utter = new SpeechSynthesisUtterance(part);
      utter.lang = voice?.lang || SPEECH_LOCALE[code];
      if (voice) utter.voice = /** @type {SpeechSynthesisVoice} */ (voice);
      utter.rate = 0.95;
      synth.speak(utter);
    }
  };
  // Browsers load their voices after the page: wait for them once, but not for ever.
  if (synth.getVoices && !synth.getVoices().length && synth.addEventListener) {
    let done = false;
    const once = () => { if (!done) { done = true; run(); } };
    synth.addEventListener('voiceschanged', once, { once: true });
    setTimeout(once, 600);
  } else run();
}

export function stopSpeaking() {
  waiting += 1;
  window.speechSynthesis?.cancel();
}
