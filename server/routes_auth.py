"""Health, catalogue, accounts, sessions and the per-user sync snapshot."""
import json
import secrets
from datetime import date

from . import forecasts, mail, messages, otp, privacy, sessions
from .admin import suspended_error
from .core import (NOT_SUSPENDED, account, audit, grievance_dict, lot_dict, offer_dict, order_dict, refuse_for_demo, reputations, require_role,
                   route, suspension, user_public)
from .db import loads
from .routes_chat import unread_total
from .schema import LAST_ORDER_STAGE
from .security import hash_password, verify_password
from .seed import catalogue_for
from .util import ApiError, bad, conflict, iso, now_ms, phone_key, text, valid_mobile

ROLES = ('farmer', 'buyer', 'fpo_operator')
LANGUAGES = tuple(messages.LANGUAGE_CODES)


def _issue_token(ctx, user_id):
    jti = secrets.token_urlsafe(12)
    now = now_ms()
    exp = now + ctx.cfg.token_ttl_s * 1000
    ctx.db.write('INSERT INTO sessions(id, user_id, created_at, expires_at, ip, user_agent) VALUES (?,?,?,?,?,?)',
                          (jti, user_id, now, exp, ctx.ip, ctx.headers.get('user-agent', '')[:200]))
    token = ctx.app.signer.sign({'sub': user_id, 'jti': jti, 'exp': exp // 1000})
    sessions.set_cookies(ctx, token, exp, jti)          # a browser on this origin uses the cookie; scripts use the token
    return token, exp


def session_payload(ctx, user, token, exp, b, *, own=True):
    """The answer to a sign-in. A browser that asks for `session: "cookie"` is not given the token at all: it stays out of the page's reach."""
    out = {'expiresAt': iso(exp), 'user': account(ctx.db, user) if own else {**user_public(user), 'policyVersion': user['policy_version']}}
    return out if b.get('session') == 'cookie' else {'token': token, **out}


def _user_by_id(ctx, uid):
    return ctx.db.one('SELECT * FROM users WHERE id = ?', (uid,))


@route('GET', '/api/health', auth='none')
def health(ctx):
    features = {'storage': ctx.app.files is not None, 'payments': ctx.cfg.payments_enabled, 'ai': bool(ctx.cfg.ai_key), 'livePrices': bool(ctx.cfg.mandi_api_key), 'forecast': forecasts.is_live(ctx.db.conn(), ctx.cfg),
                'realtime': True, 'demoAccounts': ctx.cfg.demo_mode, 'otp': otp.available(ctx.cfg), 'otpRequired': bool(ctx.cfg.require_otp),
                'emailCodes': mail.configured(ctx.cfg),
                'cookieSessions': True}
    return {'status': 'ok', 'time': iso(now_ms()), 'demoMode': ctx.cfg.demo_mode, 'liveMandi': features['livePrices'],
            'ai': features['ai'], 'forecast': features['forecast'], 'realtime': True, 'online': sum(ctx.app.hub.online().values()),
            'features': features, 'forecastDataThrough': forecasts.data_through(ctx.db.conn()),
            'policy': {'version': ctx.cfg.policy_version, 'required': bool(ctx.cfg.require_consent)}}


@route('POST', '/api/stream/ticket')
def stream_ticket(ctx):
    """EventSource can't send an Authorization header, so it authenticates with a short-lived single-purpose ticket
    (rather than putting the long-lived session token in a URL that proxies and logs record)."""
    exp = int(now_ms() / 1000) + 60
    return {'ticket': ctx.app.signer.sign({'sub': ctx.user['id'], 'typ': 'stream', 'sid': ctx.session_id, 'exp': exp}), 'expiresIn': 60}


@route('GET', '/api/catalog', auth='none')
def catalog(ctx):
    cat = catalogue_for(ctx.cfg)
    return {k: cat[k] for k in ('commodities', 'transportProviders', 'storageFacilities', 'buyers', 'orderStages')}


@route('POST', '/api/auth/register', auth='none')
def register(ctx):
    wait = ctx.app.limiter.blocked_for(f'register|{ctx.ip}', ctx.cfg.register_limit, 3600)
    if wait:
        raise ApiError(429, 'rate_limited', 'Too many sign-ups from this address. Try again later.', headers={'Retry-After': str(wait)})
    b = ctx.body()
    role = b.get('role')
    if role not in ROLES:
        raise bad('role must be one of: ' + ', '.join(ROLES))
    full_name = text(b.get('fullName'), 'Full name', min_len=2, max_len=60)
    if not valid_mobile(b.get('phone')):
        raise bad('Enter a valid 10-digit Indian mobile number (starting 6-9).', 'invalid_phone')
    password = b.get('password')
    if not isinstance(password, str) or not 6 <= len(password) <= 128:
        raise bad('Password must be 6-128 characters.', 'invalid_password')
    language = b.get('language') if b.get('language') in LANGUAGES else 'English'
    accepted = b.get('acceptPolicy') == ctx.cfg.policy_version
    if ctx.cfg.require_consent and not accepted:
        raise bad('Accept the privacy notice and terms to create an account.', 'policy_not_accepted')
    verified = False
    if ctx.cfg.require_otp or b.get('proof'):
        if ctx.cfg.require_otp:
            otp.require_available(ctx.cfg)
        otp.check_proof(ctx.app, b.get('proof'), phone_key(b['phone']), 'signup')
        verified = True
    location = text(b.get('location'), 'Location', max_len=80, required=False)
    company = text(b.get('company'), 'Company', max_len=80, required=False) or None
    fpo = text(b.get('fpo'), 'FPO', max_len=80, required=False) or None
    profile = {}
    if isinstance(b.get('weather'), (int, float)) and not isinstance(b.get('weather'), bool):
        profile['weather'] = b['weather']
    key = phone_key(b['phone'])
    ctx.app.limiter.hit(f'register|{ctx.ip}', 3600)
    pw_hash = hash_password(password)
    now = now_ms()
    with ctx.db.transaction() as c:
        if c.execute('SELECT 1 FROM users WHERE phone = ?', (key,)).fetchone():
            raise conflict('An account with this phone number already exists.', 'phone_taken')
        cur = c.execute(
            'INSERT INTO users(phone, phone_display, role, full_name, name, password_hash, location, company, fpo, language, profile_json, created_at, last_login_at, phone_verified_at, policy_version, policy_accepted_at)'
            ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id',
            (key, str(b['phone']).strip()[:20], role, full_name, full_name.split(' ')[0], pw_hash, location, company, fpo, language,
             json.dumps({**profile, 'memberSince': date.today().strftime('%b %Y')}), now, now, now if verified else None,
             ctx.cfg.policy_version if accepted else None, now if accepted else None))
        uid = cur.fetchone()['id']
    ctx.user = _user_by_id(ctx, uid)
    audit(ctx, 'register', 'user', str(uid), uid)
    token, exp = _issue_token(ctx, uid)
    return 201, session_payload(ctx, ctx.user, token, exp, b, own=False)


@route('POST', '/api/auth/login', auth='none')
def login(ctx):
    b = ctx.body()
    phone, password = b.get('phone'), b.get('password')
    if not isinstance(phone, str) or not isinstance(password, str) or not phone or not password:
        raise bad('Phone and password are required.')
    key = phone_key(phone)
    bucket = f'login|{ctx.ip}|{key}'
    wait = ctx.app.limiter.blocked_for(bucket, ctx.cfg.login_attempts, ctx.cfg.login_window_s)
    if wait:
        raise ApiError(429, 'rate_limited', 'Too many failed attempts. Please wait before trying again.', headers={'Retry-After': str(wait)})
    row = ctx.db.one('SELECT * FROM users WHERE phone = ? AND deleted_at IS NULL', (key,))
    # Verify against a dummy hash when the user is unknown so response time doesn't reveal which numbers exist.
    ok = verify_password(password, row['password_hash'] if row else ctx.app.dummy_hash)
    if not row or not ok:
        ctx.app.limiter.hit(bucket, ctx.cfg.login_window_s)
        raise ApiError(401, 'invalid_credentials', 'Incorrect phone number or password.')
    if b.get('role') in ROLES and b['role'] != row['role']:
        raise ApiError(403, 'role_mismatch', f"This number is registered as a {row['role']}.", {'role': row['role']})
    ctx.app.limiter.clear(bucket)
    banned = suspension(ctx.db.conn(), row['id'])      # only after the password matched
    if banned:
        raise suspended_error(banned)
    ctx.db.write('UPDATE users SET last_login_at = ? WHERE id = ?', (now_ms(), row['id']))
    ctx.user = row
    audit(ctx, 'login', 'user', str(row['id']))
    token, exp = _issue_token(ctx, row['id'])
    return session_payload(ctx, row, token, exp, b)


@route('POST', '/api/auth/logout')
def logout(ctx):
    ctx.db.write('UPDATE sessions SET revoked = 1 WHERE id = ?', (ctx.session_id,))
    sessions.clear_cookies(ctx)
    return {'ok': True}


@route('POST', '/api/auth/logout-all')
def logout_all(ctx):
    refuse_for_demo(ctx, 'sign everyone out of it')
    ctx.db.write('UPDATE sessions SET revoked = 1 WHERE user_id = ?', (ctx.user['id'],))
    sessions.clear_cookies(ctx)
    return {'ok': True}


@route('GET', '/api/auth/me')
def me(ctx):
    return {'user': account(ctx.db, ctx.user)}


@route('PATCH', '/api/me')
def update_profile(ctx):
    _update_profile(ctx, ctx.body())
    return {'user': account(ctx.db, _user_by_id(ctx, ctx.user['id']))}


@route('POST', '/api/me/onboarding')
def onboarding(ctx):
    """The first-run screens: where you farm or trade, and the name of your business or FPO. Saves them and marks the account as set up."""
    b = ctx.body()
    if ctx.user['is_demo']:
        refuse_for_demo(ctx, 'set it up')
    role = ctx.user['role']
    if not isinstance(b.get('location'), str) or len(b['location'].strip()) < 2:
        raise bad('Tell us where you are (village, district, state).', 'location_required')
    if role == 'buyer' and not (isinstance(b.get('company'), str) and b['company'].strip()):
        raise bad('Enter your company or firm name.', 'company_required')
    if role == 'fpo_operator' and not (isinstance(b.get('fpo'), str) and b['fpo'].strip()):
        raise bad('Enter the name of your FPO.', 'fpo_required')
    allowed = {k: b[k] for k in ('location', 'company', 'fpo', 'designation', 'language') if k in b}
    _update_profile(ctx, allowed)
    ctx.db.write('UPDATE users SET onboarded_at = COALESCE(onboarded_at, ?) WHERE id = ?', (now_ms(), ctx.user['id']))
    audit(ctx, 'onboarded', 'user', str(ctx.user['id']))
    return {'user': account(ctx.db, _user_by_id(ctx, ctx.user['id']))}


def _update_profile(ctx, b):
    if ctx.user['is_demo']:
        if any(k in b for k in ('fullName', 'company', 'fpo', 'designation')):
            refuse_for_demo(ctx, 'rename it')
        b = {k: v for k, v in b.items() if k == 'language'}      # a visitor's location is never stored on a shared account
    sets, args = [], []
    if 'fullName' in b:
        full = text(b['fullName'], 'Full name', min_len=2, max_len=60)
        sets += ['full_name = ?', 'name = ?']
        args += [full, full.split(' ')[0]]
    if 'location' in b:
        sets.append('location = ?'); args.append(text(b['location'], 'Location', max_len=80, required=False))
    if 'company' in b and ctx.user['role'] == 'buyer':
        sets.append('company = ?'); args.append(text(b['company'], 'Company', max_len=80, required=False) or None)
    if 'fpo' in b and ctx.user['role'] != 'buyer':
        sets.append('fpo = ?'); args.append(text(b['fpo'], 'FPO', max_len=80, required=False) or None)
    if 'language' in b:
        if b['language'] not in LANGUAGES:
            raise bad('Unsupported language.')
        sets.append('language = ?'); args.append(b['language'])
    profile = loads(ctx.user['profile_json'], {})
    if 'weather' in b and isinstance(b['weather'], (int, float)) and not isinstance(b['weather'], bool):
        profile['weather'] = b['weather']
        sets.append('profile_json = ?'); args.append(json.dumps(profile))
    if 'designation' in b and ctx.user['role'] == 'fpo_operator':
        profile['designation'] = text(b['designation'], 'Designation', max_len=60, required=False)
        if 'profile_json = ?' in sets:
            args[sets.index('profile_json = ?')] = json.dumps(profile)
        else:
            sets.append('profile_json = ?'); args.append(json.dumps(profile))
    if sets:
        with ctx.db.transaction() as c:
            c.execute(f'UPDATE users SET {", ".join(sets)} WHERE id = ?', (*args, ctx.user['id']))
            _recheck_if_renamed(c, ctx.user)


def _recheck_if_renamed(conn, before):
    """An approval is for the name it was given to: renaming sends it back to the queue."""
    after = conn.execute('SELECT * FROM users WHERE id = ?', (before['id'],)).fetchone()
    watched = ('full_name', 'company') if before['role'] == 'buyer' else ('fpo',) if before['role'] == 'fpo_operator' else ()
    if all(after[k] == before[k] for k in watched):
        return
    conn.execute("UPDATE kyc_applications SET status = 'pending', note = '', version = version + 1, submitted_at = ?, reviewed_at = NULL,"
                 ' reviewed_by = NULL, fpo = CASE WHEN kind = \'fpo\' THEN ? ELSE fpo END WHERE user_id = ?',
                 (now_ms(), after['fpo'], before['id']))
    conn.execute('DELETE FROM fpo_verifications WHERE user_id = ?', (before['id'],))


@route('POST', '/api/me/password')
def change_password(ctx):
    refuse_for_demo(ctx, 'change its password')
    b = ctx.body()
    current, new = b.get('currentPassword'), b.get('newPassword')
    if not isinstance(current, str) or not verify_password(current, ctx.user['password_hash']):
        raise ApiError(403, 'invalid_credentials', 'Current password is incorrect.')
    if not isinstance(new, str) or not 6 <= len(new) <= 128:
        raise bad('New password must be 6-128 characters.', 'invalid_password')
    new_hash = hash_password(new)          # slow on purpose, so done before taking the write lock
    with ctx.db.transaction() as c:
        c.execute('UPDATE users SET password_hash = ? WHERE id = ?', (new_hash, ctx.user['id']))
        c.execute('UPDATE sessions SET revoked = 1 WHERE user_id = ? AND id != ?', (ctx.user['id'], ctx.session_id))
    audit(ctx, 'password_change', 'user', str(ctx.user['id']))
    return {'ok': True}


@route('DELETE', '/api/me')
def delete_account(ctx):
    refuse_for_demo(ctx, 'delete it')
    b = ctx.body()
    if not isinstance(b.get('password'), str) or not verify_password(b['password'], ctx.user['password_hash']):
        raise ApiError(403, 'invalid_credentials', 'Password is incorrect.')
    if ctx.db.one("SELECT 1 FROM contracts WHERE (farmer_id = ? OR buyer_id = ?) AND status IN ('accepted','active')", (ctx.user['id'], ctx.user['id'])):
        raise conflict('Finish or cancel your forward contracts before deleting your account.', 'open_contracts')
    if ctx.db.one('SELECT 1 FROM orders WHERE (farmer_id = ? OR buyer_id = ?) AND deleted_at IS NULL AND stage < ?', (ctx.user['id'], ctx.user['id'], LAST_ORDER_STAGE)):
        raise conflict('Finish your open orders before deleting your account: the other side is waiting on them.', 'open_orders')
    audit(ctx, 'account_delete', 'user', str(ctx.user['id']))
    with ctx.db.transaction() as c:
        keys = remove_account(c, ctx.user['id'], now_ms())
    if keys and ctx.app.files:          # pictures and identity documents leave the bucket now, not at the next cleanup
        ctx.app.files.remove_objects(keys)
    return {'ok': True}


def remove_account(conn, uid, now) -> list:
    """Deletes what is only about the person and anonymises the account row; what the other party also owns stays (the lists are in
    server/privacy.py, which a test checks against the schema). Returns the storage keys of files to delete from the bucket after the commit."""
    conn.execute('SELECT id FROM users WHERE id = ? FOR NO KEY UPDATE', (uid,))
    conn.execute("UPDATE offers SET status = 'Withdrawn', updated_at = ? WHERE buyer_id = ? AND status = 'Pending'", (now, uid))
    conn.execute("UPDATE offers SET status = 'Declined', updated_at = ? WHERE status = 'Pending'"
                 ' AND lot_id IN (SELECT id FROM lots WHERE user_id = ?)', (now, uid))
    conn.execute('UPDATE lots SET deleted_at = ?, updated_at = ? WHERE user_id = ? AND deleted_at IS NULL', (now, now, uid))
    keys = privacy.erase_media(conn, uid)                      # lot and chat pictures first: they point at files that are about to go
    for table, column in privacy.ERASED:
        conn.execute(f'DELETE FROM {table} WHERE {column} = ?', (uid,))      # names from the constant list, never a request
    conn.execute('DELETE FROM otp_codes WHERE phone = (SELECT phone FROM users WHERE id = ?)', (uid,))      # codes are kept by number
    conn.execute('UPDATE audit_log SET ip = NULL WHERE user_id = ?', (uid,))
    conn.execute("UPDATE users SET deleted_at = ?, phone = ?, phone_display = '', full_name = 'Deleted user', name = 'Deleted user',"
                 " password_hash = '', location = '', company = NULL, fpo = NULL, profile_json = '{}', policy_version = NULL, policy_accepted_at = NULL,"
                 " email = NULL, email_verified_at = NULL WHERE id = ?",
                 (now, f'deleted:{uid}', uid))
    return keys


def _marketplace_rows(ctx):
    skip = {l['farmerLotId'] for l in catalogue_for(ctx.cfg)['availableLots'] if l.get('farmerLotId')}
    rows = ctx.db.all(
        "SELECT l.*, u.full_name AS owner_name, u.fpo AS owner_fpo, u.phone_verified_at AS owner_phone_verified_at FROM lots l JOIN users u ON u.id = l.user_id"
        " WHERE l.deleted_at IS NULL AND l.status NOT IN ('Sold','Payment Received','Offer Accepted') AND l.user_id != ?"
        f" AND {NOT_SUSPENDED.format('l.user_id')} ORDER BY l.created_at DESC LIMIT 200",
        (ctx.user['id'],))
    return [r for r in rows if r['id'] not in skip]


def market_lot(row, reps=None, file_url=None) -> dict:
    return {
        'id': row['id'], 'farmerLotId': row['id'], 'farmer': row['owner_name'], 'fpo': row['owner_fpo'], 'crop': row['crop'],
        'quantity': row['quantity'], 'unit': row['unit'], 'grade': row['grade'], 'location': row['location'],
        'distance': '—', 'askingPrice': row['asking_price'] or 0, 'harvestDate': row['harvest_date'], 'verified': row['owner_phone_verified_at'] is not None,      # the only thing about a farmer that is ever checked
        'userPhoto': (file_url(row['photo_file_id']) if file_url else None) or row['photo'], 'farmerReputation': (reps or {}).get(row['user_id']),
    }


@route('GET', '/api/sync')
def sync(ctx):
    """Everything the client mirrors in its local store for the signed-in user."""
    from .routes_contracts import for_user as contracts_for      # routes_contracts imports this module
    uid, role, db = ctx.user['id'], ctx.user['role'], ctx.db
    contracts_now = contracts_for(db, uid) if role in ('farmer', 'buyer') else []      # first: it may create orders
    lots = db.all('SELECT * FROM lots WHERE user_id = ? AND deleted_at IS NULL ORDER BY created_at DESC', (uid,)) if role == 'farmer' else []
    if role == 'buyer':
        offers = db.all('SELECT * FROM offers WHERE buyer_id = ? ORDER BY created_at DESC', (uid,))
        orders = db.all('SELECT * FROM orders WHERE buyer_id = ? AND deleted_at IS NULL ORDER BY created_at DESC', (uid,))
    elif role == 'farmer':
        offers = db.all('SELECT * FROM offers WHERE farmer_id = ? ORDER BY created_at DESC', (uid,))
        orders = db.all('SELECT * FROM orders WHERE farmer_id = ? AND deleted_at IS NULL ORDER BY created_at DESC', (uid,))
    else:
        offers, orders = [], []
    grievances = db.all('SELECT * FROM grievances WHERE user_id = ? ORDER BY created_at DESC', (uid,))
    pools = {p['id']: p for p in db.all('SELECT id, base_pooled_qty FROM pools')}
    pool_totals = {r['pool_id']: r['t'] for r in db.all('SELECT pool_id, SUM(qty) AS t FROM pool_contributions GROUP BY pool_id')}
    mine_pool = {r['pool_id']: r['qty'] for r in db.all('SELECT pool_id, qty FROM pool_contributions WHERE user_id = ?', (uid,))}
    trip_rows = db.all('SELECT id, base_booked_qtl FROM shared_trips')
    trip_totals = {r['trip_id']: r['t'] for r in db.all('SELECT trip_id, SUM(qty) AS t FROM trip_bookings GROUP BY trip_id')}
    mine_trip = {r['trip_id']: r for r in db.all('SELECT * FROM trip_bookings WHERE user_id = ?', (uid,))}
    unread = db.one('SELECT COUNT(*) AS n FROM notifications WHERE user_id = ? AND read_at IS NULL', (uid,))['n']
    accepted = [l for l in lots if l['accepted_option']]
    market = _marketplace_rows(ctx) if role != 'farmer' else []
    reps = reputations(db, [o['buyer_id'] for o in offers] + [r['user_id'] for r in market] + [uid])
    rated = [r['order_id'] for r in db.all('SELECT order_id FROM ratings WHERE rater_id = ?', (uid,))]
    return {
        'user': account(db, ctx.user),
        'lots': [lot_dict(l, file_url=ctx.file_url) for l in lots],
        'lotStatus': {l['id']: l['status'] for l in lots},
        'acceptedOption': {l['id']: l['accepted_option'] for l in accepted},
        'offerAcceptedAt': {l['id']: l['accepted_at'] for l in accepted if l['accepted_at']},
        'offers': [{**offer_dict(o), 'buyerReputation': reps.get(o['buyer_id'])} for o in offers],
        'orders': [order_dict(o) for o in orders],
        'grievances': [grievance_dict(db, g) for g in grievances],
        'poolContributions': mine_pool,
        'poolOthers': {pid: p['base_pooled_qty'] + pool_totals.get(pid, 0) - mine_pool.get(pid, 0) for pid, p in pools.items()},
        'sharedTripBookings': {tid: {'qty': r['qty'], 'perQtl': r['per_qtl'], 'myCost': r['my_cost'], 'at': r['created_at']} for tid, r in mine_trip.items()},
        'tripOthers': {t['id']: t['base_booked_qtl'] + trip_totals.get(t['id'], 0) - (mine_trip[t['id']]['qty'] if t['id'] in mine_trip else 0) for t in trip_rows},
        'bookings': [{'type': b['type'], 'name': b['name'], 'date': b['created_at']} for b in db.all('SELECT * FROM bookings WHERE user_id = ? ORDER BY id', (uid,))],
        'marketLots': [market_lot(r, reps, ctx.file_url) for r in market],
        'ratedOrders': rated,
        'reputation': reps.get(uid),
        'contracts': contracts_now,
        'unreadNotifications': unread,
        'unreadChats': unread_total(db, uid),
        'serverTime': now_ms(),
    }
