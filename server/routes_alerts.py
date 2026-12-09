"""Price alerts, push subscriptions and the admin price feed."""
from . import alerts, forecasts, places, webpush
from .core import audit, refuse_for_demo, route
from .util import ApiError, bad, conflict, iso, not_found, now_ms, number, text

MAX_ALERTS = 20
MAX_SUBSCRIPTIONS = 5
MAX_INGEST = 2000


def _known_mandi(ctx, name):
    key = places.key(name)
    if places.coordinates(name) or ctx.db.one('SELECT 1 FROM mandi_prices WHERE mandi_key = ?', (key,)):
        return key
    raise bad('Pick a market from the list.', 'unknown_mandi')


def _alert_dict(row, latest):
    return {'id': row['id'], 'crop': row['crop'], 'mandi': row['mandi'], 'radiusKm': row['radius_km'], 'near': row['near'],
            'targetPrice': row['target_price'], 'watchRise': bool(row['watch_rise']), 'status': row['status'], 'latest': latest,
            'createdAt': iso(row['created_at'])}


def _view(ctx, row, today):
    best = None
    for p in alerts.latest_prices(ctx.db.conn(), row['crop'], today):
        if alerts._matches(row, p['mandi']) and (best is None or p['price'] > best['price']):
            best = p
    return _alert_dict(row, {'mandi': best['mandi'], 'price': best['price'], 'date': best['price_date']} if best else None)


def _own(ctx):
    try:
        aid = int(ctx.params['aid'])
        row = ctx.db.one('SELECT * FROM price_alerts WHERE id = ? AND user_id = ?', (aid, ctx.user['id'])) if 0 < aid < 2 ** 62 else None
    except (ValueError, OverflowError):
        row = None
    if not row:
        raise not_found('Alert')
    return row


@route('GET', '/api/alerts', roles=('farmer',))
def list_alerts(ctx):
    today = alerts.today_ist()
    rows = ctx.db.all('SELECT * FROM price_alerts WHERE user_id = ? ORDER BY id DESC', (ctx.user['id'],))
    history = ctx.db.all('SELECT * FROM alert_events WHERE user_id = ? ORDER BY id DESC LIMIT 50', (ctx.user['id'],))
    snap = forecasts.snapshot(ctx.db.conn(), ctx.cfg)
    newest = ctx.db.one('SELECT MAX(price_date) AS d FROM mandi_prices')['d']
    return {'alerts': [_view(ctx, r, today) for r in rows],
            'history': [{'id': h['id'], 'alertId': h['alert_id'], 'kind': h['kind'], 'crop': h['crop'], 'mandi': h['mandi'], 'price': h['price'],
                         'date': h['price_date'], 'targetPrice': h['target_price'], 'risePct': h['rise_pct'], 'at': iso(h['at'])} for h in history],
            'forecast': {'current': snap['available'] and not snap.get('stale'), 'dataThrough': snap.get('dataThrough'), 'risePct': alerts.RISE_PCT},
            'prices': {'liveFeed': bool(ctx.cfg.mandi_api_key), 'latestDate': newest}}


@route('GET', '/api/alerts/places')
def alert_places(ctx):
    seen = {places.key(n): {'name': n, 'lat': c[0], 'lon': c[1]} for n, c in places.PLACES.items()}
    for r in ctx.db.all('SELECT DISTINCT mandi_key, mandi FROM mandi_prices ORDER BY mandi LIMIT 500'):
        seen.setdefault(r['mandi_key'], {'name': r['mandi'], 'lat': None, 'lon': None})
    return {'places': sorted(seen.values(), key=lambda p: p['name'])}


@route('POST', '/api/alerts', roles=('farmer',))
def create_alert(ctx):
    b = ctx.body()
    if b.get('crop') not in alerts.CROPS:
        raise bad('crop must be one of: ' + ', '.join(alerts.CROPS), 'invalid_crop')
    target = None
    if b.get('targetPrice') not in (None, ''):
        target = number(b['targetPrice'], 'Target price', minimum=1, maximum=1_000_000)
    watch = b.get('watchRise', True)
    if not isinstance(watch, bool):
        raise bad('watchRise must be true or false.')
    if target is None and not watch:
        raise bad('Set a target price, or ask to be told about a forecast rise.', 'nothing_to_watch')
    mandi = key = lat = lon = radius = None
    near = ''
    if b.get('mandi'):
        mandi = text(b['mandi'], 'Market', min_len=2, max_len=60)
        key = _known_mandi(ctx, mandi)
        mandi = places.display_name(mandi)
    else:
        radius = number(b.get('radiusKm'), 'Distance', minimum=1, maximum=500)
        # Two decimals is about a kilometre: enough to find nearby mandis, too coarse to find a house.
        lat = round(number(b.get('lat'), 'Latitude', minimum=-90, maximum=90), 2)
        lon = round(number(b.get('lon'), 'Longitude', minimum=-180, maximum=180), 2)
        near = text(b.get('near'), 'Place', max_len=40, required=False)
        if not any(places.distance_km(lat, lon, *c) <= radius for c in places.PLACES.values()):
            raise bad('No known market within that distance. Choose a larger distance or pick a market.', 'no_mandi_in_range')
    now = now_ms()
    with ctx.db.transaction() as c:
        c.execute('SELECT id FROM users WHERE id = ? FOR NO KEY UPDATE', (ctx.user['id'],))     # the limit is checked and used under one lock
        if c.execute('SELECT COUNT(*) AS n FROM price_alerts WHERE user_id = ?', (ctx.user['id'],)).fetchone()['n'] >= MAX_ALERTS:
            raise conflict(f'You can keep at most {MAX_ALERTS} alerts. Delete one first.', 'too_many_alerts')
        cur = c.execute('INSERT INTO price_alerts(user_id, crop, mandi, mandi_key, radius_km, lat, lon, near, target_price, watch_rise, created_at, updated_at)'
                        ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id',
                        (ctx.user['id'], b['crop'], mandi, key, radius, lat, lon, near, target, int(watch), now, now))
        aid = cur.fetchone()['id']
    audit(ctx, 'alert_create', 'alert', str(aid))
    triggered = alerts.evaluate(ctx.app, alert_id=aid)      # the price may already be there
    row = ctx.db.one('SELECT * FROM price_alerts WHERE id = ?', (aid,))
    return 201, {'alert': _view(ctx, row, alerts.today_ist()), 'triggered': triggered}


@route('PATCH', '/api/alerts/<aid>', roles=('farmer',))
def update_alert(ctx):
    row = _own(ctx)
    b = ctx.body()
    status = b.get('status', row['status'])
    if status not in ('active', 'paused'):
        raise bad("status must be 'active' or 'paused'.")
    target = row['target_price']
    if 'targetPrice' in b:
        target = number(b['targetPrice'], 'Target price', minimum=1, maximum=1_000_000)
    # Resuming or changing the target arms the alert again.
    rearm = (status == 'active' and row['status'] != 'active') or target != row['target_price']
    ctx.db.write('UPDATE price_alerts SET status = ?, target_price = ?, armed = ?, updated_at = ? WHERE id = ?',
                 (status, target, 1 if rearm else row['armed'], now_ms(), row['id']))
    if rearm:
        alerts.evaluate(ctx.app, alert_id=row['id'])
    return {'alert': _view(ctx, ctx.db.one('SELECT * FROM price_alerts WHERE id = ?', (row['id'],)), alerts.today_ist())}


@route('DELETE', '/api/alerts/<aid>', roles=('farmer',))
def delete_alert(ctx):
    row = _own(ctx)
    ctx.db.write('DELETE FROM price_alerts WHERE id = ?', (row['id'],))      # the history of what fired is kept
    audit(ctx, 'alert_delete', 'alert', str(row['id']))
    return {'ok': True}


# ------------------------------------------------------------------ push subscriptions

@route('GET', '/api/push/key')
def push_key(ctx):
    on = webpush.enabled(ctx.cfg)
    return {'enabled': on, 'publicKey': ctx.cfg.vapid_public if on else None}


@route('POST', '/api/push/subscription')
def subscribe(ctx):
    if not webpush.enabled(ctx.cfg):
        raise ApiError(503, 'push_disabled', 'Push notifications are not set up on this server.')
    refuse_for_demo(ctx, 'turn on push notifications')
    b = ctx.body()
    keys = b.get('keys') if isinstance(b.get('keys'), dict) else {}
    endpoint, p256dh, secret = b.get('endpoint'), keys.get('p256dh'), keys.get('auth')
    if not webpush.valid_endpoint(ctx.cfg, endpoint):
        raise bad('That push service address is not allowed.', 'invalid_endpoint')
    if not isinstance(p256dh, str) or not isinstance(secret, str) or len(p256dh) > 120 or len(secret) > 40 or not webpush.valid_keys(p256dh, secret):
        raise bad('The push subscription keys are not valid.', 'invalid_keys')
    with ctx.db.transaction() as c:
        # One row per browser: if someone else signs in on this phone, the old owner stops receiving here.
        c.execute('DELETE FROM push_subscriptions WHERE endpoint = ?', (endpoint,))
        extra = c.execute('SELECT endpoint FROM push_subscriptions WHERE user_id = ? ORDER BY created_at DESC LIMIT -1 OFFSET ?',
                          (ctx.user['id'], MAX_SUBSCRIPTIONS - 1)).fetchall()
        for old in extra:
            c.execute('DELETE FROM push_subscriptions WHERE endpoint = ?', (old['endpoint'],))
        c.execute('INSERT INTO push_subscriptions(endpoint, user_id, p256dh, auth, created_at) VALUES (?,?,?,?,?)',
                  (endpoint, ctx.user['id'], p256dh, secret, now_ms()))
    audit(ctx, 'push_subscribe', 'user', str(ctx.user['id']))
    return 201, {'ok': True}


@route('DELETE', '/api/push/subscription')
def unsubscribe(ctx):
    endpoint = ctx.body().get('endpoint')
    if not isinstance(endpoint, str):
        raise bad('endpoint is required.')
    ctx.db.write('DELETE FROM push_subscriptions WHERE endpoint = ? AND user_id = ?', (endpoint, ctx.user['id']))
    return {'ok': True}


# ------------------------------------------------------------------ price feed (admin)

@route('POST', '/api/admin/mandi-prices', auth='admin')
def ingest_prices(ctx):
    """Load prices from another source (or by hand) and check alerts against them straight away."""
    records = ctx.body().get('records')
    if not isinstance(records, list) or not records or len(records) > MAX_INGEST or not all(isinstance(r, dict) for r in records):
        raise bad(f'records must be a list of 1 to {MAX_INGEST} objects.')
    today = alerts.today_ist().isoformat()
    stored = alerts.store_prices(ctx.db, [{**r, 'date': r.get('date') or today} for r in records], 'admin')
    return {'stored': stored, 'skipped': len(records) - stored, 'triggered': alerts.evaluate(ctx.app)}
