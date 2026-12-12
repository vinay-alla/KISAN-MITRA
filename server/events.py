"""Events a request wants to publish.

Handlers never publish directly. They queue events while the request runs and the dispatcher flushes them only
after the handler succeeded (and so after its DB transaction committed), otherwise a client could be told "your
offer changed" and re-read the old row. The queue is per thread: one request, one thread.

Publishing and delivery are in bus.py (Redis Streams), so a server or a worker process can publish and every
server instance delivers to the connections it holds.
"""
import threading


# Events queued by the request currently running on this thread.
_pending = threading.local()


def queue_event(event_type, data=None, user_id=None, role=None):
    if not hasattr(_pending, 'items'):
        _pending.items = []
    _pending.items.append((event_type, data, user_id, role))


def queue_outbox_wakeup():
    """Remember that this request wrote outbox rows, so a worker is asked to deliver them once the transaction has committed."""
    _pending.outbox = True


def take_outbox_wakeup():
    woke = getattr(_pending, 'outbox', False)
    _pending.outbox = False
    return woke


def take_events():
    items = getattr(_pending, 'items', [])
    _pending.items = []
    return items


def discard_events():
    _pending.items = []
    _pending.outbox = False
