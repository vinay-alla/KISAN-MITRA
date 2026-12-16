"""Stored market prices (from the scheduled ingestion, see ingest.py) and the record of ingestion runs."""
from . import ingest
from .alerts import CROPS, today_ist
from .core import route
from .util import bad


@route('GET', '/api/prices', auth='none')
def stored_prices(ctx):
    """The newest price in each market for one crop, and the last two weeks' median per day. Nothing is invented or carried
    forward: with no price newer than KM_PRICE_MAX_AGE_DAYS the answer is `available: false` and the app says "no recent data"."""
    crop = ctx.q('crop', '')
    if crop not in CROPS:
        raise bad('crop must be one of: ' + ', '.join(CROPS))
    status = ingest.price_status(ctx.db, ctx.cfg)
    mandis = ingest.recent_prices(ctx.db, ctx.cfg, crop)
    out = {'crop': crop, 'available': bool(mandis), 'unit': 'rupees per quintal', 'source': 'Agmarknet daily prices via data.gov.in',
           'maxAgeDays': ctx.cfg.price_max_age_days, 'newestPriceDate': status['newest'], 'mandis': mandis,
           'days': ingest.price_history(ctx.db, crop, 14)}
    if mandis:
        out['asOf'] = max(m['date'] for m in mandis)
    else:
        out['reason'] = 'no_recent_data'
    return out


@route('GET', '/api/admin/ingestion', auth='admin')
def ingestion_runs(ctx):
    """The latest ingestion runs, newest first, and whether prices are fresh right now."""
    limit = ctx.q_int('limit', 20, 1, 100)
    rows = ctx.db.all('SELECT * FROM ingestion_runs ORDER BY id DESC LIMIT ?', (limit,))
    return {'runs': [ingest.run_dict(r) for r in rows], 'prices': ingest.price_status(ctx.db, ctx.cfg), 'today': today_ist().isoformat(),
            'configured': bool(ctx.cfg.mandi_api_key)}
