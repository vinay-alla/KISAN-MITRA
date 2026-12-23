"""Marketplace: lots, buyer demands, offers/bids and orders."""
from datetime import date, timedelta

from . import contracts, earnings, payments
from .core import audit, lot_dict, no_ratings, offer_dict, order_dict, reputations, route, require_role, NOT_SUSPENDED, refuse_suspended_party, suspension
from .notices import tell
from .routes_auth import market_lot
from .seed import catalogue, catalogue_for
from .util import ApiError, bad, check_total, client_id, conflict, display_date, forbidden, iso, new_id, not_found, now_ms, number, text

GRADES = ('Premium Quality', 'Grade A', 'Grade B')
LOT_STATUSES = ('Recommendation Ready', 'Offer Accepted', 'Pending Pickup', 'Payment Received', 'Sold')
CLOSED_STATUSES = ('Offer Accepted', 'Pending Pickup', 'Payment Received', 'Sold')
CANCEL_WINDOW_MS = 24 * 3600 * 1000
MAX_QTY = 100_000
MAX_PHOTO_CHARS = 450_000   # base64 data URL; the client downsizes to ~800px JPEG before upload


def _crops():
    return {c['name'] for c in catalogue()['commodities']}


def _own_lot(ctx, lot_id, conn, lock=False):
    """The signed-in farmer's lot. lock=True (a change is coming) makes any other change to this lot wait its turn."""
    row = conn.execute('SELECT * FROM lots WHERE id = ? AND deleted_at IS NULL' + (' FOR NO KEY UPDATE' if lock else ''), (lot_id,)).fetchone()
    if not row or row['user_id'] != ctx.user['id']:
        raise not_found('Lot')
    return row


def _unique_id(conn, table, prefix, wanted):
    if wanted:
        if conn.execute(f'SELECT 1 FROM {table} WHERE id = ?', (wanted,)).fetchone():
            raise conflict(f'{wanted} already exists.', 'id_taken')
        return wanted
    for _ in range(50):
        candidate = new_id(prefix)
        if not conn.execute(f'SELECT 1 FROM {table} WHERE id = ?', (candidate,)).fetchone():
            return candidate
    raise ApiError(500, 'id_exhausted', 'Could not allocate an id.')


# ------------------------------------------------------------------ lots

def _parse_lot_fields(b, *, partial=False):
    out = {}
    if not partial or 'crop' in b:
        crop = text(b.get('crop'), 'Crop', min_len=1, max_len=40)
        if crop not in _crops():
            raise bad('Unknown crop.', 'invalid_crop')
        out['crop'] = crop
    if not partial or 'quantity' in b:
        out['quantity'] = number(b.get('quantity'), 'Quantity', minimum=1, maximum=MAX_QTY)
    if not partial or 'grade' in b:
        if b.get('grade') not in GRADES:
            raise bad('grade must be one of: ' + ', '.join(GRADES))
        out['grade'] = b['grade']
    if 'harvestDate' in b:
        out['harvest_date'] = text(b['harvestDate'], 'Harvest date', max_len=30, required=False) or 'Not set'
    if 'location' in b:
        out['location'] = text(b['location'], 'Location', max_len=80, required=False)
    if 'askingPrice' in b and b['askingPrice'] not in (None, ''):
        out['asking_price'] = number(b['askingPrice'], 'Asking price', minimum=1, maximum=1_000_000)
    if 'photo' in b and b['photo']:
        photo = b['photo']
        if isinstance(photo, str) and 'api/files/' in photo[:200] and not photo.startswith('data:'):
            pass          # the address of a picture this server already holds, sent back unchanged by an edit form: nothing to store
        elif not isinstance(photo, str) or not photo.startswith('data:image/') or len(photo) > MAX_PHOTO_CHARS:
            raise bad('photo must be an image data URL under ~450 KB.', 'invalid_photo')
        else:
            out['photo'] = photo
    return out


def _keep_photo(ctx, c, fields):
    """With object storage the picture goes into the bucket (re-encoded, metadata removed) and the row keeps only its id."""
    if fields.get('photo') and ctx.app.files:
        fields['photo_file_id'] = ctx.app.files.save_data_url(c, ctx.user['id'], 'lot_photo', fields['photo'])
        fields['photo'] = None
    return fields


@route('GET', '/api/lots', roles=('farmer',))
def list_lots(ctx):
    rows = ctx.db.all('SELECT * FROM lots WHERE user_id = ? AND deleted_at IS NULL ORDER BY created_at DESC', (ctx.user['id'],))
    return {'lots': [lot_dict(r, file_url=ctx.file_url) for r in rows]}


@route('POST', '/api/lots', roles=('farmer',))
def create_lot(ctx):
    b = ctx.body()
    f = _parse_lot_fields(b)
    wanted = client_id(b.get('id'), 'LOT')
    if ctx.user['is_demo']:
        f.pop('photo', None)        # no visitor-uploaded images on a shared account
    now = now_ms()
    with ctx.db.transaction() as c:
        lot_id = _unique_id(c, 'lots', 'LOT', wanted)
        f = _keep_photo(ctx, c, f)
        c.execute(
            'INSERT INTO lots(id, user_id, crop, quantity, unit, grade, harvest_date, location, asking_price, photo, photo_file_id, created_at, updated_at)'
            " VALUES (?,?,?,?, 'Quintals', ?,?,?,?,?,?,?,?)",
            (lot_id, ctx.user['id'], f['crop'], f['quantity'], f['grade'], f.get('harvest_date', 'Not set'),
             f.get('location') or ctx.user['location'], f.get('asking_price'), f.get('photo'), f.get('photo_file_id'), now, now))
        # buyers who asked for this crop are told straight away
        since = now - DEMAND_DAYS * 86400 * 1000
        for buyer in c.execute("SELECT DISTINCT buyer_id FROM demands WHERE crop = ? AND status = 'Open' AND created_at >= ? LIMIT ?", (f['crop'], since, NOTIFY_LIMIT)).fetchall():
            tell(c, buyer['buyer_id'], 'demand', 'demand.lot.title', 'demand.lot.body', '#/browse', crop=f['crop'], quantity=f"{f['quantity']:g}", grade=f['grade'])
    audit(ctx, 'lot_create', 'lot', lot_id)
    return 201, {'lot': lot_dict(ctx.db.one('SELECT * FROM lots WHERE id = ?', (lot_id,)), file_url=ctx.file_url)}


@route('GET', '/api/lots/<lot_id>')
def get_lot(ctx):
    row = ctx.db.one('SELECT l.*, u.full_name AS owner_name, u.fpo AS owner_fpo FROM lots l JOIN users u ON u.id = l.user_id WHERE l.id = ? AND l.deleted_at IS NULL', (ctx.params['lot_id'],))
    if not row:
        raise not_found('Lot')
    if row['user_id'] != ctx.user['id'] and (row['status'] in CLOSED_STATUSES or suspension(ctx.db.conn(), row['user_id'])):
        raise not_found('Lot')
    return {'lot': lot_dict(row, owner={'full_name': row['owner_name'], 'fpo': row['owner_fpo']}, file_url=ctx.file_url)}


@route('PATCH', '/api/lots/<lot_id>', roles=('farmer',))
def update_lot(ctx):
    with ctx.db.transaction() as c:
        lot = _own_lot(ctx, ctx.params['lot_id'], c, lock=True)
        if lot['status'] in ('Sold', 'Payment Received'):
            raise conflict('A completed lot cannot be edited.', 'lot_closed')
        f = _parse_lot_fields(ctx.body(), partial=True)
        if ctx.user['is_demo']:
            f.pop('photo', None)
        if not f:
            raise bad('Nothing to update.')
        if lot['status'] == 'Offer Accepted' and ('quantity' in f or 'crop' in f):
            raise conflict('Quantity and crop cannot change while an offer is accepted.', 'lot_locked')
        f = _keep_photo(ctx, c, f)
        f['updated_at'] = now_ms()
        c.execute(f"UPDATE lots SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?", (*f.values(), lot['id']))
    return {'lot': lot_dict(ctx.db.one('SELECT * FROM lots WHERE id = ?', (ctx.params['lot_id'],)), file_url=ctx.file_url)}


@route('DELETE', '/api/lots/<lot_id>', roles=('farmer',))
def delete_lot(ctx):
    with ctx.db.transaction() as c:
        lot = _own_lot(ctx, ctx.params['lot_id'], c, lock=True)
        if lot['status'] in ('Offer Accepted', 'Pending Pickup'):
            raise conflict('Cancel the accepted offer before deleting this lot.', 'lot_locked')
        now = now_ms()
        # The lot stays in the records (offers and orders point at it); it just stops being listed. Bids still waiting are closed.
        c.execute("UPDATE offers SET status = 'Declined', updated_at = ? WHERE lot_id = ? AND status = 'Pending'", (now, lot['id']))
        c.execute('UPDATE lots SET deleted_at = ?, updated_at = ? WHERE id = ?', (now, now, lot['id']))
    audit(ctx, 'lot_delete', 'lot', ctx.params['lot_id'])
    return {'ok': True}


@route('GET', '/api/market/lots')
def market_lots(ctx):
    from .routes_auth import _marketplace_rows
    rows = _marketplace_rows(ctx)
    crop, q = ctx.q('crop'), (ctx.q('q') or '').strip().lower()
    if crop:
        rows = [r for r in rows if r['crop'] == crop]
    if q:
        rows = [r for r in rows if q in r['crop'].lower() or q in r['owner_name'].lower() or q in (r['location'] or '').lower()]
    limit, offset = ctx.q_int('limit', 50, 1, 100), ctx.q_int('offset', 0, 0, 10_000)
    page = rows[offset:offset + limit]
    reps = reputations(ctx.db, [r['user_id'] for r in page])
    return {'lots': [market_lot(r, reps, ctx.file_url) for r in page], 'total': len(rows)}


# ------------------------------------------------------------------ buyer demands (the demand board)

DEMAND_DAYS = 30           # a demand stays on the board this long unless the buyer closes it
NOTIFY_LIMIT = 25          # people told about one new demand / lot


def _demand_rows(db, where, args):
    since = now_ms() - DEMAND_DAYS * 86400 * 1000
    return db.all(
        "SELECT d.*, u.company, u.full_name FROM demands d JOIN users u ON u.id = d.buyer_id"
        f" WHERE d.status = 'Open' AND d.created_at >= ? AND {NOT_SUSPENDED.format('d.buyer_id')} {where} ORDER BY d.created_at DESC LIMIT 100",
        (since, *args))


def _demand_dict(row, reps, mine=None, responded=None, responses=0):
    out = {'id': row['id'], 'crop': row['crop'], 'quantity': row['quantity'], 'grade': row['grade'], 'price': row['price'],
           'neededBy': row['needed_by'], 'note': row['note'], 'buyer': row['company'] or row['full_name'], 'createdAt': iso(row['created_at']),
           'buyerReputation': reps.get(row['buyer_id']), 'responses': responses}
    if mine is not None:
        out['myLots'] = mine
        out['respondedLots'] = responded or []
    return out


@route('POST', '/api/demands', roles=('buyer',))
def post_demand(ctx):
    if ctx.user['is_demo']:
        raise ApiError(403, 'demo_locked', 'This is a shared demo account, so it cannot post demands. Create your own account to try it.')
    b = ctx.body()
    crop = text(b.get('crop'), 'Crop', min_len=1, max_len=40)
    if crop not in _crops():
        raise bad('Unknown crop.', 'invalid_crop')
    quantity = number(b.get('quantity'), 'Quantity', minimum=1, maximum=MAX_QTY)
    price = number(b.get('price'), 'Price', minimum=1, maximum=1_000_000)
    grade = b.get('grade') if b.get('grade') in (*GRADES, 'Any') else 'Any' if b.get('grade') in (None, '') else None
    if grade is None:
        raise bad('grade must be one of: Any, ' + ', '.join(GRADES))
    needed = b.get('neededBy')
    if needed not in (None, ''):
        try:
            when = date.fromisoformat(str(needed))
        except ValueError:
            raise bad('neededBy must be a date like 2026-12-31.')
        if not date.today() <= when <= date.today() + timedelta(days=180):
            raise bad('neededBy must be within the next 180 days.')
        needed = when.isoformat()
    else:
        needed = None
    note = text(b.get('note'), 'Note', max_len=200, required=False)
    now = now_ms()
    with ctx.db.transaction() as c:
        c.execute('SELECT id FROM users WHERE id = ? FOR NO KEY UPDATE', (ctx.user['id'],))      # the limit is checked and used under one lock
        if c.execute("SELECT COUNT(*) AS n FROM demands WHERE buyer_id = ? AND status = 'Open'", (ctx.user['id'],)).fetchone()['n'] >= 10:
            raise conflict('You already have 10 open demands. Close one first.', 'too_many_demands')
        did = _unique_id(c, 'demands', 'DEM', client_id(b.get('id'), 'DEM'))
        c.execute('INSERT INTO demands(id, buyer_id, crop, quantity, grade, price, needed_by, note, created_at) VALUES (?,?,?,?,?,?,?,?,?)',
                  (did, ctx.user['id'], crop, quantity, grade, price, needed, note, now))
        name = ctx.user['company'] or ctx.user['full_name']
        for f in c.execute("SELECT DISTINCT user_id FROM lots WHERE crop = ? AND deleted_at IS NULL AND status NOT IN ('Offer Accepted','Pending Pickup','Payment Received','Sold') AND user_id != ? LIMIT ?",
                           (crop, ctx.user['id'], NOTIFY_LIMIT)).fetchall():
            tell(c, f['user_id'], 'demand', 'demand.new.title', 'demand.new.body', '#/demands', crop=crop, quantity=f'{quantity:g}', buyer=name, price=f'{price:g}')
    audit(ctx, 'demand_post', 'demand', did)
    row = _demand_rows(ctx.db, 'AND d.id = ?', (did,))[0]
    return 201, {'demand': _demand_dict(row, {})}


@route('GET', '/api/demands', roles=('buyer', 'farmer', 'fpo_operator'))
def list_demands(ctx):
    crop = ctx.q('crop')
    extra, args = ('AND d.crop = ?', (crop,)) if crop else ('', ())
    if ctx.user['role'] == 'buyer':
        rows = _demand_rows(ctx.db, 'AND d.buyer_id = ?' + (' ' + extra if extra else ''), (ctx.user['id'], *args))
    else:
        rows = _demand_rows(ctx.db, extra, args)
    ids = [r['id'] for r in rows]
    counts = {r['demand_id']: r['n'] for r in ctx.db.all(f"SELECT demand_id, COUNT(*) AS n FROM demand_responses WHERE demand_id IN ({','.join('?' * len(ids)) or 'NULL'}) GROUP BY demand_id", ids)}
    reps = reputations(ctx.db, [r['buyer_id'] for r in rows])
    out = []
    for r in rows:
        if ctx.user['role'] == 'buyer':
            out.append(_demand_dict(r, reps, responses=counts.get(r['id'], 0)))
            continue
        lots = ctx.db.all("SELECT id, quantity, unit, grade FROM lots WHERE user_id = ? AND crop = ? AND deleted_at IS NULL AND status NOT IN ('Offer Accepted','Pending Pickup','Payment Received','Sold') ORDER BY created_at DESC LIMIT 20",
                          (ctx.user['id'], r['crop']))
        done = [x['lot_id'] for x in ctx.db.all('SELECT lot_id FROM demand_responses WHERE demand_id = ? AND farmer_id = ?', (r['id'], ctx.user['id']))]
        out.append(_demand_dict(r, reps, [{'id': l['id'], 'quantity': l['quantity'], 'unit': l['unit'], 'grade': l['grade']} for l in lots], done, counts.get(r['id'], 0)))
    return {'demands': out}


@route('POST', '/api/demands/<did>/respond', roles=('farmer',))
def respond_to_demand(ctx):
    """"I can supply this": tells the buyer which lot to look at. The sale itself still goes through a normal bid."""
    lot_id = text(ctx.body().get('lotId'), 'lotId', min_len=3, max_len=24)
    with ctx.db.transaction() as c:
        d = c.execute("SELECT * FROM demands WHERE id = ? AND status = 'Open' AND created_at >= ?", (ctx.params['did'], now_ms() - DEMAND_DAYS * 86400 * 1000)).fetchone()
        if not d or suspension(c, d['buyer_id']):
            raise not_found('Demand')
        lot = _own_lot(ctx, lot_id, c)
        if lot['crop'] != d['crop']:
            raise conflict(f"This demand is for {d['crop']}, but that lot is {lot['crop']}.", 'wrong_crop')
        if lot['status'] in CLOSED_STATUSES:
            raise conflict('That lot is no longer open.', 'lot_closed')
        if not c.execute('INSERT INTO demand_responses(demand_id, lot_id, farmer_id, created_at) VALUES (?,?,?,?) ON CONFLICT DO NOTHING RETURNING demand_id',
                         (d['id'], lot['id'], ctx.user['id'], now_ms())).fetchone():
            raise conflict('You already offered this lot for this demand.', 'already_responded')
        tell(c, d['buyer_id'], 'demand', 'demand.supply.title', 'demand.supply.body', '#/browse', crop=d['crop'], quantity=f"{lot['quantity']:g}", grade=lot['grade'])
    return 201, {'ok': True}


@route('POST', '/api/demands/<did>/close', roles=('buyer',))
def close_demand(ctx):
    cur = ctx.db.write("UPDATE demands SET status = 'Closed' WHERE id = ? AND buyer_id = ? AND status = 'Open'", (ctx.params['did'], ctx.user['id']))
    if cur.rowcount == 0:
        raise not_found('Demand')
    return {'ok': True}


# ------------------------------------------------------------------ offers / bids

@route('POST', '/api/offers', roles=('buyer',))
def create_offer(ctx):
    b = ctx.body()
    price = number(b.get('price'), 'Price', minimum=1, maximum=1_000_000)
    qty = number(b.get('quantity'), 'Quantity', minimum=1, maximum=MAX_QTY)
    listing_id = text(b.get('lotId'), 'lotId', min_len=3, max_len=24)
    check_total(price, qty)
    farmer_lot_id = b.get('farmerLotId') or (listing_id if listing_id.startswith('LOT-') else None)
    wanted = client_id(b.get('id'), 'OFR')
    now = now_ms()
    with ctx.db.transaction() as c:
        lot = c.execute('SELECT l.*, u.full_name AS owner_name FROM lots l JOIN users u ON u.id = l.user_id WHERE l.id = ? AND l.deleted_at IS NULL FOR NO KEY UPDATE OF l', (farmer_lot_id,)).fetchone() if farmer_lot_id else None
        static = next((l for l in catalogue_for(ctx.cfg)['availableLots'] if l['id'] == listing_id), None)
        if not lot and not static and not ctx.cfg.demo_mode and any(l['id'] == listing_id for l in catalogue()['availableLots']):
            raise ApiError(404, 'sample_listing', 'This is a sample listing shown for illustration. It cannot receive bids.')
        if lot and suspension(c, lot['user_id']):
            raise not_found('Lot')
        if lot:
            if lot['user_id'] == ctx.user['id']:
                raise forbidden('You cannot bid on your own lot.')
            if lot['status'] in CLOSED_STATUSES:
                raise conflict('This lot is no longer open for offers.', 'lot_closed')
            if qty > lot['quantity']:
                raise bad(f"Quantity cannot exceed the {lot['quantity']:g} quintals on offer.")
            crop, unit, farmer_name, farmer_id, lot_id = lot['crop'], lot['unit'], lot['owner_name'], lot['user_id'], lot['id']
        elif static:
            if qty > static['quantity']:
                raise bad(f"Quantity cannot exceed the {static['quantity']:g} quintals on offer.")
            crop, unit, farmer_name, farmer_id, lot_id = static['crop'], static['unit'], static['farmer'], None, None
        else:
            raise not_found('Lot')
        if c.execute("SELECT 1 FROM offers WHERE buyer_id = ? AND listing_id = ? AND status = 'Pending'", (ctx.user['id'], listing_id)).fetchone():
            raise conflict('You already have a pending offer on this lot. Withdraw it first.', 'duplicate_offer')
        offer_id = _unique_id(c, 'offers', 'OFR', wanted)
        buyer_name = ctx.user['company'] or ctx.user['full_name']
        buyer_ref = next((x['id'] for x in catalogue_for(ctx.cfg)['buyers'] if x['name'] == buyer_name), None)
        made = c.execute(      # the unique index (one pending bid per buyer and listing) is the real guard when two requests race
            'INSERT INTO offers(id, lot_id, static_lot_ref, listing_id, buyer_id, farmer_id, buyer_name, buyer_ref, farmer_name, crop, quantity, unit, price, amount, created_at, updated_at)'
            ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT (buyer_id, listing_id) WHERE status = \'Pending\' DO NOTHING RETURNING id',
            (offer_id, lot_id, None if lot else listing_id, listing_id, ctx.user['id'], farmer_id, buyer_name, buyer_ref, farmer_name, crop, qty, unit, price, price * qty, now, now)).fetchone()
        if not made:
            raise conflict('You already have a pending offer on this lot. Withdraw it first.', 'duplicate_offer')
        tell(c, farmer_id, 'offer', 'bid.new.title', 'bid.new.body', f'#/lots/{lot_id}', crop=crop, buyer=buyer_name, price=f'{price:g}', quantity=f'{qty:g}')
    audit(ctx, 'offer_create', 'offer', offer_id)
    return 201, {'offer': offer_dict(ctx.db.one('SELECT * FROM offers WHERE id = ?', (offer_id,)))}


@route('GET', '/api/offers', roles=('buyer', 'farmer'))
def list_offers(ctx):
    col = 'buyer_id' if ctx.user['role'] == 'buyer' else 'farmer_id'
    rows = ctx.db.all(f'SELECT * FROM offers WHERE {col} = ? ORDER BY created_at DESC LIMIT 200', (ctx.user['id'],))
    reps = reputations(ctx.db, [r['buyer_id'] for r in rows])
    return {'offers': [{**offer_dict(r), 'buyerReputation': reps.get(r['buyer_id'])} for r in rows]}


@route('POST', '/api/offers/<offer_id>/withdraw', roles=('buyer',))
def withdraw_offer(ctx):
    with ctx.db.transaction() as c:
        o = c.execute('SELECT * FROM offers WHERE id = ? AND buyer_id = ? FOR NO KEY UPDATE', (ctx.params['offer_id'], ctx.user['id'])).fetchone()
        if not o:
            raise not_found('Offer')
        if o['status'] != 'Pending':
            raise conflict(f"A {o['status'].lower()} offer cannot be withdrawn.", 'offer_closed')
        c.execute("UPDATE offers SET status = 'Withdrawn', updated_at = ? WHERE id = ?", (now_ms(), o['id']))
    return {'offer': offer_dict(ctx.db.one('SELECT * FROM offers WHERE id = ?', (ctx.params['offer_id'],)))}


@route('POST', '/api/offers/<offer_id>/decline', roles=('farmer',))
def decline_offer(ctx):
    with ctx.db.transaction() as c:
        o = c.execute('SELECT * FROM offers WHERE id = ? AND farmer_id = ? FOR NO KEY UPDATE', (ctx.params['offer_id'], ctx.user['id'])).fetchone()
        if not o:
            raise not_found('Offer')
        if o['status'] != 'Pending':
            raise conflict(f"A {o['status'].lower()} offer cannot be declined.", 'offer_closed')
        c.execute("UPDATE offers SET status = 'Declined', updated_at = ? WHERE id = ?", (now_ms(), o['id']))
        tell(c, o['buyer_id'], 'offer', 'bid.declined.title', 'bid.declined.body', '#/offers', crop=o['crop'], farmer=o['farmer_name'])
    return {'offer': offer_dict(ctx.db.one('SELECT * FROM offers WHERE id = ?', (ctx.params['offer_id'],)))}


# ------------------------------------------------------------------ accepting an option / bid -> order

@route('POST', '/api/lots/<lot_id>/accept', roles=('farmer',))
def accept_option(ctx):
    """Farmer accepts one of the options on a lot: a real buyer bid (offerId) or a computed option
    (mandi / FPO lot). Creates the order and locks the lot, atomically."""
    b = ctx.body()
    option_id = text(b.get('optionId'), 'optionId', min_len=1, max_len=60)
    wanted_order = client_id(b.get('orderId'), 'ORD')
    now = now_ms()
    with ctx.db.transaction() as c:
        lot = _own_lot(ctx, ctx.params['lot_id'], c, lock=True)
        if lot['status'] in CLOSED_STATUSES:
            raise conflict('An offer has already been accepted for this lot.', 'lot_closed')
        offer = None
        if b.get('offerId'):
            offer = c.execute("SELECT * FROM offers WHERE id = ? AND lot_id = ? AND status = 'Pending' FOR NO KEY UPDATE", (b['offerId'], lot['id'])).fetchone()
            if not offer:
                raise not_found('Pending offer')
            refuse_suspended_party(c, offer['buyer_id'])
            buyer_name, rate, qty, buyer_id = offer['buyer_name'], offer['price'], min(offer['quantity'], lot['quantity']), offer['buyer_id']
        else:
            if not ctx.cfg.demo_mode:      # the buyer and rate would come from the client, from sample prices: nothing real stands behind them
                raise bad("Accept a buyer's bid (offerId). An order cannot be created from estimates.", 'offer_required')
            buyer_name = text(b.get('buyer'), 'Buyer', min_len=1, max_len=80)
            rate = number(b.get('rate'), 'Rate', minimum=1, maximum=1_000_000)
            qty, buyer_id = lot['quantity'], None
            check_total(rate, qty)
        order_id = _unique_id(c, 'orders', 'ORD', wanted_order)
        advance = None        # an advance is asked of a real buyer's bid, when online payment is on and neither side is a shared demo account
        if offer and not ctx.user['is_demo'] and not c.execute('SELECT is_demo FROM users WHERE id = ?', (buyer_id,)).fetchone()['is_demo']:
            advance = payments.advance_for(ctx.cfg, rate * qty)
        c.execute(
            'INSERT INTO orders(id, lot_id, farmer_id, buyer_id, offer_id, crop, quantity, unit, buyer_name, rate, amount, stage, advance_paise, created_at, updated_at)'
            ' VALUES (?,?,?,?,?,?,?,?,?,?,?,0,?,?,?)',
            (order_id, lot['id'], ctx.user['id'], buyer_id, offer['id'] if offer else None, lot['crop'], qty, lot['unit'], buyer_name, rate, rate * qty, advance, now, now))
        c.execute('INSERT INTO order_events(order_id, stage, at, user_id) VALUES (?,0,?,?)', (order_id, now, ctx.user['id']))
        if not offer:
            earnings.record_choice(c, order_id, ctx.user['id'], lot['crop'], lot['grade'], option_id, qty, ctx.cfg)
        c.execute("UPDATE lots SET status = 'Offer Accepted', accepted_option = ?, accepted_at = ?, updated_at = ? WHERE id = ?", (option_id, now, now, lot['id']))
        if offer:
            c.execute("UPDATE offers SET status = 'Accepted', updated_at = ? WHERE id = ?", (now, offer['id']))
            losers = c.execute("SELECT id, buyer_id FROM offers WHERE lot_id = ? AND status = 'Pending' AND id != ?", (lot['id'], offer['id'])).fetchall()
            c.execute("UPDATE offers SET status = 'Declined', updated_at = ? WHERE lot_id = ? AND status = 'Pending'", (now, lot['id']))
            tell(c, offer['buyer_id'], 'offer', 'bid.accepted.title', 'bid.accepted.advance' if advance else 'bid.accepted.ready', '#/offers', crop=lot['crop'], order=order_id, amount=f'{(advance or 0) / 100:,.2f}')
            for loser in losers:
                tell(c, loser['buyer_id'], 'offer', 'bid.lost.title', 'bid.lost.body', '#/offers', crop=lot['crop'])
    audit(ctx, 'offer_accept', 'order', order_id)
    return 201, {'order': order_dict(ctx.db.one('SELECT * FROM orders WHERE id = ?', (order_id,))),
                 'lot': lot_dict(ctx.db.one('SELECT * FROM lots WHERE id = ?', (ctx.params['lot_id'],)), file_url=ctx.file_url), 'acceptedAt': now}


@route('POST', '/api/lots/<lot_id>/cancel-accept', roles=('farmer',))
def cancel_accept(ctx):
    """24-hour cooling-off: undo an acceptance before pickup."""
    b = ctx.body() if ctx.raw_body else {}
    revert = b.get('revertStatus') if b.get('revertStatus') in LOT_STATUSES else 'Recommendation Ready'
    if revert in CLOSED_STATUSES:
        revert = 'Recommendation Ready'
    with ctx.db.transaction() as c:
        lot = _own_lot(ctx, ctx.params['lot_id'], c, lock=True)
        if lot['status'] != 'Offer Accepted' or not lot['accepted_at']:
            raise conflict('There is no accepted offer to cancel on this lot.', 'nothing_to_cancel')
        if now_ms() - lot['accepted_at'] > CANCEL_WINDOW_MS:
            raise conflict('The 24-hour cancellation window has passed.', 'window_closed')
        order = c.execute('SELECT * FROM orders WHERE lot_id = ? AND deleted_at IS NULL ORDER BY created_at DESC LIMIT 1', (lot['id'],)).fetchone()
        if order and order['stage'] > 0:
            raise conflict('Pickup has already started, so this order can no longer be cancelled.', 'pickup_started')
        if order:
            c.execute('UPDATE orders SET deleted_at = ?, updated_at = ? WHERE id = ?', (now_ms(), now_ms(), order['id']))
            if order['offer_id']:
                c.execute("UPDATE offers SET status = 'Pending', updated_at = ? WHERE id = ?", (now_ms(), order['offer_id']))
                tell(c, order['buyer_id'], 'offer', 'bid.reopened.title', 'bid.reopened.body', '#/offers', crop=lot['crop'])
        c.execute('UPDATE lots SET status = ?, accepted_option = NULL, accepted_at = NULL, updated_at = ? WHERE id = ?', (revert, now_ms(), lot['id']))
    audit(ctx, 'offer_cancel', 'lot', ctx.params['lot_id'])
    return {'lot': lot_dict(ctx.db.one('SELECT * FROM lots WHERE id = ?', (ctx.params['lot_id'],)), file_url=ctx.file_url)}


# ------------------------------------------------------------------ ratings

@route('POST', '/api/orders/<order_id>/rating', roles=('farmer', 'buyer'))
def rate_order(ctx):
    """Rate the other side of a delivered order, once. Farmers may also say whether they were paid on time."""
    b = ctx.body()
    stars = number(b.get('stars'), 'stars', minimum=1, maximum=5, integer=True)
    comment = text(b.get('comment'), 'Comment', max_len=300, required=False, collapse=False)
    on_time = b.get('paidOnTime')
    if on_time is not None and not isinstance(on_time, bool):
        raise bad('paidOnTime must be true or false.')
    if ctx.user['is_demo']:
        raise ApiError(403, 'demo_locked', 'This is a shared demo account, so it cannot leave ratings. Create your own account to try it.')
    with ctx.db.transaction() as c:
        o = _order_for_party(ctx, ctx.params['order_id'], c)
        if o['stage'] < 3:
            raise conflict('You can rate once the order has been delivered.', 'not_delivered')
        farmer_rating = ctx.user['id'] == o['farmer_id']
        ratee = o['buyer_id'] if farmer_rating else o['farmer_id']
        if not ratee:
            raise conflict('This order was not placed through a registered buyer, so there is no one to rate.', 'no_counterparty')
        if on_time is not None and not (farmer_rating and o['stage'] == 4):
            raise conflict('"Paid on time" can only be answered by the farmer, after payment.', 'invalid_rating')
        if not c.execute('INSERT INTO ratings(order_id, rater_id, ratee_id, stars, paid_on_time, comment, created_at) VALUES (?,?,?,?,?,?,?)'
                         ' ON CONFLICT(order_id, rater_id) DO NOTHING RETURNING id',
                         (o['id'], ctx.user['id'], ratee, stars, None if on_time is None else int(on_time), comment, now_ms())).fetchone():
            raise conflict('You have already rated this order.', 'already_rated')
        tell(c, ratee, 'rating', 'rating.new.title', link='#/profile', text=comment[:120], stars=stars, order=o['id'])
    audit(ctx, 'rating', 'order', ctx.params['order_id'])
    return 201, {'reputation': reputations(ctx.db, [ratee]).get(ratee)}


@route('GET', '/api/users/<uid>/reputation')
def get_reputation(ctx):
    try:
        uid = int(ctx.params['uid'])
    except ValueError:
        raise not_found('User')
    return {'reputation': reputations(ctx.db, [uid]).get(uid) or no_ratings()}


# ------------------------------------------------------------------ orders

def _order_for_party(ctx, order_id, conn=None):
    sql = 'SELECT * FROM orders WHERE id = ? AND (farmer_id = ? OR buyer_id = ?) AND deleted_at IS NULL'
    args = (order_id, ctx.user['id'], ctx.user['id'])
    row = conn.execute(sql + ' FOR NO KEY UPDATE', args).fetchone() if conn else ctx.db.one(sql, args)    # inside a transaction: one change to an order at a time
    if not row:
        raise not_found('Order')
    return row


@route('GET', '/api/orders', roles=('farmer', 'buyer'))
def list_orders(ctx):
    col = 'farmer_id' if ctx.user['role'] == 'farmer' else 'buyer_id'
    rows = ctx.db.all(f'SELECT * FROM orders WHERE {col} = ? AND deleted_at IS NULL ORDER BY created_at DESC LIMIT 200', (ctx.user['id'],))
    return {'orders': [order_dict(r) for r in rows]}


@route('GET', '/api/orders/<order_id>', roles=('farmer', 'buyer'))
def get_order(ctx):
    o = _order_for_party(ctx, ctx.params['order_id'])
    events = ctx.db.all('SELECT stage, at FROM order_events WHERE order_id = ? ORDER BY id', (o['id'],))
    stages = catalogue()['orderStages']
    return {'order': order_dict(o), 'events': [{'stage': stages[e['stage']], 'at': e['at']} for e in events]}


@route('POST', '/api/orders/<order_id>/stage', roles=('farmer', 'buyer'))
def advance_order(ctx):
    stages = catalogue()['orderStages']
    target = number(ctx.body().get('stage'), 'stage', minimum=1, maximum=len(stages) - 1, integer=True)
    now = now_ms()
    with ctx.db.transaction() as c:
        o = _order_for_party(ctx, ctx.params['order_id'], c)
        if target == len(stages) - 1 and ctx.user['id'] != o['farmer_id']:
            # Only the person being paid can say the money arrived; otherwise a buyer could close the sale unpaid.
            raise ApiError(403, 'payment_confirmation', 'Only the farmer can confirm that payment was received.')
        if target == 1 and o['advance_paise'] is not None and o['advance_paid_at'] is None:
            raise conflict('The buyer has not paid the advance yet, so pickup cannot start.', 'advance_unpaid')
        if target != o['stage'] + 1:
            raise conflict(f"Order is at '{stages[o['stage']]}'; the next step is '{stages[min(o['stage'] + 1, len(stages) - 1)]}'.", 'invalid_stage')
        c.execute('UPDATE orders SET stage = ?, updated_at = ? WHERE id = ?', (target, now, o['id']))
        c.execute('INSERT INTO order_events(order_id, stage, at, user_id) VALUES (?,?,?,?)', (o['id'], target, now, ctx.user['id']))
        if target == len(stages) - 1:
            c.execute("UPDATE lots SET status = 'Payment Received', updated_at = ? WHERE id = ?", (now, o['lot_id']))
        contracts.on_order_stage(c, o['id'], target, len(stages) - 1)
        other = o['buyer_id'] if ctx.user['id'] == o['farmer_id'] else o['farmer_id']
        tell(c, other, 'order', 'order.stage.title', 'order.goods', '#/orders' if other == o['farmer_id'] else '#/offers', order=o['id'], stage=stages[target], crop=o['crop'], quantity=f"{o['quantity']:g}")
    return {'order': order_dict(ctx.db.one('SELECT * FROM orders WHERE id = ?', (ctx.params['order_id'],)))}
