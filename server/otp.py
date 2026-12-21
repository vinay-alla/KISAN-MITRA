"""One-time codes sent to a phone (sign up, sign in, reset a password, verify the number you have).

- A code is 6 digits, valid for `otp_ttl_s` (5 minutes), and works once. Only an HMAC of it (keyed with the server's secret,
  bound to the phone and the purpose) is stored.
- Wrong guesses: `otp_max_attempts` per code, then it is dead and a new one has to be asked for.
- Asking: a number may ask once per `otp_resend_s`, `otp_per_phone_hour` times an hour, and an address `otp_per_ip_hour` times an
  hour, so the SMS bill cannot be run up by one caller and a number cannot be flooded with messages.
- Proof of a verified number for sign-up and password reset is a signed, 10-minute token (`phone_proof`) that the next call presents.
- A code can also go by email (`deliver`), for signing in only, to an address the account has already proved. Such codes have their
  own purpose, so one never counts as proof of the phone number.
"""
import hmac
import secrets

from . import mail, sms
from .util import ApiError, now_ms

PROOF_TTL_S = 600


def _hash(app, phone, purpose, code, bind=''):
    return app.signer.derive(f'otp|{phone}|{purpose}|{code}' + (f'|{bind}' if bind else ''))


def available(cfg) -> bool:
    return sms.configured(cfg)


def require_available(cfg):
    if not available(cfg):
        raise ApiError(503, 'otp_unavailable', 'Phone verification is not available on this server right now.')


def request_code(ctx, phone, purpose, *, send=True, deliver=None, bind=''):
    """Makes and sends a code. With send=False (the number has no account to sign in to) everything but the message happens, so the
    answer and the limits are the same for numbers that exist and numbers that do not. `deliver(code)` sends it some other way than
    SMS; `bind` ties the code to something more than the number (the email address being proved)."""
    cfg, db = ctx.cfg, ctx.db
    bucket = f'otp-ip|{ctx.ip}'
    wait = ctx.app.limiter.blocked_for(bucket, cfg.otp_per_ip_hour, 3600)
    if wait:
        raise ApiError(429, 'rate_limited', 'Too many codes asked for from this address. Try again later.', headers={'Retry-After': str(wait)})
    now = now_ms()
    recent = db.all('SELECT created_at FROM otp_codes WHERE phone = ? AND created_at > ? ORDER BY created_at DESC', (phone, now - 3600 * 1000))
    if recent and now - int(recent[0]['created_at']) < cfg.otp_resend_s * 1000:
        wait = max(1, cfg.otp_resend_s - (now - int(recent[0]['created_at'])) // 1000)
        raise ApiError(429, 'otp_wait', f'Wait {wait} seconds before asking for another code.', headers={'Retry-After': str(wait)})
    if len(recent) >= cfg.otp_per_phone_hour:
        raise ApiError(429, 'rate_limited', 'Too many codes asked for this number. Try again in an hour.', headers={'Retry-After': '3600'})
    ctx.app.limiter.hit(bucket, 3600)
    code = f'{secrets.randbelow(10 ** 6):06d}'
    with db.transaction() as c:
        row = c.execute('INSERT INTO otp_codes(phone, purpose, code_hash, created_at, expires_at, ip) VALUES (?,?,?,?,?,?) RETURNING id',
                        (phone, purpose, _hash(ctx.app, phone, purpose, code, bind), now, now + cfg.otp_ttl_s * 1000, ctx.ip)).fetchone()
    if send:
        try:
            if deliver:
                deliver(code)
            else:
                sms.send_code(cfg, phone, code)
        except (sms.SmsError, mail.MailError) as e:
            db.write('UPDATE otp_codes SET consumed_at = ? WHERE id = ?', (now_ms(), row['id']))
            if not cfg.quiet:
                import sys
                print(f'otp: could not send a code: {e}', file=sys.stderr)         # never the code or the number
            raise ApiError(502, 'email_failed' if deliver else 'sms_failed', 'The code could not be sent. Try again in a minute.')
    return {'sent': True, 'expiresIn': cfg.otp_ttl_s, 'resendIn': cfg.otp_resend_s}


def check_code(ctx, phone, purpose, code, bind=''):
    """True and the code is used up, or ApiError(400, 'invalid_code'). The same answer for a wrong code, an old one, a used one and none."""
    cfg, db = ctx.cfg, ctx.db
    wrong = ApiError(400, 'invalid_code', 'That code is not right or has expired. Ask for a new one.')
    if not isinstance(code, str) or not code.isdigit() or len(code) != 6:
        raise wrong
    now = now_ms()
    row = db.one('SELECT * FROM otp_codes WHERE phone = ? AND purpose = ? AND consumed_at IS NULL AND expires_at > ? ORDER BY id DESC LIMIT 1', (phone, purpose, now))
    if not row:
        raise wrong
    # The guess is counted before it is compared, in one statement, so that many requests at once cannot all slip under the limit.
    if not db.one('UPDATE otp_codes SET attempts = attempts + 1 WHERE id = ? AND attempts < ? AND consumed_at IS NULL RETURNING id',
                  (row['id'], cfg.otp_max_attempts)):
        raise wrong
    if not hmac.compare_digest(row['code_hash'], _hash(ctx.app, phone, purpose, code, bind)):
        raise wrong
    won = db.one('UPDATE otp_codes SET consumed_at = ? WHERE id = ? AND consumed_at IS NULL RETURNING id', (now, row['id']))
    if not won:            # two requests with the right code at once: only one gets in
        raise wrong
    return True


def phone_proof(app, phone, purpose):
    return app.signer.sign({'typ': 'phone', 'phone': phone, 'purpose': purpose, 'exp': int(now_ms() / 1000) + PROOF_TTL_S})


def check_proof(app, proof, phone, purpose):
    payload = app.signer.verify(proof) if isinstance(proof, str) else None
    if not payload or payload.get('typ') != 'phone' or payload.get('phone') != phone or payload.get('purpose') != purpose:
        raise ApiError(400, 'phone_not_verified', 'Verify your phone number with a code first.')
