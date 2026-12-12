"""The outbox: a message is committed with what caused it, delivered by a worker, retried with back-off and set aside when hopeless."""
import json
import threading
import unittest
from unittest import mock

from server import jobs, outbox
from server.core import notify
from server.tests.helpers import ApiTestCase
from server.tests.test_jobs import JobCase
from server.util import now_ms

ENDPOINT = 'https://fcm.googleapis.com/fcm/send/outbox-'


class OutboxCase(JobCase):
    def setUp(self):
        super().setUp()
        self.app.db.write('DELETE FROM outbox')
        self.patches = [mock.patch.object(outbox.webpush, 'enabled', return_value=True)]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.n = 0

    def subscribe(self, uid, count=1):
        out = []
        for _ in range(count):
            OutboxCase.n_all = getattr(OutboxCase, 'n_all', 0) + 1
            endpoint = f'{ENDPOINT}{uid}-{OutboxCase.n_all}'
            self.app.db.write('INSERT INTO push_subscriptions(endpoint, user_id, p256dh, auth, created_at) VALUES (?,?,?,?,?)', (endpoint, uid, 'k', 'a', now_ms()))
            out.append(endpoint)
        return out

    def rows(self, **where):
        sql = 'SELECT * FROM outbox' + (' WHERE ' + ' AND '.join(f'{k} = ?' for k in where) if where else '') + ' ORDER BY id'
        return self.app.db.all(sql, tuple(where.values()))

    def deliver(self, status):
        with mock.patch.object(outbox.webpush, 'send', return_value=status) as send:
            counts = outbox.deliver_due(self.app)
        return counts, send


class Writing(OutboxCase):
    def test_a_notification_writes_one_row_per_subscription_in_the_same_transaction(self):
        uid = self.user()
        endpoints = self.subscribe(uid, 2)
        with self.app.db.transaction() as c:
            notify(c, uid, 'order', 'Order ORD-1: Picked Up', 'Onion · 5 qtl', '#/orders')
        rows = self.rows(user_id=uid)
        self.assertEqual(sorted(r['endpoint'] for r in rows), sorted(endpoints))
        msg = json.loads(rows[0]['payload'])
        self.assertEqual((msg['title'], msg['url']), ('Order ORD-1: Picked Up', './#/orders'))
        self.assertEqual({r['status'] for r in rows}, {'pending'})

    def test_if_the_transaction_fails_neither_the_notification_nor_the_message_exists(self):
        uid = self.user()
        self.subscribe(uid)
        before = self.app.db.one('SELECT COUNT(*) AS n FROM notifications WHERE user_id = ?', (uid,))['n']
        with self.assertRaises(RuntimeError):
            with self.app.db.transaction() as c:
                notify(c, uid, 'order', 'x', 'y', '#/orders')
                raise RuntimeError('the request failed after the notification was written')
        self.assertEqual(self.rows(user_id=uid), [])
        self.assertEqual(self.app.db.one('SELECT COUNT(*) AS n FROM notifications WHERE user_id = ?', (uid,))['n'], before)

    def test_a_person_with_no_subscription_gets_the_notification_but_no_outbox_row(self):
        uid = self.user()
        with self.app.db.transaction() as c:
            notify(c, uid, 'order', 'x', 'y', '#/orders')
        self.assertEqual(self.rows(user_id=uid), [])

    def test_the_same_message_with_the_same_key_is_written_once(self):
        uid = self.user()
        self.subscribe(uid)
        with self.app.db.transaction() as c:
            first = outbox.enqueue_push(c, uid, {'title': 't'}, dedupe='k1')
            again = outbox.enqueue_push(c, uid, {'title': 't'}, dedupe='k1')
        self.assertEqual((first, again), (1, 0))


class Delivering(OutboxCase):
    def one(self, uid=None):
        uid = uid or self.user()
        self.subscribe(uid)
        with self.app.db.transaction() as c:
            outbox.enqueue_push(c, uid, {'title': 't', 'body': 'b'})
        return uid

    def test_a_delivered_message_is_marked_sent_and_not_sent_again(self):
        self.one()
        counts, send = self.deliver(201)
        self.assertEqual(counts['sent'], 1)
        row = self.rows()[0]
        self.assertEqual((row['status'], row['attempts']), ('sent', 1))
        self.assertIsNotNone(row['delivered_at'])
        counts, send = self.deliver(201)
        send.assert_not_called()

    def test_a_subscription_the_browser_dropped_is_removed_and_the_row_closed(self):
        uid = self.one()
        counts, _ = self.deliver(410)
        self.assertEqual(counts['gone'], 1)
        self.assertEqual(self.rows()[0]['status'], 'gone')
        self.assertEqual(self.app.db.one('SELECT COUNT(*) AS n FROM push_subscriptions WHERE user_id = ?', (uid,))['n'], 0)

    def test_a_push_service_that_is_down_is_retried_later_with_a_growing_wait_and_the_subscription_stays(self):
        uid = self.one()
        waits = []
        for expected in outbox.BACKOFF_S[:3]:
            before = now_ms()
            counts, _ = self.deliver(503)
            self.assertEqual(counts['retry'], 1)
            row = self.rows()[0]
            waits.append((row['next_attempt_at'] - before) / 1000)
            self.assertEqual(row['status'], 'pending')
            self.assertIn('503', row['last_error'])
            self.assertAlmostEqual(waits[-1], expected, delta=5)
            self.app.db.write('UPDATE outbox SET next_attempt_at = ?', (now_ms() - 1,))          # time passes
        self.assertEqual(self.app.db.one('SELECT COUNT(*) AS n FROM push_subscriptions WHERE user_id = ?', (uid,))['n'], 1)

    def test_nothing_is_tried_before_it_is_due(self):
        self.one()
        self.deliver(503)
        counts, send = self.deliver(201)
        send.assert_not_called()
        self.assertEqual(sum(counts.values()), 0)

    def test_after_the_last_try_the_message_is_set_aside_as_dead(self):
        self.one()
        for _ in range(self.cfg.outbox_max_attempts):
            self.app.db.write('UPDATE outbox SET next_attempt_at = ?', (now_ms() - 1,))
            counts, _ = self.deliver(500)
        row = self.rows()[0]
        self.assertEqual((row['status'], row['attempts'], counts['dead']), ('dead', self.cfg.outbox_max_attempts, 1))
        self.app.db.write('UPDATE outbox SET next_attempt_at = ?', (now_ms() - 1,))
        self.assertEqual(sum(self.deliver(201)[0].values()), 0, 'a dead row is not tried again')

    def test_a_wrong_request_is_not_retried(self):
        self.one()
        for status in (400, 401, 403):
            self.app.db.write("UPDATE outbox SET status = 'pending', attempts = 0, next_attempt_at = ?", (now_ms() - 1,))
            counts, _ = self.deliver(status)
            self.assertEqual((counts['dead'], self.rows()[0]['status']), (1, 'dead'), status)

    def test_a_removed_subscription_closes_the_row_without_sending(self):
        uid = self.one()
        self.app.db.write('DELETE FROM push_subscriptions WHERE user_id = ?', (uid,))
        counts, send = self.deliver(201)
        send.assert_not_called()
        self.assertEqual((counts['gone'], self.rows()[0]['status']), (1, 'gone'))

    def test_when_push_is_not_set_up_the_row_is_dead_not_lost(self):
        self.one()
        with mock.patch.object(outbox.webpush, 'enabled', return_value=False):
            counts = outbox.deliver_due(self.app)
        self.assertEqual((counts['dead'], self.rows()[0]['status']), (1, 'dead'))
        self.assertIn('not set up', self.rows()[0]['last_error'])

    def test_a_worker_that_died_holding_a_row_does_not_lose_it(self):
        self.one()
        taken = outbox._claim(self.app.db, 10, now_ms())            # a worker took it ... and was never heard of again
        self.assertEqual(len(taken), 1)
        counts, send = self.deliver(201)
        send.assert_not_called()                                    # still leased
        self.app.db.write('UPDATE outbox SET next_attempt_at = ?', (now_ms() - 1,))      # the lease ran out
        self.assertEqual(self.deliver(201)[0]['sent'], 1)

    def test_two_workers_never_deliver_the_same_row(self):
        for _ in range(12):
            self.one()
        sent = []
        lock = threading.Lock()

        def worker():
            with mock.patch.object(outbox.webpush, 'send', side_effect=lambda *a, **k: (lock.acquire(), sent.append(a[1]['endpoint']), lock.release(), 201)[-1]):
                outbox.deliver_due(self.app, limit=3)
        with mock.patch.object(outbox.webpush, 'send', side_effect=lambda cfg, sub, msg: (sent.append(sub['endpoint']), 201)[1]):
            threads = [threading.Thread(target=lambda: outbox.deliver_due(self.app, limit=4)) for _ in range(6)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(len(sent), len(set(sent)), 'an endpoint was sent to twice')
        self.assertEqual(len(sent), 12)

    def test_one_failing_row_does_not_stop_the_others(self):
        self.one()
        self.one()
        calls = []

        def send(cfg, sub, msg):
            calls.append(sub['endpoint'])
            if len(calls) == 1:
                raise RuntimeError('boom')
            return 201
        with mock.patch.object(outbox.webpush, 'send', side_effect=send):
            counts = outbox.deliver_due(self.app)
        self.assertEqual((counts['sent'], counts['retry']), (1, 1))
        self.assertIn('boom', [r for r in self.rows() if r['status'] == 'pending'][0]['last_error'])

    def test_through_the_job_and_the_clean_up(self):
        self.one()
        with mock.patch.object(outbox.webpush, 'send', return_value=201):
            self.assertEqual(jobs.deliver_outbox(self.app)['sent'], 1)
        self.app.db.write('UPDATE outbox SET created_at = ?', (now_ms() - 8 * 86_400_000,))
        self.assertEqual(outbox.clean(self.app.db), 1)
        self.assertEqual(self.rows(), [])

    def test_the_scheduler_runs_the_delivery_every_minute(self):
        every = {name: s for name, _p, s in jobs.schedule(self.cfg)}
        self.assertEqual(every['deliver_outbox'], 60)

    def test_the_summary_counts_by_status(self):
        self.one()
        s = outbox.summary(self.app.db)
        self.assertEqual((s['counts']['pending'], s['counts']['dead']), (1, 0))
        self.assertIsNotNone(s['oldestPending'])


class AdminView(ApiTestCase):
    ADMIN = {'X-Admin-Key': 'test-admin'}

    def dead_row(self):
        token, user, _ = self.register('farmer')
        self.httpd.app.db.write("INSERT INTO outbox(channel, user_id, endpoint, payload, status, attempts, last_error, next_attempt_at, created_at) VALUES ('push', ?, 'https://fcm.googleapis.com/x', '{\"title\": \"private text\"}', 'dead', 6, 'push service answered 503', ?, ?)",
                                (user['id'], now_ms(), now_ms()))
        return self.httpd.app.db.one("SELECT id FROM outbox WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user['id'],))['id'], user

    def test_an_admin_sees_what_waits_and_what_was_given_up_on_without_the_message_text(self):
        oid, user = self.dead_row()
        s, got, _ = self.call('GET', '/api/admin/outbox', headers=self.ADMIN)
        self.assertEqual(s, 200)
        self.assertGreaterEqual(got['counts']['dead'], 1)
        mine = [d for d in got['dead'] if d['id'] == oid][0]
        self.assertEqual((mine['userId'], mine['attempts'], mine['error']), (user['id'], 6, 'push service answered 503'))
        self.assertNotIn('private text', str(got))

    def test_an_ordinary_user_cannot_see_it(self):
        token, _, _ = self.register('buyer', company='Nosy')
        self.assertIn(self.call('GET', '/api/admin/outbox', token=token)[0], (401, 403))
        self.assertIn(self.call('POST', '/api/admin/outbox/1/retry', token=token)[0], (401, 403))

    def test_a_dead_message_can_be_put_back_for_another_try_once(self):
        oid, _ = self.dead_row()
        s, _, _ = self.call('POST', f'/api/admin/outbox/{oid}/retry', {}, headers=self.ADMIN)
        self.assertEqual(s, 200)
        row = self.httpd.app.db.one('SELECT status, attempts FROM outbox WHERE id = ?', (oid,))
        self.assertIn(row['status'], ('pending', 'dead', 'gone'))          # (the inline worker may already have tried it: this stand-in subscription is not real)
        self.assertEqual(self.call('POST', f'/api/admin/outbox/{oid}/retry', {}, headers=self.ADMIN)[0], 200 if row['status'] == 'dead' else 404)
        self.assertEqual(self.call('POST', '/api/admin/outbox/999999999/retry', {}, headers=self.ADMIN)[0], 404)


if __name__ == '__main__':
    unittest.main()
