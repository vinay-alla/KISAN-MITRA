// @ts-check
// Reads the details of a lot from a spoken or typed sentence in English, Hindi or Marathi, with plain rules.
// Used when there is no Claude key or no server. It only knows the words listed here: anything it does not
// recognise is left empty for the farmer to fill in on the confirm screen. Pure, so it is tested in Node.

// Lower case, one spelling for the variants speech engines produce (nukta, chandrabindu), plain digits.
export function normalize(text) {
  return String(text || '')
    .normalize('NFD').replace(/[़​-‍]/g, '').normalize('NFC')
    .replace(/ँ/g, 'ं')
    .replace(/[०-९]/g, (d) => String(d.charCodeAt(0) - 0x0966))
    .toLowerCase()
    .replace(/(\d),(?=\d)/g, '$1')
    .replace(/(\d)(st|nd|rd|th)\b/g, '$1')
    .replace(/[,;:!?()"'।–—/-]|\.(?!\d)/g, ' ')
    .replace(/(\d)(?=\p{L})/gu, '$1 ')
    .replace(/\s+/g, ' ')
    .trim();
}

// [canonical value, spellings]. A spelling ending in * also matches longer words (Marathi suffixes).
const table = (rows) => rows.map(([value, spellings]) => [value, spellings.split('|').map((s) => {
  const open = s.endsWith('*');
  return { words: normalize(open ? s.slice(0, -1) : s).split(' '), open };
})]);

const CROPS = table([
  ['Tomato', 'tomato|tomatoes|tamatar|टमाटर*|टोमॅटो*|टोमैटो|टोमाटो'],
  ['Onion', 'onion|onions|pyaz|pyaaz|kanda|प्याज|कांदा*|कांदे*|कांद्या*'],
  ['Wheat', 'wheat|gehu|gehun|गेहूं|गेहू|गहू*|गव्हा*'],
  ['Cotton', 'cotton|kapas|kapus|कपास|कापूस*|कापसा*'],
  ['Soybean', 'soybean|soybeans|soyabean|soyabeans|soya bean|soya|सोयाबीन*|सोयाबिन*'],
]);

const PLACES = table([
  ['Nashik', 'nashik|nasik|नाशिक*|नासिक*'], ['Lasalgaon', 'lasalgaon|लासलगाव*|लासलगांव*'], ['Niphad', 'niphad|निफाड*'],
  ['Pimpalgaon', 'pimpalgaon|पिंपळगाव*|पिंपलगाव*|पिंपलगांव*|पिंपळगांव*'], ['Pune', 'pune|पुणे*|पुण्या*|पूना'],
  ['Malegaon', 'malegaon|मालेगाव*|मालेगांव*'], ['Amravati', 'amravati|amaravati|अमरावती*'], ['Nagpur', 'nagpur|नागपूर*|नागपुर*'],
  ['Solapur', 'solapur|sholapur|सोलापूर*|सोलापुर*'], ['Ahmednagar', 'ahmednagar|ahilyanagar|अहमदनगर*|अहिल्यानगर*'],
  ['Kolhapur', 'kolhapur|कोल्हापूर*|कोल्हापुर*'], ['Latur', 'latur|लातूर*|लातुर*'],
  ['Chhatrapati Sambhajinagar', 'sambhajinagar|aurangabad|संभाजीनगर*|औरंगाबाद*'], ['Yeola', 'yeola|येवला|येवल्या*'], ['Sangamner', 'sangamner|संगमनेर*'],
]);

const UNITS = table([
  ['quintal', 'quintal|quintals|qtl|क्विंटल*|क्विन्टल*|क्विंटाल*|कुंटल'],
  ['kg', 'kg|kgs|kilo|kilos|kilogram|kilograms|किलो*'],
  ['tonne', 'ton|tons|tonne|tonnes|टन'],
]);

const MONTHS = table([
  [0, 'january|jan|जनवरी|जानेवारी*'], [1, 'february|feb|फरवरी|फेब्रुवारी*'], [2, 'march|मार्च*'], [3, 'april|apr|अप्रैल|एप्रिल*'],
  [4, 'may|मई|मे'], [5, 'june|jun|जून*'], [6, 'july|jul|जुलाई|जुलै*'], [7, 'august|aug|अगस्त|ऑगस्ट*'], [8, 'september|sept|sep|सितंबर|सप्टेंबर*'],
  [9, 'october|oct|अक्टूबर|अक्तूबर|ऑक्टोबर*'], [10, 'november|nov|नवंबर|नोव्हेंबर*'], [11, 'december|dec|दिसंबर|डिसेंबर*'],
]);

const WEEKDAYS = table([
  [0, 'sunday|रविवार*|इतवार'], [1, 'monday|सोमवार*'], [2, 'tuesday|मंगलवार*|मंगळवार*'], [3, 'wednesday|बुधवार*'],
  [4, 'thursday|गुरुवार*|गुरूवार*|बृहस्पतिवार'], [5, 'friday|शुक्रवार*'], [6, 'saturday|शनिवार*|शनीवार*'],
]);

// Offsets from today. Longer phrases come first so "day after tomorrow" is not read as "tomorrow".
const RELATIVE = table([
  [2, 'day after tomorrow|परसों|परसो|परवा*'], [1, 'tomorrow|कल|उद्या*'], [0, 'today|आज*'],
  [7, 'next week|अगले हफ्ते|अगले सप्ताह|पुढच्या आठवड्यात|पुढील आठवड्यात'],
]);

const PREMIUM = table([['Premium Quality', 'premium|प्रीमियम*']]);

const NUMBERS = new Map(Object.entries({
  one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14,
  fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19, twenty: 20, thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90,
  एक: 1, दो: 2, तीन: 3, चार: 4, पांच: 5, छह: 6, छः: 6, सात: 7, आठ: 8, नौ: 9, दस: 10, ग्यारह: 11, बारह: 12, पंद्रह: 15, बीस: 20, पच्चीस: 25, तीस: 30, पैंतीस: 35,
  चालीस: 40, पैंतालीस: 45, पचास: 50, साठ: 60, सत्तर: 70, पचहत्तर: 75, अस्सी: 80, नब्बे: 90, डेढ: 1.5, ढाई: 2.5,
  दोन: 2, पाच: 5, सहा: 6, नऊ: 9, दहा: 10, अकरा: 11, बारा: 12, पंधरा: 15, वीस: 20, पंचवीस: 25, पस्तीस: 35, चाळीस: 40, पंचेचाळीस: 45, पन्नास: 50,
  पंच्याहत्तर: 75, ऐंशी: 80, नव्वद: 90, दीड: 1.5, अडीच: 2.5,
}).map(([word, n]) => [normalize(word), n]));
const SCALES = new Map(Object.entries({ hundred: 100, सौ: 100, शंभर: 100, thousand: 1000, हजार: 1000 }).map(([w, n]) => [normalize(w), n]));

// Marathi writes "five hundred" as one word: पाचशे.
function hundreds(token) {
  const stem = token.endsWith(normalize('शे')) ? token.slice(0, -2) : null;
  const n = stem ? NUMBERS.get(stem) : undefined;
  return n ? n * 100 : undefined;
}

// Replace runs of number words with digits: "two hundred" -> "200", "पाँच सौ" -> "500".
export function wordsToDigits(tokens) {
  const out = [];
  let total = 0, current = 0, inNumber = false;
  const flush = () => { if (inNumber) out.push(String(total + current)); total = 0; current = 0; inNumber = false; };
  for (const token of tokens) {
    const plain = NUMBERS.get(token) ?? hundreds(token);
    const scale = SCALES.get(token);
    if (plain !== undefined) { current += plain; inNumber = true; }
    else if (scale === 100) { current = (current || 1) * 100; inNumber = true; }
    else if (scale) { total += (current || 1) * scale; current = 0; inNumber = true; }
    else { flush(); out.push(token); }
  }
  flush();
  return out;
}

function matchesAt(tokens, i, spelling) {
  return spelling.words.every((word, k) => {
    const token = tokens[i + k];
    if (token === undefined) return false;
    return spelling.open && k === spelling.words.length - 1 ? token.startsWith(word) : token === word;
  });
}

// First match of any entry of a table: {value, at, length} or null. `rows` are tried in order.
function find(tokens, rows) {
  for (const [value, spellings] of rows) {
    for (let at = 0; at < tokens.length; at += 1) {
      const hit = spellings.find((s) => matchesAt(tokens, at, s));
      if (hit) return { value, at, length: hit.words.length };
    }
  }
  return null;
}
const valueAt = (tokens, i, rows) => {
  if (i < 0 || i >= tokens.length) return null;
  const row = rows.find(([, spellings]) => spellings.some((s) => s.words.length === 1 && matchesAt(tokens, i, s)));
  return row ? row[0] : null;
};

const isNumber = (token) => /^\d+(\.\d+)?$/.test(token || '');
const iso = (date) => date.toISOString().slice(0, 10);
const plusDays = (today, days) => { const d = new Date(today); d.setUTCDate(d.getUTCDate() + days); return iso(d); };
const GRADE_WORD = [normalize('ग्रेड'), 'grade'];
const GRADE_LETTER = new Map([['a', 'Grade A'], ['ए', 'Grade A'], ['अ', 'Grade A'], ['b', 'Grade B'], ['बी', 'Grade B'], ['ब', 'Grade B']]);

function readGrade(tokens) {
  if (find(tokens, PREMIUM)) return 'Premium Quality';
  for (let i = 0; i < tokens.length; i += 1) {
    if (!GRADE_WORD.includes(tokens[i])) continue;
    const grade = GRADE_LETTER.get(tokens[i + 1]) || GRADE_LETTER.get(tokens[i - 1]);
    if (grade) return grade;
  }
  return null;
}

// Returns {date, used}: `used` are the token positions that belong to the date, so they are not read as a quantity.
function readDate(tokens, today) {
  const now = new Date(`${today}T00:00:00Z`);
  // "15 December" or "December 15"
  for (let i = 0; i < tokens.length; i += 1) {
    const month = valueAt(tokens, i, MONTHS);
    if (month === null) continue;
    for (const k of [i - 1, i + 1]) {
      const day = Number(tokens[k]);
      if (!isNumber(tokens[k]) || !Number.isInteger(day) || day < 1 || day > 31) continue;
      let date = new Date(Date.UTC(now.getUTCFullYear(), month, day));
      if (date < now) date = new Date(Date.UTC(now.getUTCFullYear() + 1, month, day));
      if (date.getUTCMonth() === month) return { date: iso(date), used: [i, k] };
    }
  }
  // "in 3 days", "3 दिन में", "3 दिवसांनी"
  for (let i = 0; i < tokens.length - 1; i += 1) {
    if (isNumber(tokens[i]) && /^(days?|दिन|दिनो.*|दिवस.*)$/u.test(tokens[i + 1]) && Number(tokens[i]) <= 365) {
      return { date: plusDays(now, Number(tokens[i])), used: [i, i + 1] };
    }
  }
  const relative = find(tokens, RELATIVE);
  if (relative) return { date: plusDays(now, relative.value), used: [] };
  const weekday = find(tokens, WEEKDAYS);
  if (weekday) return { date: plusDays(now, ((weekday.value - now.getUTCDay() + 7) % 7) || 7), used: [] };
  return { date: null, used: [] };
}

function readQuantity(tokens, used) {
  const free = (i) => isNumber(tokens[i]) && !used.includes(i);
  for (let i = 0; i < tokens.length; i += 1) {
    const unit = valueAt(tokens, i, UNITS);
    if (!unit) continue;
    for (const k of [i - 1, i + 1]) if (free(k)) return { quantity: Number(tokens[k]), unit };
  }
  // No unit said: take the only number there is, as quintals. The confirm screen shows it.
  const rest = tokens.map((_, i) => i).filter(free).filter((i) => tokens[i].length < 7);
  return rest.length === 1 ? { quantity: Number(tokens[rest[0]]), unit: 'quintal' } : { quantity: null, unit: null };
}

// The same shape the server returns from Claude, so the confirm screen treats both alike.
export function parseLot(text, today) {
  const tokens = wordsToDigits(normalize(text).split(' ').filter(Boolean));
  const { date, used } = readDate(tokens, today);
  const { quantity, unit } = readQuantity(tokens, used);
  const usable = quantity !== null && quantity > 0 && toQuintals(quantity, unit) <= 100000;
  return {
    crop: find(tokens, CROPS)?.value ?? null,
    quantity: usable ? quantity : null,
    unit: usable ? unit : null,
    grade: readGrade(tokens),
    readyDate: date,
    location: find(tokens, PLACES)?.value ?? null,
  };
}

// Lots are held in quintals.
export function toQuintals(quantity, unit) {
  const factor = unit === 'kg' ? 0.01 : unit === 'tonne' ? 10 : 1;
  return Math.round(quantity * factor * 1000) / 1000;
}
