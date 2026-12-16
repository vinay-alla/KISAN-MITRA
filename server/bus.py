"""Redis: live events, rate limits and a small cache, shared by every server and worker process.

Everything that used to live in one process's memory and was wrong, lost or doubled with two instances:

- `EventHub`    events go into a Redis Stream (`XADD`); every server instance reads the stream and hands each event to
                the live connections it holds. Any process can publish, so a worker can tell a farmer about a bid.
                The stream also lets a client that reconnects ask for what it missed (`?last=<id>`).
- `RateLimiter` the sliding-window limiter, with its counters in Redis so the limit is per address, not per instance.
- `Cache`       short-lived copies of answers from outside services.

Redis is only a courier and a counter. The database holds the truth: a lost event costs a client one re-read, and
when Redis is unreachable the server keeps answering requests (events are dropped and logged; rate limits fall back
to each instance's own memory, which is stricter in total but never lets a flood through).
"""
import asyncio
import json
import re
import sys
import threading
import time
import uuid

import redis
import redis.asyncio as aredis
from redis.exceptions import RedisError

from .security import RateLimiter as LocalRateLimiter

STREAM_MAXLEN = 10_000          # events kept for clients that reconnect; older ones are trimmed (approximately)
MAX_STREAMS_PER_USER = 5        # live connections per account, over all instances together
QUEUE_SIZE = 100                # events waiting for one slow client before it is told to re-read
LIVE_TTL_S = 60                 # a connection that stops sending heartbeats counts as gone after this
HEARTBEAT_S = 20
REPLAY_LIMIT = 500              # more missed events than this: tell the client to re-read instead of replaying
ROLES = ('farmer', 'buyer', 'fpo_operator')
_STREAM_ID = re.compile(r'^\d{1,16}-\d{1,10}$')


def connect(url: str, **options):
    """A synchronous client. Values come back as text."""
    return redis.Redis.from_url(url, decode_responses=True, socket_timeout=3, socket_connect_timeout=3, health_check_interval=30, **options)


def connect_async(url: str):
    return aredis.Redis.from_url(url, decode_responses=True, socket_timeout=15, socket_connect_timeout=3, health_check_interval=30)


def valid_stream_id(value) -> bool:
    return isinstance(value, str) and bool(_STREAM_ID.match(value))


def id_after(a: str, b: str) -> bool:
    """True if stream id `a` comes after `b`."""
    (am, asq), (bm, bsq) = (tuple(int(x) for x in v.split('-')) for v in (a, b))
    return (am, asq) > (bm, bsq)


class Breaker:
    """After Redis fails, stay away from it for a few seconds, so a dead Redis costs each request nothing instead of a
    connection timeout, and a flapping one is not hammered. The caller uses its fallback while it is open."""

    def __init__(self, pause_s=5.0):
        self.pause_s, self._until = pause_s, 0.0

    @property
    def open(self) -> bool:
        return time.monotonic() < self._until

    def trip(self):
        self._until = time.monotonic() + self.pause_s

    def reset(self):
        self._until = 0.0


def _report(quiet, what, error):
    if not quiet:
        print(f'redis: {what}: {error}', file=sys.stderr)


# ------------------------------------------------------------------ live events

# Counts a connection against the account's limit, over all instances. Time comes from Redis, so clocks do not matter.
_ADMIT = """
local t = redis.call('TIME')
local now = tonumber(t[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, now)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) then return 0 end
redis.call('ZADD', KEYS[1], now + tonumber(ARGV[3]), ARGV[1])
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[3]) * 2)
return 1
"""


class Subscriber:
    """One open event stream. Everything except `put` runs on the event loop thread."""

    def __init__(self, loop, user_id, role, conn_id):
        self.loop, self.user_id, self.role, self.conn_id = loop, user_id, role, conn_id
        self.queue = asyncio.Queue(QUEUE_SIZE)
        self.held = []              # live events that arrive while missed ones are being replayed

    def wants(self, user_id, role) -> bool:
        if user_id is not None:
            return user_id == self.user_id
        return role is None or role == self.role

    def push(self, item):
        if self.held is not None:
            self.held.append(item)
        else:
            self._put(item)

    def _put(self, item):
        try:
            self.queue.put_nowait(item)
        except asyncio.QueueFull:   # a stuck client must not hold memory: drop its backlog and tell it to re-read
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(('resync', {}, time.time(), None))

    def release(self, replayed):
        """Missed events first, then whatever arrived live meanwhile (minus what the replay already covered)."""
        newest = None
        for item in replayed:
            self._put(item)
            newest = item[3]
        for item in self.held:
            if newest is None or item[3] is None or id_after(item[3], newest):
                self._put(item)
        self.held = None


class EventHub:
    def __init__(self, url: str, prefix: str = 'km:', quiet=False):
        self.url, self.prefix, self.quiet = url, prefix, quiet
        self.redis = connect(url)                    # used from worker threads (publish, online)
        self.aredis = None                           # used on the event loop (subscribe, reading), made in start()
        self.stream = prefix + 'events'
        self._lock = threading.Lock()
        self._subs: set[Subscriber] = set()
        self._tasks: list = []
        self._admit = self.redis.register_script(_ADMIT)
        self._aadmit = None
        self.degraded = False
        self.breaker = Breaker()

    # -- publishing (any thread, any process) ---------------------------------
    def publish(self, event_type: str, data=None, user_id=None, role=None):
        """user_id=None broadcasts to everyone (optionally only to one role)."""
        fields = {'t': event_type, 'd': json.dumps(data or {}, ensure_ascii=False), 'ts': repr(time.time())}
        if user_id is not None:
            fields['u'] = str(user_id)
        if role is not None:
            fields['r'] = role
        if self.breaker.open:
            return
        try:
            self.redis.xadd(self.stream, fields, maxlen=STREAM_MAXLEN, approximate=True)
        except RedisError as e:             # the database is the truth: clients re-read when they reconnect
            self.breaker.trip()
            _report(self.quiet, 'event not published', e)

    # -- the reader and heartbeat (event loop) --------------------------------
    async def start(self):
        self.aredis = connect_async(self.url)
        self._aadmit = self.aredis.register_script(_ADMIT)
        loop = asyncio.get_running_loop()
        self._tasks = [loop.create_task(self._read()), loop.create_task(self._beat())]

    async def stop(self):
        # Python 3.11 can lose a cancellation that arrives just as a timed wait inside the task completes (fixed in 3.12), and the reader's loop
        # would then run for ever with stop() waiting on it. So ask again until each task has really ended.
        for task in self._tasks:
            while not task.done():
                task.cancel()
                await asyncio.wait([task], timeout=0.5)
            if not task.cancelled():
                task.exception()                # seen, so asyncio does not report it as never retrieved
        if self.aredis:
            await self.aredis.aclose()
            self.aredis = None

    async def _newest_id(self):
        newest = await self.aredis.xrevrange(self.stream, count=1)
        return newest[0][0] if newest else '0-0'

    async def _read(self):
        last = None
        while True:
            try:
                if last is None:
                    last = await self._newest_id()
                    if self.degraded:           # events were missed while Redis was away: everyone re-reads
                        self.degraded = False
                        self._fan_out([('resync', {}, time.time(), None)], None, None)
                reply = await self.aredis.xread({self.stream: last}, block=5000, count=100)
            except asyncio.CancelledError:
                raise
            except (RedisError, OSError) as e:
                self.degraded, last = True, None
                _report(self.quiet, 'reader will retry', e)
                await asyncio.sleep(1)
                continue
            for _name, entries in reply or []:
                for entry_id, fields in entries:
                    last = entry_id
                    self._deliver(entry_id, fields)

    def _deliver(self, entry_id, fields):
        try:
            data = json.loads(fields.get('d') or '{}')
        except ValueError:
            return
        user_id = int(fields['u']) if fields.get('u', '').isdigit() else None
        role = fields.get('r')
        item = (fields.get('t', 'message'), data, float(fields.get('ts') or time.time()), entry_id)
        self._fan_out([item], user_id, role)

    def _fan_out(self, items, user_id, role):
        with self._lock:
            targets = [s for s in self._subs if s.wants(user_id, role)]
        for sub in targets:
            for item in items:
                sub.push(item)

    async def _beat(self):
        while True:
            await asyncio.sleep(HEARTBEAT_S)
            try:
                with self._lock:
                    mine = list(self._subs)
                if not mine:
                    continue
                now = int((await self.aredis.time())[0])
                pipe = self.aredis.pipeline(transaction=False)
                for sub in mine:
                    pipe.zadd(f'{self.prefix}conn:{sub.user_id}', {sub.conn_id: now + LIVE_TTL_S})
                    pipe.zadd(f'{self.prefix}online:{sub.role}', {str(sub.user_id): now + LIVE_TTL_S})
                await pipe.execute()
            except asyncio.CancelledError:
                raise
            except (RedisError, OSError) as e:
                _report(self.quiet, 'heartbeat failed', e)

    # -- connections -----------------------------------------------------------
    async def subscribe(self, user_id: int, role: str, last=None):
        """A new stream for this user, or None when they already have too many open (over all instances)."""
        conn_id = uuid.uuid4().hex
        try:
            admitted = await self._aadmit(keys=[f'{self.prefix}conn:{user_id}'], args=[conn_id, MAX_STREAMS_PER_USER, LIVE_TTL_S])
            if not admitted:
                return None
            now = int((await self.aredis.time())[0])
            await self.aredis.zadd(f'{self.prefix}online:{role}', {str(user_id): now + LIVE_TTL_S})
        except (RedisError, OSError) as e:          # cannot count: allow it rather than lock a farmer out
            _report(self.quiet, 'could not count the connection', e)
        sub = Subscriber(asyncio.get_running_loop(), user_id, role, conn_id)
        with self._lock:
            self._subs.add(sub)
        sub.release(await self._missed(sub, last) if valid_stream_id(last) else [])
        return sub

    async def _missed(self, sub, last):
        """What this connection missed since stream id `last`, oldest first. Too much, or Redis trouble: re-read instead."""
        try:
            found = await self.aredis.xrange(self.stream, min=f'({last}', max='+', count=REPLAY_LIMIT + 1)
        except (RedisError, OSError) as e:
            _report(self.quiet, 'could not replay', e)
            return [('resync', {}, time.time(), None)]
        if len(found) > REPLAY_LIMIT:
            return [('resync', {}, time.time(), None)]
        missed = []
        for entry_id, fields in found:
            if not sub.wants(int(fields['u']) if fields.get('u', '').isdigit() else None, fields.get('r')):
                continue
            try:
                missed.append((fields.get('t', 'message'), json.loads(fields.get('d') or '{}'), float(fields.get('ts') or time.time()), entry_id))
            except ValueError:
                continue
        return missed

    async def unsubscribe(self, sub):
        with self._lock:
            self._subs.discard(sub)
        try:
            await self.aredis.zrem(f'{self.prefix}conn:{sub.user_id}', sub.conn_id)
            if not await self.aredis.zcard(f'{self.prefix}conn:{sub.user_id}'):
                await self.aredis.zrem(f'{self.prefix}online:{sub.role}', str(sub.user_id))
        except (RedisError, OSError, RuntimeError) as e:
            _report(self.quiet, 'could not release the connection', e)

    def online(self) -> dict:
        """{role: people with a live connection somewhere}."""
        if self.breaker.open:
            return {}
        try:
            now = int(self.redis.time()[0])
            pipe = self.redis.pipeline(transaction=False)
            for role in ROLES:
                pipe.zremrangebyscore(f'{self.prefix}online:{role}', 0, now)
                pipe.zcard(f'{self.prefix}online:{role}')
            counts = pipe.execute()[1::2]
        except RedisError as e:
            self.breaker.trip()
            _report(self.quiet, 'online count unavailable', e)
            return {}
        return {role: n for role, n in zip(ROLES, counts) if n}

    def close_all(self):
        """Ends every stream this instance holds (it is shutting down). Runs on the event loop thread."""
        self._fan_out([('close', {}, time.time(), None)], None, None)

    def ping(self):
        self.redis.ping()


# ------------------------------------------------------------------ rate limits

# Sliding window per key. Time comes from Redis, so instances need not agree on the clock.
_BLOCKED = """
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, now - tonumber(ARGV[2]))
if redis.call('ZCARD', KEYS[1]) < tonumber(ARGV[1]) then return 0 end
local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
return math.max(1, math.floor(tonumber(oldest[2]) + tonumber(ARGV[2]) - now) + 1)
"""
_HIT = """
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, now - tonumber(ARGV[1]))
redis.call('ZADD', KEYS[1], now, ARGV[2])
redis.call('EXPIRE', KEYS[1], math.ceil(tonumber(ARGV[1])) + 1)
return 1
"""


class RateLimiter:
    """Same three calls as security.RateLimiter. Falls back to this process's own counters if Redis is unreachable."""

    def __init__(self, client, prefix: str = 'km:', quiet=False):
        self.redis, self.prefix, self.quiet = client, prefix + 'limit:', quiet
        self._blocked, self._hit = client.register_script(_BLOCKED), client.register_script(_HIT)
        self._local = LocalRateLimiter()
        self._told = 0.0
        self.breaker = Breaker()

    def _down(self, error):
        self.breaker.trip()
        if time.time() - self._told > 60:
            self._told = time.time()
            _report(self.quiet, 'rate limits are using this process only', error)

    def blocked_for(self, key: str, limit: int, window: int) -> int:
        if self.breaker.open:
            return self._local.blocked_for(key, limit, window)
        try:
            return int(self._blocked(keys=[self.prefix + key], args=[limit, window]))
        except RedisError as e:
            self._down(e)
            return self._local.blocked_for(key, limit, window)

    def hit(self, key: str, window: int):
        if self.breaker.open:
            return self._local.hit(key, window)
        try:
            self._hit(keys=[self.prefix + key], args=[window, uuid.uuid4().hex[:16]])
        except RedisError as e:
            self._down(e)
            self._local.hit(key, window)

    def clear(self, key: str):
        self._local.clear(key)
        if self.breaker.open:
            return
        try:
            self.redis.delete(self.prefix + key)
        except RedisError as e:
            self._down(e)


# ------------------------------------------------------------------ cache

class Cache:
    """Short-lived copies of what outside services answered. A miss is always safe."""

    def __init__(self, client, prefix: str = 'km:', quiet=False):
        self.redis, self.prefix, self.quiet = client, prefix + 'cache:', quiet
        self.breaker = Breaker()

    def get(self, key: str):
        if self.breaker.open:
            return None
        try:
            return self.redis.get(self.prefix + key)
        except RedisError as e:
            self.breaker.trip()
            _report(self.quiet, 'cache read failed', e)
            return None

    def clear(self):
        """Forgets everything (tests; or after the upstream data changed)."""
        try:
            for key in self.redis.scan_iter(self.prefix + '*'):
                self.redis.delete(key)
        except RedisError as e:
            _report(self.quiet, 'cache clear failed', e)

    def set(self, key: str, value: str, ttl_s: int):
        if self.breaker.open:
            return
        try:
            self.redis.set(self.prefix + key, value, ex=max(1, int(ttl_s)))
        except RedisError as e:
            self.breaker.trip()
            _report(self.quiet, 'cache write failed', e)
