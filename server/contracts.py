"""Forward contracts: a buyer agrees today to buy a future harvest from one farmer.

States:  offered -> (countered by either side) -> accepted -> active -> completed
         offered/countered -> declined | withdrawn | expired
         accepted/active   -> cancelled (free, in time) | defaulted
While a contract is being negotiated, `turn` says whose answer is awaited. When the delivery window opens an
accepted contract becomes an ordinary lot and order. Kisan Mitra never holds money or collects a penalty: the
only consequence of defaulting is that it is recorded on the person's profile.
"""
import json
from datetime import date, datetime, time, timedelta

from . import messages, places
from .alerts import IST, today_ist
from .core import NOT_SUSPENDED, notify
from .events import discard_events, queue_event, take_events
from .util import ApiError, bad, check_total, conflict, display_date, new_id, now_ms, number, text

GRADES = ('Premium Quality', 'Grade A', 'Grade B')
CROPS = ('Tomato', 'Onion', 'Wheat', 'Cotton', 'Soybean')
NEGOTIATING = ('offered', 'countered')
BINDING = ('accepted', 'active')
OFFER_DAYS = 7              # an unanswered offer or counter-offer lapses after this
FREE_CANCEL_DAYS = 7        # free cancellation until this many days before delivery starts
MIN_LEAD_DAYS = FREE_CANCEL_DAYS + 1
MAX_LEAD_DAYS = 270
MAX_WINDOW_DAYS = 30
DISPUTE_DAYS = 7            # time to answer a claim that you defaulted
PRICE_WAIT_DAYS = 2         # how long to wait for the delivery day's own price before using an earlier one
PRICE_LOOKBACK_DAYS = 3     # ... from at most this many days before delivery
PAYMENT_DAYS = 7            # after delivery, how long before the farmer may claim non-payment
MAX_OPEN_PER_BUYER = 20
DELIVERED_STAGE = 3         # index into the catalogue's order stages

messages.add({
    'contract.offer': {'en': 'Forward contract offer for your {crop}', 'hi': 'आपकी {crop} के लिए अग्रिम सौदे का प्रस्ताव', 'mr': 'तुमच्या {crop} साठी आगाऊ कराराचा प्रस्ताव', 'bn': 'আপনার {crop}-এর জন্য আগাম চুক্তির প্রস্তাব', 'te': 'మీ {crop} కోసం ముందస్తు ఒప్పంద ప్రతిపాదన', 'ta': 'உங்கள் {crop}-க்கு முன்கூட்டிய ஒப்பந்த முன்மொழிவு'},
    'contract.counter': {'en': 'New terms proposed for the {crop} contract', 'hi': '{crop} सौदे के लिए नई शर्तें आईं', 'mr': '{crop} करारासाठी नव्या अटी आल्या', 'bn': '{crop} চুক্তির নতুন শর্ত প্রস্তাব করা হয়েছে', 'te': '{crop} ఒప్పందానికి కొత్త షరతులు ప్రతిపాదించారు', 'ta': '{crop} ஒப்பந்தத்துக்கு புதிய நிபந்தனைகள் முன்மொழியப்பட்டன'},
    'contract.accepted': {'en': '{crop} contract accepted', 'hi': '{crop} का सौदा स्वीकार हुआ', 'mr': '{crop} करार स्वीकारला', 'bn': '{crop} চুক্তি গৃহীত হয়েছে', 'te': '{crop} ఒప్పందం అంగీకరించబడింది', 'ta': '{crop} ஒப்பந்தம் ஏற்கப்பட்டது'},
    'contract.declined': {'en': '{crop} contract offer declined', 'hi': '{crop} सौदे का प्रस्ताव अस्वीकार हुआ', 'mr': '{crop} कराराचा प्रस्ताव नाकारला', 'bn': '{crop} চুক্তির প্রস্তাব প্রত্যাখ্যাত', 'te': '{crop} ఒప్పంద ప్రతిపాదన తిరస్కరించబడింది', 'ta': '{crop} ஒப்பந்த முன்மொழிவு நிராகரிக்கப்பட்டது'},
    'contract.withdrawn': {'en': '{crop} contract offer withdrawn', 'hi': '{crop} सौदे का प्रस्ताव वापस लिया गया', 'mr': '{crop} कराराचा प्रस्ताव मागे घेतला', 'bn': '{crop} চুক্তির প্রস্তাব তুলে নেওয়া হয়েছে', 'te': '{crop} ఒప్పంద ప్రతిపాదన ఉపసంహరించబడింది', 'ta': '{crop} ஒப்பந்த முன்மொழிவு திரும்பப் பெறப்பட்டது'},
    'contract.expired': {'en': '{crop} contract offer expired', 'hi': '{crop} सौदे का प्रस्ताव समाप्त हुआ', 'mr': '{crop} कराराच्या प्रस्तावाची मुदत संपली', 'bn': '{crop} চুক্তির প্রস্তাবের মেয়াদ শেষ', 'te': '{crop} ఒప్పంద ప్రతిపాదన గడువు ముగిసింది', 'ta': '{crop} ஒப்பந்த முன்மொழிவின் காலம் முடிந்தது'},
    'contract.opened': {'en': '{crop} delivery window is open: an order was created', 'hi': '{crop} की डिलीवरी अवधि शुरू: ऑर्डर बन गया', 'mr': '{crop} ची वितरण मुदत सुरू: ऑर्डर तयार झाली', 'bn': '{crop} সরবরাহের সময় শুরু: অর্ডার তৈরি হয়েছে', 'te': '{crop} డెలివరీ గడువు మొదలైంది: ఆర్డర్ సృష్టించబడింది', 'ta': '{crop} விநியோகக் காலம் தொடங்கியது: ஆர்டர் உருவாக்கப்பட்டது'},
    'contract.cancelled': {'en': '{crop} contract cancelled', 'hi': '{crop} का सौदा रद्द हुआ', 'mr': '{crop} करार रद्द झाला', 'bn': '{crop} চুক্তি বাতিল হয়েছে', 'te': '{crop} ఒప్పందం రద్దయింది', 'ta': '{crop} ஒப்பந்தம் ரத்தானது'},
    'contract.defaulted': {'en': '{crop} contract recorded as defaulted', 'hi': '{crop} सौदा चूक के रूप में दर्ज', 'mr': '{crop} करार कसूर म्हणून नोंदला', 'bn': '{crop} চুক্তি খেলাপ হিসেবে নথিভুক্ত', 'te': '{crop} ఒప్పందం ఉల్లంఘనగా నమోదైంది', 'ta': '{crop} ஒப்பந்தம் மீறலாகப் பதிவானது'},
    'contract.claim': {'en': 'You are said to have defaulted on the {crop} contract. Answer within {days} days.', 'hi': 'कहा गया है कि आपने {crop} सौदा पूरा नहीं किया। {days} दिन में जवाब दें।', 'mr': 'तुम्ही {crop} करार पूर्ण केला नाही असे म्हटले आहे. {days} दिवसांत उत्तर द्या.', 'bn': 'অভিযোগ এসেছে যে আপনি {crop} চুক্তি পূরণ করেননি। {days} দিনের মধ্যে উত্তর দিন।', 'te': 'మీరు {crop} ఒప్పందాన్ని నెరవేర్చలేదని ఆరోపణ వచ్చింది. {days} రోజుల్లో జవాబు ఇవ్వండి.', 'ta': 'நீங்கள் {crop} ஒப்பந்தத்தை நிறைவேற்றவில்லை எனக் கூறப்பட்டுள்ளது. {days} நாட்களுக்குள் பதிலளியுங்கள்.'},
    'contract.disputed': {'en': '{crop} contract: the claim is disputed and will be reviewed', 'hi': '{crop} सौदा: दावे पर आपत्ति हुई, समीक्षा होगी', 'mr': '{crop} करार: दाव्यावर आक्षेप, तपासणी होईल', 'bn': '{crop} চুক্তি: দাবিতে আপত্তি জানানো হয়েছে, পর্যালোচনা হবে', 'te': '{crop} ఒప్పందం: ఆరోపణపై అభ్యంతరం వచ్చింది, పరిశీలిస్తారు', 'ta': '{crop} ஒப்பந்தம்: கோரிக்கைக்கு ஆட்சேபம், பரிசீலிக்கப்படும்'},
    'contract.priced': {'en': '{crop} contract price fixed at {price}/qtl', 'hi': '{crop} सौदे का भाव {price}/क्विंटल तय हुआ', 'mr': '{crop} कराराचा भाव {price}/क्विंटल ठरला', 'bn': '{crop} চুক্তির দাম {price}/কুইন্টাল ঠিক হয়েছে', 'te': '{crop} ఒప్పంద ధర {price}/క్వింటాల్‌గా నిర్ణయమైంది', 'ta': '{crop} ஒப்பந்த விலை {price}/குவிண்டால் என நிர்ணயமானது'},
})


# ------------------------------------------------------------------ price formula

def formula_price(modal, pct):
    """"Mandi modal price on delivery day, plus or minus pct percent", to the nearest rupee."""
    return float(int(round(modal * (100 + pct) / 100, 6) + 0.5))


def mandi_price(conn, crop, mandi_key, day=None, lookback=None):
    """The latest price on or before `day` (within `lookback` days of it), or None."""
    sql, args = 'SELECT price, price_date, mandi FROM mandi_prices WHERE crop = ? AND mandi_key = ?', [crop, mandi_key]
    if day:
        sql, args = sql + ' AND price_date <= ?', [*args, day.isoformat()]
        if lookback is not None:
            sql, args = sql + ' AND price_date >= ?', [*args, (day - timedelta(days=lookback)).isoformat()]
    return conn.execute(sql + ' ORDER BY price_date DESC LIMIT 1', args).fetchone()


# ------------------------------------------------------------------ terms

def _day(value, label):
    try:
        return date.fromisoformat(value if isinstance(value, str) and len(value) == 10 else '')
    except ValueError:
        raise bad(f'{label} must be a date like 2026-12-31.')


def parse_terms(conn, b, crop, today):
    """Validate a set of terms from a request into column values."""
    out = {'quantity': number(b.get('quantity'), 'Quantity', minimum=1, maximum=100_000), 'grade': b.get('grade')}
    if out['grade'] not in GRADES:
        raise bad('grade must be one of: ' + ', '.join(GRADES))
    kind = b.get('priceType')
    out.update(price_type=kind, price=None, formula_mandi=None, formula_mandi_key=None, formula_pct=None)
    if kind == 'fixed':
        out['price'] = number(b.get('price'), 'Price', minimum=1, maximum=1_000_000)
        check_total(out['price'], out['quantity'])
    elif kind == 'formula':
        key = places.key(text(b.get('mandi'), 'Market', min_len=2, max_len=60))
        row = mandi_price(conn, crop, key)
        if not row:
            raise bad('This server has no price on file for that market and crop, so a formula cannot use it.', 'no_price_data')
        out.update(formula_mandi=row['mandi'], formula_mandi_key=key, formula_pct=number(b.get('pct', 0), 'Percentage', minimum=-50, maximum=50))
    else:
        raise bad('priceType must be "fixed" or "formula".')
    start, end = _day(b.get('windowStart'), 'windowStart'), _day(b.get('windowEnd'), 'windowEnd')
    if not today + timedelta(days=MIN_LEAD_DAYS) <= start <= today + timedelta(days=MAX_LEAD_DAYS):
        raise bad(f'Delivery must start {MIN_LEAD_DAYS} to {MAX_LEAD_DAYS} days from today.', 'bad_window')
    if not start <= end <= start + timedelta(days=MAX_WINDOW_DAYS):
        raise bad(f'The delivery window must end on or after it starts and last at most {MAX_WINDOW_DAYS} days.', 'bad_window')
    out.update(window_start=start.isoformat(), window_end=end.isoformat(), note=text(b.get('note'), 'Note', max_len=300, required=False))
    return out


TERM_COLUMNS = ('quantity', 'grade', 'price_type', 'price', 'formula_mandi', 'formula_mandi_key', 'formula_pct', 'window_start', 'window_end', 'note')


def expiry_for(window_start, now):
    """An offer lapses after OFFER_DAYS, or when delivery would start, whichever is first."""
    start = datetime.combine(date.fromisoformat(window_start), time(), IST)
    return min(now + OFFER_DAYS * 86_400_000, int(start.timestamp() * 1000))


def free_cancel_until(row):
    return date.fromisoformat(row['window_start']) - timedelta(days=FREE_CANCEL_DAYS)


# ------------------------------------------------------------------ bookkeeping

def record(conn, contract_id, user_id, action, detail=None):
    conn.execute('INSERT INTO contract_events(contract_id, user_id, action, detail, at) VALUES (?,?,?,?,?)',
                 (contract_id, user_id, action, json.dumps(detail or {}, ensure_ascii=False), now_ms()))


def update(conn, row, **changes):
    """Apply changes, bump the version, and tell both sides to re-read."""
    changes.update(updated_at=now_ms(), version=row['version'] + 1)
    conn.execute(f"UPDATE contracts SET {', '.join(k + ' = ?' for k in changes)} WHERE id = ?", (*changes.values(), row['id']))
    announce(row)
    return conn.execute('SELECT * FROM contracts WHERE id = ?', (row['id'],)).fetchone()


def announce(row):
    for uid in (row['buyer_id'], row['farmer_id']):
        queue_event('contracts', {'id': row['id']}, user_id=uid)


def tell(conn, row, user_id, key, **params):
    language = messages.language_of(conn, user_id)
    notify(conn, user_id, 'contract', messages.msg(language, f'contract.{key}', crop=row['crop'], **params),
           f"{row['id']} · {row['quantity']:g} qtl", f"#/contracts/{row['id']}")


# ------------------------------------------------------------------ things that happen with time

def open_delivery(conn, row, today):
    """The window has opened: turn an accepted contract into a lot and an order."""
    now = now_ms()
    names = conn.execute('SELECT company, full_name FROM users WHERE id = ?', (row['buyer_id'],)).fetchone()
    source = conn.execute('SELECT location FROM lots WHERE id = ?', (row['lot_ref'],)).fetchone()
    farmer = conn.execute('SELECT location FROM users WHERE id = ?', (row['farmer_id'],)).fetchone()

    def unused(table, prefix):
        while True:
            candidate = new_id(prefix)
            if not conn.execute(f'SELECT 1 FROM {table} WHERE id = ?', (candidate,)).fetchone():
                return candidate

    provisional = 0
    rate = row['price']
    if row['price_type'] == 'formula':           # indicative until the delivery-day price is known
        latest = mandi_price(conn, row['crop'], row['formula_mandi_key'], today) or mandi_price(conn, row['crop'], row['formula_mandi_key'])
        rate = formula_price(latest['price'], row['formula_pct']) if latest else 0.0
        provisional = 1
    lot_id, order_id = unused('lots', 'LOT'), unused('orders', 'ORD')
    # accepted_at stays empty on purpose: the 24-hour "cancel acceptance" must not undo a contract
    conn.execute('INSERT INTO lots(id, user_id, crop, quantity, unit, grade, harvest_date, location, status, accepted_option, created_at, updated_at)'
                 " VALUES (?,?,?,?, 'Quintals', ?,?,?, 'Offer Accepted', ?,?,?)",
                 (lot_id, row['farmer_id'], row['crop'], row['quantity'], row['grade'], display_date(now),
                  (source or farmer)['location'], f"contract:{row['id']}", now, now))
    conn.execute('INSERT INTO orders(id, lot_id, farmer_id, buyer_id, crop, quantity, unit, buyer_name, rate, amount, stage, created_at, updated_at)'
                 " VALUES (?,?,?,?,?,?, 'Quintals', ?,?,?, 0, ?,?)",
                 (order_id, lot_id, row['farmer_id'], row['buyer_id'], row['crop'], row['quantity'],
                  names['company'] or names['full_name'], rate, rate * row['quantity'], now, now))
    conn.execute('INSERT INTO order_events(order_id, stage, at, user_id) VALUES (?,0,?,NULL)', (order_id, now))
    row = update(conn, row, status='active', order_id=order_id, provisional=provisional)
    record(conn, row['id'], None, 'opened', {'orderId': order_id})
    for uid in (row['farmer_id'], row['buyer_id']):
        tell(conn, row, uid, 'opened')
        queue_event('market', {}, user_id=uid)
    return row


def fix_price(conn, row, today):
    """Set the final price of a formula contract: the mandi price of the delivery day. If that has not arrived
    PRICE_WAIT_DAYS later, the latest of the few days before delivery is used instead."""
    delivery_day = date.fromisoformat(row['delivered_on'])
    lookback = PRICE_LOOKBACK_DAYS if today > delivery_day + timedelta(days=PRICE_WAIT_DAYS) else 0
    found = mandi_price(conn, row['crop'], row['formula_mandi_key'], delivery_day, lookback)
    if not found:
        return row
    rate = formula_price(found['price'], row['formula_pct'])
    conn.execute('UPDATE orders SET rate = ?, amount = ?, updated_at = ? WHERE id = ?', (rate, rate * row['quantity'], now_ms(), row['order_id']))
    row = update(conn, row, provisional=0)
    record(conn, row['id'], None, 'priced', {'price': rate, 'modal': found['price'], 'priceDate': found['price_date']})
    for uid in (row['farmer_id'], row['buyer_id']):
        tell(conn, row, uid, 'priced', price=messages.rupees(rate))
    return row


def on_order_stage(conn, order_id, stage, final_stage):
    """Called when an order moves on (see routes_market.advance_order)."""
    row = conn.execute("SELECT * FROM contracts WHERE order_id = ? AND status = 'active'", (order_id,)).fetchone()
    if not row:
        return
    if stage == DELIVERED_STAGE:
        row = update(conn, row, delivered_on=today_ist().isoformat(), claim_by=None, claim_at=None, claim_reason=None, claim_grievance=None)
        record(conn, row['id'], None, 'delivered')
        if row['provisional']:
            fix_price(conn, row, today_ist())
    elif stage == final_stage:
        update(conn, row, status='completed')
        record(conn, row['id'], None, 'completed')


def default(conn, row, who, actor, reason):
    """`who` defaulted. Their profile will show it."""
    order = conn.execute('SELECT * FROM orders WHERE id = ? AND deleted_at IS NULL', (row['order_id'],)).fetchone() if row['order_id'] else None
    if order and order['stage'] == 0:            # nothing moved: no order left hanging
        now = now_ms()
        conn.execute('UPDATE orders SET deleted_at = ?, updated_at = ? WHERE id = ?', (now, now, order['id']))
        conn.execute('UPDATE lots SET deleted_at = ?, updated_at = ? WHERE id = ?', (now, now, order['lot_id']))
    row = update(conn, row, status='defaulted', defaulted_by=who)
    record(conn, row['id'], actor, 'defaulted', {'by': 'farmer' if who == row['farmer_id'] else 'buyer', 'reason': reason})
    for uid in (row['farmer_id'], row['buyer_id']):
        tell(conn, row, uid, 'defaulted')
    return row


def drop_order(conn, row):
    """Remove the order and lot a cancelled contract created, if nothing has been picked up."""
    order = conn.execute('SELECT * FROM orders WHERE id = ? AND deleted_at IS NULL', (row['order_id'],)).fetchone() if row['order_id'] else None
    if not order:
        return
    if order['stage'] > 0:
        raise conflict('Pickup has already started, so this contract can no longer be cancelled. Raise a grievance instead.', 'pickup_started')
    now = now_ms()
    conn.execute('UPDATE orders SET deleted_at = ?, updated_at = ? WHERE id = ?', (now, now, order['id']))
    conn.execute('UPDATE lots SET deleted_at = ?, updated_at = ? WHERE id = ?', (now, now, order['lot_id']))


def sweep(db, today=None, now=None):
    """Move along every contract whose time has come. Safe to run as often as you like."""
    today, now = today or today_ist(), now or now_ms()
    stamp = today.isoformat()
    due = db.all("SELECT id FROM contracts WHERE (status IN ('offered','countered') AND (expires_at <= ? OR window_start <= ?))"
                 " OR (status = 'accepted' AND window_start <= ?)"
                 " OR (status = 'active' AND claim_at IS NOT NULL AND claim_grievance IS NULL AND claim_at <= ?"
                 # someone locked out cannot answer, so their silence is not agreement
                 f" AND {NOT_SUSPENDED.format('CASE WHEN claim_by = farmer_id THEN buyer_id ELSE farmer_id END')})"
                 " OR (status = 'active' AND provisional = 1 AND delivered_on IS NOT NULL)",
                 (now, stamp, stamp, now - DISPUTE_DAYS * 86_400_000))
    moved = 0
    for item in due:
        with db.transaction() as c:                       # one at a time, re-read inside the transaction
            row = c.execute('SELECT * FROM contracts WHERE id = ? FOR NO KEY UPDATE', (item['id'],)).fetchone()    # waits if someone is answering it right now
            if not row:
                continue
            if row['status'] in NEGOTIATING and (row['expires_at'] <= now or row['window_start'] <= stamp):
                row = update(c, row, status='expired')
                record(c, row['id'], None, 'expired')
                for uid in (row['farmer_id'], row['buyer_id']):
                    tell(c, row, uid, 'expired')
            elif row['status'] == 'accepted' and row['window_start'] <= stamp:
                open_delivery(c, row, today)
            elif row['status'] == 'active' and row['claim_at'] and not row['claim_grievance'] and row['claim_at'] <= now - DISPUTE_DAYS * 86_400_000:
                accused = row['buyer_id'] if row['claim_by'] == row['farmer_id'] else row['farmer_id']
                default(c, row, accused, None, 'claim not disputed')
            elif row['status'] == 'active' and row['provisional'] and row['delivered_on']:
                # once paid (completed) an amount is never rewritten
                if fix_price(c, row, today)['provisional']:
                    continue
            else:
                continue
            moved += 1
    return moved


def sweep_forever(app, stop):
    """Background loop (see app.py). Events queued here have no request to flush them, so publish them ourselves."""
    wait = 5
    while not stop.wait(wait):
        wait = app.cfg.contract_sweep_minutes * 60
        try:
            sweep(app.db)
            for event in take_events():
                app.hub.publish(*event)
        except Exception:                      # try again next time; never take the server down
            discard_events()
            if not app.cfg.quiet:
                import traceback
                traceback.print_exc()
        finally:
            app.db.release()


def outcomes(db, user_ids):
    """{user id: (completed, defaulted)} for the reputation shown on profiles."""
    ids = list(user_ids)
    if not ids:
        return {}
    marks = ','.join('?' * len(ids))
    out = {}
    for column in ('farmer_id', 'buyer_id'):
        for r in db.all(f"SELECT {column} AS uid, COUNT(*) FILTER (WHERE status = 'completed') AS done, COUNT(*) FILTER (WHERE status = 'defaulted' AND defaulted_by = {column}) AS bad"
                        f" FROM contracts WHERE {column} IN ({marks}) AND status IN ('completed','defaulted') GROUP BY {column}", ids):
            done, failed = out.get(r['uid'], (0, 0))
            out[r['uid']] = (done + (r['done'] or 0), failed + (r['bad'] or 0))
    return out
