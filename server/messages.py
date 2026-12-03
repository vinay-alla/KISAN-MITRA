"""Text the server itself writes to people (notifications and push messages), in the reader's language."""

CROP_NAMES = {
    'Tomato': {'hi': 'टमाटर', 'mr': 'टोमॅटो'}, 'Onion': {'hi': 'प्याज़', 'mr': 'कांदा'}, 'Wheat': {'hi': 'गेहूं', 'mr': 'गहू'},
    'Cotton': {'hi': 'कपास', 'mr': 'कापूस'}, 'Soybean': {'hi': 'सोयाबीन', 'mr': 'सोयाबीन'},
}
_CODES = {'English': 'en', 'हिंदी': 'hi', 'मराठी': 'mr'}

MESSAGES: dict[str, dict[str, str]] = {}


def add(entries):
    """Feature modules register their own message keys here."""
    MESSAGES.update(entries)


def code(language):
    return _CODES.get(language, 'en')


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
