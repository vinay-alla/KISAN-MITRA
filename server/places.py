"""Where mandis are, for "any mandi within X km" alerts, and how to match the many spellings of one name.

Coordinates are approximate town centres entered by hand, good to a few kilometres. A mandi that is not
listed here can still be picked by name, but never matches a distance-based alert.
"""
import math
import re

PLACES = {
    'Nashik': (19.9975, 73.7898), 'Lasalgaon': (20.1417, 74.2397), 'Niphad': (20.0800, 74.1090), 'Pimpalgaon': (20.1700, 73.9870),
    'Pune': (18.5204, 73.8567), 'Malegaon': (20.5579, 74.5089), 'Amravati': (20.9374, 77.7796), 'Nagpur': (21.1458, 79.0882),
    'Solapur': (17.6599, 75.9064), 'Ahmednagar': (19.0948, 74.7480), 'Kolhapur': (16.7050, 74.2433), 'Latur': (18.4088, 76.5604),
    'Chhatrapati Sambhajinagar': (19.8762, 75.3433), 'Yeola': (20.0420, 74.4890), 'Sangamner': (19.5677, 74.2115),
}
_ALIASES = {'nasik': 'nashik', 'amarawati': 'amravati', 'lasalgaonniphad': 'niphad', 'pimpalgaonbaswant': 'pimpalgaon',
            'aurangabad': 'chhatrapatisambhajinagar', 'ahilyanagar': 'ahmednagar'}
_SUFFIXES = re.compile(r'\b(apmc|mandi|market yard|market)\b')


def key(name):
    """'Nashik APMC', 'Nasik' and 'nashik mandi' are the same place."""
    plain = re.sub(r'[^a-z0-9]', '', _SUFFIXES.sub('', str(name).lower()))
    return _ALIASES.get(plain, plain)


_BY_KEY = {key(n): (n, c) for n, c in PLACES.items()}


def display_name(name):
    hit = _BY_KEY.get(key(name))
    return hit[0] if hit else str(name).strip()


def coordinates(name):
    hit = _BY_KEY.get(key(name))
    return hit[1] if hit else None


def distance_km(lat1, lon1, lat2, lon2):
    rad = math.pi / 180
    a = (math.sin((lat2 - lat1) * rad / 2) ** 2
         + math.cos(lat1 * rad) * math.cos(lat2 * rad) * math.sin((lon2 - lon1) * rad / 2) ** 2)
    return 6371 * 2 * math.asin(math.sqrt(a))
