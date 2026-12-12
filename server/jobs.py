"""Background jobs. Plain functions that a worker process runs; the scheduler (scheduler.py) says when.

Every job is safe to run twice: contract sweeping takes row locks, prices are stored with ON CONFLICT, the cleanups
only delete what is already past its time, and a push goes to one subscription per job. A job that raises is retried
with back-off by the queue (see `RETRY`); after that it stays in the failed-job list for someone to look at.

Each takes an optional `app` so tests can run a job in their own process; a worker leaves it out and gets its own.
"""
import threading
import time

from . import alerts, contracts, files, forecasts, payments, webpush
from .config import Config
from . import outbox
from .events import discard_events, take_events, take_outbox_wakeup
from .seed import reset_demo_data
from .util import now_ms

DAY_MS = 86_400_000
SESSION_GRACE_MS = DAY_MS            # an expired session row is kept this long before it is deleted

_app = None
_lock = threading.Lock()


def use_application(app):
    """Run jobs against this application instead of making one from the environment (tests)."""
    global _app
    _app = app


def application():
    """The application context of this worker process, made on first use."""
    global _app
    with _lock:
        if _app is None:
            from .app import App
            _app = App(Config(), role='worker')
        return _app


def _run(app, work):
    """Runs `work(app)`. With no `app` this is a worker process: use its own application and give its database
    connection back afterwards. With one, the caller owns it (tests, or a job run inline inside a request)."""
    own = app is None
    app = app or application()
    try:
        result = work(app)
        if own or app.role == 'worker':
            for event in take_events():      # nothing is serving a request, so events queued by the work are published here
                app.hub.publish(*event)
            if take_outbox_wakeup():
                app.enqueue('deliver_outbox')
        return result
    except BaseException:
        if own:
            discard_events()
        raise
    finally:
        if own:
            app.db.release()


def price_check(app=None):
    """Fetch today's prices (when there is a key), then evaluate every price alert."""
    return _run(app, alerts.check_once)


def contract_sweep(app=None):
    """Expire, open and settle forward contracts whose time has come."""
    return _run(app, lambda a: contracts.sweep(a.db))


def load_forecasts(app=None):
    """Store the forecast file if it is new (see forecasts.py). Returns what happened."""
    return _run(app, lambda a: forecasts.import_file(a.db, a.cfg.forecast_path))


def clean_sessions(app=None):
    """Delete sessions that expired more than a day ago (and phone codes that did). Returns how many sessions."""
    def work(a):
        a.db.write('DELETE FROM otp_codes WHERE expires_at < ?', (now_ms() - SESSION_GRACE_MS,))
        return a.db.write('DELETE FROM sessions WHERE expires_at < ?', (now_ms() - SESSION_GRACE_MS,)).rowcount
    return _run(app, work)


def clean_notifications(app=None):
    """Delete notifications older than KM_NOTIFICATION_KEEP_DAYS. Returns how many."""
    def work(a):
        cutoff = now_ms() - a.cfg.notification_keep_days * DAY_MS
        outbox.clean(a.db)
        return a.db.write('DELETE FROM notifications WHERE created_at < ?', (cutoff,)).rowcount
    return _run(app, work)


def deliver_outbox(app=None):
    """Send the messages in the outbox that are due (push notifications), retrying failures later. Returns a count per outcome."""
    def deliver(a):
        return outbox.deliver_due(a)
    return _run(app, deliver)


def reconcile_payments(app=None):
    """Ask Razorpay about advance payments whose notification never arrived; close ones nobody paid. Returns counts."""
    return _run(app, lambda a: payments.reconcile(a))


def clean_files(app=None):
    """Delete stored files nothing refers to, and bucket objects with no row. Returns (files, objects) removed."""
    return _run(app, lambda a: files.clean(a))


def migrate_files(app=None):
    """Move pictures and documents still stored in database rows into the bucket (does nothing without object storage)."""
    return _run(app, lambda a: files.migrate(a))


def reset_demo(app=None):
    """Put the shared demo accounts back to their starting state (demo mode only)."""
    return _run(app, lambda a: reset_demo_data(a.db) if a.cfg.demo_mode else None)


# What the scheduler runs, and how often: (name, dotted path, seconds between runs, or None when it is switched off).
def schedule(cfg):
    every = lambda minutes: max(60, int(minutes * 60)) if minutes and minutes > 0 else None      # noqa: E731   (whole seconds, at least a minute)
    return [
        ('price_check', 'server.jobs.price_check', every(cfg.price_check_minutes)),
        ('contract_sweep', 'server.jobs.contract_sweep', every(cfg.contract_sweep_minutes)),
        ('load_forecasts', 'server.jobs.load_forecasts', 6 * 3600),
        ('deliver_outbox', 'server.jobs.deliver_outbox', 60),
        ('clean_sessions', 'server.jobs.clean_sessions', 6 * 3600),
        ('clean_notifications', 'server.jobs.clean_notifications', 24 * 3600),
        ('reconcile_payments', 'server.jobs.reconcile_payments', 600 if cfg.payments_enabled else None),
        ('clean_files', 'server.jobs.clean_files', 6 * 3600 if cfg.storage_enabled else None),
        ('migrate_files', 'server.jobs.migrate_files', 3600 if cfg.storage_enabled else None),
        ('reset_demo', 'server.jobs.reset_demo', max(3600, int(cfg.demo_reset_hours * 3600)) if cfg.demo_mode and cfg.demo_reset_hours > 0 else None),
    ]
