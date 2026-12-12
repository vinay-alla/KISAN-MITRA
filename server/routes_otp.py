"""Phone one-time codes: sign up, sign in, reset a password, and verify the number on an account (see otp.py)."""
from . import otp
from .admin import suspended_error
from .core import audit, route, suspension
from .routes_auth import LANGUAGES, ROLES, _issue_token, session_payload  # noqa: F401
from .security import hash_password
from .util import ApiError, bad, iso, now_ms, phone_key, valid_mobile

PUBLIC_PURPOSES = ('signup', 'login', 'reset')


def _phone(b):
    if not valid_mobile(b.get('phone')):
        raise bad('Enter a valid 10-digit Indian mobile number (starting 6-9).', 'invalid_phone')
    return phone_key(b['phone'])


def _purpose(b):
    if b.get('purpose') not in PUBLIC_PURPOSES:
        raise bad('purpose must be one of: ' + ', '.join(PUBLIC_PURPOSES))
    return b['purpose']


def _account(ctx, phone):
    return ctx.db.one('SELECT * FROM users WHERE phone = ? AND deleted_at IS NULL', (phone,))


@route('POST', '/api/auth/otp/request', auth='none')
def otp_request(ctx):
    """Sends a code. For signing in or resetting a password the answer is the same whether or not the number has an account."""
    b = ctx.body()
    phone, purpose = _phone(b), _purpose(b)
    otp.require_available(ctx.cfg)
    user = _account(ctx, phone)
    if purpose == 'signup' and user:
        raise ApiError(409, 'phone_taken', 'An account with this phone number already exists.')
    return otp.request_code(ctx, phone, purpose, send=purpose == 'signup' or bool(user and not user['is_demo']))


@route('POST', '/api/auth/otp/verify', auth='none')
def otp_verify(ctx):
    """Checks a code. Sign-up and password reset get a 10-minute proof to present next; sign-in gets a session."""
    b = ctx.body()
    phone, purpose = _phone(b), _purpose(b)
    bucket = f'otp-verify|{ctx.ip}'
    wait = ctx.app.limiter.blocked_for(bucket, 30, 900)
    if wait:
        raise ApiError(429, 'rate_limited', 'Too many wrong codes. Please wait before trying again.', headers={'Retry-After': str(wait)})
    try:
        otp.check_code(ctx, phone, purpose, b.get('code'))
    except ApiError:
        ctx.app.limiter.hit(bucket, 900)
        raise
    if purpose in ('signup', 'reset'):
        return {'proof': otp.phone_proof(ctx.app, phone, purpose), 'expiresIn': otp.PROOF_TTL_S}
    row = _account(ctx, phone)
    if not row or row['is_demo']:                 # a code was right for a number with no account to sign in to
        raise ApiError(400, 'invalid_code', 'That code is not right or has expired. Ask for a new one.')
    if b.get('role') in ROLES and b['role'] != row['role']:
        raise ApiError(403, 'role_mismatch', f"This number is registered as a {row['role']}.", {'role': row['role']})
    banned = suspension(ctx.db.conn(), row['id'])
    if banned:
        raise suspended_error(banned)
    now = now_ms()
    ctx.db.write('UPDATE users SET last_login_at = ?, phone_verified_at = COALESCE(phone_verified_at, ?) WHERE id = ?', (now, now, row['id']))
    ctx.user = ctx.db.one('SELECT * FROM users WHERE id = ?', (row['id'],))
    audit(ctx, 'login_otp', 'user', str(row['id']))
    token, exp = _issue_token(ctx, row['id'])
    return session_payload(ctx, ctx.user, token, exp, b)


@route('POST', '/api/auth/password/reset', auth='none')
def password_reset(ctx):
    """A new password, for someone who proved they have the number (otp/verify with purpose 'reset'). Signs them out everywhere."""
    b = ctx.body()
    phone = _phone(b)
    otp.check_proof(ctx.app, b.get('proof'), phone, 'reset')
    password = b.get('password')
    if not isinstance(password, str) or not 6 <= len(password) <= 128:
        raise bad('Password must be 6-128 characters.', 'invalid_password')
    row = _account(ctx, phone)
    if not row or row['is_demo']:
        raise ApiError(400, 'phone_not_verified', 'Verify your phone number with a code first.')
    new_hash = hash_password(password)
    with ctx.db.transaction() as c:
        c.execute('UPDATE users SET password_hash = ?, phone_verified_at = COALESCE(phone_verified_at, ?) WHERE id = ?', (new_hash, now_ms(), row['id']))
        c.execute('UPDATE sessions SET revoked = 1 WHERE user_id = ?', (row['id'],))
    ctx.user = row
    audit(ctx, 'password_reset', 'user', str(row['id']))
    return {'ok': True}


@route('POST', '/api/me/phone/request')
def phone_request(ctx):
    """A code for the number on this account, so it can be marked verified."""
    otp.require_available(ctx.cfg)
    if ctx.user['is_demo']:
        raise ApiError(403, 'demo_locked', 'This is a shared demo account.')
    if ctx.user['phone_verified_at']:
        raise ApiError(409, 'already_verified', 'This number is already verified.')
    return otp.request_code(ctx, ctx.user['phone'], 'verify')


@route('POST', '/api/me/phone/verify')
def phone_verify(ctx):
    otp.check_code(ctx, ctx.user['phone'], 'verify', ctx.body().get('code'))
    ctx.db.write('UPDATE users SET phone_verified_at = COALESCE(phone_verified_at, ?) WHERE id = ?', (now_ms(), ctx.user['id']))
    return {'verified': True, 'at': iso(now_ms())}
