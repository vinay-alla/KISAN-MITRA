"""One-time codes: sign up, sign in, reset a password, verify the number on an account, and the optional email fallback (see otp.py)."""
import re
import sys

from . import mail, messages, otp
from .admin import suspended_error
from .core import audit, route, suspension
from .routes_auth import LANGUAGES, ROLES, _issue_token, session_payload  # noqa: F401
from .security import hash_password, verify_password
from .util import ApiError, bad, iso, now_ms, phone_key, valid_mobile

PUBLIC_PURPOSES = ('signup', 'login', 'reset')
CHANNELS = ('sms', 'email')
EMAIL_RE = re.compile(r'^[^@\s<>,;:"\\]{1,64}@[A-Za-z0-9-]{1,63}(\.[A-Za-z0-9-]{1,63})*\.[A-Za-z]{2,24}$')

messages.add({
    'email.code.subject': {'en': 'Your Kisan Mitra code', 'hi': 'आपका Kisan Mitra कोड', 'mr': 'तुमचा Kisan Mitra कोड',
                           'bn': 'আপনার Kisan Mitra কোড', 'te': 'మీ Kisan Mitra కోడ్', 'ta': 'உங்கள் Kisan Mitra குறியீடு'},
    'email.code.body': {
        'en': 'Your code is {code}. It works once, for {minutes} minutes. If you did not ask for it, ignore this message and tell nobody the code.',
        'hi': 'आपका कोड {code} है। यह {minutes} मिनट तक, एक ही बार काम करता है। अगर आपने यह नहीं माँगा, तो इस संदेश को अनदेखा करें और कोड किसी को न बताएँ।',
        'mr': 'तुमचा कोड {code} आहे. तो {minutes} मिनिटे, एकदाच चालतो. तुम्ही तो मागितला नसेल तर हा संदेश दुर्लक्षित करा आणि कोड कोणालाही सांगू नका.',
        'bn': 'আপনার কোড {code}। এটি {minutes} মিনিট পর্যন্ত, একবারই কাজ করে। আপনি না চেয়ে থাকলে এই বার্তা উপেক্ষা করুন এবং কাউকে কোডটি বলবেন না।',
        'te': 'మీ కోడ్ {code}. ఇది {minutes} నిమిషాల పాటు, ఒక్కసారే పనిచేస్తుంది. మీరు అడగకపోతే ఈ సందేశాన్ని పట్టించుకోకండి, కోడ్ ఎవరికీ చెప్పకండి.',
        'ta': 'உங்கள் குறியீடு {code}. இது {minutes} நிமிடங்களுக்கு, ஒருமுறை மட்டுமே செல்லும். நீங்கள் கேட்கவில்லை என்றால் இந்தச் செய்தியைப் புறக்கணியுங்கள்; குறியீட்டை யாரிடமும் சொல்லாதீர்கள்.'},
})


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


def _channel(b, purpose):
    channel = b.get('channel', 'sms')
    if channel not in CHANNELS:
        raise bad('channel must be one of: ' + ', '.join(CHANNELS))
    if channel == 'email' and purpose != 'login':
        raise bad('A code can be sent by email only for signing in.', 'email_login_only')
    return channel


def _require_mail(cfg):
    if not mail.configured(cfg):
        raise ApiError(503, 'email_unavailable', 'Email codes are not available on this server.')


def _mailer(ctx, to, language):
    def deliver(code):
        mail.send(ctx.cfg, to, messages.msg(language, 'email.code.subject'),
                  messages.msg(language, 'email.code.body', code=code, minutes=max(1, ctx.cfg.otp_ttl_s // 60)))
    return deliver


@route('POST', '/api/auth/otp/request', auth='none')
def otp_request(ctx):
    """Sends a code. For signing in or resetting a password the answer is the same whether or not the number has an account."""
    b = ctx.body()
    phone, purpose = _phone(b), _purpose(b)
    if _channel(b, purpose) == 'email':
        return _email_login_request(ctx, phone)
    otp.require_available(ctx.cfg)
    user = _account(ctx, phone)
    if purpose == 'signup' and user:
        raise ApiError(409, 'phone_taken', 'An account with this phone number already exists.')
    return otp.request_code(ctx, phone, purpose, send=purpose == 'signup' or bool(user and not user['is_demo']))


def _email_login_request(ctx, phone):
    """Sends a sign-in code to the account's proved email address. The answer never says whether there is such an account or address."""
    _require_mail(ctx.cfg)
    user = _account(ctx, phone)
    send = bool(user and not user['is_demo'] and user['email_verified_at'])

    def deliver(code):
        try:
            _mailer(ctx, user['email'], user['language'])(code)
        except mail.MailError as e:          # an error answer here would tell the caller this number has an email address
            if not ctx.cfg.quiet:
                print(f'otp: could not email a code: {e}', file=sys.stderr)

    return otp.request_code(ctx, phone, 'email_login', send=send, deliver=deliver)


@route('POST', '/api/auth/otp/verify', auth='none')
def otp_verify(ctx):
    """Checks a code. Sign-up and password reset get a 10-minute proof to present next; sign-in gets a session."""
    b = ctx.body()
    phone, purpose = _phone(b), _purpose(b)
    by_email = _channel(b, purpose) == 'email'
    bucket = f'otp-verify|{ctx.ip}'
    wait = ctx.app.limiter.blocked_for(bucket, 30, 900)
    if wait:
        raise ApiError(429, 'rate_limited', 'Too many wrong codes. Please wait before trying again.', headers={'Retry-After': str(wait)})
    try:
        otp.check_code(ctx, phone, 'email_login' if by_email else purpose, b.get('code'))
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
    if by_email:            # proves the email address, not the phone
        ctx.db.write('UPDATE users SET last_login_at = ? WHERE id = ?', (now, row['id']))
    else:
        ctx.db.write('UPDATE users SET last_login_at = ?, phone_verified_at = COALESCE(phone_verified_at, ?) WHERE id = ?', (now, now, row['id']))
    ctx.user = ctx.db.one('SELECT * FROM users WHERE id = ?', (row['id'],))
    audit(ctx, 'login_email' if by_email else 'login_otp', 'user', str(row['id']))
    token, exp = _issue_token(ctx, row['id'])
    return session_payload(ctx, ctx.user, token, exp, b)


@route('POST', '/api/auth/password/reset', auth='none')
def password_reset(ctx):
    """A new password, for someone who proved they have the number (otp/verify with purpose 'reset'). Signs them out everywhere, and
    removes the email address: this is how an account is taken back, and whoever had it may have added their own."""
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
        c.execute('UPDATE users SET password_hash = ?, phone_verified_at = COALESCE(phone_verified_at, ?), email = NULL, email_verified_at = NULL WHERE id = ?',
                  (new_hash, now_ms(), row['id']))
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


# ---- the optional email address a sign-in code can be sent to ----

def _email(b):
    email = b.get('email')
    email = email.strip() if isinstance(email, str) else ''
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise bad('Enter a valid email address.', 'invalid_email')
    return email.lower()


def _confirm_password(ctx, b):
    """Changing where sign-in codes go needs the password, so that a borrowed session cannot add its own way back in."""
    if ctx.user['is_demo']:
        raise ApiError(403, 'demo_locked', 'This is a shared demo account.')
    bucket = f'email-password|{ctx.user["id"]}'
    wait = ctx.app.limiter.blocked_for(bucket, 10, 900)
    if wait:
        raise ApiError(429, 'rate_limited', 'Too many wrong passwords. Please wait before trying again.', headers={'Retry-After': str(wait)})
    password = b.get('password')
    if not isinstance(password, str) or not verify_password(password, ctx.user['password_hash']):
        ctx.app.limiter.hit(bucket, 900)
        raise ApiError(403, 'invalid_credentials', 'Password is incorrect.')


@route('POST', '/api/me/email/request')
def email_request(ctx):
    """Sends a code to an address, to prove the person can read it. Nothing is stored about the address until the code comes back."""
    _require_mail(ctx.cfg)
    b = ctx.body()
    email = _email(b)
    _confirm_password(ctx, b)
    return otp.request_code(ctx, ctx.user['phone'], 'email', deliver=_mailer(ctx, email, ctx.user['language']), bind=email)


@route('POST', '/api/me/email/verify')
def email_verify(ctx):
    b = ctx.body()
    email = _email(b)
    otp.check_code(ctx, ctx.user['phone'], 'email', b.get('code'), bind=email)
    ctx.db.write('UPDATE users SET email = ?, email_verified_at = ? WHERE id = ?', (email, now_ms(), ctx.user['id']))
    audit(ctx, 'email_added', 'user', str(ctx.user['id']))
    return {'email': email}


@route('DELETE', '/api/me/email')
def email_remove(ctx):
    _confirm_password(ctx, ctx.body())
    ctx.db.write('UPDATE users SET email = NULL, email_verified_at = NULL WHERE id = ?', (ctx.user['id'],))
    audit(ctx, 'email_removed', 'user', str(ctx.user['id']))
    return {'email': None}
