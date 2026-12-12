"""Browser sessions as cookies, with a CSRF token, next to the Authorization header that scripts and other origins still use.

- `km_session`: the signed session token, `HttpOnly` (page scripts cannot read it), `SameSite=Lax`, `Secure` over HTTPS.
- `km_csrf`: readable by the page, which echoes it in `X-CSRF-Token` on every write. It is derived from the session id with
  the server's secret, so another site (or a cookie planted from a sibling subdomain) cannot make one that matches.
- A request that authenticates with the Authorization header needs no CSRF token: a browser never adds that header by itself.
"""
import hmac
import urllib.parse

COOKIE = 'km_session'
CSRF_COOKIE = 'km_csrf'
SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')


def parse_cookies(header: str) -> dict:
    out = {}
    for part in (header or '').split(';'):
        name, sep, value = part.strip().partition('=')
        if sep and name and name not in out:
            out[name] = value.strip().strip('"')
    return out


def csrf_for(signer, session_id: str) -> str:
    return signer.derive('csrf|' + session_id)


def _cookie(name, value, *, max_age, http_only, secure, path):
    parts = [f'{name}={value}', f'Max-Age={max_age}', f'Path={path}', 'SameSite=Lax']
    if http_only:
        parts.append('HttpOnly')
    if secure:
        parts.append('Secure')
    return '; '.join(parts)


def set_cookies(ctx, token: str, expires_ms: int, session_id: str):
    """Queues the two Set-Cookie lines on the request's answer."""
    from .util import now_ms
    max_age = max(1, (expires_ms - now_ms()) // 1000)
    secure = ctx.secure or ctx.cfg.cookie_secure
    ctx.cookies += [_cookie(COOKIE, token, max_age=max_age, http_only=True, secure=secure, path='/api'),
                    _cookie(CSRF_COOKIE, csrf_for(ctx.app.signer, session_id), max_age=max_age, http_only=False, secure=secure, path='/')]


def clear_cookies(ctx):
    secure = ctx.secure or ctx.cfg.cookie_secure
    ctx.cookies += [_cookie(COOKIE, '', max_age=0, http_only=True, secure=secure, path='/api'),
                    _cookie(CSRF_COOKIE, '', max_age=0, http_only=False, secure=secure, path='/')]


def same_origin(ctx) -> bool:
    """An Origin (or, failing that, Referer) header from another site is a cross-site request. Neither header present is allowed:
    the CSRF token still has to match."""
    host = (ctx.headers.get('host') or '').lower()
    allowed = {host}
    if ctx.cfg.trust_proxy and ctx.headers.get('x-forwarded-host'):          # a proxy that does not pass the public name on in Host
        allowed.add(ctx.headers['x-forwarded-host'].split(',')[0].strip().lower())
    if ctx.cfg.cors_origin:
        allowed.add(urllib.parse.urlsplit(ctx.cfg.cors_origin).netloc.lower())
    for name in ('origin', 'referer'):
        value = ctx.headers.get(name)
        if value:
            return urllib.parse.urlsplit(value).netloc.lower() in allowed
    return True


def check_csrf(ctx, session_id: str):
    """For a request signed in by cookie that changes something. Raises ApiError(403, 'csrf')."""
    from .util import ApiError
    if ctx.method in SAFE_METHODS:
        return
    given = ctx.headers.get('x-csrf-token', '')
    if not same_origin(ctx) or not given or not hmac.compare_digest(given, csrf_for(ctx.app.signer, session_id)):
        raise ApiError(403, 'csrf', 'This request was not made by the Kisan Mitra app. Reload the page and try again.')
