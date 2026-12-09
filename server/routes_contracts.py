"""Forward contract routes (the rules that depend on time live in contracts.py)."""
import json
from datetime import date, timedelta

from . import contracts
from .alerts import today_ist
from .contracts import BINDING, DELIVERED_STAGE, DISPUTE_DAYS, NEGOTIATING, PAYMENT_DAYS, record, tell
from .core import audit, refuse_suspended_party, reputations, route, suspension
from .routes_chat import mask_phones
from .routes_market import CLOSED_STATUSES
from .util import ApiError, bad, client_id, conflict, iso, new_id, not_found, now_ms, text

ROLES = ('farmer', 'buyer')


def _today():
    return today_ist()


def _clean(value, label, **kwargs):
    """Free text one side writes to the other: phone numbers stay hidden until there is an order."""
    return mask_phones(text(value, label, **kwargs))[0]


def _other(row, me):
    return row['buyer_id'] if me == row['farmer_id'] else row['farmer_id']


def _actions(row, me, today, stage):
    """What this person may do now. The same rules are enforced by each route."""
    if row['status'] in NEGOTIATING:
        return ['accept', 'counter', 'decline'] if row['turn'] == me else ['withdraw']
    out = []
    if row['status'] in BINDING and not stage:
        out.append('cancel')
    if row['status'] == 'active':
        if row['claim_at']:
            if row['claim_by'] != me and not row['claim_grievance']:
                out.append('dispute')
        elif _claimable(row, me, today, stage):
            out.append('claim-default')
    return out


def _claimable(row, me, today, stage):
    """Not delivered after the window closed (either side), or delivered but still unpaid (the farmer)."""
    if stage is None:
        return False
    if stage < DELIVERED_STAGE:
        return today > date.fromisoformat(row['window_end'])
    return stage == DELIVERED_STAGE and me == row['farmer_id'] and bool(row['delivered_on']) \
        and today > date.fromisoformat(row['delivered_on']) + timedelta(days=PAYMENT_DAYS)


def _dicts(db, rows, me):
    today = _today()
    people = {i for r in rows for i in (r['buyer_id'], r['farmer_id'])}
    users, orders = {}, {}
    if people:
        marks = ','.join('?' * len(people))
        users = {u['id']: u for u in db.all(f'SELECT id, role, full_name, company, location FROM users WHERE id IN ({marks})', tuple(people))}
    ids = [r['order_id'] for r in rows if r['order_id']]
    if ids:
        marks = ','.join('?' * len(ids))
        orders = {o['id']: o for o in db.all(f'SELECT id, stage, rate, amount FROM orders WHERE id IN ({marks}) AND deleted_at IS NULL', ids)}
    reps = reputations(db, people)

    def party(uid):
        u = users[uid]
        return {'id': uid, 'name': u['company'] or u['full_name'], 'location': u['location'], 'reputation': reps.get(uid)}

    def side(uid):
        return None if uid is None else 'you' if uid == me else 'them'

    out = []
    for r in rows:
        order = orders.get(r['order_id'])
        stage = order['stage'] if order else None
        d = {
            'id': r['id'], 'status': r['status'], 'crop': r['crop'], 'quantity': r['quantity'], 'grade': r['grade'],
            'priceType': r['price_type'], 'price': r['price'], 'mandi': r['formula_mandi'], 'pct': r['formula_pct'],
            'windowStart': r['window_start'], 'windowEnd': r['window_end'], 'note': r['note'], 'version': r['version'],
            'yourSide': 'farmer' if me == r['farmer_id'] else 'buyer', 'farmer': party(r['farmer_id']), 'buyer': party(r['buyer_id']),
            'yourTurn': r['status'] in NEGOTIATING and r['turn'] == me,
            'expiresAt': iso(r['expires_at']) if r['status'] in NEGOTIATING else None,
            'freeCancelUntil': contracts.free_cancel_until(r).isoformat(),
            'lateCancel': today > contracts.free_cancel_until(r),
            'orderId': r['order_id'], 'orderStage': stage,
            'orderRate': order['rate'] if order else None, 'orderAmount': order['amount'] if order else None,
            'provisional': bool(r['provisional']), 'deliveredOn': r['delivered_on'],
            'cancelledBy': side(r['cancelled_by']), 'defaultedBy': side(r['defaulted_by']),
            'claim': None, 'actions': _actions(r, me, today, stage), 'createdAt': iso(r['created_at']),
        }
        if r['claim_at']:
            d['claim'] = {'by': side(r['claim_by']), 'reason': r['claim_reason'], 'disputed': bool(r['claim_grievance']),
                          'answerBy': iso(r['claim_at'] + DISPUTE_DAYS * 86_400_000)}
        if r['price_type'] == 'formula' and r['status'] in (*NEGOTIATING, 'accepted'):
            latest = contracts.mandi_price(db.conn(), r['crop'], r['formula_mandi_key'])
            if latest:                         # indicative only: the real price is the delivery day's
                d['today'] = {'modal': latest['price'], 'priceDate': latest['price_date'],
                              'price': contracts.formula_price(latest['price'], r['formula_pct'])}
        out.append(d)
    return out


def _mine(conn, cid, me, lock=False):
    """The contract if `me` is a party to it. lock=True (inside a transaction that will change it) makes anyone
    else answering the same contract wait, so two answers cannot both be accepted."""
    row = conn.execute('SELECT * FROM contracts WHERE id = ? AND (farmer_id = ? OR buyer_id = ?)' + (' FOR NO KEY UPDATE' if lock else ''), (cid, me, me)).fetchone()
    if not row:
        raise not_found('Contract')
    return row


def _detail(ctx, cid):
    me = ctx.user['id']
    row = _mine(ctx.db.conn(), cid, me)
    events = ctx.db.all('SELECT user_id, action, detail, at FROM contract_events WHERE contract_id = ? ORDER BY id', (cid,))
    out = _dicts(ctx.db, [row], me)[0]
    out['history'] = [{'action': e['action'], 'by': None if e['user_id'] is None else 'farmer' if e['user_id'] == row['farmer_id'] else 'buyer',
                       'detail': json.loads(e['detail']), 'at': iso(e['at'])} for e in events]
    return {'contract': out}


def for_user(db, user_id):
    """The user's contracts for the sync snapshot."""
    contracts.sweep(db)
    return _dicts(db, db.all('SELECT * FROM contracts WHERE farmer_id = ? OR buyer_id = ? ORDER BY created_at DESC LIMIT 100', (user_id, user_id)), user_id)


@route('GET', '/api/contract-markets', roles=ROLES)
def contract_markets(ctx):
    """Mandis a formula price can refer to: the ones this server has a price on file for."""
    crop = ctx.q('crop')
    if crop not in contracts.CROPS:
        raise bad('crop must be one of: ' + ', '.join(contracts.CROPS))
    rows = ctx.db.all('SELECT mandi, price, price_date FROM mandi_prices p WHERE crop = ? AND price_date ='
                      ' (SELECT MAX(price_date) FROM mandi_prices q WHERE q.crop = p.crop AND q.mandi_key = p.mandi_key) ORDER BY mandi LIMIT 300', (crop,))
    return {'markets': [{'mandi': r['mandi'], 'price': r['price'], 'priceDate': r['price_date']} for r in rows]}


@route('POST', '/api/contracts', roles=('buyer',))
def create_contract(ctx):
    b = ctx.body()
    lot_id = text(b.get('lotId'), 'lotId', min_len=3, max_len=24)
    wanted = client_id(b.get('id'), 'CON')
    me, now = ctx.user['id'], now_ms()
    with ctx.db.transaction() as c:
        lot = c.execute('SELECT l.*, u.is_demo AS owner_demo, u.role AS owner_role FROM lots l JOIN users u ON u.id = l.user_id WHERE l.id = ? AND l.deleted_at IS NULL', (lot_id,)).fetchone()
        if not lot or lot['owner_role'] != 'farmer' or lot['status'] in CLOSED_STATUSES or suspension(c, lot['user_id']):
            raise not_found('Lot')
        if bool(lot['owner_demo']) != bool(ctx.user['is_demo']):
            raise ApiError(403, 'demo_locked', 'Demo accounts can only make contracts with each other.')
        terms = contracts.parse_terms(c, b, lot['crop'], _today())
        terms['note'] = mask_phones(terms['note'])[0]
        c.execute('SELECT id FROM users WHERE id = ? FOR NO KEY UPDATE', (me,))      # the limit is checked and used under one lock
        open_now = c.execute("SELECT COUNT(*) AS n FROM contracts WHERE buyer_id = ? AND status IN ('offered','countered')", (me,)).fetchone()['n']
        if open_now >= contracts.MAX_OPEN_PER_BUYER:
            raise conflict(f'You already have {contracts.MAX_OPEN_PER_BUYER} unanswered contract offers. Withdraw one first.', 'too_many_contracts')
        cid = wanted
        if cid and c.execute('SELECT 1 FROM contracts WHERE id = ?', (cid,)).fetchone():
            raise conflict(f'{cid} already exists.', 'id_taken')
        while not cid:
            candidate = new_id('CON')
            cid = None if c.execute('SELECT 1 FROM contracts WHERE id = ?', (candidate,)).fetchone() else candidate
        values = {'id': cid, 'buyer_id': me, 'farmer_id': lot['user_id'], 'lot_ref': lot['id'], 'crop': lot['crop'], **terms,
                  'status': 'offered', 'turn': lot['user_id'], 'expires_at': contracts.expiry_for(terms['window_start'], now),
                  'created_at': now, 'updated_at': now}
        c.execute(f"INSERT INTO contracts({', '.join(values)}) VALUES ({','.join('?' * len(values))})", tuple(values.values()))
        row = _mine(c, cid, me)
        record(c, cid, me, 'offered', _snapshot(row))
        contracts.announce(row)
        tell(c, row, row['farmer_id'], 'offer')
    audit(ctx, 'contract_offer', 'contract', cid)
    return 201, _detail(ctx, cid)


def _snapshot(row):
    """The terms as they stood, for the history."""
    return {k: row[k] for k in contracts.TERM_COLUMNS}


@route('GET', '/api/contracts', roles=ROLES)
def list_contracts(ctx):
    return {'contracts': for_user(ctx.db, ctx.user['id'])}


@route('GET', '/api/contracts/<cid>', roles=ROLES)
def get_contract(ctx):
    contracts.sweep(ctx.db)
    return _detail(ctx, ctx.params['cid'])


def _answerable(c, ctx, b, *, my_turn=True, seen_terms=False):
    """The row for a negotiation step, after checking it is still open, whose turn it is and which terms were seen."""
    row = _mine(c, ctx.params['cid'], ctx.user['id'], lock=True)
    if row['status'] not in NEGOTIATING or row['expires_at'] <= now_ms():
        raise conflict('This offer is no longer open.', 'not_open')
    if (row['turn'] == ctx.user['id']) != my_turn:
        raise conflict('It is the other side\'s turn to answer.' if my_turn else 'These are the other side\'s terms: accept, counter or decline them.', 'not_your_turn')
    if seen_terms and b.get('version') != row['version']:
        raise conflict('The terms have changed since you opened this. Check them again.', 'terms_changed')
    return row


def _step(ctx, action):
    """accept / counter / decline / withdraw"""
    contracts.sweep(ctx.db)
    b = ctx.body()
    me = ctx.user['id']
    with ctx.db.transaction() as c:
        row = _answerable(c, ctx, b, my_turn=action != 'withdraw', seen_terms=action == 'accept')
        other = _other(row, me)
        if action in ('accept', 'counter'):
            refuse_suspended_party(c, other)
        if action == 'accept':
            row = contracts.update(c, row, status='accepted', turn=None)
            record(c, row['id'], me, 'accepted', _snapshot(row))
            tell(c, row, other, 'accepted')
        elif action == 'counter':
            terms = contracts.parse_terms(c, b, row['crop'], _today())
            terms['note'] = mask_phones(terms['note'])[0]
            row = contracts.update(c, row, **terms, status='countered', turn=other, expires_at=contracts.expiry_for(terms['window_start'], now_ms()))
            record(c, row['id'], me, 'countered', _snapshot(row))
            tell(c, row, other, 'counter')
        else:
            done = 'declined' if action == 'decline' else 'withdrawn'
            row = contracts.update(c, row, status=done, turn=None)
            record(c, row['id'], me, done)
            tell(c, row, other, done)
    audit(ctx, f'contract_{action}', 'contract', row['id'])
    if action == 'accept':
        contracts.sweep(ctx.db)
    return _detail(ctx, row['id'])


@route('POST', '/api/contracts/<cid>/accept', roles=ROLES)
def accept_contract(ctx):
    return _step(ctx, 'accept')


@route('POST', '/api/contracts/<cid>/counter', roles=ROLES)
def counter_contract(ctx):
    return _step(ctx, 'counter')


@route('POST', '/api/contracts/<cid>/decline', roles=ROLES)
def decline_contract(ctx):
    return _step(ctx, 'decline')


@route('POST', '/api/contracts/<cid>/withdraw', roles=ROLES)
def withdraw_contract(ctx):
    return _step(ctx, 'withdraw')


@route('POST', '/api/contracts/<cid>/cancel', roles=ROLES)
def cancel_contract(ctx):
    """Free until FREE_CANCEL_DAYS before delivery starts. After that it counts as your default, and you must say so."""
    contracts.sweep(ctx.db)
    b = ctx.body()
    me = ctx.user['id']
    reason = _clean(b.get('reason'), 'Reason', max_len=300, required=False)
    with ctx.db.transaction() as c:
        row = _mine(c, ctx.params['cid'], me, lock=True)
        if row['status'] not in BINDING:
            raise conflict('There is no accepted contract to cancel.', 'not_binding')
        late = _today() > contracts.free_cancel_until(row)
        if late and b.get('acceptDefault') is not True:
            raise conflict('Free cancellation has ended. Cancelling now is recorded on your profile as a default; send acceptDefault: true to go ahead.', 'late_cancel')
        contracts.drop_order(c, row)
        if late:
            contracts.default(c, row, me, me, reason or 'cancelled late')
        else:
            row = contracts.update(c, row, status='cancelled', cancelled_by=me)
            record(c, row['id'], me, 'cancelled', {'reason': reason})
            tell(c, row, _other(row, me), 'cancelled')
    audit(ctx, 'contract_cancel', 'contract', ctx.params['cid'])
    return _detail(ctx, ctx.params['cid'])


@route('POST', '/api/contracts/<cid>/claim-default', roles=ROLES)
def claim_default(ctx):
    contracts.sweep(ctx.db)
    me = ctx.user['id']
    reason = _clean(ctx.body().get('reason'), 'Reason', min_len=10, max_len=300)
    with ctx.db.transaction() as c:
        row = _mine(c, ctx.params['cid'], me, lock=True)
        order = c.execute('SELECT stage FROM orders WHERE id = ? AND deleted_at IS NULL', (row['order_id'],)).fetchone() if row['order_id'] else None
        if row['status'] != 'active' or row['claim_at'] or not _claimable(row, me, _today(), order['stage'] if order else None):
            raise conflict('A default cannot be claimed on this contract now.', 'cannot_claim')
        row = contracts.update(c, row, claim_by=me, claim_reason=reason, claim_at=now_ms(), claim_grievance=None)
        record(c, row['id'], me, 'claimed', {'reason': reason})
        tell(c, row, _other(row, me), 'claim', days=DISPUTE_DAYS)
    audit(ctx, 'contract_claim', 'contract', ctx.params['cid'])
    return _detail(ctx, ctx.params['cid'])


@route('POST', '/api/contracts/<cid>/dispute', roles=ROLES)
def dispute_claim(ctx):
    """Answering a claim stops it becoming a default by itself and opens a grievance for a person to decide."""
    contracts.sweep(ctx.db)
    me = ctx.user['id']
    reason = _clean(ctx.body().get('reason'), 'Reason', min_len=10, max_len=300)
    now = now_ms()
    with ctx.db.transaction() as c:
        row = _mine(c, ctx.params['cid'], me, lock=True)
        if row['status'] != 'active' or not row['claim_at'] or row['claim_by'] == me or row['claim_grievance']:
            raise conflict('There is no claim against you to dispute.', 'nothing_to_dispute')
        gid = None
        while not gid:
            candidate = new_id('GR')
            gid = None if c.execute('SELECT 1 FROM grievances WHERE id = ?', (candidate,)).fetchone() else candidate
        c.execute('INSERT INTO grievances(id, user_id, type, description, ref, created_at) VALUES (?,?,?,?,?,?)',
                  (gid, me, 'Contract dispute', f"{row['id']}: {reason}", row['order_id'] or '', now))
        c.execute("INSERT INTO grievance_events(grievance_id, status, at, by_user) VALUES (?, 'Submitted', ?, ?)", (gid, now, me))
        row = contracts.update(c, row, claim_grievance=gid)
        record(c, row['id'], me, 'disputed', {'reason': reason})
        tell(c, row, _other(row, me), 'disputed')
    audit(ctx, 'contract_dispute', 'contract', ctx.params['cid'])
    return _detail(ctx, ctx.params['cid'])
