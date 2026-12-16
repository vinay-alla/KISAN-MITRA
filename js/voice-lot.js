// @ts-check
// Reads the details of a lot from a spoken or typed sentence in English, Hindi, Bengali, Marathi,
// Telugu or Tamil, with plain rules.
// Used when there is no Claude key or no server. It only knows the words listed here: anything it does not
// recognise is left empty for the farmer to fill in on the confirm screen. Pure, so it is tested in Node.

// Lower case, one spelling for the variants speech engines produce (nukta, chandrabindu, joiners), plain digits.
export function normalize(text) {
  return String(text || '')
    .normalize('NFD').replace(/[़​-‍]/g, '').normalize('NFC')
    .replace(/ँ/g, 'ं')
    .replace(/\u0981/g, '') // Bengali chandrabindu: পেঁয়াজ is often written without it
    .replace(/[०-९]/g, (d) => String(d.charCodeAt(0) - 0x0966))
    .replace(/[০-৯]/g, (d) => String(d.charCodeAt(0) - 0x09e6))
    .replace(/[౦-౯]/g, (d) => String(d.charCodeAt(0) - 0x0c66))
    .replace(/[௦-௯]/g, (d) => String(d.charCodeAt(0) - 0x0be6))
    .toLowerCase()
    .replace(/(\d),(?=\d)/g, '$1')
    .replace(/(\d)(st|nd|rd|th)\b/g, '$1')
    .replace(/(\d)(ই|শে|লা|রা|ঠা)(?=\s|$)/g, '$1') // Bengali dates: ১৫ই, ২০শে, ১লা
    .replace(/[,;:!?()"'।–—/-]|\.(?!\d)/g, ' ')
    .replace(/(\d)(?=\p{L})/gu, '$1 ')
    .replace(/\s+/g, ' ')
    .trim();
}

// [canonical value, spellings]. A spelling ending in * also matches longer words (case endings).
const table = (rows) => rows.map(([value, spellings]) => [value, spellings.split('|').map((s) => {
  const open = s.endsWith('*');
  return { words: normalize(open ? s.slice(0, -1) : s).split(' '), open };
})]);

const CROPS = table([
  ['Tomato', 'tomato|tomatoes|tamatar|टमाटर*|टोमॅटो*|टोमैटो|टोमाटो|টমেটো*|টম্যাটো*|టమాట*|టొమాటో*|தக்காளி*'],
  ['Onion', 'onion|onions|pyaz|pyaaz|kanda|प्याज|कांदा*|कांदे*|कांद्या*|পেঁয়াজ*|পিঁয়াজ*|ఉల్లి*|வெங்காய*'],
  ['Wheat', 'wheat|gehu|gehun|गेहूं|गेहू|गहू*|गव्हा*|গম|গমের|గోధుమ*|கோதுமை*'],
  ['Cotton', 'cotton|kapas|kapus|कपास|कापूस*|कापसा*|তুলা*|তুলো*|కపాస్|పత్తి*|பருத்தி*'],
  ['Soybean', 'soybean|soybeans|soyabean|soyabeans|soya bean|soya|सोयाबीन*|सोयाबिन*|সয়াবিন*|সোয়াবিন*|సోయా*|சோயா*'],
]);

const PLACES = table([
  ['Nashik', 'nashik|nasik|नाशिक*|नासिक*|নাশিক*|নাসিক*|నాసిక్*|నాశిక్*|நாசிக்*|நாஷிக்*'], ['Lasalgaon', 'lasalgaon|लासलगाव*|लासलगांव*|লাসলগাঁও*|লাসালগাঁও*|లాసల్‌గావ్*|లాసల్ గావ్*|லாசல்காவ்*|லசல்காவ்*'], ['Niphad', 'niphad|निफाड*|নিফাড*|নিফাদ*|నిఫాడ్*|నిఫాద్*|நிபாத்*|நிஃபாட்*'],
  ['Pimpalgaon', 'pimpalgaon|पिंपळगाव*|पिंपलगाव*|पिंपलगांव*|पिंपळगांव*|পিম্পলগাঁও*|పింపల్‌గావ్*|పింపాల్‌గావ్*|பிம்பல்காவ்*'], ['Pune', 'pune|पुणे*|पुण्या*|पूना|পুনে*|পুণে*|పూణే*|పుణే*|పూనే*|புனே*|பூனே*'],
  ['Malegaon', 'malegaon|मालेगाव*|मालेगांव*|মালেগাঁও*|మాలేగావ్*|மாலேகாவ்*'], ['Amravati', 'amravati|amaravati|अमरावती*|অমরাবতী*|অমরাবতি*|అమరావతి*|அமராவதி*'], ['Nagpur', 'nagpur|नागपूर*|नागपुर*|নাগপুর*|నాగ్‌పూ*|నాగపూ*|நாக்பூ*'],
  ['Solapur', 'solapur|sholapur|सोलापूर*|सोलापुर*|সোলাপুর*|సోలాపూ*|షోలాపూ*|சோலாப்பூ*|சோலாபூ*'], ['Ahmednagar', 'ahmednagar|ahilyanagar|अहमदनगर*|अहिल्यानगर*|আহমেদনগর*|অহল্যানগর*|అహ్మద్‌నగర్*|అహిల్యానగర్*|அகமதுநக*|அகில்யாநக*'],
  ['Kolhapur', 'kolhapur|कोल्हापूर*|कोल्हापुर*|কোলহাপুর*|కొల్హాపూ*|கோலாப்பூ*|கோலாபூ*'], ['Latur', 'latur|लातूर*|लातुर*|লাতুর*|లాతూ*|లాతుర్*|லாத்தூ*|லாதூ*'],
  ['Chhatrapati Sambhajinagar', 'sambhajinagar|aurangabad|संभाजीनगर*|औरंगाबाद*|সম্ভাজিনগর*|ঔরঙ্গাবাদ*|আওরঙ্গাবাদ*|సంభాజీనగర్*|ఔరంగాబాద్*|சம்பாஜிநக*|அவுரங்காபா*|ஔரங்காபா*'], ['Yeola', 'yeola|येवला|येवल्या*|ইয়েওলা*|యేవలా*|యెవలా*|யேவலா*|யேவ்லா*'], ['Sangamner', 'sangamner|संगमनेर*|সঙ্গমনের*|సంగమ్‌నేర్*|సంగమనేర్*|சங்கம்னே*|சங்கமனே*'],
]);

const UNITS = table([
  ['quintal', 'quintal|quintals|qtl|क्विंटल*|क्विन्टल*|क्विंटाल*|कुंटल|কুইন্টাল*|কুইন্টল*|క్వింటా*|குவிண்டா*|குவின்டா*'],
  ['kg', 'kg|kgs|kilo|kilos|kilogram|kilograms|किलो*|কেজি*|কিলো*|కిలో*|కేజీ*|కేజి*|கிலோ*'],
  ['tonne', 'ton|tons|tonne|tonnes|टन|টন|টনের|టన్|టన్ను*|டன்*'],
]);

const MONTHS = table([
  [0, 'january|jan|जनवरी|जानेवारी*|জানুয়ারি*|জানুয়ারী*|జనవరి*|ஜனவரி*'], [1, 'february|feb|फरवरी|फेब्रुवारी*|ফেব্রুয়ারি*|ফেব্রুয়ারী*|ఫిబ్రవరి*|பிப்ரவரி*'], [2, 'march|मार्च*|মার্চ*|మార్చి*|మార్చ్*|மார்ச்*'], [3, 'april|apr|अप्रैल|एप्रिल*|এপ্রিল*|ఏప్రిల్*|ஏப்ர*'],
  [4, 'may|मई|मे|মে|మే|மே'], [5, 'june|jun|जून*|জুন*|జూన్*|ஜூன்*'], [6, 'july|jul|जुलाई|जुलै*|জুলাই*|జూలై*|జులై*|ஜூலை*'], [7, 'august|aug|अगस्त|ऑगस्ट*|আগস্ট*|অগাস্ট*|ఆగస్ట*|ஆகஸ்ட*|ஆகஸ்*'], [8, 'september|sept|sep|सितंबर|सप्टेंबर*|সেপ্টেম্বর*|సెప్టెంబ*|செப்டம்ப*'],
  [9, 'october|oct|अक्टूबर|अक्तूबर|ऑक्टोबर*|অক্টোবর*|అక్టోబ*|அக்டோப*'], [10, 'november|nov|नवंबर|नोव्हेंबर*|নভেম্বর*|నవంబ*|நவம்ப*'], [11, 'december|dec|दिसंबर|डिसेंबर*|ডিসেম্বর*|డిసెంబ*|டிசம்ப*'],
]);

const WEEKDAYS = table([
  [0, 'sunday|रविवार*|इतवार|রবিবার*|ఆదివార*|ஞாயிறு|ஞாயிற்று*'], [1, 'monday|सोमवार*|সোমবার*|సోమవార*|திங்க*'], [2, 'tuesday|मंगलवार*|मंगळवार*|মঙ্গলবার*|మంగళవార*|செவ்வா*'], [3, 'wednesday|बुधवार*|বুধবার*|బుధవార*|புதன்*'],
  [4, 'thursday|गुरुवार*|गुरूवार*|बृहस्पतिवार|বৃহস্পতিবার*|గురువార*|வியாழ*'], [5, 'friday|शुक्रवार*|শুক্রবার*|శుక్రవార*|வெள்ளி|வெள்ளிக்*'], [6, 'saturday|शनिवार*|शनीवार*|শনিবার*|శనివార*|சனி*'],
]);

// Offsets from today. Longer phrases come first so "day after tomorrow" is not read as "tomorrow".
const RELATIVE = table([
  [2, 'day after tomorrow|परसों|परसो|परवा*|পরশু*|ఎల్లుండి*|நாளை மறுநாள்*|நாளைமறுநாள்*'],
  [1, 'tomorrow|कल|उद्या*|কাল|কালকে|আগামীকাল*|రేపు|రేపటి*|நாளை|நாளைக்கு'],
  [0, 'today|आज*|আজ|আজকে|ఈరోజు*|ఈ రోజు*|నేడు|இன்று|இன்றைக்கு|இன்னைக்கு'],
  [7, 'next week|अगले हफ्ते|अगले सप्ताह|पुढच्या आठवड्यात|पुढील आठवड्यात|পরের সপ্তাহ*|আগামী সপ্তাহ*|వచ్చే వార*|வரும் வார*|அடுத்த வார*'],
]);

const PREMIUM = table([['Premium Quality', 'premium|प्रीमियम*|প্রিমিয়াম*|ప్రీమియ*|பிரீமிய*']]);

const NUMBERS = new Map(Object.entries({
  one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14,
  fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19, twenty: 20, thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90,
  एक: 1, दो: 2, तीन: 3, चार: 4, पांच: 5, छह: 6, छः: 6, सात: 7, आठ: 8, नौ: 9, दस: 10, ग्यारह: 11, बारह: 12, पंद्रह: 15, बीस: 20, पच्चीस: 25, तीस: 30, पैंतीस: 35,
  चालीस: 40, पैंतालीस: 45, पचास: 50, साठ: 60, सत्तर: 70, पचहत्तर: 75, अस्सी: 80, नब्बे: 90, डेढ: 1.5, ढाई: 2.5,
  दोन: 2, पाच: 5, सहा: 6, नऊ: 9, दहा: 10, अकरा: 11, बारा: 12, पंधरा: 15, वीस: 20, पंचवीस: 25, पस्तीस: 35, चाळीस: 40, पंचेचाळीस: 45, पन्नास: 50,
  पंच्याहत्तर: 75, ऐंशी: 80, नव्वद: 90, दीड: 1.5, अडीच: 2.5,
  // Bengali
  এক: 1, দুই: 2, দু: 2, তিন: 3, চার: 4, পাঁচ: 5, ছয়: 6, সাত: 7, আট: 8, নয়: 9, দশ: 10, এগারো: 11, বারো: 12, পনেরো: 15, বিশ: 20, কুড়ি: 20, পঁচিশ: 25,
  ত্রিশ: 30, তিরিশ: 30, পঁয়ত্রিশ: 35, চল্লিশ: 40, পঁয়তাল্লিশ: 45, পঞ্চাশ: 50, ষাট: 60, সত্তর: 70, পঁচাত্তর: 75, আশি: 80, নব্বই: 90, দেড়: 1.5, আড়াই: 2.5,
  // Telugu
  ఒక: 1, ఒకటి: 1, రెండు: 2, మూడు: 3, నాలుగు: 4, ఐదు: 5, అయిదు: 5, ఆరు: 6, ఏడు: 7, ఎనిమిది: 8, తొమ్మిది: 9, పది: 10, పదకొండు: 11, పన్నెండు: 12,
  పదిహేను: 15, ఇరవై: 20, ముప్పై: 30, ముప్ఫై: 30, నలభై: 40, యాభై: 50, ఏభై: 50, అరవై: 60, డెబ్బై: 70, ఎనభై: 80, తొంభై: 90,
  // Tamil, including the joining forms of the tens (முப்பத்தி ஐந்து) and the one-word hundreds
  ஒன்று: 1, ஒரு: 1, இரண்டு: 2, ரெண்டு: 2, மூன்று: 3, மூணு: 3, நான்கு: 4, நாலு: 4, ஐந்து: 5, அஞ்சு: 5, ஆறு: 6, ஏழு: 7, எட்டு: 8, ஒன்பது: 9, பத்து: 10,
  பதினொன்று: 11, பன்னிரண்டு: 12, பதினைந்து: 15, இருபது: 20, இருபத்தைந்து: 25, முப்பது: 30, நாற்பது: 40, ஐம்பது: 50, அறுபது: 60, எழுபது: 70, எண்பது: 80,
  தொண்ணூறு: 90, இருபத்தி: 20, முப்பத்தி: 30, நாற்பத்தி: 40, ஐம்பத்தி: 50, அறுபத்தி: 60, எழுபத்தி: 70, எண்பத்தி: 80,
  இருநூறு: 200, முந்நூறு: 300, முன்னூறு: 300, நானூறு: 400, ஐநூறு: 500, ஐந்நூறு: 500, அறுநூறு: 600, எழுநூறு: 700, எண்ணூறு: 800,
}).map(([word, n]) => [normalize(word), n]));
const SCALES = new Map(Object.entries({
  hundred: 100, सौ: 100, शंभर: 100, শো: 100, শ: 100, వంద: 100, వందల: 100, వందలు: 100, నూరు: 100, நூறு: 100,
  thousand: 1000, हजार: 1000, হাজার: 1000, వెయ్యి: 1000, వేల: 1000, వేలు: 1000, ஆயிரம்: 1000,
}).map(([w, n]) => [normalize(w), n]));

// Marathi and Bengali write "five hundred" as one word: पाचशे, পাঁচশো.
const HUNDRED_ENDINGS = ['शे', 'শো', 'শ'].map(normalize);
function hundreds(token) {
  for (const ending of HUNDRED_ENDINGS) {
    const n = token.endsWith(ending) ? NUMBERS.get(token.slice(0, -ending.length)) : undefined;
    if (n) return n * 100;
  }
  return undefined;
}

// Tamil ஒரு and Telugu ఒక also mean "a", so they count as 1 only before a unit or a scale.
const ARTICLES = new Set(['ஒரு', 'ఒక'].map(normalize));
const isMeasure = (token) => token !== undefined && (SCALES.has(token) || valueAt([token], 0, UNITS) !== null);

// Replace runs of number words with digits: "two hundred" -> "200", "पाँच सौ" -> "500".
export function wordsToDigits(tokens) {
  const out = [];
  let total = 0, current = 0, inNumber = false;
  const flush = () => { if (inNumber) out.push(String(total + current)); total = 0; current = 0; inNumber = false; };
  for (const [i, token] of tokens.entries()) {
    const article = ARTICLES.has(token) && !isMeasure(tokens[i + 1]);
    const plain = article ? undefined : NUMBERS.get(token) ?? hundreds(token);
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
const GRADE_WORD = ['grade', 'ग्रेड', 'গ্রেড', 'గ్రేడ్', 'கிரேடு', 'கிரேட்', 'தரம்'].map(normalize);
/** @type {[string, string[]][]} */
const GRADE_LETTERS = [['Grade A', ['a', 'ए', 'अ', 'এ', 'ఏ', 'ஏ']], ['Grade B', ['b', 'बी', 'ब', 'বি', 'బి', 'பி']]];
const GRADE_LETTER = new Map();
for (const [grade, letters] of GRADE_LETTERS) for (const letter of letters) GRADE_LETTER.set(normalize(letter), grade);

function readGrade(tokens) {
  if (find(tokens, PREMIUM)) return 'Premium Quality';
  for (let i = 0; i < tokens.length; i += 1) {
    if (!GRADE_WORD.includes(tokens[i])) continue;
    const grade = GRADE_LETTER.get(tokens[i + 1]) || GRADE_LETTER.get(tokens[i - 1]);
    if (grade) return grade;
  }
  return null;
}

const DAYS = new RegExp(`^(days?|${['दिन', 'दिनो.*', 'दिवस.*', 'দিন.*', 'రోజు.*', 'நாள்.*', 'நாட்.*', 'நாளில்.*'].join('|')})$`, 'u');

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
  // "in 3 days", "3 दिन में", "3 दिवसांनी", "3 দিনে", "3 రోజుల్లో", "3 நாட்களில்"
  for (let i = 0; i < tokens.length - 1; i += 1) {
    if (isNumber(tokens[i]) && DAYS.test(tokens[i + 1]) && Number(tokens[i]) <= 365) {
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
