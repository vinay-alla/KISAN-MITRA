"""The application: shared state (database, signer, limiter, event hub), authentication, and the server entry points.

The HTTP layer is FastAPI (server/web.py); uvicorn runs it.
"""
import secrets
import socket
import sys
import threading

import uvicorn

from .protocol import Protocol
from .queueing import job_queue
from . import admin, envfile, alerts, bus, contracts, forecasts, jobs, queueing, webpush, settings_check, routes_admin, routes_ai, routes_alerts, routes_auth, routes_chat, routes_community, routes_contracts, routes_crop, routes_earnings, routes_forecast, routes_mandi, routes_market, routes_files, routes_kyc_docs, routes_otp, routes_payments, routes_prices, routes_privacy, routes_second_factor, sessions  # noqa: F401  (importing registers the routes)
from .config import Config
from .core import Ctx, admin_ok, is_admin, suspension
from .db import Database
from .files import FileStore
from .events import discard_events, take_events, take_outbox_wakeup
from .security import TokenSigner, hash_password
from .seed import remove_demo_users, remove_sample_catalogue, seed_catalogue, seed_demo_users
from .util import ApiError, now_ms
from .vault import Vault, missing_keys
from .web import build_asgi


class App:
    def __init__(self, cfg: Config | None = None, role='server'):
        """`role` is 'server' (answers requests) or 'worker' (runs jobs). Neither runs background threads: the scheduler
        and the workers (scheduler.py, worker.py) do the periodic work, so it happens once however many servers run."""
        self.cfg = cfg or Config()
        self.role = role
        self.queue = None            # made on first use
        if not self.cfg.database_url:
            raise SystemExit('KM_DATABASE_URL is not set. Example: postgresql+psycopg://user:password@localhost:5432/kisan_mitra')
        if not self.cfg.redis_url:
            raise SystemExit('KM_REDIS_URL is not set. Example: redis://localhost:6379/0')
        self.db = Database(self.cfg.database_url, schema=self.cfg.db_schema, pool_size=self.cfg.db_pool, max_overflow=self.cfg.db_pool * 2)
        # Without KM_SECRET the secret is made once and kept in the database, so every instance signs and checks the same way.
        # A worker never signs or checks a token, so it must not be the one to create it.
        secret = self.cfg.secret or (self.db.get_or_create_meta('signing_secret', lambda: secrets.token_hex(32)) if role == 'server' else 'unused')
        self.signer = TokenSigner(secret)
        self.vault = Vault.open(self.cfg, self.db) if role == 'server' else None
        lost = missing_keys(self.db, self.vault) if self.vault else {}
        if lost:
            raise SystemExit('Some stored values were encrypted with keys that are not in KM_DATA_KEYS: '
                             + ', '.join(f'key {k} ({n} values)' for k, n in lost.items()) + '. Put the old key back, after the new one (docs/SECURITY.md).')
        self.hub = bus.EventHub(self.cfg.redis_url, self.cfg.redis_prefix, quiet=self.cfg.quiet)
        self.limiter = bus.RateLimiter(self.hub.redis, self.cfg.redis_prefix, quiet=self.cfg.quiet)
        self.cache = bus.Cache(self.hub.redis, self.cfg.redis_prefix, quiet=self.cfg.quiet)
        self.activity = admin.ActivityLog(self.db)
        self.files = FileStore(self.cfg, self.signer) if self.cfg.storage_enabled else None      # pictures and documents; None = kept in the database
        self.dummy_hash = hash_password('not-a-real-password')
        if role == 'server':
            forecasts.import_file(self.db, self.cfg.forecast_path)      # the shipped file, stored once (see forecasts.py)
            if self.cfg.demo_mode:
                seed_catalogue(self.db)
                seed_demo_users(self.db)
            else:
                remove_sample_catalogue(self.db)
                remove_demo_users(self.db)
        self.db.release()          # the starting thread does not keep a connection

    def close(self):
        self.db.close()
        self.hub.redis.close()

    # -- background jobs -------------------------------------------------------
    def enqueue(self, name, *args):
        """Puts `jobs.<name>(*args)` on the queue for a worker. Inline mode (tests, one-box setups) runs it here instead,
        and a failure is only reported: there is nobody to retry it."""
        if self.cfg.jobs_inline:
            try:
                getattr(jobs, name)(*args, app=self)
            except Exception as e:
                if not self.cfg.quiet:
                    print(f'job {name} failed: {e}', file=sys.stderr)
            return
        if self.queue is None:
            self.queue = job_queue(self.cfg)
        try:
            self.queue.enqueue(queueing.JOB_PATH + name, *args, retry=queueing.RETRY, job_timeout=300, result_ttl=60, failure_ttl=7 * 86400)
        except Exception as e:             # Redis away: the push is lost, the notification itself is in the database
            if not self.cfg.quiet:
                print(f'job {name} not queued: {e}', file=sys.stderr)

    # -- authentication ---------------------------------------------------
    def authenticate(self, ctx: Ctx):
        header = ctx.headers.get('authorization', '')
        if header.lower().startswith('bearer '):
            raw = header[7:].strip()
        else:       # a browser signed in by cookie (see sessions.py)
            raw = sessions.parse_cookies(ctx.headers.get('cookie', '')).get(sessions.COOKIE, '')
            ctx.via_cookie = bool(raw)
        if not raw:
            raise ApiError(401, 'unauthenticated', 'Sign in to continue.')
        payload = self.signer.verify(raw)
        if not payload:
            raise ApiError(401, 'invalid_token', 'Your session has expired. Please sign in again.')
        sess = self.db.one('SELECT * FROM sessions WHERE id = ?', (payload.get('jti'),))
        if not sess or sess['expires_at'] < now_ms() or sess['user_id'] != payload.get('sub'):
            raise ApiError(401, 'invalid_token', 'Your session has expired. Please sign in again.')
        user = self.db.one('SELECT * FROM users WHERE id = ?', (sess['user_id'],))
        if not user or user['deleted_at']:
            raise ApiError(401, 'invalid_token', 'Account no longer exists.')
        banned = suspension(self.db.conn(), user['id'])      # before "revoked", so they are told why
        if banned:
            raise admin.suspended_error(banned)
        if sess['revoked']:
            raise ApiError(401, 'invalid_token', 'Your session has expired. Please sign in again.')
        if ctx.via_cookie:
            sessions.check_csrf(ctx, sess['id'])
        ctx.user, ctx.session_id = user, sess['id']
        self.activity.seen(user['id'])

    def require_admin(self, ctx: Ctx):
        """A valid X-Admin-Key (scripts, price feeds), or a signed-in account that has the admin role."""
        if ctx.headers.get('x-admin-key'):
            bucket = f'adminkey|{ctx.ip}'
            wait = self.limiter.blocked_for(bucket, 10, 600)
            if wait:
                raise ApiError(429, 'rate_limited', 'Too many wrong admin keys. Try again later.', headers={'Retry-After': str(wait)})
            if admin_ok(ctx):
                return
            self.limiter.hit(bucket, 600)
        self.require_admin_session(ctx)
        routes_second_factor.check(ctx)

    def require_admin_session(self, ctx: Ctx):
        """A signed-in admin, whether or not they have shown the second step yet."""
        self.authenticate(ctx)
        if not is_admin(self.db.conn(), ctx.user['id']):
            bucket = f"admindenied|{ctx.user['id']}"
            if not self.limiter.blocked_for(bucket, 20, 3600):      # a script hammering it must not fill the log
                self.limiter.hit(bucket, 3600)
                admin.finish_entry(self.db, admin.start_entry(ctx, 'refused'), ctx, 'denied')
            raise ApiError(403, 'forbidden', 'Only an admin can do this.')

    # -- running a route -----------------------------------------------------
    def invoke(self, fn, ctx: Ctx, auth):
        """Runs a route function after its guard has passed. Returns (status, payload)."""
        entry = None
        if auth in ('admin', 'admin_session') and (ctx.method != 'GET' or getattr(fn, 'sensitive', False)):
            # Written before the action runs, so nothing an admin does can happen without a trace.
            entry = admin.start_entry(ctx, fn.__name__)
        try:
            result = fn(ctx)
        except BaseException as e:
            discard_events()          # nothing committed, so nothing to announce
            if entry:
                admin.finish_entry(self.db, entry, ctx, e.code if isinstance(e, ApiError) else 'error')
            raise
        if entry:
            admin.finish_entry(self.db, entry, ctx, 'ok')
        self._publish(ctx)
        status = 200
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], int):
            status, result = result
        return status, result

    def _publish(self, ctx: Ctx):
        for event_type, data, user_id, role in take_events():
            self.hub.publish(event_type, data, user_id=user_id, role=role)
        if take_outbox_wakeup():
            self.enqueue('deliver_outbox')          # the rows are committed; a worker takes them now (the scheduler is the safety net)
        if ctx.method == 'GET':
            return
        # Broadcast "something you may be looking at changed" hints; clients re-read via /api/sync.
        if ctx.path.startswith(('/api/lots', '/api/offers')):
            self.hub.publish('market', {}, role='buyer')
        elif ctx.path.startswith('/api/pools'):
            self.hub.publish('pools', {})
        elif ctx.path.startswith('/api/trips'):
            self.hub.publish('trips', {})

    # -- live stream ---------------------------------------------------------
    def stream_user(self, ticket):
        """(user row, session id) for a stream ticket, or an error."""
        payload = self.signer.verify(ticket)
        if not payload or payload.get('typ') != 'stream':
            raise ApiError(401, 'invalid_ticket', 'Stream ticket is missing or expired.')
        sess = self.db.one('SELECT * FROM sessions WHERE id = ?', (payload.get('sid'),))
        user = self.db.one('SELECT id, role FROM users WHERE id = ? AND deleted_at IS NULL', (payload.get('sub'),))
        if not sess or sess['revoked'] or sess['expires_at'] < now_ms() or not user or suspension(self.db.conn(), user['id']):
            raise ApiError(401, 'invalid_ticket', 'Session is no longer valid.')
        return user, payload.get('sid')

    def session_alive(self, sid) -> bool:
        s = self.db.one('SELECT revoked, expires_at FROM sessions WHERE id = ?', (sid,))
        return bool(s) and not s['revoked'] and s['expires_at'] >= now_ms()


class _Server(uvicorn.Server):
    """uvicorn's server, which first tells every open stream to end so a shutdown does not wait for them."""
    hub = None

    async def shutdown(self, sockets=None):
        if self.hub:
            self.hub.close_all()
        await super().shutdown(sockets)


class Httpd:
    """A running server: the same small interface the tests and scripts already use (serve_forever, shutdown, ...)."""
    daemon_threads = True              # kept for callers that still set it

    def __init__(self, app: App, host: str, port: int):
        self.app = app
        family = socket.AF_INET6 if ':' in host else socket.AF_INET
        self._sock = socket.socket(family, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((host, port))
        self._sock.listen(2048)          # from now on a connection waits in the queue, instead of being refused, until the server has finished starting
        self.server_address = self._sock.getsockname()
        config = uvicorn.Config(build_asgi(app), log_level='warning', access_log=False, proxy_headers=False, server_header=False,
                                http=Protocol, timeout_keep_alive=30, timeout_graceful_shutdown=2, ws='none', lifespan='on')
        self._server = _Server(config)
        self._server.hub = app.hub
        self._done = threading.Event()

    def serve_forever(self):
        try:
            self._server.run(sockets=[self._sock])
        finally:
            self._done.set()

    def shutdown(self):
        self._server.should_exit = True
        self._done.wait(15)

    def server_close(self):
        try:
            self._sock.close()
        except OSError:
            pass


def create_server(cfg: Config | None = None, host='127.0.0.1', port=8800) -> Httpd:
    return Httpd(App(cfg), host, port)


def serve(host='127.0.0.1', port=8800):
    envfile.load()                       # a local .env fills in what the environment does not already set
    cfg = Config()
    settings_check.enforce(cfg)          # before anything is opened: an unsafe combination stops the process with a list of what to change
    httpd = Httpd(App(cfg), host, port)
    app = httpd.app
    print(f'Kisan Mitra on http://{host}:{httpd.server_address[1]}  (db: {app.db.engine.url.render_as_string(hide_password=True)})')
    print('  demo mode: ' + ('ON — demo accounts seeded (password demo123)' if app.cfg.demo_mode else 'off'))
    print('  live mandi prices: ' + ('enabled' if app.cfg.mandi_api_key else 'disabled (set DATA_GOV_IN_API_KEY)'))
    if app.cfg.admin_key:
        print('  admin API: enabled')
    print('  web push: ' + ('enabled' if webpush.enabled(app.cfg) else 'disabled (set KM_VAPID_* and install requirements-push.txt)'))
    if app.cfg.demo_mode and host not in ('127.0.0.1', 'localhost', '::1'):
        print('  WARNING: demo mode is on while listening on a public interface — set KM_DEMO_MODE=0 for real users.')
    if app.cfg.ai_key:
        print(f'  AI assistant: enabled ({app.cfg.ai_model})')
    try:
        httpd.serve_forever()           # uvicorn handles Ctrl-C and SIGTERM (docker stop, platform restarts)
    finally:
        print('Shutting down.')
        httpd.server_close()
        app.close()
