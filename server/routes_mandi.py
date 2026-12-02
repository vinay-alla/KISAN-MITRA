"""The 7-day price trend for the market page, built from data.gov.in's daily Agmarknet price data.

Only active when DATA_GOV_IN_API_KEY is set. It asks for one day at a time (7 requests in parallel), takes
the median modal price across the markets that reported that day, and caches the answer for six hours so many
visitors cost the upstream service a handful of calls.

NOT yet exercised against the real service: the field and filter names follow the same resource the ML
pipeline reads (ml/fetch_data.py), and are tested here against a stand-in. If the real service answers
differently the endpoint returns fewer than 3 days and the app keeps showing its labelled sample chart.
"""
import json
import re
import statistics
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from .core import route
from .util import ApiError, bad

HISTORY_RESOURCE = '35985678-0d79-46b4-9ed6-6f13308a1d24'   # "Variety-wise Daily Market Prices Data of Commodity"
API_COMMODITY = {'Tomato': 'Tomato', 'Onion': 'Onion', 'Wheat': 'Wheat', 'Cotton': 'Cotton', 'Soybean': 'Soyabean'}
DAYS = 7
CACHE_SECONDS = 6 * 3600
CACHE_MAX = 100
PAGE = 200
_cache: dict[tuple, tuple[float, dict]] = {}


def _parse_date(value):
    for fmt in ('%d/%m/%Y', '%d-%m-%Y', '%Y-%m-%d'):
        try:
            return datetime.strptime(str(value).strip()[:10], fmt).date()
        except ValueError:
            continue
    return None


def _field(rec, *names):
    """API records vary in key case and style (Modal_Price, modal_price, Modal Price)."""
    lowered = {re.sub(r'[^a-z]', '', k.lower()): v for k, v in rec.items()}
    for n in names:
        if re.sub(r'[^a-z]', '', n.lower()) in lowered:
            return lowered[re.sub(r'[^a-z]', '', n.lower())]
    return None


def _day_prices(cfg, commodity, state, day, timeout):
    """Modal prices reported for one day, as numbers. Records for other days are ignored."""
    params = {'api-key': cfg.mandi_api_key, 'format': 'json', 'limit': str(PAGE), 'filters[State]': state,
              'filters[Commodity]': commodity, 'filters[Arrival_Date]': day.strftime('%d/%m/%Y')}
    url = f'{cfg.mandi_base_url}/resource/{HISTORY_RESOURCE}?' + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'kisan-mitra/1.0'}), timeout=timeout) as resp:
        records = json.loads(resp.read()).get('records') or []
    prices = []
    for rec in records:
        if not isinstance(rec, dict) or _parse_date(_field(rec, 'Arrival_Date', 'arrival date', 'date')) != day:
            continue
        try:
            price = float(_field(rec, 'Modal_Price', 'modal price'))
        except (TypeError, ValueError):
            continue
        if price > 0:
            prices.append(price)
    return prices


def build_trend(cfg, commodity, state, today=None, timeout=4):
    """Returns {'days': [...], 'failed': n}. Days with no reports are left out, never filled in."""
    today = today or datetime.now(timezone.utc).date()
    wanted = [today - timedelta(days=i) for i in range(DAYS - 1, -1, -1)]

    def one(day):
        try:
            return day, _day_prices(cfg, API_COMMODITY[commodity], state, day, timeout), None
        except Exception as e:      # network error, bad key, rate limit
            return day, [], e

    with ThreadPoolExecutor(max_workers=DAYS) as pool:
        results = list(pool.map(one, wanted))
    days = [{'date': d.isoformat(), 'price': round(statistics.median(p)), 'markets': len(p)} for d, p, err in results if p]
    return {'days': days, 'failed': sum(1 for _, _, err in results if err)}


@route('GET', '/api/mandi/trend', auth='none')
def mandi_trend(ctx):
    if not ctx.cfg.mandi_api_key:
        raise ApiError(503, 'mandi_disabled', 'DATA_GOV_IN_API_KEY is not set; live prices are disabled.')
    commodity, state = ctx.q('commodity', ''), ctx.q('state', '') or 'Maharashtra'
    if commodity not in API_COMMODITY:
        raise bad('commodity must be one of: ' + ', '.join(API_COMMODITY))
    if not re.fullmatch(r"[A-Za-z &.'-]{2,40}", state):
        raise bad('state is not valid.')
    key = (commodity, state.lower(), date.today().isoformat())
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    trend = build_trend(ctx.cfg, commodity, state)
    if trend['failed'] == DAYS:
        raise ApiError(502, 'upstream_error', 'The price service did not answer.')
    body = {'commodity': commodity, 'state': state, 'unit': 'rupees per quintal', 'days': trend['days'],
            'source': 'Agmarknet daily prices via data.gov.in', 'method': 'median of the modal prices reported that day'}
    if len(_cache) >= CACHE_MAX:
        _cache.pop(min(_cache, key=lambda k: _cache[k][0]))
    if trend['failed'] == 0:           # do not cache a partial answer for six hours
        _cache[key] = (time.time(), body)
    return body
