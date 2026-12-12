"""Many requests at the same instant, against the real PostgreSQL.

Each test releases its requests together (a barrier) so they really overlap, then checks that exactly the
right number got through and that no invariant is broken. The row locks and unique indexes are what make
these pass: take them away and more than one request wins.
"""
import threading
import unittest

from server import simulate
from server.tests.helpers import ApiTestCase

N = 20


class SimultaneousRequests(ApiTestCase):
    cfg_overrides = {'demo_mode': False, 'require_otp': False}      # these tests are not about the phone code

    def together(self, jobs):
        """Run every job at the same moment; return their (status, body) answers in order."""
        barrier, answers = threading.Barrier(len(jobs)), [None] * len(jobs)

        def run(i, job):
            barrier.wait()
            answers[i] = job()

        threads = [threading.Thread(target=run, args=(i, job)) for i, job in enumerate(jobs)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        return answers

    def lot_with_bids(self, bids=N):
        farmer = self.register('farmer')[0]
        lot = self.ok('POST', '/api/lots', {'crop': 'Tomato', 'quantity': 30, 'grade': 'Grade A'}, farmer, status=201)['lot']['id']
        buyers = [self.register('buyer')[0] for _ in range(bids)]
        offers = [self.ok('POST', '/api/offers', {'lotId': lot, 'farmerLotId': lot, 'price': 1600 + i, 'quantity': 10}, b, status=201)['offer']['id']
                  for i, b in enumerate(buyers)]
        return farmer, lot, buyers, offers

    def accept(self, farmer, lot, offer):
        return lambda: self.call('POST', f'/api/lots/{lot}/accept', {'optionId': offer, 'offerId': offer}, farmer)[:2]

    def count(self, sql, *args):
        return self.httpd.app.db.one(sql, args)['n']

    def assertConsistent(self):
        self.assertEqual(simulate.audit_database(self.httpd.app.db), [])

    def test_twenty_bids_accepted_at_once_make_exactly_one_order(self):
        farmer, lot, buyers, offers = self.lot_with_bids()
        answers = self.together([self.accept(farmer, lot, o) for o in offers])
        statuses = sorted(s for s, _ in answers)
        self.assertEqual(statuses, [201] + [409] * (N - 1), answers)
        self.assertTrue(all(body['error']['code'] == 'lot_closed' for s, body in answers if s == 409))
        self.assertEqual(self.count('SELECT COUNT(*) AS n FROM orders WHERE lot_id = ? AND deleted_at IS NULL', lot), 1)
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM offers WHERE lot_id = ? AND status = 'Accepted'", lot), 1)
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM offers WHERE lot_id = ? AND status = 'Declined'", lot), N - 1)
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM offers WHERE lot_id = ? AND status = 'Pending'", lot), 0)
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM lots WHERE id = ? AND status = 'Offer Accepted'", lot), 1)
        self.assertConsistent()

    def test_the_same_bid_accepted_twenty_times_at_once_makes_one_order(self):
        farmer, lot, buyers, offers = self.lot_with_bids(bids=1)
        answers = self.together([self.accept(farmer, lot, offers[0]) for _ in range(N)])
        self.assertEqual(sorted(s for s, _ in answers), [201] + [409] * (N - 1), answers)
        self.assertEqual(self.count('SELECT COUNT(*) AS n FROM orders WHERE lot_id = ?', lot), 1)
        self.assertEqual(self.count('SELECT COUNT(*) AS n FROM order_events oe JOIN orders o ON o.id = oe.order_id WHERE o.lot_id = ?', lot), 1)
        self.assertConsistent()

    def test_twenty_identical_bids_at_once_leave_one_pending_bid(self):
        farmer, lot, _, _ = self.lot_with_bids(bids=0)
        buyer = self.register('buyer')[0]
        body = {'lotId': lot, 'farmerLotId': lot, 'price': 1700, 'quantity': 10}
        answers = self.together([lambda: self.call('POST', '/api/offers', body, buyer)[:2] for _ in range(N)])
        self.assertEqual(sorted(s for s, _ in answers), [201] + [409] * (N - 1), answers)
        self.assertTrue(all(b['error']['code'] == 'duplicate_offer' for s, b in answers if s == 409), answers)
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM offers WHERE lot_id = ? AND status = 'Pending'", lot), 1)

    def test_bids_arriving_while_the_lot_is_accepted_never_stay_pending_on_a_sold_lot(self):
        farmer, lot, buyers, offers = self.lot_with_bids(bids=1)
        late = [self.register('buyer')[0] for _ in range(N - 1)]
        jobs = [self.accept(farmer, lot, offers[0])] + [
            (lambda tok: lambda: self.call('POST', '/api/offers', {'lotId': lot, 'farmerLotId': lot, 'price': 1500, 'quantity': 5}, tok)[:2])(t) for t in late]
        answers = self.together(jobs)
        self.assertEqual(answers[0][0], 201)
        self.assertTrue(all(s in (201, 409) for s, _ in answers[1:]), answers)
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM offers WHERE lot_id = ? AND status = 'Pending'", lot), 0)
        self.assertConsistent()

    def test_a_lot_deleted_while_it_is_accepted_ends_in_one_clean_state(self):
        farmer, lot, buyers, offers = self.lot_with_bids(bids=1)
        answers = self.together([self.accept(farmer, lot, offers[0]), lambda: self.call('DELETE', f'/api/lots/{lot}', token=farmer)[:2]])
        accepted, deleted = answers[0][0] == 201, answers[1][0] == 200
        self.assertNotEqual(accepted and deleted, True, 'a lot cannot be both accepted and deleted')
        self.assertTrue(accepted or deleted, answers)
        self.assertConsistent()

    def test_twenty_ratings_of_one_order_at_once_leave_one_rating(self):
        farmer, lot, buyers, offers = self.lot_with_bids(bids=1)
        order = self.call('POST', f'/api/lots/{lot}/accept', {'optionId': offers[0], 'offerId': offers[0]}, farmer)[1]['order']['id']
        for stage in range(1, 4):
            self.ok('POST', f'/api/orders/{order}/stage', {'stage': stage}, farmer)
        answers = self.together([lambda: self.call('POST', f'/api/orders/{order}/rating', {'stars': 5}, farmer)[:2] for _ in range(N)])
        self.assertEqual(sorted(s for s, _ in answers), [201] + [409] * (N - 1), answers)
        self.assertEqual(self.count('SELECT COUNT(*) AS n FROM ratings WHERE order_id = ?', order), 1)

    def test_twenty_demands_at_once_stop_at_the_limit_of_ten(self):
        buyer = self.register('buyer')[0]
        body = {'crop': 'Onion', 'quantity': 10, 'price': 1500}
        answers = self.together([lambda: self.call('POST', '/api/demands', body, buyer)[:2] for _ in range(N)])
        self.assertEqual(sorted(s for s, _ in answers), [201] * 10 + [409] * 10, answers)

    def test_twenty_alerts_at_once_stop_at_the_limit(self):
        farmer = self.register('farmer')[0]
        body = {'crop': 'Onion', 'mandi': 'Lasalgaon', 'targetPrice': 3000}
        from server.routes_alerts import MAX_ALERTS
        answers = self.together([lambda: self.call('POST', '/api/alerts', body, farmer)[:2] for _ in range(MAX_ALERTS + 10)])
        made = [s for s, _ in answers].count(201)
        self.assertEqual(made, MAX_ALERTS, [s for s, _ in answers])

    def test_twenty_chat_messages_with_the_same_client_id_arrive_once(self):
        farmer, lot, buyers, offers = self.lot_with_bids(bids=1)
        chat = self.ok('POST', '/api/chats', {'lotId': lot}, buyers[0], status=201)['chat']['id']
        body = {'body': 'Hello', 'clientId': 'same-for-every-retry-1'}
        answers = self.together([lambda: self.call('POST', f'/api/chats/{chat}/messages', body, buyers[0])[:2] for _ in range(N)])
        self.assertTrue(all(s in (200, 201) for s, _ in answers), answers)
        self.assertEqual(self.count('SELECT COUNT(*) AS n FROM chat_messages WHERE conversation_id = ?', chat), 1)


if __name__ == '__main__':
    unittest.main()
