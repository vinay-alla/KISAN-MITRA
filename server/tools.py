"""The tools the assistant may call. All of them only READ; draft_lot returns a draft that the user has to
confirm in the app. Nothing here includes the user's name, phone number or village.
"""
import json
import urllib.parse
import urllib.request

from . import forecasts, knowledge, net_returns
from .ingest import recent_prices
from .seed import catalogue

CROPS = ['Tomato', 'Onion', 'Wheat', 'Cotton', 'Soybean']
GRADES = ['Premium Quality', 'Grade A', 'Grade B']
# District-level coordinates only: the weather tool never receives or sends a village.
DISTRICTS = {'Nashik': (20.00, 73.79), 'Pune': (18.52, 73.86), 'Amravati': (20.94, 77.78), 'Ahmednagar': (19.10, 74.75),
             'Chhatrapati Sambhajinagar': (19.88, 75.34), 'Nagpur': (21.15, 79.09), 'Solapur': (17.66, 75.91), 'Kolhapur': (16.71, 74.24), 'Latur': (18.41, 76.56)}
MANDI_RESOURCE = '9ef84268-d588-465a-a308-a864a43d0070'


class ToolError(Exception):
    pass


def _crop(args):
    crop = args.get('crop')
    match = next((c for c in CROPS if isinstance(crop, str) and c.lower() == crop.strip().lower()), None)
    if not match:
        raise ToolError(f'crop must be one of: {", ".join(CROPS)}')
    return match


def _quantity(args):
    q = args.get('quantity')
    if isinstance(q, bool) or not isinstance(q, (int, float)) or not 0 < q <= 100_000:
        raise ToolError('quantity must be a number of quintals between 0 and 100000')
    return q


def _get_json(url, timeout):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'kisan-mitra/1.0'}), timeout=timeout) as resp:  # nosec B310
        return json.loads(resp.read())


def get_mandi_prices(ctx, args):
    crop = _crop(args)
    stored = recent_prices(ctx.db, ctx.cfg, crop)      # what the scheduled ingestion saved: no outside call needed
    if stored:
        return ({'crop': crop, 'source': 'data.gov.in daily prices (stored)', 'unit': 'rupees per quintal',
                 'mandis': [{'market': m['name'], 'modalPrice': m['price'], 'date': m['date']} for m in stored[:10]]},
                {'name': 'get_mandi_prices', 'crop': crop})
    if ctx.cfg.mandi_api_key:
        try:
            url = f'{ctx.cfg.mandi_base_url}/resource/{MANDI_RESOURCE}?' + urllib.parse.urlencode(
                {'api-key': ctx.cfg.mandi_api_key, 'format': 'json', 'limit': 10, 'filters[commodity]': 'Soyabean' if crop == 'Soybean' else crop, 'filters[state]': 'Maharashtra'})
            rows = [{'market': str(r.get('market'))[:60], 'modalPrice': r.get('modal_price'), 'date': str(r.get('arrival_date'))[:20]}
                    for r in _get_json(url, ctx.cfg.tool_timeout_s).get('records', [])]
            if rows:
                return {'crop': crop, 'source': 'live data.gov.in feed', 'unit': 'rupees per quintal', 'mandis': rows}, {'name': 'get_mandi_prices', 'crop': crop}
        except Exception:      # any failure: the sample prices (demo mode only), else "no recent data"
            pass
    if not ctx.cfg.demo_mode:
        return ({'crop': crop, 'available': False, 'reason': 'no recent price data for this crop',
                 'maxAgeDays': ctx.cfg.price_max_age_days}, {'name': 'get_mandi_prices', 'crop': crop})
    commodity = next(c for c in catalogue()['commodities'] if c['name'] == crop)
    return ({'crop': crop, 'source': 'SAMPLE prices built into the app, not live market data', 'unit': 'rupees per quintal',
             'mandis': [{'market': m['name'], 'modalPrice': m['price']} for m in commodity['mandis']]},
            {'name': 'get_mandi_prices', 'crop': crop})


def get_forecast(ctx, args):
    crop = _crop(args)
    snap = forecasts.snapshot(ctx.db.conn(), ctx.cfg, crop)
    summary = {'name': 'get_forecast', 'crop': crop}
    if not snap['available'] or snap['stale']:
        reason = 'the newest price data is too old to rely on' if snap.get('stale') else 'no forecast is available for this crop'
        return {'available': False, 'reason': reason, 'dataThrough': snap.get('dataThrough')}, summary
    series = [{'mandi': s['mandi'], 'method': s['method'], 'latestPrice': s['lastPrice'], 'latestDate': s['lastDate'],
               'forecast': [s['points'][i] for i in (0, 2, 6, 13) if i < len(s['points'])],
               'pastTestErrorPercent': (s.get('backtest') or {}).get('mape')} for s in snap['series'][:6]]
    return {'available': True, 'dataThrough': snap['dataThrough'], 'bandMeaning': '80% likely range', 'unit': 'rupees per quintal', 'series': series}, summary


def compare_net_returns(ctx, args):
    crop, qty = _crop(args), _quantity(args)
    grade = args.get('grade') if args.get('grade') in GRADES else 'Grade A'
    found = net_returns.options(crop, grade, ctx.cfg)
    if not found:
        return ({'crop': crop, 'available': False, 'reason': 'no estimate: this needs prices and costs the app does not have for real yet'},
                {'name': 'compare_net_returns', 'crop': crop, 'count': 0})
    rows = [{'option': o['label'], 'netPerQuintal': o['net'], 'totalNet': round(o['net'] * qty), 'price': o['basePrice'],
             'transport': o['transport'], 'commission': o['commission'], 'verifiedBuyer': o['verified']} for o in found[:6]]
    return ({'crop': crop, 'grade': grade, 'quantityQuintals': qty, 'note': 'based on the app\'s sample prices and costs', 'rankedByNet': rows},
            {'name': 'compare_net_returns', 'crop': crop, 'count': len(found)})


def get_weather(ctx, args):
    district = next((d for d in DISTRICTS if d.lower() == str(args.get('district', '')).strip().lower()), 'Nashik')
    lat, lon = DISTRICTS[district]
    url = f'{ctx.cfg.weather_base_url}/v1/forecast?' + urllib.parse.urlencode({
        'latitude': lat, 'longitude': lon, 'daily': 'temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum',
        'forecast_days': 5, 'timezone': 'Asia/Kolkata'})
    try:
        d = _get_json(url, ctx.cfg.tool_timeout_s)['daily']
        days = [{'date': d['time'][i], 'maxC': d['temperature_2m_max'][i], 'minC': d['temperature_2m_min'][i],
                 'rainChancePercent': d['precipitation_probability_max'][i], 'rainMm': d['precipitation_sum'][i]} for i in range(len(d['time']))]
    except Exception:
        raise ToolError('the weather service could not be reached')
    return {'district': district, 'source': 'Open-Meteo', 'days': days}, {'name': 'get_weather', 'district': district}


def list_my_lots(ctx, args):
    rows = ctx.db.all('SELECT crop, quantity, unit, grade, status, harvest_date FROM lots WHERE user_id = ? AND deleted_at IS NULL ORDER BY created_at DESC LIMIT 15', (ctx.user['id'],))
    lots = [{'crop': r['crop'], 'quantity': r['quantity'], 'unit': r['unit'], 'grade': r['grade'], 'status': r['status'], 'harvestDate': r['harvest_date']} for r in rows]
    return {'lots': lots}, {'name': 'list_my_lots', 'count': len(lots)}


def draft_lot(ctx, args):
    if ctx.user['role'] != 'farmer':
        raise ToolError('only farmers can create lots')
    crop, qty = _crop(args), _quantity(args)
    if args.get('grade') not in GRADES:
        raise ToolError(f'grade must be one of: {", ".join(GRADES)}; ask the user which grade')
    draft = {'crop': crop, 'quantity': qty, 'grade': args['grade']}
    return ({'draft': draft, 'created': False, 'next': 'Nothing has been created. The user must review and confirm this draft in the app.'},
            {'name': 'draft_lot', 'crop': crop, 'draft': draft})


def search_schemes(ctx, args):
    query = args.get('query')
    if not isinstance(query, str) or not query.strip():
        raise ToolError('query is required')
    found = knowledge.search(query[:300], limit=4)
    return ({'passages': [{'note': f['title'], 'source': f['url'], 'retrieved': f['retrieved'], 'text': f['text']} for f in found]},
            {'name': 'search_schemes', 'sources': [{'title': f['title'], 'url': f['url']} for f in found]})


def _spec(name, description, properties=None, required=()):
    return {'name': name, 'description': description, 'input_schema': {'type': 'object', 'properties': properties or {}, 'required': list(required)}}


_CROP = {'type': 'string', 'enum': CROPS}
_QTY = {'type': 'number', 'description': 'quantity in quintals'}
_GRADE = {'type': 'string', 'enum': GRADES}

REGISTRY = {
    'get_mandi_prices': (get_mandi_prices, _spec('get_mandi_prices', "Current mandi prices for a crop. The result says whether they are live or sample prices.", {'crop': _CROP}, ['crop'])),
    'get_forecast': (get_forecast, _spec('get_forecast', 'Price forecast for the next two weeks with its likely range and past test error. May be unavailable.', {'crop': _CROP}, ['crop'])),
    'compare_net_returns': (compare_net_returns, _spec('compare_net_returns', 'Rank mandis and buyers by what the farmer keeps after transport and commission.', {'crop': _CROP, 'quantity': _QTY, 'grade': _GRADE}, ['crop', 'quantity'])),
    'get_weather': (get_weather, _spec('get_weather', 'Five day weather outlook for a Maharashtra district.', {'district': {'type': 'string', 'enum': list(DISTRICTS)}})),
    'list_my_lots': (list_my_lots, _spec('list_my_lots', "The signed-in user's own produce lots and their status.")),
    'draft_lot': (draft_lot, _spec('draft_lot', 'Prepare (not create) a new lot for a farmer to review and confirm. Only use when they ask to list produce and you know crop, quantity and grade.', {'crop': _CROP, 'quantity': _QTY, 'grade': _GRADE}, ['crop', 'quantity', 'grade'])),
    'search_schemes': (search_schemes, _spec('search_schemes', 'Search notes on government schemes (PM-KISAN, e-NAM, MSP, PMFBY). Use for questions about schemes, eligibility, insurance or support prices. Queries may be in English, Hindi, Bengali, Marathi, Telugu or Tamil.', {'query': {'type': 'string'}}, ['query'])),
}


def specs_for(role):
    return [spec for name, (_, spec) in REGISTRY.items() if role == 'farmer' or name != 'draft_lot']


def execute(ctx, name, args):
    """(result for the model, summary for the UI or None, is_error)."""
    entry = REGISTRY.get(name)
    if not entry:
        return {'error': 'unknown tool'}, None, True
    try:
        result, summary = entry[0](ctx, args if isinstance(args, dict) else {})
        return result, summary, False
    except ToolError as e:
        return {'error': str(e)}, None, True
    except Exception:          # a bug or outage in one tool must not break the conversation
        return {'error': 'this tool failed'}, None, True
