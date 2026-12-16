"""The Redis layer: events, rate limits, the cache, and what happens when Redis is not there."""
import asyncio
import time
import unittest

from server import bus
from server.tests.testdb import TestSchema, clear_redis


class Limits(unittest.TestCase):
    def setUp(self):
        self.schema = TestSchema.__new__(TestSchema)            # only the Redis half of a schema is needed here
        self.prefix = f'bus_{time.time_ns()}:'
        self.url = 'redis://127.0.0.1:6379/0'
        self.client = bus.connect(self.url)
        self.addCleanup(clear_redis, self.url, self.prefix)
        self.addCleanup(self.client.close)
        self.limiter = bus.RateLimiter(self.client, self.prefix, quiet=True)

    def test_allows_up_to_the_limit_then_blocks_with_a_wait(self):
        for _ in range(3):
            self.assertEqual(self.limiter.blocked_for('k', 3, 60), 0)
            self.limiter.hit('k', 60)
        wait = self.limiter.blocked_for('k', 3, 60)
        self.assertTrue(1 <= wait <= 61, wait)

    def test_keys_are_independent(self):
        for _ in range(3):
            self.limiter.hit('a', 60)
        self.assertGreater(self.limiter.blocked_for('a', 3, 60), 0)
        self.assertEqual(self.limiter.blocked_for('b', 3, 60), 0)

    def test_the_window_slides(self):
        self.limiter.hit('k', 1)
        self.limiter.hit('k', 1)
        self.assertGreater(self.limiter.blocked_for('k', 2, 1), 0)
        time.sleep(1.2)
        self.assertEqual(self.limiter.blocked_for('k', 2, 1), 0)

    def test_clear_forgets_the_key(self):
        for _ in range(2):
            self.limiter.hit('k', 60)
        self.limiter.clear('k')
        self.assertEqual(self.limiter.blocked_for('k', 2, 60), 0)

    def test_two_limiters_on_the_same_redis_share_their_counts(self):
        other = bus.RateLimiter(bus.connect(self.url), self.prefix, quiet=True)
        self.limiter.hit('k', 60)
        other.hit('k', 60)
        self.assertGreater(self.limiter.blocked_for('k', 2, 60), 0)

    def test_old_hits_expire_from_redis_on_their_own(self):
        self.limiter.hit('k', 60)
        ttl = self.client.ttl(self.prefix + 'limit:k')
        self.assertTrue(0 < ttl <= 62, ttl)

    def test_with_redis_unreachable_the_limiter_still_limits_in_this_process(self):
        down = bus.RateLimiter(bus.connect('redis://127.0.0.1:1/0'), self.prefix, quiet=True)      # nothing listens on port 1
        for _ in range(3):
            self.assertEqual(down.blocked_for('k', 3, 60), 0)
            down.hit('k', 60)
        self.assertGreater(down.blocked_for('k', 3, 60), 0)
        down.clear('k')
        self.assertEqual(down.blocked_for('k', 3, 60), 0)


class Breaker(unittest.TestCase):
    def test_a_dead_redis_costs_one_failure_then_nothing_for_a_while(self):
        down = bus.RateLimiter(bus.connect('redis://127.0.0.1:1/0'), 'x:', quiet=True)
        down.hit('k', 60)                                          # the one attempt that finds Redis gone
        self.assertTrue(down.breaker.open)
        started = time.monotonic()
        for _ in range(200):
            down.blocked_for('k', 5, 60)
            down.hit('k', 60)
        self.assertLess(time.monotonic() - started, 0.5, 'with the breaker open, requests do not wait for a connection timeout')

    def test_it_closes_again_after_its_pause(self):
        breaker = bus.Breaker(pause_s=0.2)
        breaker.trip()
        self.assertTrue(breaker.open)
        time.sleep(0.3)
        self.assertFalse(breaker.open)


class Cache(unittest.TestCase):
    def setUp(self):
        self.prefix = f'bus_{time.time_ns()}:'
        self.url = 'redis://127.0.0.1:6379/0'
        self.client = bus.connect(self.url)
        self.addCleanup(clear_redis, self.url, self.prefix)
        self.addCleanup(self.client.close)
        self.cache = bus.Cache(self.client, self.prefix, quiet=True)

    def test_set_get_and_expiry(self):
        self.assertIsNone(self.cache.get('k'))
        self.cache.set('k', 'v', 1)
        self.assertEqual(self.cache.get('k'), 'v')
        time.sleep(1.3)
        self.assertIsNone(self.cache.get('k'))

    def test_clear_only_removes_this_prefix(self):
        self.cache.set('k', 'v', 60)
        self.client.set('unrelated:' + self.prefix, '1', ex=60)
        self.cache.clear()
        self.assertIsNone(self.cache.get('k'))
        self.assertEqual(self.client.get('unrelated:' + self.prefix), '1')

    def test_a_cache_that_cannot_reach_redis_is_just_always_a_miss(self):
        down = bus.Cache(bus.connect('redis://127.0.0.1:1/0'), self.prefix, quiet=True)
        down.set('k', 'v', 60)
        self.assertIsNone(down.get('k'))
        down.clear()


class StreamIds(unittest.TestCase):
    def test_only_real_stream_ids_are_accepted(self):
        for good in ('0-0', '1700000000000-0', '1700000000000-12'):
            self.assertTrue(bus.valid_stream_id(good), good)
        for bad in ('', None, '*', '$', '1-', '-1', '1-1-1', 'abc', '1700000000000', '(1-1', '1-1 ', '9' * 30 + '-0', 5):
            self.assertFalse(bus.valid_stream_id(bad), bad)

    def test_ordering(self):
        self.assertTrue(bus.id_after('2-0', '1-9'))
        self.assertTrue(bus.id_after('1-2', '1-1'))
        self.assertFalse(bus.id_after('1-1', '1-1'))
        self.assertFalse(bus.id_after('1-0', '2-0'))


class Hub(unittest.TestCase):
    """The hub on its own, without HTTP."""

    def setUp(self):
        self.prefix = f'bus_{time.time_ns()}:'
        self.url = 'redis://127.0.0.1:6379/0'
        self.addCleanup(clear_redis, self.url, self.prefix)

    def run_async(self, coro):
        return asyncio.run(coro)

    def test_a_connection_gets_events_for_its_user_and_role_and_for_everyone(self):
        async def go():
            hub = bus.EventHub(self.url, self.prefix, quiet=True)
            await hub.start()
            try:
                sub = await hub.subscribe(7, 'farmer')
                await asyncio.sleep(0.2)                         # the reader is at the end of the stream
                for args in (('mine', {}, 7, None), ('other-user', {}, 8, None), ('farmers', {}, None, 'farmer'),
                             ('buyers', {}, None, 'buyer'), ('all', {}, None, None)):
                    hub.publish(args[0], args[1], user_id=args[2], role=args[3])
                got = []
                while len(got) < 3:
                    got.append((await asyncio.wait_for(sub.queue.get(), 3))[0])
                await asyncio.sleep(0.3)
                self.assertEqual(got, ['mine', 'farmers', 'all'])
                self.assertTrue(sub.queue.empty())
            finally:
                await hub.stop()
        self.run_async(go())

    def test_a_stuck_client_is_told_to_reread_instead_of_holding_memory(self):
        async def go():
            hub = bus.EventHub(self.url, self.prefix, quiet=True)
            await hub.start()
            try:
                sub = await hub.subscribe(1, 'farmer')
                await asyncio.sleep(0.2)
                for i in range(bus.QUEUE_SIZE + 20):
                    hub.publish('tick', {'i': i}, user_id=1)
                await asyncio.sleep(1.0)
                events = []
                while not sub.queue.empty():
                    events.append(sub.queue.get_nowait()[0])
                self.assertIn('resync', events)
                self.assertLessEqual(len(events), bus.QUEUE_SIZE)
            finally:
                await hub.stop()
        self.run_async(go())

    def test_stopping_ends_a_task_that_lost_the_first_cancellation(self):
        # Python 3.11 can swallow a cancellation that lands as a timed wait completes (fixed in 3.12); stop() must not wait for ever.
        async def go():
            async def stubborn():
                lost = False
                while True:
                    try:
                        await asyncio.sleep(3600)
                    except asyncio.CancelledError:
                        if lost:
                            raise
                        lost = True

            hub = bus.EventHub(self.url, self.prefix, quiet=True)
            task = asyncio.get_running_loop().create_task(stubborn())
            hub._tasks = [task]
            await asyncio.sleep(0.05)
            stopping = asyncio.get_running_loop().create_task(hub.stop())
            done, _ = await asyncio.wait([stopping], timeout=3)
            finished = stopping in done
            while not task.done():                  # clean up whatever happened, so a failure reports instead of hanging
                task.cancel()
                await asyncio.wait([task], timeout=0.2)
            self.assertTrue(finished, 'stop() is still waiting after 3 seconds')
        self.run_async(go())

    def test_too_much_missed_is_answered_with_a_resync_not_a_flood(self):
        async def go():
            hub = bus.EventHub(self.url, self.prefix, quiet=True)
            await hub.start()
            try:
                hub.publish('first', {}, user_id=1)
                newest = (await hub.aredis.xrevrange(hub.stream, count=1))[0][0]
                for i in range(bus.REPLAY_LIMIT + 5):
                    hub.redis.xadd(hub.stream, {'t': 'tick', 'd': '{}', 'ts': '1', 'u': '1'})
                sub = await hub.subscribe(1, 'farmer', newest)
                first = await asyncio.wait_for(sub.queue.get(), 3)
                self.assertEqual(first[0], 'resync')
            finally:
                await hub.stop()
        self.run_async(go())

    def test_a_made_up_resume_id_is_ignored(self):
        async def go():
            hub = bus.EventHub(self.url, self.prefix, quiet=True)
            await hub.start()
            try:
                hub.publish('old', {}, user_id=1)
                sub = await hub.subscribe(1, 'farmer', '*')       # not a stream id: nothing replayed
                await asyncio.sleep(0.3)
                self.assertTrue(sub.queue.empty())
            finally:
                await hub.stop()
        self.run_async(go())

    def test_publishing_with_redis_down_does_not_raise(self):
        hub = bus.EventHub('redis://127.0.0.1:1/0', self.prefix, quiet=True)
        hub.publish('x', {}, user_id=1)                          # logged, not raised
        self.assertEqual(hub.online(), {})

    def test_online_counts_people_not_connections(self):
        async def go():
            hub = bus.EventHub(self.url, self.prefix, quiet=True)
            await hub.start()
            try:
                a1, a2 = await hub.subscribe(1, 'farmer'), await hub.subscribe(1, 'farmer')
                b = await hub.subscribe(2, 'buyer')
                online = await asyncio.get_running_loop().run_in_executor(None, hub.online)
                self.assertEqual(online, {'farmer': 1, 'buyer': 1})
                for sub in (a1, a2, b):
                    await hub.unsubscribe(sub)
                online = await asyncio.get_running_loop().run_in_executor(None, hub.online)
                self.assertEqual(online, {})
            finally:
                await hub.stop()
        self.run_async(go())

    def test_a_sixth_connection_for_one_account_is_refused(self):
        async def go():
            hub = bus.EventHub(self.url, self.prefix, quiet=True)
            await hub.start()
            try:
                held = [await hub.subscribe(3, 'farmer') for _ in range(bus.MAX_STREAMS_PER_USER)]
                self.assertTrue(all(held))
                self.assertIsNone(await hub.subscribe(3, 'farmer'))
                await hub.unsubscribe(held[0])
                self.assertIsNotNone(await hub.subscribe(3, 'farmer'))
            finally:
                await hub.stop()
        self.run_async(go())


if __name__ == '__main__':
    unittest.main()
