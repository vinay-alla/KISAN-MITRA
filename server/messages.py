"""Text the server itself writes to people (notifications and push messages), in the reader's language."""

CROP_NAMES = {
    'Tomato': {'hi': 'टमाटर', 'bn': 'টমেটো', 'mr': 'टोमॅटो', 'te': 'టమాటా', 'ta': 'தக்காளி'},
    'Onion': {'hi': 'प्याज़', 'bn': 'পেঁয়াজ', 'mr': 'कांदा', 'te': 'ఉల్లిపాయ', 'ta': 'வெங்காயம்'},
    'Wheat': {'hi': 'गेहूं', 'bn': 'গম', 'mr': 'गहू', 'te': 'గోధుమ', 'ta': 'கோதுமை'},
    'Cotton': {'hi': 'कपास', 'bn': 'তুলা', 'mr': 'कापूस', 'te': 'పత్తి', 'ta': 'பருத்தி'},
    'Soybean': {'hi': 'सोयाबीन', 'bn': 'সয়াবিন', 'mr': 'सोयाबीन', 'te': 'సోయాబీన్', 'ta': 'சோயாபீன்'},
}
# The app stores a language as its own name; the same list as js/langs.js.
LANGUAGE_CODES = {'English': 'en', 'हिंदी': 'hi', 'বাংলা': 'bn', 'मराठी': 'mr', 'తెలుగు': 'te', 'தமிழ்': 'ta'}

MESSAGES: dict[str, dict[str, str]] = {}


def add(entries):
    """Feature modules register their own message keys here."""
    MESSAGES.update(entries)


def code(language):
    return LANGUAGE_CODES.get(language, 'en')


def crop_name(language, crop):
    return CROP_NAMES.get(crop, {}).get(code(language), crop)


def msg(language, key, **params):
    entry = MESSAGES[key]
    if 'crop' in params:
        params['crop'] = crop_name(language, params['crop'])
    return entry.get(code(language), entry['en']).format(**params)


def language_of(conn, user_id):
    row = conn.execute('SELECT language FROM users WHERE id = ?', (user_id,)).fetchone()
    return row['language'] if row else 'English'


def rupees(value):
    return f'₹{value:,.0f}' if float(value).is_integer() else f'₹{value:,.2f}'
