"""Two-step sign-in for admins. After the password, an admin's session opens the admin routes only once it has shown a code from an
authenticator app (or a recovery code), and must show one again after KM_ADMIN_2FA_HOURS. App.require_admin asks `check` below.

These routes are for a signed-in admin who has not passed yet, so they use the 'admin_session' guard instead of 'admin'."""
import base64
import hashlib
import re
import secrets

from . import totp
from .core import route
from .security import verify_password
from .util import ApiError, now_ms

SECRET, PENDING = 'admin_totp.secret', 'admin_totp.pending'
RECOVERY_CODES = 10


def _wrong():
    return ApiError(403, 'invalid_code', 'This code is wrong, or it has already been used.')


def _state(ctx) -> dict:
    row = ctx.db.one('SELECT s.second_factor_at, t.secret, t.pending FROM sessions s LEFT JOIN admin_totp t ON t.user_id = s.user_id WHERE s.id = ?', (ctx.session_id,))
    enabled = row['secret'] is not None
    fresh = row['second_factor_at'] is not None and row['second_factor_at'] > now_ms() - ctx.cfg.admin_2fa_hours * 3_600_000
    return {'enabled': enabled, 'verified': enabled and fresh, 'secret': row['secret'], 'pending': row['pending']}


def check(ctx):
    """Raises unless this admin's session may use the admin routes."""
    s = _state(ctx)
    if s['enabled'] and not s['verified']:
        raise ApiError(403, 'second_factor_required', 'Enter the code from your authenticator app to continue.')
    if not s['enabled'] and ctx.cfg.require_admin_2fa:
        raise ApiError(403, 'second_factor_setup_required', 'Set up two-step sign-in first.')


def _guess(ctx, bucket, good, error, message):
    """Runs `good()` unless there have been too many wrong answers; counts a wrong one."""
    key = f"{bucket}|{ctx.user['id']}"
    wait = ctx.app.limiter.blocked_for(key, 5, 900)
    if wait:
        raise ApiError(429, 'rate_limited', message, headers={'Retry-After': str(wait)})
    out = good()
    if not out:
        ctx.app.limiter.hit(key, 900)
        raise error
    return out


def _typed(ctx) -> str:
    code = ctx.body().get('code')
    return re.sub(r'[\s-]', '', code).upper() if isinstance(code, str) and len(code) <= 40 else ''


def _totp_step(ctx, sealed, column, code):
    if not re.fullmatch('[0-9]{6}', code) or not sealed:
        return None
    return totp.matching_step(ctx.app.vault.unseal(sealed, column, ctx.user['id']), code)


def _use_totp(ctx, sealed, code) -> bool:
    """A code counts once: its half-minute must be later than the last one used, decided by the database so two at once cannot both win."""
    step = _totp_step(ctx, sealed, SECRET, code)
    return step is not None and ctx.db.write('UPDATE admin_totp SET last_step = ? WHERE user_id = ? AND last_step < ?', (step, ctx.user['id'], step)).rowcount == 1


def _hash(user_id, code) -> str:      # 80 random bits, so a plain hash cannot be searched
    return hashlib.sha256(f'{user_id}|{code}'.encode()).hexdigest()


def _use_recovery(ctx, code) -> bool:
    return bool(re.fullmatch('[A-Z2-7]{16}', code)) and ctx.db.write(
        'UPDATE admin_recovery_codes SET used_at = ? WHERE user_id = ? AND code_hash = ? AND used_at IS NULL',
        (now_ms(), ctx.user['id'], _hash(ctx.user['id'], code))).rowcount == 1


def _new_recovery_codes(conn, user_id) -> list[str]:
    conn.execute('DELETE FROM admin_recovery_codes WHERE user_id = ?', (user_id,))
    codes = [base64.b32encode(secrets.token_bytes(10)).decode() for _ in range(RECOVERY_CODES)]
    for code in codes:
        conn.execute('INSERT INTO admin_recovery_codes(user_id, code_hash, created_at) VALUES (?,?,?)', (user_id, _hash(user_id, code), now_ms()))
    return ['-'.join(code[i:i + 4] for i in range(0, 16, 4)) for code in codes]


@route('GET', '/api/admin/2fa', auth='admin_session')
def second_factor_status(ctx):
    s = _state(ctx)
    left = ctx.db.one('SELECT COUNT(*) AS n FROM admin_recovery_codes WHERE user_id = ? AND used_at IS NULL', (ctx.user['id'],))['n']
    return {'required': ctx.cfg.require_admin_2fa, 'enabled': s['enabled'], 'verified': s['verified'], 'recoveryCodesLeft': left}


@route('POST', '/api/admin/2fa/setup', auth='admin_session')
def second_factor_setup(ctx):
    """A new key, shown this once. It counts only after a code from it has been given back (confirm)."""
    password = ctx.body().get('password')
    if _state(ctx)['enabled']:
        check(ctx)                # replacing a key needs the old one, or a recovery code
    _guess(ctx, '2fa-password', lambda: isinstance(password, str) and verify_password(password, ctx.user['password_hash']),
           ApiError(403, 'invalid_credentials', 'Password is incorrect.'), 'Too many wrong passwords. Please wait before trying again.')
    secret, uid = totp.new_secret(), ctx.user['id']
    ctx.db.write('INSERT INTO admin_totp(user_id, pending, created_at) VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET pending = excluded.pending',
                 (uid, ctx.app.vault.seal(secret, PENDING, uid), now_ms()))
    return {'secret': secret, 'uri': totp.uri(secret, ctx.user['phone_display'])}


@route('POST', '/api/admin/2fa/confirm', auth='admin_session')
def second_factor_confirm(ctx):
    """Turns the new key on, and hands over the recovery codes. Every other session of this admin has to show a code again."""
    code, s, uid = _typed(ctx), _state(ctx), ctx.user['id']
    if s['enabled']:
        check(ctx)
    step = _guess(ctx, '2fa', lambda: _totp_step(ctx, s['pending'], PENDING, code), _wrong(), 'Too many wrong codes. Please wait before trying again.')
    with ctx.db.transaction() as c:
        done = c.execute('UPDATE admin_totp SET secret = ?, pending = NULL, confirmed_at = ?, last_step = ? WHERE user_id = ? AND pending = ?',
                         (ctx.app.vault.seal(ctx.app.vault.unseal(s['pending'], PENDING, uid), SECRET, uid), now_ms(), step, uid, s['pending'])).rowcount
        if not done:              # another tab confirmed it, or asked for a new key, a moment ago
            raise _wrong()
        codes = _new_recovery_codes(c, uid)
        c.execute('UPDATE sessions SET second_factor_at = CASE WHEN id = ? THEN ?::timestamptz END WHERE user_id = ?', (ctx.session_id, now_ms(), uid))
    return {'recoveryCodes': codes}


@route('POST', '/api/admin/2fa/verify', auth='admin_session')
def second_factor_verify(ctx):
    code, s = _typed(ctx), _state(ctx)
    _guess(ctx, '2fa', lambda: s['enabled'] and (_use_totp(ctx, s['secret'], code) or _use_recovery(ctx, code)), _wrong(),
           'Too many wrong codes. Please wait before trying again.')
    ctx.db.write('UPDATE sessions SET second_factor_at = ? WHERE id = ?', (now_ms(), ctx.session_id))
    return {'ok': True}


@route('POST', '/api/admin/2fa/recovery', auth='admin_session')
def second_factor_recovery(ctx):
    """Ten new recovery codes; the old ones stop working. Needs a code from the app itself, not a recovery code."""
    code, s = _typed(ctx), _state(ctx)
    check(ctx)
    _guess(ctx, '2fa', lambda: _use_totp(ctx, s['secret'], code), _wrong(), 'Too many wrong codes. Please wait before trying again.')
    with ctx.db.transaction() as c:
        return {'recoveryCodes': _new_recovery_codes(c, ctx.user['id'])}
