"""Routing, request context, auth helpers and row serialisers shared by every route module."""
import hmac
import re
from dataclasses import dataclass, field

from . import outbox
from .payments import advance_dict
from .db import loads
from .events import queue_event
from .util import ApiError, bad, display_date, iso, now_ms


@dataclass
class Ctx:
    app: object
    method: str
    path: str
    query: dict
    headers: dict
    ip: str
    raw_body: bytes = b''
    params: dict = field(default_factory=dict)
    user: object = None          # the row of the signed-in user (db.Row)
    session_id: str = ''
    _json: object = None
    admin_note: dict = field(default_factory=dict)      # what an admin route wants written in the audit entry
    cookies: list = field(default_factory=list)         # Set-Cookie lines the route wants sent with its answer
    secure: bool = False                                # the request came over HTTPS
    via_cookie: bool = False                            # the session came from the cookie, not an Authorization header

    def file_url(self, file_id):
        """The short-lived address of a stored picture (None when there is none, or the server has no object storage)."""
        files = getattr(self.app, 'files', None)
        return files.url(file_id) if files and file_id else None

    @property
    def db(self):
        return self.app.db

    @property
    def cfg(self):
        return self.app.cfg

    def body(self) -> dict:
        if self._json is None:
            if not self.raw_body:
                raise bad('A JSON body is required.')
            import json
            try:
                self._json = json.loads(self.raw_body)
            except (ValueError, RecursionError):   # deep nesting raises RecursionError, not ValueError
                raise bad('Request body is not valid JSON.', 'invalid_json')
        if not isinstance(self._json, dict):
            raise bad('Request body must be a JSON object.')
        return self._json

    def q(self, name, default=None):
        vals = self.query.get(name)
        return vals[0] if vals else default

    def q_int(self, name, default, lo, hi):
        try:
            return max(lo, min(hi, int(self.q(name, default))))
        except (TypeError, ValueError):
            return default


class Router:
    def __init__(self):
        self.routes = []
        self.patterns = []       # the pattern text of each route, in the same order (web.py turns them into FastAPI routes)

    def add(self, method, pattern, fn, auth, roles):
        regex = re.compile('^' + re.sub(r'<(\w+)>', r'(?P<\1>[^/]+)', pattern) + '$')
        self.routes.append((method, regex, fn, auth, roles))
        self.patterns.append(pattern)

    def match(self, method, path):
        """Returns (route, params), or (None, allowed_methods) when only the method is wrong."""
        allowed = []
        for m, regex, fn, auth, roles in self.routes:
            hit = regex.match(path)
            if not hit:
                continue
            if m == method:
                return (fn, auth, roles), hit.groupdict()
            allowed.append(m)
        return None, allowed


ROUTER = Router()


def route(method, pattern, auth='user', roles=None):
    """auth: 'none' | 'user' (valid session) | 'admin' (a signed-in admin past the second step, or
    X-Admin-Key) | 'admin_session' (a signed-in admin, second step or not). roles restricts
    'user' routes."""
    def deco(fn):
        ROUTER.add(method, pattern, fn, auth, roles)
        return fn
    return deco


def admin_ok(ctx: Ctx) -> bool:
    key = ctx.cfg.admin_key
    given = ctx.headers.get('x-admin-key', '')
    return bool(key) and hmac.compare_digest(key.encode(), given.encode())


def sensitive(fn):
    """Marks an admin read that shows private data, so it is written to the admin audit log like an action."""
    fn.sensitive = True
    return fn


# SQL for "this user is not suspended"; .format() it with the column holding the user id.
NOT_SUSPENDED = 'NOT EXISTS (SELECT 1 FROM suspensions x WHERE x.user_id = {} AND x.lifted_at IS NULL)'


def suspension(conn, user_id):
    """The suspension in force on this account, or None."""
    return conn.execute('SELECT * FROM suspensions WHERE user_id = ? AND lifted_at IS NULL ORDER BY id DESC LIMIT 1', (user_id,)).fetchone()


def refuse_suspended_party(conn, user_id):
    if user_id and suspension(conn, user_id):
        raise ApiError(409, 'counterparty_suspended', 'That account is suspended, so you cannot do business with it.')


def is_admin(conn, user_id) -> bool:
    return bool(conn.execute('SELECT 1 FROM admins a JOIN users u ON u.id = a.user_id WHERE a.user_id = ? AND u.is_demo = 0', (user_id,)).fetchone())


def account(db, row) -> dict:
    """The signed-in person's own profile (user_public plus what only they need to know)."""
    return {**user_public(row), 'isAdmin': is_admin(db.conn(), row['id']),      # always sent: a removed role must not linger
            'email': row['email'] if row['email_verified_at'] is not None else None,    # never shown to other people
            'policyVersion': row['policy_version']}          # the privacy notice and terms they accepted, or null


def audit(ctx: Ctx, action, entity=None, entity_id=None, user_id=None):
    uid = user_id if user_id is not None else (ctx.user['id'] if ctx.user else None)
    ctx.db.write('INSERT INTO audit_log(at, user_id, action, entity, entity_id, ip) VALUES (?,?,?,?,?,?)',
                          (now_ms(), uid, action, entity, entity_id, ctx.ip))


def notify(conn, user_id, kind, title, body='', link='', tag=None):
    """An in-app notification, shown live over SSE, plus a web push (through the outbox) to each browser the person subscribed."""
    if user_id:
        conn.execute('INSERT INTO notifications(user_id, kind, title, body, link, created_at) VALUES (?,?,?,?,?,?)',
                     (user_id, kind, title, body, link, now_ms()))
        push = {'title': title[:120], 'body': body[:300], 'url': './' + link if link.startswith('#') else './', 'tag': tag or kind}
        outbox.enqueue_push(conn, user_id, push)
        # Delivered live over SSE once the request's transaction has committed (see events.py).
        queue_event('notification', {'kind': kind, 'title': title, 'body': body, 'link': link}, user_id=user_id)


PROVISIONAL_BELOW = 3     # fewer ratings than this are shown, but flagged as too few to judge


def reputations(db, user_ids) -> dict:
    """{user id: {count, average, paidOnTimePct, provisional}} for everyone who has been rated or has a finished
    forward contract (then also contractsCompleted / contractsDefaulted)."""
    from .contracts import outcomes      # contracts imports this module
    ids = sorted({i for i in user_ids if isinstance(i, int)})
    if not ids:
        return {}
    rows = db.all(
        'SELECT ratee_id, COUNT(*) AS n, AVG(stars) AS a, COUNT(*) FILTER (WHERE paid_on_time = 1) AS ok, COUNT(paid_on_time) AS asked FROM ratings'
        f" WHERE ratee_id IN ({','.join('?' * len(ids))}) GROUP BY ratee_id", ids)
    out = {r['ratee_id']: {'count': r['n'], 'average': round(r['a'], 1), 'provisional': r['n'] < PROVISIONAL_BELOW,
                           'paidOnTimePct': round(100 * r['ok'] / r['asked']) if r['asked'] else None} for r in rows}
    for uid, (done, failed) in outcomes(db, ids).items():      # forward contracts, rated or not
        if not (done or failed):
            continue
        entry = out.setdefault(uid, no_ratings())
        entry.update({k: v for k, v in (('contractsCompleted', done), ('contractsDefaulted', failed)) if v})
    for row in db.all(f"SELECT user_id FROM kyc_applications WHERE kind = 'buyer' AND status = 'approved' AND user_id IN ({','.join('?' * len(ids))})", ids):
        out.setdefault(row['user_id'], no_ratings())['kycApproved'] = True
    return out


def no_ratings():
    return {'count': 0, 'average': None, 'provisional': True, 'paidOnTimePct': None}


def refuse_for_demo(ctx: Ctx, action: str):
    """The demo accounts are shared by every visitor, so nobody may lock the others out of them."""
    if ctx.user['is_demo']:
        raise ApiError(403, 'demo_locked', f'This is a shared demo account, so you cannot {action}. Create your own account to try it.')


def require_role(ctx: Ctx, *roles):
    if ctx.user['role'] not in roles:
        raise ApiError(403, 'forbidden', f"This action is only available to: {', '.join(roles)}.")


# ---- serialisers: shaped like the objects the front end already uses ----

def user_public(row) -> dict:
    out = {
        'id': row['id'], 'role': row['role'], 'name': row['name'], 'fullName': row['full_name'],
        'phone': row['phone_display'], 'location': row['location'], 'language': row['language'],
        'phoneVerified': row['phone_verified_at'] is not None, 'onboarded': row['onboarded_at'] is not None or bool(row['is_demo']),
    }
    if row['is_demo']:
        out['isDemo'] = True
    if row['company']:
        out['company'] = row['company']
    if row['fpo']:
        out['fpo'] = row['fpo']
    out.update(loads(row['profile_json'], {}))
    return out


def lot_dict(row, owner=None, file_url=None) -> dict:
    out = {
        'id': row['id'], 'crop': row['crop'], 'quantity': row['quantity'], 'unit': row['unit'], 'grade': row['grade'],
        'harvestDate': row['harvest_date'], 'location': row['location'], 'status': row['status'],
    }
    if row['asking_price']:
        out['askingPrice'] = row['asking_price']
    photo = (file_url(row['photo_file_id']) if file_url else None) or row['photo']        # a stored picture's address, else an old data URL
    if photo:
        out['userPhoto'] = photo
    if owner is not None:
        out['farmer'] = owner['full_name']
        out['fpo'] = owner['fpo']
    return out


def offer_dict(row) -> dict:
    return {
        'id': row['id'], 'lotId': row['listing_id'] or row['lot_id'] or row['static_lot_ref'], 'farmerLotId': row['lot_id'],
        'crop': row['crop'], 'farmer': row['farmer_name'], 'quantity': row['quantity'], 'unit': row['unit'],
        'price': row['price'], 'amount': row['amount'], 'status': row['status'], 'date': display_date(row['created_at']),
        'buyer': row['buyer_name'], 'buyerId': row['buyer_ref'],
    }


def order_dict(row) -> dict:
    return {
        'id': row['id'], 'lotId': row['lot_id'], 'crop': row['crop'], 'quantity': row['quantity'], 'unit': row['unit'],
        'buyer': row['buyer_name'], 'rate': row['rate'], 'amount': row['amount'], 'stage': row['stage'],
        'date': display_date(row['created_at']), 'offerId': row['offer_id'], 'advance': advance_dict(row),
    }


def grievance_dict(db, row) -> dict:
    events = db.all('SELECT status, at, note FROM grievance_events WHERE grievance_id = ? ORDER BY id', (row['id'],))
    return {
        'id': row['id'], 'type': row['type'], 'description': row['description'], 'ref': row['ref'], 'status': row['status'],
        'createdAt': iso(row['created_at']),
        'history': [{'status': e['status'], 'at': iso(e['at']), **({'note': e['note']} if e['note'] else {})} for e in events],
    }
