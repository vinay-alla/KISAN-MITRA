"""Check crop health: what might be wrong with a plant in a photo. Separate from quality grading.

This is never a diagnosis. The model's answer is held to a strict shape, and anything that reads like a
pesticide name or dose is removed: a farmer should get that only from someone who has seen the field.
"""
import json
import re
from pathlib import Path

from .ai import LANG_NAME, request_claude
from .util import ApiError

REFERENCE = json.loads((Path(__file__).parent / 'knowledge' / 'crop_health.json').read_text(encoding='utf-8'))
CROPS = tuple(REFERENCE['crops'])
CONFIDENCE = ('low', 'medium', 'high')
OTHER_IDS = ('healthy', 'other', 'unsure')

_DOSE = re.compile(
    r'\d\s*(?:ml|millilit(?:er|re)s?|lit(?:er|re)s?|l\b|mg|g\b|gm|grams?|kg|ec\b|sc\b|wp\b|wg\b|sl\b'
    r'|मिली|मि\.?\s?ली|मिलि|ग्राम|ग्रॅम|किलो|लीटर|लिटर)'
    r'|\d\s*%\s*(?:ec|sc|wp|wg|sl)\b', re.IGNORECASE)
# Common active ingredients. Not exhaustive: the prompt asks for none, and this catches the usual slips.
_CHEMICAL = re.compile(
    r'mancozeb|chlorothalonil|carbendazim|hexaconazole|propiconazole|tebuconazole|azoxystrobin|metalaxyl|copper\s+oxychloride|streptomycin|streptocycline'
    r'|imidacloprid|thiamethoxam|acetamiprid|fipronil|chlorpyri|cypermethrin|deltamethrin|lambda[\s-]?cyhalothrin|emamectin|spinosad|profenophos|monocrotophos'
    r'|quinalphos|dimethoate|indoxacarb|chlorantraniliprole|acephate|triazophos'
    r'|मैंकोज|मॅन्कोझ|कार्बेंडाज|कार्बेन्डाझ|इमिडाक्लो|इमिडॅक्लो|क्लोरपायरी|क्लोरोपायरी|साइपरमेथ्रिन|सायपरमेथ्रीन|इमामेक्टिन|इमामेक्टीन', re.IGNORECASE)

SAFE_STEP = {
    'en': 'Remove badly affected leaves and show a sample to your Krishi Vigyan Kendra before spraying anything.',
    'hi': 'बुरी तरह प्रभावित पत्तियाँ हटाएँ और कुछ भी छिड़कने से पहले नमूना कृषि विज्ञान केंद्र को दिखाएँ।',
    'mr': 'जास्त बाधित पाने काढा आणि काहीही फवारण्यापूर्वी नमुना कृषी विज्ञान केंद्राला दाखवा.',
}
SAFE_KVK = {
    'en': 'Contact your Krishi Vigyan Kendra if it spreads, covers much of the field, or before using any chemical.',
    'hi': 'यदि यह फैले, खेत के बड़े हिस्से में हो, या कोई रसायन इस्तेमाल करने से पहले कृषि विज्ञान केंद्र से संपर्क करें।',
    'mr': 'हे पसरत असल्यास, शेताच्या मोठ्या भागात असल्यास किंवा कोणतेही रसायन वापरण्यापूर्वी कृषी विज्ञान केंद्राशी संपर्क साधा.',
}
# Shown when the server has no AI key. It says plainly that the photo was not looked at.
DEMO = {
    'en': {'issue': 'Example only: your photo was not analysed', 'symptoms': ['Brown spots on older leaves (an example, not from your photo)']},
    'hi': {'issue': 'केवल उदाहरण: आपकी फ़ोटो की जाँच नहीं हुई', 'symptoms': ['पुरानी पत्तियों पर भूरे धब्बे (उदाहरण, आपकी फ़ोटो से नहीं)']},
    'mr': {'issue': 'फक्त उदाहरण: तुमचा फोटो तपासलेला नाही', 'symptoms': ['जुन्या पानांवर तपकिरी ठिपके (उदाहरण, तुमच्या फोटोतून नाही)']},
}
_CODES = {'English': 'en', 'हिंदी': 'hi', 'मराठी': 'mr'}


def reference(crop):
    return REFERENCE['crops'][crop]


def demo_result(language):
    code = _CODES.get(language, 'en')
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
    return not (_DOSE.search(line) or _CHEMICAL.search(line))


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
    code = _CODES.get(language, 'en')
    issue, symptoms = line(raw['issue'], 100), lines(raw['symptoms'], 200)
    steps = [s for s in lines(raw['first_steps'], 220) if _safe(s)]
    kvk = line(raw['kvk_advice'], 300)
    return {'issueId': issue_id, 'issue': issue if _safe(issue) else SAFE_STEP[code], 'confidence': confidence, 'symptoms': symptoms,
            'firstSteps': steps or [SAFE_STEP[code]], 'kvk': kvk if _safe(kvk) else SAFE_KVK[code]}


def analyse(cfg, media_type, data_b64, crop, language):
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
