"""The HTTP layer: a FastAPI application built from the routes that the route modules register with @route.

What lives where
- `Edge` (pure ASGI middleware): everything the old server did before it looked at the route: request id,
  security and CORS headers, body-size and content-type checks, OPTIONS, the access-log line. It also gives routing the
  path as the caller wrote it (not percent-decoded, trailing slash removed) so that matching is unchanged.
- One `APIRouter` per `routes_*.py` module. A route's request context is a FastAPI dependency; its access check (signed in,
  role, admin) and the route function run together on one worker thread, so a request takes one database connection.
- A catch-all route answers `404` / `405` for unknown API paths in the old JSON shape, and serves the static app.
- `/api/stream` is an async Server-Sent-Events response; `/healthz` and `/readyz` are new.

The route functions themselves (`fn(ctx)`) are unchanged: they validate their own input, so the API contract is the
one the contract tests recorded.
"""
import asyncio
import gzip
import hashlib
import hmac
import json
import mimetypes
import secrets
import time
import urllib.parse
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import TYPE_CHECKING, NamedTuple

import anyio.to_thread

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

from . import obs
from .config import ROOT
from .core import ROUTER, Ctx
from .db import database_error
from .util import ApiError, now_ms

if TYPE_CHECKING:     # pragma: no cover
    from .app import App

# Only these parts of the repository are web-visible; server code, the database and tests never are.
STATIC_ROOTS = ('index.html', 'manifest.json', 'sw.js', 'css', 'js', 'assets')       # not docs/: it is for people reading the repository, not for the app
SECURITY_HEADERS = {
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'strict-origin-when-cross-origin',
    'Permissions-Policy': 'geolocation=(self), microphone=(self), camera=(self), payment=(self "https://checkout.razorpay.com")',
    'Cross-Origin-Opener-Policy': 'same-origin-allow-popups',          # keeps other windows from reaching this one, while Razorpay's payment window may still open
}
JSON_TYPE = 'application/json; charset=utf-8'

def page_policy(payments: bool) -> str:
    """What the page may load and talk to: itself, the weather (Open-Meteo) and place names (OpenStreetMap). No inline scripts, no eval,
    no inline styles, no fonts or styles from elsewhere.

    With online payment on, Razorpay Checkout as well: its script, its window and its calls. That script writes a <style> block and style
    attributes into the page, so inline styles (never scripts) have to be allowed on such a server, and only there."""
    def when_paying(*hosts):
        return ''.join(f' {h}' for h in hosts) if payments else ''
    return '; '.join([
        "default-src 'self'",
        "script-src 'self'" + when_paying('https://checkout.razorpay.com'),
        "style-src 'self'" + when_paying("'unsafe-inline'"),
        "font-src 'self'",
        "img-src 'self' data: blob:" + when_paying('https://*.razorpay.com'),
        "connect-src 'self' https://api.open-meteo.com https://nominatim.openstreetmap.org" + when_paying('https://*.razorpay.com'),
        'frame-src ' + (when_paying('https://api.razorpay.com', 'https://checkout.razorpay.com').strip() or "'none'"),
        "worker-src 'self'", "manifest-src 'self'", "media-src 'self' blob:",
        "object-src 'none'", "base-uri 'self'", "form-action 'self'", "frame-ancestors 'none'",
    ])


PAGE_CSP, PAYING_PAGE_CSP = page_policy(False), page_policy(True)
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
HSTS = 'max-age=31536000; includeSubDomains'


# ------------------------------------------------------------------ helpers

def json_bytes(payload) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode()


def error_response(e: ApiError) -> Response:
    err = {'code': e.code, 'message': e.message}
    if e.details:
        err['details'] = e.details
    return Response(json_bytes({'error': err}), status_code=e.status, headers=e.headers or None, media_type=JSON_TYPE)


def result_response(status, result) -> Response:
    if isinstance(result, tuple) and result and result[0] == 'raw':
        return Response(result[1], status_code=status, media_type=JSON_TYPE)
    if isinstance(result, tuple) and result and result[0] == 'blob':        # ('blob', bytes, content type, headers): a picture
        return Response(result[1], status_code=status, media_type=result[2], headers=result[3])
    return Response(json_bytes(result), status_code=status, media_type=JSON_TYPE)


def internal_error(e: Exception, cfg) -> ApiError:
    """What a caller is told when something other than an ApiError escaped a route (never the details)."""
    known = database_error(e)
    if known:          # the database refused a value or a duplicate: the caller's problem, not a server fault
        return known
    obs.error(cfg, e)
    return ApiError(500, 'internal_error', 'Something went wrong on the server.')


def static_path(url_path: str):
    rel = urllib.parse.unquote(url_path).lstrip('/') or 'index.html'
    if rel.endswith('/'):
        rel += 'index.html'
    parts = [p for p in rel.split('/') if p]
    if any(p in ('..', '.') or p.startswith('.') or '\\' in p for p in parts) or not parts or parts[0] not in STATIC_ROOTS:
        return None
    path = (ROOT / '/'.join(parts)).resolve()
    try:
        path.relative_to(ROOT)
    except ValueError:
        return None
    return path if path.is_file() else None


class StaticFile(NamedTuple):
    content_type: str
    body: bytes
    compressed: bytes | None        # gzip, for text; pictures and fonts are compressed already
    etag: str


TYPES = {'.js': 'text/javascript', '.webp': 'image/webp', '.avif': 'image/avif', '.woff2': 'font/woff2'}      # what a machine's own list may lack or get wrong


@lru_cache(maxsize=512)
def _read_static(path, _modified: int, _size: int) -> StaticFile:
    body = path.read_bytes()
    ctype = TYPES.get(path.suffix) or mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
    is_text = ctype.startswith('text/') or ctype in ('application/json', 'image/svg+xml')
    return StaticFile(f'{ctype}; charset=utf-8' if is_text else ctype, body, gzip.compress(body, 9, mtime=0) if is_text else None, hashlib.sha256(body).hexdigest()[:20])


def static_file(path) -> StaticFile:
    """A file of the app, read and compressed once and again only when it changes on disk."""
    info = path.stat()
    return _read_static(path, info.st_mtime_ns, info.st_size)


def static_response(path, headers) -> Response:
    """The file, compressed if the browser can read that, or 304 when the copy it has is still right. `no-cache` lets a browser keep the
    copy but makes it ask every time, so a deploy is seen at once and an unchanged file costs a few bytes."""
    file = static_file(path)
    zipped = file.compressed if 'gzip' in headers.get('accept-encoding', '').lower() else None
    etag = f'"{file.etag}{"-gz" if zipped else ""}"'
    out = {'ETag': etag, 'Cache-Control': 'no-cache'}
    if file.compressed:
        out['Vary'] = 'Accept-Encoding'
    if etag in (tag.strip().removeprefix('W/') for tag in headers.get('if-none-match', '').split(',')):
        return Response(status_code=304, headers=out)
    if zipped:
        out['Content-Encoding'] = 'gzip'
    return Response(zipped or file.body, media_type=file.content_type, headers=out)


def client_ip(cfg, headers: list, peer: str) -> str:
    """The address rate limits and records are keyed on. Behind a proxy only what the proxy itself wrote
    can be believed: a caller can put anything at the start of X-Forwarded-For."""
    if cfg.trust_proxy:
        if cfg.client_ip_header:
            values = [v for k, v in headers if k == cfg.client_ip_header.lower()]
            found = values[-1] if values else ''
        else:
            chain = ','.join(v for k, v in headers if k == 'x-forwarded-for').split(',')
            found = chain[-cfg.proxy_hops] if len(chain) >= cfg.proxy_hops else ''
        if found.strip():
            return found.strip()[:45]
    return peer


# ------------------------------------------------------------------ edge middleware

class Edge:
    """Request id, headers, CORS, the checks that come before routing, and the access-log line."""

    def __init__(self, asgi, km: 'App'):
        self.asgi, self.km, self.cfg = asgi, km, km.cfg

    def _cors(self):
        if not self.cfg.cors_origin:
            return []
        return [(b'access-control-allow-origin', self.cfg.cors_origin.encode()), (b'vary', b'Origin'),
                (b'access-control-allow-headers', b'Authorization, Content-Type, X-Admin-Key, X-CSRF-Token'),
                (b'access-control-allow-methods', b'GET, POST, PUT, PATCH, DELETE, OPTIONS'), (b'access-control-max-age', b'600')]

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.asgi(scope, receive, send)
        rid, started, method = secrets.token_hex(6), time.time(), scope['method']
        obs.REQUEST_ID.set(rid)
        holder = {}
        scope = {**scope, 'km_holder': holder}          # the route's name is written here once routing has found it (raw_context)
        raw_path = (scope.get('raw_path') or scope['path'].encode()).decode('latin-1').split('?')[0]
        is_api = raw_path.startswith('/api/')
        headers = [(k.decode('latin-1').lower(), v.decode('latin-1')) for k, v in scope['headers']]
        state = {'status': 0, 'close': False, 'stream': False}

        async def wrapped(message):
            if message['type'] == 'http.response.start':
                state['status'] = message['status']
                have = {k.lower() for k, _ in message['headers']}
                extra = []
                if b'cache-control' not in have:
                    extra.append((b'cache-control', b'no-store'))
                extra += [(k.lower().encode(), v.encode()) for k, v in SECURITY_HEADERS.items() if k.lower().encode() not in have]
                if b'content-security-policy' not in have:
                    extra.append((b'content-security-policy', (API_CSP if is_api else PAYING_PAGE_CSP if self.cfg.payments_enabled else PAGE_CSP).encode()))
                if scope.get('scheme') == 'https' or (self.cfg.trust_proxy and dict(headers).get('x-forwarded-proto', '').lower() == 'https'):
                    extra.append((b'strict-transport-security', HSTS.encode()))          # only over HTTPS: on plain HTTP it would be ignored, and a mistake could lock a test host out
                extra += [(b'x-request-id', rid.encode()), (b'server', b'KisanMitra/2.0')] + self._cors()
                if state['close'] and b'connection' not in have:
                    extra.append((b'connection', b'close'))
                message = {**message, 'headers': [*message['headers'], *extra]}
            await send(message)

        try:
            await self._dispatch(scope, receive, wrapped, method, raw_path, is_api, headers, state)
        finally:
            seconds = time.time() - started
            route = holder.get('route') or (raw_path.strip('/') if raw_path in ('/healthz', '/readyz', '/metrics') else 'unmatched' if is_api else 'static')
            obs.METRICS.request(method, route, state['status'], seconds)
            peer = (scope.get('client') or ('-', 0))[0]
            obs.access(self.cfg, rid, method, route, state['status'], seconds, raw_path, client_ip(self.cfg, headers, peer))

    async def _dispatch(self, scope, receive, send, method, raw_path, is_api, headers, state):
        def one(name):
            return [v for k, v in headers if k == name]

        async def refuse(e: ApiError, close=False):
            state['close'] = close
            await error_response(e)(scope, receive, send)

        if one('transfer-encoding'):
            return await refuse(ApiError(411, 'length_required', 'Send the request body with a Content-Length.'), close=True)
        declared = {v.strip() for v in one('content-length')} or {'0'}
        value = next(iter(declared))
        if len(declared) > 1 or not (value.isascii() and value.isdigit() and len(value) <= 15):
            return await refuse(ApiError(400, 'invalid_content_length', 'Content-Length must be a whole number of bytes.'), close=True)
        length = int(value)
        is_stream = is_api and raw_path == '/api/stream' and method == 'GET'
        if length and (method == 'OPTIONS' or not is_api or is_stream):
            state['close'] = True          # this body is never read, so it must not become the next request
        if method == 'OPTIONS':
            await send({'type': 'http.response.start', 'status': 204, 'headers': [(b'content-length', b'0'), *self._cors()]})
            return await send({'type': 'http.response.body', 'body': b''})
        if is_api and not is_stream:
            if length > self.cfg.max_body:
                return await refuse(ApiError(413, 'payload_too_large', 'Request body is too large.'), close=True)
            if method in ('POST', 'PUT', 'PATCH') and length and 'json' not in (one('content-type') or [''])[-1].lower():
                return await refuse(ApiError(415, 'unsupported_media_type', 'Content-Type must be application/json.'))
        # Routing sees the path as written (not percent-decoded); API paths lose a trailing slash.
        path = (raw_path.rstrip('/') or '/') if is_api else raw_path
        scope = {**scope, 'path': path, 'raw_path': path.encode('latin-1')}
        try:
            await self.asgi(scope, receive, send)
        except ApiError as e:
            await refuse(e)
        except Exception as e:             # never leak internals to the client
            await refuse(internal_error(e, self.cfg))


# ------------------------------------------------------------------ dependencies

async def raw_context(request: Request) -> Ctx:
    """The request as the route functions know it. Cheap, so it runs on the event loop."""
    km = request.app.state.km
    scope = request.scope
    if 'km_holder' in scope:
        scope['km_holder']['route'] = getattr(scope.get('endpoint'), '__name__', 'unknown')
    headers = [(k.decode('latin-1').lower(), v.decode('latin-1')) for k, v in scope['headers']]
    return Ctx(app=km, method=request.method, path=scope['path'],
               query=urllib.parse.parse_qs(scope['query_string'].decode('latin-1')),
               headers=dict(headers), ip=client_ip(km.cfg, headers, (scope.get('client') or ('-', 0))[0]),
               raw_body=await request.body(), params=dict(request.path_params),
               secure=scope.get('scheme') == 'https' or (km.cfg.trust_proxy and dict(headers).get('x-forwarded-proto', '').lower() == 'https'))


def _guarded(km, work):
    """Runs blocking work on a worker thread's database connection and gives the connection back afterwards."""
    try:
        return work()
    except ApiError:
        raise
    except Exception as e:
        raise internal_error(e, km.cfg)
    finally:
        km.db.release()


# What a signed-in person who has not accepted the current privacy notice may still do: accept it, leave, delete the account.
CONSENT_NOT_NEEDED = {('POST', '/api/me/policy'), ('POST', '/api/auth/logout'), ('DELETE', '/api/me'), ('POST', '/api/stream/ticket')}


def check_access(ctx: Ctx, auth, roles):
    km = ctx.app
    if auth == 'admin':
        km.require_admin(ctx)
    elif auth == 'admin_session':
        km.require_admin_session(ctx)
    elif auth == 'user':
        km.authenticate(ctx)
        if roles and ctx.user['role'] not in roles:
            raise ApiError(403, 'forbidden', f"This action is only available to: {', '.join(roles)}.")
        if km.cfg.require_consent and ctx.method != 'GET' and ctx.user['policy_version'] != km.cfg.policy_version \
                and (ctx.method, ctx.path) not in CONSENT_NOT_NEEDED and not ctx.user['is_demo']:
            raise ApiError(403, 'policy_not_accepted', 'Please read and accept the updated privacy notice and terms first.')


SLOW_MODULES = {'routes_ai', 'routes_crop'}          # these call an outside AI service for up to a minute, so they get a longer deadline


def make_endpoint(fn, auth, roles):
    slow = fn.__module__.rsplit('.', 1)[-1] in SLOW_MODULES

    async def endpoint(ctx: Ctx = Depends(raw_context)) -> Response:
        km = ctx.app

        def work():
            check_access(ctx, auth, roles)       # the guard and the route share one worker thread and one connection
            return km.invoke(fn, ctx, auth)
        # A deadline for the whole request. A database that stops answering without closing the connection (a network cut, a failover) would
        # otherwise hold the caller for ever. The worker thread is left to finish by itself; the caller gets a 503 now.
        # (A write that was already on its way may still happen: the app's writes carry ids a retry can reuse.)
        try:
            with anyio.fail_after(km.cfg.request_timeout_s * (4 if slow else 1)):
                status, result = await anyio.to_thread.run_sync(_guarded, km, work, abandon_on_cancel=True)
        except TimeoutError:
            obs.event(km.cfg, 'error', 'request_timeout', route=fn.__name__, request_id=obs.REQUEST_ID.get())
            raise ApiError(503, 'timeout', 'The server took too long to answer. Try again in a moment.', headers={'Retry-After': '5'})
        response = result_response(status, result)
        for line in ctx.cookies:
            response.headers.append('set-cookie', line)
        return response

    endpoint.__name__ = fn.__name__
    endpoint.__doc__ = fn.__doc__
    return endpoint


def to_path(pattern: str) -> str:
    return pattern.replace('<', '{').replace('>', '}')


# ------------------------------------------------------------------ the application

def build_asgi(km: 'App') -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app):
        # Route functions block on the database, so they run on worker threads. No more threads than database
        # connections the pool may open, so a busy server queues requests instead of queuing them on the pool.
        anyio.to_thread.current_default_thread_limiter().total_tokens = km.cfg.db_pool * 3
        await km.hub.start()           # reads the Redis event stream for the connections this instance holds
        try:
            yield
        finally:
            await km.hub.stop()

    api = FastAPI(title='Kisan Mitra', openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False, lifespan=lifespan)
    api.state.km = km

    @api.exception_handler(ApiError)
    async def on_api_error(_request, e: ApiError):
        return error_response(e)

    # --- health: /api/health is the public status (routes_auth); these two are for orchestrators
    @api.get('/healthz')
    async def healthz():          # no thread, no I/O: it answers even when every worker thread is stuck
        return Response(json_bytes({'status': 'ok'}), media_type=JSON_TYPE)

    def _ready():
        try:
            km.db.check_ready()
            km.hub.ping()
            return True, {'status': 'ready'}
        except BaseException as e:
            return False, {'status': 'not_ready', 'reason': str(e).splitlines()[0][:200] if str(e) else type(e).__name__}
        finally:
            km.db.release()

    @api.get('/readyz')
    async def readyz():
        try:
            with anyio.fail_after(5):          # a probe is answered within seconds even if the database never answers
                ok, body = await anyio.to_thread.run_sync(_ready, abandon_on_cancel=True)
        except TimeoutError:
            ok, body = False, {'status': 'not_ready', 'reason': 'timeout'}
        return Response(json_bytes(body), status_code=200 if ok else 503, media_type=JSON_TYPE)

    # --- metrics: off unless KM_METRICS_TOKEN is set, then Bearer-protected
    @api.get('/metrics')
    def metrics(request: Request):
        token = km.cfg.metrics_token
        given = request.headers.get('authorization', '')
        if not token:
            return error_response(ApiError(404, 'not_found', 'Not found.'))
        if not given.startswith('Bearer ') or not hmac.compare_digest(given[7:].encode(), token.encode()):
            return error_response(ApiError(401, 'unauthorized', 'A metrics token is required.'))
        try:
            gauges = {
                'km_outbox_pending': km.db.one("SELECT count(*) AS n FROM outbox WHERE status = 'pending'")['n'],
                'km_outbox_dead': km.db.one("SELECT count(*) AS n FROM outbox WHERE status = 'dead'")['n'],
                'km_payments_unpaid_advances': km.db.one('SELECT count(*) AS n FROM orders WHERE advance_paise > 0 AND advance_paid_at IS NULL AND deleted_at IS NULL')['n'],
                'km_users': km.db.one('SELECT count(*) AS n FROM users WHERE deleted_at IS NULL')['n'],
            }
        except Exception:                      # the numbers about the database are missing, the process's own numbers are not
            gauges = {}
        finally:
            km.db.release()
        return Response(obs.METRICS.render(gauges), media_type='text/plain; version=0.0.4; charset=utf-8')

    # --- live events
    @api.get('/api/stream')
    async def stream(request: Request):
        ticket = (urllib.parse.parse_qs(request.scope['query_string'].decode('latin-1')).get('ticket') or [''])[0]
        user, sid = await run_in_threadpool(_guarded, km, lambda: km.stream_user(ticket))
        last = (urllib.parse.parse_qs(request.scope['query_string'].decode('latin-1')).get('last') or [''])[0]
        sub = await km.hub.subscribe(user['id'], user['role'], last)
        if sub is None:
            raise ApiError(429, 'too_many_streams', 'Too many open live connections for this account.')

        def emit(event_type, data, event_id=None):
            ident = f'id: {event_id}\n' if event_id else ''
            return f'{ident}event: {event_type}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n'.encode()

        async def body():
            try:
                yield b'retry: 3000\n\n'
                yield emit('hello', {'online': sum((await run_in_threadpool(km.hub.online)).values())})
                while True:
                    try:
                        event_type, data, _ts, event_id = await asyncio.wait_for(sub.queue.get(), 15)
                    except asyncio.TimeoutError:
                        yield b': ping\n\n'          # keeps proxies from idling the connection out
                        continue
                    if event_type == 'close':        # the account was suspended
                        return
                    yield emit(event_type, data, event_id)
                    # Re-check the session now and then so a logged-out tab stops receiving data.
                    if event_type == 'notification' or time.time() % 60 < 1:
                        if not await run_in_threadpool(_guarded, km, lambda: km.session_alive(sid)):
                            return
            finally:
                with anyio.CancelScope(shield=True):      # the client left, so this task is being cancelled: still free the slot
                    await km.hub.unsubscribe(sub)

        return StreamingResponse(body(), media_type='text/event-stream; charset=utf-8',
                                 headers={'Cache-Control': 'no-store', 'Connection': 'close', 'X-Accel-Buffering': 'no'})

    # --- the API: one router per route module, built from the @route registry
    routers: dict[str, APIRouter] = {}
    for (method, _rx, fn, auth, roles), pattern in zip(ROUTER.routes, ROUTER.patterns):
        module = fn.__module__.rsplit('.', 1)[-1]
        router = routers.setdefault(module, APIRouter(tags=[module]))
        router.add_api_route(to_path(pattern), make_endpoint(fn, auth, roles), methods=[method], response_class=Response)
    for router in routers.values():
        api.include_router(router)

    # --- everything else: unknown API paths, then the static app
    @api.api_route('/{rest:path}', methods=['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'TRACE'], include_in_schema=False)
    def fallback(request: Request):
        method, path = request.method, request.scope['path']
        if path.startswith('/api/'):
            found, allowed = ROUTER.match(method, path)
            if found is None and allowed:
                raise ApiError(405, 'method_not_allowed', 'Method not allowed.', headers={'Allow': ', '.join(sorted(set(allowed)))})
            raise ApiError(404, 'not_found', 'No such endpoint.')
        found = static_path(path) if km.cfg.serve_static and method in ('GET', 'HEAD') else None
        if not found:
            raise ApiError(404, 'not_found', 'Not found.')
        return static_response(found, request.headers)

    return Edge(api, km)
