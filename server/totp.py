"""Time-based one-time codes (RFC 6238: SHA-1, 30 seconds, 6 digits), which is what every authenticator app speaks."""
import base64
import hashlib
import hmac
import secrets
import time
from urllib.parse import quote, urlencode

STEP_S = 30
ISSUER = 'Kisan Mitra'


def new_secret() -> str:
    """160 random bits in base32: the key the app and the server share."""
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), step.to_bytes(8, 'big'), hashlib.sha1).digest()
    at = digest[-1] & 15
    return f'{(int.from_bytes(digest[at:at + 4], "big") & 0x7FFFFFFF) % 1_000_000:06d}'


def matching_step(secret: str, code: str, now: float | None = None) -> int | None:
    """The half-minute `code` belongs to: this one, or one either side for a clock that is a little off. None when it is wrong."""
    step = int((time.time() if now is None else now) // STEP_S)
    found = None
    for candidate in (step - 1, step, step + 1):
        if hmac.compare_digest(code_at(secret, candidate).encode(), code.encode()):
            found = candidate
    return found


def uri(secret: str, account: str) -> str:
    """The address an authenticator app opens to add the key."""
    return f'otpauth://totp/{quote(f"{ISSUER}:{account}")}?{urlencode({"secret": secret, "issuer": ISSUER}, quote_via=quote)}'
