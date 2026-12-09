"""Real-time push: a hub that fans events out to Server-Sent-Events connections.

Handlers never publish directly. They queue events while the request runs and the dispatcher
flushes them only after the handler succeeded (and so after its DB transaction committed) —
otherwise a client could be told "your offer changed" and re-read the old row.

Each open connection is an asyncio queue living on the server's event loop. Events are published from
worker threads (request handlers, scheduled jobs), so delivery hops onto the loop with call_soon_threadsafe.
"""
import asyncio
import threading
import time

MAX_STREAMS_PER_USER = 5
QUEUE_SIZE = 100


class Subscriber:
    """One open event stream. `push` only ever runs on the event loop thread."""

    def __init__(self, loop):
        self.loop = loop
        self.queue = asyncio.Queue(QUEUE_SIZE)

    def push(self, payload):
        try:
            self.queue.put_nowait(payload)
        except asyncio.QueueFull:     # a stuck client must not hold memory: drop its backlog and tell it to re-read
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(('resync', {}, time.time()))


class EventHub:
    def __init__(self):
        self._lock = threading.Lock()
        self._subs: dict[int, set] = {}      # user_id -> set of Subscribers
        self._roles: dict[int, str] = {}

    def subscribe(self, user_id: int, role: str, loop=None):
        """A new stream for this user, or None when they already have too many open."""
        with self._lock:
            subs = self._subs.setdefault(user_id, set())
            if len(subs) >= MAX_STREAMS_PER_USER:
                return None
            sub = Subscriber(loop or asyncio.get_running_loop())
            subs.add(sub)
            self._roles[user_id] = role
            return sub

    def unsubscribe(self, user_id: int, sub):
        with self._lock:
            subs = self._subs.get(user_id)
            if subs:
                subs.discard(sub)
                if not subs:
                    del self._subs[user_id]
                    self._roles.pop(user_id, None)

    def publish(self, event_type: str, data=None, user_id=None, role=None):
        """user_id=None broadcasts to everyone (optionally only to one role). Safe to call from any thread."""
        payload = (event_type, data or {}, time.time())
        with self._lock:
            targets = [self._subs.get(user_id, set())] if user_id is not None else [
                s for uid, s in self._subs.items() if role is None or self._roles.get(uid) == role]
            subscribers = [sub for group in targets for sub in group]
        for sub in subscribers:
            try:
                sub.loop.call_soon_threadsafe(sub.push, payload)
            except RuntimeError:             # the loop is closed: the server is shutting down
                pass

    def close_all(self):
        """Ends every open stream (the server is shutting down). Runs on the event loop thread."""
        self.publish('close')

    def online(self) -> dict:
        with self._lock:
            counts: dict[str, int] = {}
            for uid in self._subs:
                role = self._roles.get(uid, 'unknown')
                counts[role] = counts.get(role, 0) + 1
            return counts


# Events queued by the request currently running on this thread.
_pending = threading.local()


def queue_event(event_type, data=None, user_id=None, role=None):
    if not hasattr(_pending, 'items'):
        _pending.items = []
    _pending.items.append((event_type, data, user_id, role))


def take_events():
    items = getattr(_pending, 'items', [])
    _pending.items = []
    return items


def discard_events():
    _pending.items = []
