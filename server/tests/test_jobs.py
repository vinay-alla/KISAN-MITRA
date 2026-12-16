"""Background work: the jobs themselves, the scheduler that queues them (once, however many run) and the worker that runs them."""
import itertools
import time
import unittest
from unittest import mock

from rq import SimpleWorker
from rq.job import JobStatus

from server import jobs, queueing
from server.app import App
from server.config import Config
from server.scheduler import Scheduler
from server.tests.testdb import TestSchema, clear_redis
from server.util import now_ms
from server.worker import make_worker

DAY = 86_400_000

PHONE_NUMBERS = itertools.count(500000000)


class JobCase(unittest.TestCase):
    cfg_overrides: dict = {}

    @classmethod
    def setUpClass(cls):
        cls.schema = TestSchema()
        cls.cfg = Config(**cls.schema.config(), quiet=True, secret='s', demo_mode=False, **cls.cfg_overrides)
        cls.app = App(cls.cfg)
        jobs.use_application(cls.app)               # a worker in this process uses this application

    @classmethod
    def tearDownClass(cls):
        jobs.use_application(None)
        cls.app.close()
        cls.schema.drop()

    def setUp(self):
        self.queue = queueing.job_queue(self.cfg, inline=False)
        self.queue.empty()
        clear_redis(self.cfg.redis_url, self.cfg.redis_prefix + 'sched:')       # slot claims from an earlier test
        for registry in (self.queue.scheduled_job_registry, self.queue.failed_job_registry, self.queue.finished_job_registry):
            for job_id in registry.get_job_ids():
                registry.remove(job_id, delete_job=True)
        self.addCleanup(self.queue.connection.close)

    def user(self):
        phone = f'9{next(PHONE_NUMBERS):09d}'          # in order, not from the clock: two users can be made in the same millisecond
        self.app.db.write("INSERT INTO users(role, full_name, name, phone, phone_display, password_hash, language, created_at) VALUES ('farmer', 'J', 'J', ?, ?, 'x', 'English', ?)", (phone, phone, now_ms()))
        uid = self.app.db.one('SELECT id FROM users WHERE phone = ?', (phone,))['id']
        return uid

    def work(self):
        SimpleWorker([self.queue], connection=self.queue.connection).work(burst=True)


class Cleaning(JobCase):
    def test_two_users_made_in_the_same_millisecond_get_different_phones(self):
        with mock.patch.object(time, 'time', return_value=time.time()):
            self.assertNotEqual(self.user(), self.user())

    def test_old_sessions_are_deleted_and_current_ones_kept(self):
        uid = self.user()
        for sid, expires in (('old', now_ms() - 3 * DAY), ('recent', now_ms() - 3600_000), ('live', now_ms() + DAY)):
            self.app.db.write('INSERT INTO sessions(id, user_id, created_at, expires_at) VALUES (?,?,?,?)', (sid, uid, now_ms() - 10 * DAY, expires))
        self.assertEqual(jobs.clean_sessions(self.app), 1)
        left = {r['id'] for r in self.app.db.all('SELECT id FROM sessions WHERE user_id = ?', (uid,))}
        self.assertEqual(left, {'recent', 'live'}, 'a session that only just expired stays for a day, so a "session expired" message can still be explained')

    def test_old_notifications_are_deleted_after_the_retention_period(self):
        uid = self.user()
        keep = self.cfg.notification_keep_days
        for title, age in (('ancient', (keep + 5) * DAY), ('fresh', DAY)):
            self.app.db.write("INSERT INTO notifications(user_id, kind, title, created_at) VALUES (?, 'x', ?, ?)", (uid, title, now_ms() - age))
        self.assertEqual(jobs.clean_notifications(self.app), 1)
        self.assertEqual([r['title'] for r in self.app.db.all('SELECT title FROM notifications WHERE user_id = ?', (uid,))], ['fresh'])

    def test_running_a_cleanup_twice_is_harmless(self):
        jobs.clean_sessions(self.app)
        self.assertEqual(jobs.clean_sessions(self.app), 0)


class Simple(JobCase):
    def test_the_sweep_and_the_price_check_run_without_a_key_or_any_data(self):
        self.assertEqual(jobs.contract_sweep(self.app), 0)
        self.assertEqual(jobs.price_check(self.app), 0)

    def test_the_demo_reset_does_nothing_outside_demo_mode(self):
        uid = self.user()
        self.assertIsNone(jobs.reset_demo(self.app))
        self.assertIsNotNone(self.app.db.one('SELECT id FROM users WHERE id = ?', (uid,)))


class Scheduling(JobCase):
    cfg_overrides = {'price_check_minutes': 60, 'contract_sweep_minutes': 30}

    def scheduler(self):
        return Scheduler(self.cfg, queue=self.queue)

    def names(self):
        return sorted(j.id.rsplit('-', 1)[0] for j in self.queue.jobs)

    def test_each_job_is_queued_once_per_slot_even_with_two_schedulers(self):
        first, second = self.scheduler(), self.scheduler()
        queued = first.tick() + second.tick()
        self.assertEqual(sorted(queued), self.names())
        self.assertEqual(self.names(), sorted(set(self.names())), 'no job twice')
        self.assertEqual(self.names(), ['apply_retention', 'clean_notifications', 'clean_sessions', 'contract_sweep', 'deliver_outbox', 'load_forecasts', 'price_check'])
        self.assertEqual(first.tick(), [], 'a second look at the same slot queues nothing')

    def test_the_next_slot_queues_them_again(self):
        sched = self.scheduler()
        sched.tick()
        self.queue.empty()
        later = int(sched.redis.time()[0]) + 3 * 3600
        with mock.patch.object(sched.redis, 'time', return_value=(later, 0)):
            queued = sched.tick()
        self.assertIn('price_check', queued)
        self.assertIn('contract_sweep', queued)

    def test_a_job_switched_off_is_not_queued(self):
        cfg = Config(**self.schema.config(), quiet=True, price_check_minutes=0, contract_sweep_minutes=0, demo_mode=False)
        sched = Scheduler(cfg, queue=self.queue)
        self.assertEqual(sorted(sched.tick()), ['apply_retention', 'clean_notifications', 'clean_sessions', 'deliver_outbox', 'load_forecasts'])

    def test_the_demo_reset_is_scheduled_only_in_demo_mode(self):
        plain = [name for name, _p, every in jobs.schedule(Config(**self.schema.config(), demo_mode=False)) if every]
        demo = [name for name, _p, every in jobs.schedule(Config(**self.schema.config(), demo_mode=True, demo_reset_hours=24)) if every]
        self.assertNotIn('reset_demo', plain)
        self.assertIn('reset_demo', demo)

    def test_a_worker_runs_what_the_scheduler_queued(self):
        uid = self.user()
        self.app.db.write('INSERT INTO sessions(id, user_id, created_at, expires_at) VALUES (?,?,?,?)', ('sched-old', uid, now_ms() - 9 * DAY, now_ms() - 8 * DAY))
        self.scheduler().tick()
        self.work()
        self.assertIsNone(self.app.db.one("SELECT id FROM sessions WHERE id = 'sched-old'"))
        self.assertEqual(self.queue.count, 0)
        self.assertEqual(self.queue.failed_job_registry.count, 0)

    def test_two_workers_never_run_the_same_job_twice(self):
        runs = []
        original = jobs.clean_sessions

        def counted(app=None):
            runs.append(1)
            return original(app)

        self.scheduler().tick()
        with mock.patch.object(jobs, 'clean_sessions', counted):
            self.work()
            self.work()                                           # a second worker finds the queue empty
        self.assertEqual(len(runs), 1)

    def test_the_worker_picks_the_right_class_for_the_platform(self):
        worker = make_worker(self.cfg, self.queue)
        self.assertIn(type(worker).__name__, ('Worker', 'SimpleWorker'))
        self.assertEqual(worker.queues[0].name, self.queue.name)


class Inline(JobCase):
    """KM_JOBS_INLINE: tests and one-box setups run a job right where it is asked for."""

    def test_enqueue_runs_the_job_now_and_a_failure_is_not_raised(self):
        inline = App(Config(**self.schema.config(jobs_inline=True), quiet=True, secret='s', demo_mode=False))
        try:
            with mock.patch.object(jobs, 'deliver_outbox', side_effect=RuntimeError('boom')) as run:
                inline.enqueue('deliver_outbox')
            run.assert_called_once()
        finally:
            inline.close()


if __name__ == '__main__':
    unittest.main()
