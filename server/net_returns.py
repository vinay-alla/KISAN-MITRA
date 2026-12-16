"""What a farmer keeps from each way of selling: a Python port of generateOptions/rankOptions in
js/logic.js. tests/fixtures/net_returns.json (generated from the JavaScript) pins the two together.
"""
import math
import re

from .seed import catalogue


def _round(x):
    return math.floor(x + 0.5)      # JavaScript's Math.round, not Python's banker's rounding


def _leading_int(text, default):
    m = re.match(r'\s*(\d+)', str(text))
    return int(m.group(1)) if m and int(m.group(1)) else default


def options(crop: str, grade: str, cfg):
    """Ranked ways to sell, from the built-in sample prices and costs. Demo mode only: outside it there is no estimate
    (an empty list), because these prices and costs are invented."""
    if not cfg.demo_mode:
        return []
    cat = catalogue()
    commodity = next((c for c in cat['commodities'] if c['name'].lower() == str(crop).lower()), None)
    if not commodity:
        return []
    out = []
    for i, m in enumerate(commodity['mandis']):
        km = _leading_int(m.get('distance'), 10)
        out.append({'id': f'mandi-{i}', 'label': m['name'], 'basePrice': m['price'], 'transport': _round(km * 2.6),
                    'commission': _round(m['price'] * 0.05), 'storage': 0, 'verified': True, 'reliability': 4.0})
    for b in cat['buyers']:
        preferred = b.get('preferredGrades')
        if commodity['name'] not in b['crops'] or (preferred and grade not in preferred):
            continue
        km = _leading_int(b.get('distance'), 8)
        bonus = 60 if grade == 'Premium Quality' and preferred and preferred[0] == 'Premium Quality' else 0
        out.append({'id': f"buyer-{b['id']}", 'label': b['name'],
                    'basePrice': commodity['mandis'][0]['price'] + (40 if b['reliability'] >= 4.7 else -20) + bonus,
                    'transport': _round(km * 2.2), 'commission': 30 if b['verified'] else 0, 'storage': 0,
                    'verified': b['verified'], 'reliability': b['reliability']})
    for o in out:
        o['net'] = o['basePrice'] - o['transport'] - o['commission'] - o['storage']
    # best net first; ties go to verified buyers, then reliability (sort is stable, as in JavaScript)
    out.sort(key=lambda o: (-o['net'], -int(o['verified']), -o['reliability']))
    return out
