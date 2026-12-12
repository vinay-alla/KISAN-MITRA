"""The outbox: messages that must reach someone, written in the same transaction as the thing that made them.

Before, a push was queued after the request committed, so a crash in between lost it, and a push service that was down was
retried only three times. Now the row is committed together with the order or the alert it announces, and a worker delivers
it: `deliver_due` takes a few due rows at a time (leasing them, so two workers never take the same one), sends each, and on
a failure tries again later with a growing wait (1 min, 5 min, 30 min, 2 h, 6 h). After `outbox_max_attempts` failed tries the
row is set aside as `dead`, where an admin can see it (GET /api/admin/outbox) instead of it vanishing.

There is one row per push subscription, so a retry never sends again to a browser that already got the message.
Only web push exists today; the channel column leaves room for SMS or WhatsApp, which need approved templates first.
"""
import json

from . import webpush
from .util import now_ms

BACKOFF_S = (60, 300, 1800, 7200, 21600)        # wait after the 1st, 2nd, ... failed try
LEASE_MS = 5 * 60_000                           # a row taken by a worker that then dies becomes due again after this
KEEP_DONE_DAYS = 7                              # delivered rows are kept this long (for an admin looking into "did it go out?")
KEEP_DEAD_DAYS = 30


def enqueue_push(conn, user_id, message, dedupe=None):
    """Writes one outbox row for each push subscription of `user_id`. Call it inside the transaction that makes the news, so both
    are saved or neither is. `dedupe` makes a repeat of the same message a no-op. Returns the number of rows written."""
    from .events import queue_outbox_wakeup
    payload = json.dumps(message, ensure_ascii=False)
    written = 0
    now = now_ms()
    for sub in conn.execute('SELECT endpoint FROM push_subscriptions WHERE user_id = ?', (user_id,)).fetchall():
        written += conn.execute('INSERT INTO outbox(channel, user_id, endpoint, payload, dedupe_key, next_attempt_at, created_at) VALUES (?,?,?,?,?,?,?)'
                                ' ON CONFLICT DO NOTHING', ('push', user_id, sub['endpoint'], payload, dedupe, now, now)).rowcount
    if written:
        queue_outbox_wakeup()          # the request's dispatcher asks a worker to deliver as soon as the transaction has committed
    return written


def _claim(db, limit, now):
    """Takes up to `limit` due rows for this worker: counts the try and pushes the next due time out by the lease."""
    with db.transaction() as c:
        return c.execute(
            "UPDATE outbox SET attempts = attempts + 1, next_attempt_at = ? WHERE id IN"
            " (SELECT id FROM outbox WHERE status = 'pending' AND next_attempt_at <= ? ORDER BY id LIMIT ? FOR UPDATE SKIP LOCKED) RETURNING *",
            (now + LEASE_MS, now, limit)).fetchall()


def _finish(db, row, status, error=None, retry_in_s=None, now=None):
    now = now or now_ms()
    if retry_in_s is not None:
        db.write("UPDATE outbox SET next_attempt_at = ?, last_error = ? WHERE id = ?", (now + retry_in_s * 1000, error, row['id']))
    else:
        db.write('UPDATE outbox SET status = ?, last_error = ?, delivered_at = ? WHERE id = ?', (status, error, now if status == 'sent' else None, row['id']))


def deliver_one(app, row):
    """Tries one row. Returns what happened: 'sent', 'gone', 'dead' or 'retry'."""
    db, cfg = app.db, app.cfg
    sub = db.one('SELECT * FROM push_subscriptions WHERE endpoint = ?', (row['endpoint'],))
    if not sub:                                       # unsubscribed since the message was written
        _finish(db, row, 'gone', 'subscription was removed')
        return 'gone'
    if not webpush.enabled(cfg):
        _finish(db, row, 'dead', 'web push is not set up on this server')
        return 'dead'
    try:
        status = webpush.send(cfg, sub, json.loads(row['payload']))
    except ValueError as e:                           # a message too long to send: retrying cannot help
        _finish(db, row, 'dead', str(e))
        return 'dead'
    if 200 <= status < 300:
        _finish(db, row, 'sent')
        return 'sent'
    if status in (404, 410):                          # the browser dropped this subscription
        db.write('DELETE FROM push_subscriptions WHERE endpoint = ?', (row['endpoint'],))
        _finish(db, row, 'gone', f'push service answered {status}')
        return 'gone'
    error = 'push service could not be reached' if status == 0 else f'push service answered {status}'
    if status == 0 or status == 429 or status >= 500:    # worth another try
        if row['attempts'] >= cfg.outbox_max_attempts:
            _finish(db, row, 'dead', error)
            return 'dead'
        _finish(db, row, None, error, retry_in_s=BACKOFF_S[min(row['attempts'], len(BACKOFF_S)) - 1])
        return 'retry'
    _finish(db, row, 'dead', error)                   # 400, 401, 403 ...: the request itself is wrong, a repeat would be too
    return 'dead'


def deliver_due(app, limit=50):
    """Delivers what is due. Returns a count per outcome. Safe to run from several workers at once."""
    counts = {'sent': 0, 'gone': 0, 'dead': 0, 'retry': 0}
    for row in _claim(app.db, limit, now_ms()):
        try:
            counts[deliver_one(app, row)] += 1
        except Exception as e:                        # never let one bad row stop the others; it stays leased and is tried again
            _finish(app.db, row, None, f'{type(e).__name__}: {e}'[:300], retry_in_s=BACKOFF_S[0])
            counts['retry'] += 1
    return counts


def clean(db, now=None):
    now = now or now_ms()
    done = db.write("DELETE FROM outbox WHERE status IN ('sent', 'gone') AND created_at < ?", (now - KEEP_DONE_DAYS * 86_400_000,)).rowcount
    dead = db.write("DELETE FROM outbox WHERE status = 'dead' AND created_at < ?", (now - KEEP_DEAD_DAYS * 86_400_000,)).rowcount
    return done + dead


def summary(db):
    counts = {r['status']: r['n'] for r in db.all('SELECT status, COUNT(*) AS n FROM outbox GROUP BY status')}
    oldest = db.one("SELECT MIN(created_at) AS at FROM outbox WHERE status = 'pending'")
    return {'counts': {s: counts.get(s, 0) for s in ('pending', 'sent', 'gone', 'dead')}, 'oldestPending': oldest['at'] if oldest else None}
