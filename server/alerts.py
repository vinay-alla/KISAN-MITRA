"""Price alerts: store incoming mandi prices, check every active alert against them and against the
forecasts, then tell the farmer in the app (SSE) and by Web Push.
"""
import json
import threading
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

from . import forecasts, messages, places, webpush
from .core import NOT_SUSPENDED, notify
from .events import discard_events, take_events
from .util import now_ms

IST = timezone(timedelta(hours=5, minutes=30))
CROPS = ('Tomato', 'Onion', 'Wheat', 'Cotton', 'Soybean')
FRESH_DAYS = 3            # a price older than this never triggers an alert
RISE_PCT = 8.0            # "likely to rise more than this within FORECAST_DAYS"
FORECAST_DAYS = 7
LIVE_RESOURCE = '9ef84268-d588-465a-a308-a864a43d0070'

messages.add({
    'alert.reached.title': {'en': '{crop} reached your price', 'hi': '{crop} का भाव आपके लक्ष्य पर पहुँचा', 'mr': '{crop} चा भाव तुमच्या लक्ष्यावर पोहोचला', 'bn': '{crop}-এর দাম আপনার লক্ষ্যে পৌঁছেছে', 'te': '{crop} ధర మీ లక్ష్యానికి చేరింది', 'ta': '{crop} விலை உங்கள் இலக்கை எட்டியது'},
    'alert.reached.body': {'en': '{price}/qtl at {mandi} on {date} (your target {target}).', 'hi': '{date} को {mandi} में {price}/क्विंटल (आपका लक्ष्य {target})।', 'mr': '{date} रोजी {mandi} येथे {price}/क्विंटल (तुमचे लक्ष्य {target}).', 'bn': '{date} তারিখে {mandi}-তে {price}/কুইন্টাল (আপনার লক্ষ্য {target})।', 'te': '{date}న {mandi}లో {price}/క్వింటాల్ (మీ లక్ష్యం {target}).', 'ta': '{date} அன்று {mandi}-ல் {price}/குவிண்டால் (உங்கள் இலக்கு {target}).'},
    'alert.forecast_target.title': {'en': '{crop} may reach your price', 'hi': '{crop} का भाव आपके लक्ष्य तक पहुँच सकता है', 'mr': '{crop} चा भाव तुमच्या लक्ष्यापर्यंत पोहोचू शकतो', 'bn': '{crop}-এর দাম আপনার লক্ষ্যে পৌঁছতে পারে', 'te': '{crop} ధర మీ లక్ష్యానికి చేరవచ్చు', 'ta': '{crop} விலை உங்கள் இலக்கை எட்டக்கூடும்'},
    'alert.forecast_target.body': {'en': 'Forecast for {mandi}: about {price}/qtl on {date} (your target {target}). A forecast, not a price yet.', 'hi': '{mandi} का पूर्वानुमान: {date} को लगभग {price}/क्विंटल (आपका लक्ष्य {target})। यह अनुमान है, अभी भाव नहीं।', 'mr': '{mandi} चा अंदाज: {date} रोजी सुमारे {price}/क्विंटल (तुमचे लक्ष्य {target}). हा अंदाज आहे, अजून भाव नाही.', 'bn': '{mandi}-র পূর্বাভাস: {date} তারিখে প্রায় {price}/কুইন্টাল (আপনার লক্ষ্য {target})। এটি পূর্বাভাস, এখনও দাম নয়।', 'te': '{mandi} అంచనా: {date}న సుమారు {price}/క్వింటాల్ (మీ లక్ష్యం {target}). ఇది అంచనా మాత్రమే, ఇంకా ధర కాదు.', 'ta': '{mandi} கணிப்பு: {date} அன்று சுமார் {price}/குவிண்டால் (உங்கள் இலக்கு {target}). இது கணிப்பு, இன்னும் விலை அல்ல.'},
    'alert.forecast_rise.title': {'en': '{crop} price likely to rise', 'hi': '{crop} का भाव बढ़ने की संभावना', 'mr': '{crop} चा भाव वाढण्याची शक्यता', 'bn': '{crop}-এর দাম বাড়তে পারে', 'te': '{crop} ధర పెరిగే అవకాశం', 'ta': '{crop} விலை உயர வாய்ப்பு'},
    'alert.forecast_rise.body': {'en': '{mandi}: forecast about {price}/qtl by {date}, {pct}% above the last price. Forecasts can be wrong.', 'hi': '{mandi}: {date} तक लगभग {price}/क्विंटल का पूर्वानुमान, पिछले भाव से {pct}% अधिक। पूर्वानुमान गलत हो सकता है।', 'mr': '{mandi}: {date} पर्यंत सुमारे {price}/क्विंटल असा अंदाज, मागील भावापेक्षा {pct}% जास्त. अंदाज चुकू शकतो.', 'bn': '{mandi}: {date} নাগাদ প্রায় {price}/কুইন্টাল পূর্বাভাস, শেষ দামের চেয়ে {pct}% বেশি। পূর্বাভাস ভুল হতে পারে।', 'te': '{mandi}: {date} నాటికి సుమారు {price}/క్వింటాల్ అంచనా, చివరి ధర కంటే {pct}% ఎక్కువ. అంచనాలు తప్పు కావచ్చు.', 'ta': '{mandi}: {date}-க்குள் சுமார் {price}/குவிண்டால் எனக் கணிப்பு, கடைசி விலையைவிட {pct}% அதிகம். கணிப்புகள் தவறாகலாம்.'},
})


def today_ist() -> date:
    return datetime.now(IST).date()


def parse_date(value):
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
        try:
            return datetime.strptime(str(value).strip()[:10], fmt).date()
        except ValueError:
            continue
    return None


# ------------------------------------------------------------------ incoming prices

def store_prices(db, records, source) -> int:
    """records: {crop, mandi, price, date, state?}. Bad rows are skipped; a repeat for the same day replaces it."""
    stored, now = 0, now_ms()
    with db.transaction() as c:
        for r in records:
            day = parse_date(r.get('date'))
            try:
                price = float(r.get('price'))
            except (TypeError, ValueError):
                continue
            crop, mandi = r.get('crop'), str(r.get('mandi') or '').strip()[:60]
            if crop not in CROPS or not places.key(mandi) or day is None or not 0 < price <= 1_000_000 or day > today_ist() + timedelta(days=1):
                continue
            c.execute('INSERT INTO mandi_prices(crop, mandi_key, mandi, state, price_date, price, source, fetched_at) VALUES (?,?,?,?,?,?,?,?)'
                      ' ON CONFLICT(crop, mandi_key, price_date) DO UPDATE SET price = excluded.price, mandi = excluded.mandi, source = excluded.source, fetched_at = excluded.fetched_at',
                      (crop, places.key(mandi), places.display_name(mandi), str(r.get('state') or '')[:40], day.isoformat(), price, source[:40], now))
            stored += 1
    return stored


def fetch_live_prices(cfg, state='Maharashtra', timeout=8):
    """Today's list from data.gov.in for each crop. Raises nothing: a failed crop is simply missing."""
    records = []
    for crop in CROPS:
        params = {'api-key': cfg.mandi_api_key, 'format': 'json', 'limit': '300',
                  'filters[commodity]': 'Soyabean' if crop == 'Soybean' else crop, 'filters[state]': state}
        try:
            url = f'{cfg.mandi_base_url}/resource/{LIVE_RESOURCE}?' + urllib.parse.urlencode(params)
            with urllib.request.urlopen(url, timeout=timeout) as response:
                rows = json.loads(response.read()).get('records') or []
        except Exception:
            continue
        records += [{'crop': crop, 'mandi': r.get('market'), 'price': r.get('modal_price'), 'date': r.get('arrival_date'), 'state': state}
                    for r in rows if isinstance(r, dict)]
    return records


# ------------------------------------------------------------------ matching

def _matches(alert, mandi_name):
    if alert['mandi_key']:
        return places.key(mandi_name) == alert['mandi_key']
    where = places.coordinates(mandi_name)
    return bool(where) and places.distance_km(alert['lat'], alert['lon'], *where) <= alert['radius_km']


def latest_prices(conn, crop, today):
    """The newest recent price of this crop in each mandi."""
    since = (today - timedelta(days=FRESH_DAYS - 1)).isoformat()
    rows = conn.execute('SELECT mandi_key, mandi, price, price_date FROM mandi_prices WHERE crop = ? AND price_date >= ? AND price_date <= ?'
                        ' ORDER BY price_date', (crop, since, (today + timedelta(days=1)).isoformat())).fetchall()
    return list({r['mandi_key']: r for r in rows}.values())


def _forecast_hits(cfg, alert, today, reached_already):
    snap = forecasts.snapshot(cfg, alert['crop'], today=today)
    if not snap['available'] or snap['stale']:
        return []
    horizon = (today + timedelta(days=FORECAST_DAYS)).isoformat()
    rises, targets = [], []
    for series in snap['series']:
        if not _matches(alert, series['mandi']):
            continue
        coming = [p for p in series['points'] if today.isoformat() < p['date'] <= horizon]
        if not coming:
            continue
        peak = max(coming, key=lambda p: p['price'])
        pct = round((peak['price'] / series['lastPrice'] - 1) * 100, 2)     # rounded: exactly 8% is not "more than 8%"
        if alert['watch_rise'] and pct > RISE_PCT:
            rises.append((pct, series['mandi'], peak))
        if alert['target_price'] and not reached_already and peak['price'] >= alert['target_price']:
            targets.append((peak['price'], series['mandi'], peak))
    hits = []
    if rises:
        pct, mandi, peak = max(rises, key=lambda x: x[0])
        hits.append(('forecast_rise', mandi, peak['price'], peak['date'], f"forecast:{snap['dataThrough']}", round(pct, 1)))
    if targets:
        price, mandi, peak = max(targets, key=lambda x: x[0])
        hits.append(('forecast_target', mandi, price, peak['date'], f"forecast:{snap['dataThrough']}", None))
    return hits


def _record(conn, alert, kind, mandi, price, price_date, dedupe, pct):
    """Write one triggered alert (once), and the in-app notification that goes with it."""
    mandi = places.display_name(mandi)
    cur = conn.execute('INSERT INTO alert_events(alert_id, user_id, kind, crop, mandi, price, price_date, target_price, rise_pct, dedupe_key, at)'
                       ' VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING',
                       (alert['id'], alert['user_id'], kind, alert['crop'], mandi, price, price_date, alert['target_price'], pct, dedupe, now_ms()))
    if cur.rowcount == 0:
        return None
    language = messages.language_of(conn, alert['user_id'])
    name = 'reached' if kind == 'price_reached' else kind
    params = {'crop': alert['crop'], 'mandi': mandi, 'price': messages.rupees(price), 'date': price_date,
              'target': messages.rupees(alert['target_price']) if alert['target_price'] else '', 'pct': pct}
    title, body = messages.msg(language, f'alert.{name}.title', **params), messages.msg(language, f'alert.{name}.body', **params)
    notify(conn, alert['user_id'], 'alert', title, body, '#/alerts')
    return alert['user_id'], {'title': title, 'body': body, 'url': './#/alerts', 'tag': f"alert-{alert['id']}-{kind}"}


def evaluate(app, *, alert_id=None, today=None):
    """Check active alerts. Returns the number of new alert events. Safe to call as often as you like."""
    today = today or today_ist()
    pushes = []
    with app.db.transaction() as c:
        where, args = ("status = 'active' AND id = ?", (alert_id,)) if alert_id else ("status = 'active'", ())
        alerts = c.execute(f"SELECT * FROM price_alerts WHERE {where} AND {NOT_SUSPENDED.format('price_alerts.user_id')}", args).fetchall()
        prices = {}
        for alert in alerts:
            if alert['crop'] not in prices:
                prices[alert['crop']] = latest_prices(c, alert['crop'], today)
            matched = [p for p in prices[alert['crop']] if _matches(alert, p['mandi'])]
            reached = False
            if alert['target_price'] and matched:
                best = max(matched, key=lambda p: p['price'])
                reached = best['price'] >= alert['target_price']
                if reached and alert['armed']:
                    hit = _record(c, alert, 'price_reached', best['mandi'], best['price'], best['price_date'],
                                  f"price:{best['price_date']}:{best['mandi_key']}", None)
                    pushes += [hit] if hit else []
                # Say it once; speak again only after the price has dropped below the target and come back.
                if bool(alert['armed']) == reached:
                    c.execute('UPDATE price_alerts SET armed = ? WHERE id = ?', (0 if reached else 1, alert['id']))
            for hit in _forecast_hits(app.cfg, alert, today, reached or not alert['armed']):
                done = _record(c, alert, *hit)
                pushes += [done] if done else []
    send_pushes(app, pushes)
    return len(pushes)


def send_pushes(app, pushes):
    """Deliver on a separate thread: a slow push service must never hold up the request that found the price."""
    if not pushes or not webpush.enabled(app.cfg):
        return

    def run():
        try:
            for user_id, message in pushes:
                for sub in app.db.all('SELECT * FROM push_subscriptions WHERE user_id = ?', (user_id,)):
                    status = webpush.send(app.cfg, sub, message)
                    if status in (404, 410):           # the browser dropped this subscription
                        app.db.write('DELETE FROM push_subscriptions WHERE endpoint = ?', (sub['endpoint'],))
        finally:
            app.db.release()

    threading.Thread(target=run, daemon=True).start()


# ------------------------------------------------------------------ background checking

def check_once(app):
    """Fetch today's prices (when there is a key) and evaluate every alert. Used by the poller."""
    if app.cfg.mandi_api_key:
        records = fetch_live_prices(app.cfg)
        if records:
            store_prices(app.db, records, 'data.gov.in')
    count = evaluate(app)
    for event_type, data, user_id, role in take_events():     # there is no request to flush them for us
        app.hub.publish(event_type, data, user_id=user_id, role=role)
    return count


def poll_forever(app, stop, first_delay=20):
    delay = first_delay
    while not stop.wait(delay):
        started = time.monotonic()
        try:
            check_once(app)
        except Exception:                  # try again next time; never take the server down
            discard_events()
            if not app.cfg.quiet:
                import traceback
                traceback.print_exc()
        finally:
            app.db.release()
        delay = max(60, app.cfg.price_check_minutes * 60 - (time.monotonic() - started))
