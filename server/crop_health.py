"""Check crop health: what might be wrong with a plant in a photo. Separate from quality grading.

This is never a diagnosis. The model's answer is held to a strict shape, and anything that reads like a
pesticide name or dose is removed: a farmer should get that only from someone who has seen the field.
"""
import json
import re
import unicodedata
from pathlib import Path

from .ai import LANG_NAME, request_claude
from .messages import code as language_code
from .util import ApiError

REFERENCE = json.loads((Path(__file__).parent / 'knowledge' / 'crop_health.json').read_text(encoding='utf-8'))
CROPS = tuple(REFERENCE['crops'])
CONFIDENCE = ('low', 'medium', 'high')
OTHER_IDS = ('healthy', 'other', 'unsure')

def _pattern(*parts):
    return re.compile(unicodedata.normalize('NFC', '|'.join(parts)), re.IGNORECASE)


# A number followed by a unit, in the scripts the app answers in. \d also matches Indian digits.
_UNITS = (
    r'ml|millilit(?:er|re)s?|lit(?:er|re)s?|l\b|mg|g\b|gm|grams?|kg|ec\b|sc\b|wp\b|wg\b|sl\b',
    r'मिली|मि\.?\s?ली|मिलि|ग्राम|ग्रॅम|किलो(?!मी)|लीटर|लिटर',                                    # Hindi, Marathi
    r'মিলি|মি\.\s?লি|গ্রাম|গ্রা\.|কেজি|কিলো(?!মি)|লিটার|সি\.?সি',                                  # Bengali
    # Telugu and Tamil words for "village" start like "gram", so the unit endings are spelled out.
    r'మి\.?\s?లీ|మిల్లీ(?!మీ)|ఎం\.?\s?ఎల్|గ్రాము|గ్రామ్|గ్రా(?![\u0C00-\u0C7F])|కిలో(?!మీ)|కేజీ|కేజి|లీటర',
    r'மி\.?\s?லி|மில்லி(?!மீ)|எம்\.?\s?எல்|கிராம்|கிராமு|கி\.\s?(?!மீ)|கிலோ(?!மீ)|லிட்டர|லி\.',            # Tamil
)
_DOSE = _pattern(r'\d\s*(?:' + '|'.join(_UNITS) + ')', r'\d\s*%\s*(?:ec|sc|wp|wg|sl)\b')

# Common active ingredients. Not exhaustive: the prompt asks for none, and this catches the usual slips.
# Indian-language entries are the distinctive part of each name, because spellings vary.
_CHEMICAL = _pattern(
    r'mancozeb|chlorothalonil|carbendazim|hexaconazole|propiconazole|tebuconazole|azoxystrobin|metalaxyl|copper\s+oxychloride|streptomycin|streptocycline',
    r'imidacloprid|thiamethoxam|acetamiprid|fipronil|chlorpyri|cypermethrin|deltamethrin|lambda[\s-]?cyhalothrin|emamectin|spinosad|profenophos|profenofos',
    r'monocrotophos|quinalphos|dimethoate|indoxacarb|chlorantraniliprole|acephate|triazophos',
    # Devanagari
    r'मैंकोज|मॅन्कोझ|कोज़?ेब|कोझेब|क्लोरोथ[ाैॅे]लोनिल|बेंडा[जझ]|बेन्डा[जझ]|कोन[ाॅे]?[जझ]़?ोल|स्ट्र[ोॉ]बिन|ल[ैेॅा]क्सिल|क्स[ीि]\s?क्लोर|स्ट्रेप्टो',
    r'इमिडाक्लो|इमिडॅक्लो|क्लोप्रिड|म[ेि]थ[ोॉ]क्साम|मिप्रिड|फिप्रोनिल|क्लोरो?पायरी|पा[यइ]र[ीि]फ|मेथ्र[िी]न|लोथ्र[िी]न|मेक्ट[िी]न|स्प[ाि]इ?नोस',
    r'प्रोफेनो|क्रोटोफ|क्विन[ाॉ]लफ|ज[ोॉ]फ[ाॉ]स|म[ेि]थोएट|क्साकार्ब|निलिप्रोल|[एऍअ]स[ीि]फेट|ऐस[ीि]?फेट',
    # Bengali
    r'ম্যানকো|ম্যাঙ্কো|কোজেব|ক্লোরোথ্যালোনিল|বেন্ডাজ|বেনডাজ|কোনা?[জয]ো?ল|স্ট্রোবিন|ল(?:্য)?াক্সিল|ক্সি\s?ক্লোর|স্ট্রেপ্টো',
    r'ইমিডাক্লো|ক্লোপ্রিড|ম[েি]থোক্সাম|মিপ্রিড|ফিপ্রোনিল|ক্লোরো?পাইরি|পাইরিফ|মেথ্রিন|লোথ্রিন|মেক্টিন|স্পিনোস',
    r'প্রোফেনো|ক্রোটোফ|কুইনালফ|জোফস|মেথোয়েট|ক্সাকার্ব|নিলিপ্রোল|অ্যাসিফেট|এসিফেট',
    # Telugu
    r'మ(?:్య)?ాంకోజ|కోజెబ|క్లోరోథలోనిల్|బెండ[ాి]?జి|కోన[ాే]?జోల్|స్ట్రోబిన్|లాక్సిల్|క్స[ిీ]\s?క్లోరై|స్ట్రెప్టో',
    r'ఇమిడాక్లో|క్లోప్రిడ్|మ[ెి]థాక్సా|మిప్రిడ్|ఫిప్రోనిల్|క్లోర[ిో]?పైరి|పైరిఫా|మెత్రిన్|లోత్రిన్|మెక్టిన్|స్పినోస',
    r'ఫెనోఫా|క్రోటోఫా|క్వినాల్|జోఫాస్|థోయేట్|క్సాకార్బ్|నిలిప్రోల్|ఎసిఫేట్|అసిఫేట్',
    # Tamil
    r'ன்கோ[செஸ]|கோ[சஸ]ெப்|குளோரோதலோனில்|பெ[ன்ண]்டா?[சஜ]ி|கோன[சஜஸ]ோல்|ஸ்ட்ரோபின்|லாக்[சஸ]ில்|ஆக்[ஸச]ி\s?(?:குளோர|க்ளோர)|ஸ்ட்ரெப்ட',
    r'இமிடா(?:க்|குள)|(?:குளோ|க்ளோ)(?:பி|ப்)ரிட|மெத்தாக்[சஸ]ா|மி(?:ப்|பி)ரிட|ிப்ரோ[னந]ில்|(?:குளோர்|க்ளோர்)\s?பைரி|பைரி[பஃ]|மெத்ரின்|லோத்ரின்|மெக்(?:ட்)?டின்|ஸ்ப[ைி]னோ[சஸ]',
    r'ரோ[பஃ]ெனோ|(?:குரோ|க்ரோ)(?:ட்)?டோ|கு[யவ]ினால்|சோபாஸ்|மெத்தோயேட்|க்[சஸ]ாகார்ப்|[னந]ிலி(?:ப்ரோ|புரோ)ல்|அசி[பஃ]ேட்',
)

SAFE_STEP = {
    'en': 'Remove badly affected leaves and show a sample to your Krishi Vigyan Kendra before spraying anything.',
    'hi': 'बुरी तरह प्रभावित पत्तियाँ हटाएँ और कुछ भी छिड़कने से पहले नमूना कृषि विज्ञान केंद्र को दिखाएँ।',
    'mr': 'जास्त बाधित पाने काढा आणि काहीही फवारण्यापूर्वी नमुना कृषी विज्ञान केंद्राला दाखवा.',
    'bn': 'বেশি আক্রান্ত পাতা তুলে ফেলুন এবং কিছু স্প্রে করার আগে নমুনা কৃষি বিজ্ঞান কেন্দ্রে দেখান।',
    'te': 'ఎక్కువగా దెబ్బతిన్న ఆకులను తీసివేయండి, ఏదైనా పిచికారీ చేసే ముందు నమూనాను కృషి విజ్ఞాన కేంద్రంలో చూపించండి.',
    'ta': 'அதிகம் பாதிக்கப்பட்ட இலைகளை அகற்றுங்கள்; எதையும் தெளிப்பதற்கு முன் மாதிரியை வேளாண் அறிவியல் நிலையத்தில் காட்டுங்கள்.',
}
SAFE_KVK = {
    'en': 'Contact your Krishi Vigyan Kendra if it spreads, covers much of the field, or before using any chemical.',
    'hi': 'यदि यह फैले, खेत के बड़े हिस्से में हो, या कोई रसायन इस्तेमाल करने से पहले कृषि विज्ञान केंद्र से संपर्क करें।',
    'mr': 'हे पसरत असल्यास, शेताच्या मोठ्या भागात असल्यास किंवा कोणतेही रसायन वापरण्यापूर्वी कृषी विज्ञान केंद्राशी संपर्क साधा.',
    'bn': 'রোগ ছড়ালে, খেতের বড় অংশে দেখা দিলে, বা কোনো রাসায়নিক ব্যবহারের আগে কৃষি বিজ্ঞান কেন্দ্রে যোগাযোগ করুন।',
    'te': 'ఇది వ్యాపిస్తే, పొలంలో ఎక్కువ భాగంలో కనిపిస్తే, లేదా ఏదైనా రసాయనం వాడే ముందు కృషి విజ్ఞాన కేంద్రాన్ని సంప్రదించండి.',
    'ta': 'இது பரவினால், வயலின் பெரும் பகுதியில் இருந்தால், அல்லது எந்த இரசாயனத்தையும் பயன்படுத்தும் முன் வேளாண் அறிவியல் நிலையத்தைத் தொடர்பு கொள்ளுங்கள்.',
}
# Shown when the server has no AI key. It says plainly that the photo was not looked at.
DEMO = {
    'en': {'issue': 'Example only: your photo was not analysed', 'symptoms': ['Brown spots on older leaves (an example, not from your photo)']},
    'hi': {'issue': 'केवल उदाहरण: आपकी फ़ोटो की जाँच नहीं हुई', 'symptoms': ['पुरानी पत्तियों पर भूरे धब्बे (उदाहरण, आपकी फ़ोटो से नहीं)']},
    'mr': {'issue': 'फक्त उदाहरण: तुमचा फोटो तपासलेला नाही', 'symptoms': ['जुन्या पानांवर तपकिरी ठिपके (उदाहरण, तुमच्या फोटोतून नाही)']},
    'bn': {'issue': 'শুধু উদাহরণ: আপনার ছবি বিশ্লেষণ করা হয়নি', 'symptoms': ['পুরনো পাতায় বাদামি দাগ (একটি উদাহরণ, আপনার ছবি থেকে নয়)']},
    'te': {'issue': 'ఉదాహరణ మాత్రమే: మీ ఫోటోను విశ్లేషించలేదు', 'symptoms': ['పాత ఆకులపై గోధుమ రంగు మచ్చలు (ఉదాహరణ మాత్రమే, మీ ఫోటో నుండి కాదు)']},
    'ta': {'issue': 'எடுத்துக்காட்டு மட்டுமே: உங்கள் படம் ஆராயப்படவில்லை', 'symptoms': ['பழைய இலைகளில் பழுப்புப் புள்ளிகள் (எடுத்துக்காட்டு, உங்கள் படத்திலிருந்து அல்ல)']},
}


def reference(crop):
    return REFERENCE['crops'][crop]


def demo_result(language):
    code = language_code(language)
    return {'issueId': 'unsure', 'issue': DEMO[code]['issue'], 'confidence': 'low', 'symptoms': DEMO[code]['symptoms'],
            'firstSteps': [SAFE_STEP[code]], 'kvk': SAFE_KVK[code]}


def _strings(max_items, max_len):
    return {'type': 'array', 'minItems': 1, 'maxItems': max_items, 'items': {'type': 'string', 'minLength': 2, 'maxLength': max_len}}


def tool_for(crop):
    return {
        'name': 'report_crop_health',
        'description': 'Report what might be wrong with the plant in the photo.',
        'input_schema': {'type': 'object', 'additionalProperties': False,
                         'required': ['is_plant', 'issue_id', 'issue', 'confidence', 'symptoms', 'first_steps', 'kvk_advice'],
                         'properties': {
                             'is_plant': {'type': 'boolean', 'description': 'false if the photo does not show a plant or leaf'},
                             'issue_id': {'type': 'string', 'enum': [x['id'] for x in reference(crop)] + list(OTHER_IDS)},
                             'issue': {'type': 'string', 'minLength': 2, 'maxLength': 100, 'description': 'the likely problem, or that it looks healthy or cannot be judged'},
                             'confidence': {'type': 'string', 'enum': list(CONFIDENCE)},
                             'symptoms': {**_strings(5, 200), 'description': 'only what is visible in this photo'},
                             'first_steps': {**_strings(5, 220), 'description': 'low-cost, non-chemical things to do first'},
                             'kvk_advice': {'type': 'string', 'minLength': 5, 'maxLength': 300, 'description': 'when to contact a Krishi Vigyan Kendra'}}},
    }


def _unreadable():
    return ApiError(502, 'ai_unreadable', 'The AI could not judge this photo. Try a closer, sharper one in daylight.')


def _safe(line):
    # Typing in Indian scripts often leaves invisible joiners inside a word.
    plain = unicodedata.normalize('NFC', line).replace('\u200c', '').replace('\u200d', '')
    return not (_DOSE.search(plain) or _CHEMICAL.search(plain))


def validate(raw, crop, language):
    """Check the answer against the schema ourselves, then strip anything that looks like spraying advice."""
    schema = tool_for(crop)['input_schema']
    if not isinstance(raw, dict) or set(raw) != set(schema['required']) or not isinstance(raw['is_plant'], bool):
        raise _unreadable()
    if raw['is_plant'] is False:
        raise ApiError(422, 'not_plant', 'This does not look like a photo of a plant. Please take a close photo of the affected leaf or plant.')

    def line(value, limit):
        if not isinstance(value, str) or not 2 <= len(value.strip()) <= limit:
            raise _unreadable()
        return value.strip()

    def lines(value, limit):
        if not isinstance(value, list) or not 1 <= len(value) <= 5:
            raise _unreadable()
        return [line(v, limit) for v in value]

    issue_id, confidence = raw['issue_id'], raw['confidence']
    if issue_id not in schema['properties']['issue_id']['enum']:
        issue_id = 'other'
    if confidence not in CONFIDENCE:
        raise _unreadable()
    code = language_code(language)
    issue = line(raw['issue'], 100)
    symptoms = [s for s in lines(raw['symptoms'], 200) if _safe(s)]
    steps = [s for s in lines(raw['first_steps'], 220) if _safe(s)]
    kvk = line(raw['kvk_advice'], 300)
    return {'issueId': issue_id, 'issue': issue if _safe(issue) else SAFE_STEP[code], 'confidence': confidence, 'symptoms': symptoms,
            'firstSteps': steps or [SAFE_STEP[code]], 'kvk': kvk if _safe(kvk) else SAFE_KVK[code]}


def analyse(cfg, media_type, data_b64, crop, language):
    # The reference file has local names in Hindi and Marathi only.
    notes = '\n'.join(f"- {x['id']}: {x['name']['en']} (Hindi: {x['name']['hi']}; Marathi: {x['name']['mr']}). {x['symptoms']} "
                      f"First steps: {'; '.join(x['firstSteps'])}." for x in reference(crop))
    system = (
        f'You help a farmer in India understand a photo of their {crop} crop. Report with the report_crop_health tool.\n'
        f'Write issue, symptoms, first_steps and kvk_advice in simple {LANG_NAME.get(language, "English")}.\n'
        'One photo cannot confirm anything: use confidence "high" only when the signs are unmistakable, and issue_id "unsure" '
        'when you cannot tell. Describe only symptoms you can see. Suggest only cheap, non-chemical first steps. Never name a '
        'pesticide or give a dose; say to ask a Krishi Vigyan Kendra before spraying.\n'
        f'Reference notes on common {crop} problems (not exhaustive; use "other" for anything else):\n{notes}')
    content = [{'type': 'image', 'source': {'type': 'base64', 'media_type': media_type, 'data': data_b64}},
               {'type': 'text', 'text': f'The farmer says this is {crop}. What might be wrong?'}]
    out = request_claude(cfg, {'max_tokens': 900, 'temperature': 0, 'system': system, 'tools': [tool_for(crop)],
                               'tool_choice': {'type': 'tool', 'name': 'report_crop_health'}, 'messages': [{'role': 'user', 'content': content}]})
    call = next((b for b in out['content'] if isinstance(b, dict) and b.get('type') == 'tool_use' and b.get('name') == 'report_crop_health'), None)
    if not call:
        raise _unreadable()
    return validate(call.get('input'), crop, language)
