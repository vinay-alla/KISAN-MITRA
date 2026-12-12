"""The buyer's advance on an order, against a local stand-in for Razorpay (see razorpay_standin.py: this proves our side, not Razorpay's)."""
import hashlib
import hmac
import threading
import unittest

from server import payments
from server.config import Config
from server.tests.helpers import ApiTestCase
from server.tests.razorpay_standin import KEY_ID, KEY_SECRET, WEBHOOK_SECRET, StandInRazorpay
from server.util import now_ms


class Amounts(unittest.TestCase):
    def cfg(self, **kw):
        return Config(razorpay_key_id=KEY_ID, razorpay_key_secret=KEY_SECRET, **kw)

    def test_the_advance_is_a_share_of_the_amount_in_paise(self):
        self.assertEqual(payments.advance_for(self.cfg(advance_percent=10), 24000), 240000)
        self.assertEqual(payments.advance_for(self.cfg(advance_percent=10), 1234.56), 12346)
        self.assertEqual(payments.advance_for(self.cfg(advance_percent=100), 500), 50000)
        self.assertEqual(payments.advance_for(self.cfg(advance_percent=250), 500), 50000, 'never more than the whole amount')

    def test_a_tiny_order_still_asks_for_at_least_one_rupee(self):
        self.assertEqual(payments.advance_for(self.cfg(advance_percent=1), 50), 100)

    def test_nothing_is_asked_when_payment_is_off_or_there_is_no_amount(self):
        self.assertIsNone(payments.advance_for(Config(), 24000))
        self.assertIsNone(payments.advance_for(self.cfg(advance_percent=10), 0))
        self.assertIsNone(payments.advance_for(self.cfg(advance_percent=0), 24000))

    def test_live_keys_are_ignored_unless_they_were_asked_for(self):
        live = dict(razorpay_key_id='rzp_live_abc', razorpay_key_secret='s')
        self.assertFalse(Config(**live).payments_enabled)
        self.assertTrue(Config(**live, razorpay_live=True).payments_enabled)
        self.assertTrue(Config(razorpay_key_id='rzp_test_abc', razorpay_key_secret='s').payments_enabled)
        self.assertFalse(Config(razorpay_key_id='rzp_test_abc').payments_enabled, 'both keys are needed')


class PaymentCase(ApiTestCase):
    @classmethod
    def setUpClass(cls):
        cls.rzp = StandInRazorpay().start()
        cls.cfg_overrides = {**cls.cfg_overrides, **cls.rzp.config(), 'advance_percent': 10}
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.rzp.stop()

    @property
    def db(self):
        return self.httpd.app.db

    def setUp(self):
        self.rzp.fail_with = None

    def order(self, price=2000, quantity=10):
        farmer, fu, _ = self.register('farmer')
        buyer, bu, _ = self.register('buyer', company='Advance Traders')
        lot = self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': quantity, 'grade': 'Grade A', 'location': 'Nashik'}, farmer, 201)['lot']
        offer = self.ok('POST', '/api/offers', {'lotId': lot['id'], 'farmerLotId': lot['id'], 'price': price, 'quantity': quantity}, buyer, 201)['offer']
        order = self.ok('POST', f"/api/lots/{lot['id']}/accept", {'optionId': offer['id'], 'offerId': offer['id'], 'buyer': 'Advance Traders', 'rate': price}, farmer, 201)['order']
        return {'farmer': farmer, 'buyer': buyer, 'fu': fu, 'bu': bu, 'order': order}

    def start(self, o, token=None, status=201):
        return self.ok('POST', f"/api/orders/{o['order']['id']}/payments", {}, token or o['buyer'], status)

    def pay(self, o):
        """Start a payment, have the customer pay at the stand-in, and return (checkout, payment id)."""
        checkout = self.start(o)['checkout']
        return checkout, self.rzp.capture(checkout['orderId'])

    def verify_body(self, checkout, payment_id, **override):
        body = {'razorpayOrderId': checkout['orderId'], 'razorpayPaymentId': payment_id, 'razorpaySignature': self.rzp.checkout_signature(checkout['orderId'], payment_id)}
        return {**body, **override}

    def advance(self, o):
        return self.ok('GET', f"/api/orders/{o['order']['id']}", token=o['buyer'])['order']['advance']

    def post_webhook(self, body, headers):
        return self.call('POST', '/api/payments/razorpay/webhook', raw=body, headers=headers)


class Starting(PaymentCase):
    def test_an_accepted_bid_asks_for_ten_percent_and_health_says_payment_is_on(self):
        o = self.order(price=2000, quantity=10)
        self.assertEqual(o['order']['advance'], {'amount': 2000.0, 'status': 'due', 'paidAt': None})
        self.assertTrue(self.ok('GET', '/api/health')['features']['payments'])

    def test_the_buyer_starts_a_payment_for_exactly_the_servers_amount(self):
        o = self.order(price=1500, quantity=7)
        made = self.ok('POST', f"/api/orders/{o['order']['id']}/payments", {'amount': 1, 'amountPaise': 100}, o['buyer'], 201)
        self.assertEqual((made['checkout']['amount'], made['checkout']['currency'], made['checkout']['keyId']), (105000, 'INR', KEY_ID))
        self.assertEqual(self.rzp.orders[made['checkout']['orderId']]['amount'], 105000, 'what the browser sent is ignored')
        self.assertEqual(made['payment']['status'], 'created')

    def test_asking_again_resumes_the_same_payment_instead_of_making_a_second(self):
        o = self.order()
        first = self.start(o)
        again = self.ok('POST', f"/api/orders/{o['order']['id']}/payments", {}, o['buyer'], 200)
        self.assertEqual(first['checkout']['orderId'], again['checkout']['orderId'])
        made = [r for r in self.rzp.requests if r[0] == 'POST' and (r[2] or {}).get('receipt') == f"km-{o['order']['id']}"]
        self.assertEqual(len(made), 1)

    def test_only_the_buyer_of_that_order_can_pay_it(self):
        o = self.order()
        other, _, _ = self.register('buyer', company='Someone Else')
        self.err('POST', f"/api/orders/{o['order']['id']}/payments", {}, other, 404)
        self.err('POST', f"/api/orders/{o['order']['id']}/payments", {}, o['farmer'], 403)

    def test_an_order_with_no_advance_cannot_be_paid(self):
        o = self.order(price=1000, quantity=5)
        self.db.write('UPDATE orders SET advance_paise = NULL WHERE id = ?', (o['order']['id'],))       # an order made before payment was switched on
        self.err('POST', f"/api/orders/{o['order']['id']}/payments", {}, o['buyer'], 409, 'no_advance')
        self.ok('POST', f"/api/orders/{o['order']['id']}/stage", {'stage': 1}, o['farmer'])             # and it moves on as it always did

    def test_when_razorpay_is_down_nothing_is_left_behind(self):
        o = self.order()
        self.rzp.fail_with = 500
        self.err('POST', f"/api/orders/{o['order']['id']}/payments", {}, o['buyer'], 502, 'payment_provider_error')
        self.assertEqual(self.db.one('SELECT COUNT(*) AS n FROM payments WHERE order_id = ?', (o['order']['id'],))['n'], 0)
        self.rzp.fail_with = None
        self.start(o)

    def test_pickup_waits_for_the_advance(self):
        o = self.order()
        err = self.err('POST', f"/api/orders/{o['order']['id']}/stage", {'stage': 1}, o['farmer'], 409, 'advance_unpaid')
        self.assertIn('advance', err['error']['message'])

    def test_the_server_sends_the_right_keys_to_razorpay(self):
        o = self.order()
        self.start(o)          # the stand-in answers 401 (so this would be 502) unless the Authorization header is right
        self.assertTrue(any(r[1] == '/v1/orders' for r in self.rzp.requests))


class Confirming(PaymentCase):
    def test_a_right_signature_records_the_payment_and_unlocks_pickup(self):
        o = self.order()
        checkout, pid = self.pay(o)
        done = self.ok('POST', f"/api/orders/{o['order']['id']}/payments/verify", self.verify_body(checkout, pid), o['buyer'])
        self.assertEqual(done['status'], 'paid')
        self.assertEqual(done['order']['advance']['status'], 'paid')
        self.assertIsNotNone(done['order']['advance']['paidAt'])
        self.ok('POST', f"/api/orders/{o['order']['id']}/stage", {'stage': 1}, o['farmer'])
        self.assertEqual(self.ok('GET', f"/api/orders/{o['order']['id']}/payments", token=o['farmer'])['payments'][0]['status'], 'paid')

    def test_a_wrong_signature_changes_nothing(self):
        o = self.order()
        checkout, pid = self.pay(o)
        for wrong in ('0' * 64, self.rzp.checkout_signature(checkout['orderId'], pid, secret='another secret'), 'x'):
            self.err('POST', f"/api/orders/{o['order']['id']}/payments/verify", self.verify_body(checkout, pid, razorpaySignature=wrong), o['buyer'], 400, 'invalid_signature')
        self.err('POST', f"/api/orders/{o['order']['id']}/payments/verify", self.verify_body(checkout, 'pay_other', razorpaySignature=self.rzp.checkout_signature(checkout['orderId'], pid)), o['buyer'], 400, 'invalid_signature')
        self.assertEqual(self.advance(o)['status'], 'due')
        self.err('POST', f"/api/orders/{o['order']['id']}/stage", {'stage': 1}, o['farmer'], 409, 'advance_unpaid')

    def test_saying_you_paid_without_a_signature_proves_nothing(self):
        o = self.order()
        checkout, _ = self.pay(o)
        self.err('POST', f"/api/orders/{o['order']['id']}/payments/verify", {'razorpayOrderId': checkout['orderId'], 'razorpayPaymentId': 'pay_x'}, o['buyer'], 400)
        self.assertEqual(self.advance(o)['status'], 'due')

    def test_someone_elses_payment_cannot_be_confirmed_on_my_order(self):
        a, b = self.order(), self.order()
        checkout, pid = self.pay(a)
        self.start(b)
        self.err('POST', f"/api/orders/{b['order']['id']}/payments/verify", self.verify_body(checkout, pid), b['buyer'], 404)
        other, _, _ = self.register('buyer', company='Thief')
        self.err('POST', f"/api/orders/{a['order']['id']}/payments/verify", self.verify_body(checkout, pid), other, 404)

    def test_confirming_twice_is_harmless_and_both_sides_are_told_once(self):
        o = self.order()
        checkout, pid = self.pay(o)
        path = f"/api/orders/{o['order']['id']}/payments/verify"
        self.assertEqual(self.ok('POST', path, self.verify_body(checkout, pid), o['buyer'])['status'], 'paid')
        self.assertEqual(self.ok('POST', path, self.verify_body(checkout, pid), o['buyer'])['status'], 'already_paid')
        told = self.db.all("SELECT user_id FROM notifications WHERE title LIKE ?", (f"Advance of%{o['order']['id']}",))
        self.assertEqual(sorted(r['user_id'] for r in told), sorted([o['fu']['id'], o['bu']['id']]))

    def test_the_database_itself_allows_one_paid_payment_per_order(self):
        o = self.order()
        checkout, pid = self.pay(o)
        self.ok('POST', f"/api/orders/{o['order']['id']}/payments/verify", self.verify_body(checkout, pid), o['buyer'])
        with self.assertRaises(Exception):
            self.db.write("INSERT INTO payments(order_id, payer_id, provider_order_id, provider_payment_id, amount_paise, status, paid_at, created_at, updated_at) VALUES (?,?,?,?,?,'paid',?,?,?)",
                          (o['order']['id'], o['bu']['id'], 'order_dup', 'pay_dup', 100, now_ms(), now_ms(), now_ms()))

    def test_eight_simultaneous_confirmations_record_one_payment(self):
        o = self.order()
        checkout, pid = self.pay(o)
        results = []

        def go():
            results.append(self.call('POST', f"/api/orders/{o['order']['id']}/payments/verify", self.verify_body(checkout, pid), o['buyer'])[1].get('status'))
        threads = [threading.Thread(target=go) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(results), ['already_paid'] * 7 + ['paid'])
        self.assertEqual(self.db.one("SELECT COUNT(*) AS n FROM notifications WHERE user_id = ? AND title LIKE 'Advance of%'", (o['fu']['id'],))['n'], 1)


class Webhook(PaymentCase):
    def event(self, o, event='payment.captured', event_id='evt_1', amount=None, **kw):
        checkout = self.start(o)['checkout']
        pid = f"pay_{event_id}"
        return checkout, self.rzp.webhook(event, checkout['orderId'], pid, amount or checkout['amount'], event_id, **kw)

    def test_a_signed_capture_event_records_the_payment(self):
        o = self.order()
        checkout, (body, headers) = self.event(o, event_id='evt_cap_1')
        s, answer, _ = self.post_webhook(body, headers)
        self.assertEqual((s, answer), (200, {'ok': True}))
        self.assertEqual(self.advance(o)['status'], 'paid')
        self.assertEqual(self.db.one('SELECT outcome FROM payment_events WHERE provider_event_id = ?', ('evt_cap_1',))['outcome'], 'paid')

    def test_the_same_event_delivered_again_does_nothing(self):
        o = self.order()
        _, (body, headers) = self.event(o, event_id='evt_replay')
        self.assertEqual(self.post_webhook(body, headers)[1], {'ok': True})
        before = self.db.one("SELECT COUNT(*) AS n FROM notifications WHERE user_id = ?", (o['fu']['id'],))['n']
        s, answer, _ = self.post_webhook(body, headers)
        self.assertEqual((s, answer), (200, {'ok': True, 'duplicate': True}))
        self.assertEqual(self.db.one("SELECT COUNT(*) AS n FROM notifications WHERE user_id = ?", (o['fu']['id'],))['n'], before)
        self.assertEqual(self.db.one('SELECT COUNT(*) AS n FROM payment_events WHERE provider_event_id = ?', ('evt_replay',))['n'], 1)

    def test_a_second_event_for_a_payment_already_recorded_changes_nothing(self):
        o = self.order()
        checkout, (body, headers) = self.event(o, event_id='evt_first')
        self.post_webhook(body, headers)
        body2, headers2 = self.rzp.webhook('order.paid', checkout['orderId'], 'pay_evt_first', checkout['amount'], 'evt_second')
        self.assertEqual(self.post_webhook(body2, headers2)[0], 200)
        self.assertEqual(self.db.one('SELECT outcome FROM payment_events WHERE provider_event_id = ?', ('evt_second',))['outcome'], 'already_paid')

    def test_an_event_with_a_wrong_or_missing_signature_is_refused_and_leaves_no_trace(self):
        o = self.order()
        _, (body, headers) = self.event(o, event_id='evt_forged')
        for tampered in ({**headers, 'X-Razorpay-Signature': '0' * 64}, {k: v for k, v in headers.items() if k != 'X-Razorpay-Signature'}):
            s, answer, _ = self.post_webhook(body, tampered)
            self.assertEqual((s, answer['error']['code']), (400, 'invalid_signature'))
        self.assertEqual(self.post_webhook(body + b' ', headers)[0], 400)            # a changed body no longer matches its signature
        self.assertEqual(self.advance(o)['status'], 'due')
        self.assertIsNone(self.db.one('SELECT 1 FROM payment_events WHERE provider_event_id = ?', ('evt_forged',)))

    def test_an_event_signed_with_the_key_secret_instead_of_the_webhook_secret_is_refused(self):
        o = self.order()
        _, (body, headers) = self.event(o, event_id='evt_wrongkey', secret=KEY_SECRET)
        self.assertEqual(self.post_webhook(body, headers)[0], 400)

    def test_a_payment_of_the_wrong_amount_is_not_accepted(self):
        o = self.order()
        _, (body, headers) = self.event(o, event_id='evt_short', amount=100)
        self.assertEqual(self.post_webhook(body, headers)[0], 200)
        self.assertEqual(self.advance(o)['status'], 'due')
        self.assertEqual(self.db.one('SELECT outcome FROM payment_events WHERE provider_event_id = ?', ('evt_short',))['outcome'], 'amount_mismatch')
        self.assertIn('does not match', self.db.one('SELECT failure FROM payments WHERE order_id = ?', (o['order']['id'],))['failure'])

    def test_a_failed_attempt_is_noted_and_the_payment_can_still_be_completed(self):
        o = self.order()
        checkout, (body, headers) = self.event(o, event='payment.failed', event_id='evt_failed', status='failed', extra={'error_description': 'Card declined'})
        self.assertEqual(self.post_webhook(body, headers)[0], 200)
        row = self.db.one('SELECT status, failure FROM payments WHERE order_id = ?', (o['order']['id'],))
        self.assertEqual((row['status'], row['failure']), ('created', 'Card declined'))
        pid = self.rzp.capture(checkout['orderId'])
        self.ok('POST', f"/api/orders/{o['order']['id']}/payments/verify", self.verify_body(checkout, pid), o['buyer'])
        self.assertEqual(self.advance(o)['status'], 'paid')

    def test_an_event_for_an_order_we_never_made_is_acknowledged_and_recorded(self):
        body, headers = self.rzp.webhook('payment.captured', 'order_notours', 'pay_x', 5000, 'evt_stranger')
        self.assertEqual(self.post_webhook(body, headers)[0], 200)
        self.assertEqual(self.db.one('SELECT outcome FROM payment_events WHERE provider_event_id = ?', ('evt_stranger',))['outcome'], 'unknown_order')

    def test_an_event_of_another_kind_is_ignored(self):
        o = self.order()
        _, (body, headers) = self.event(o, event='refund.processed', event_id='evt_refund')
        self.assertEqual(self.post_webhook(body, headers)[0], 200)
        self.assertEqual(self.advance(o)['status'], 'due')
        self.assertEqual(self.db.one('SELECT outcome FROM payment_events WHERE provider_event_id = ?', ('evt_refund',))['outcome'], 'ignored')

    def test_a_signed_body_that_is_not_an_event_is_refused(self):
        for raw in (b'not json', b'{}', b'[]', b'{"event": "x"}'):
            sig = hmac.new(WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
            s, _, _ = self.post_webhook(raw, {'X-Razorpay-Signature': sig, 'X-Razorpay-Event-Id': 'evt_junk', 'Content-Type': 'application/json'})
            self.assertEqual(s, 400, raw)
        self.assertEqual(self.post_webhook(b'x' * 200_000, {'X-Razorpay-Signature': 'a', 'X-Razorpay-Event-Id': 'e'})[0], 413)

    def test_an_event_without_an_id_is_refused(self):
        o = self.order()
        _, (body, headers) = self.event(o, event_id='evt_noid')
        del headers['X-Razorpay-Event-Id']
        self.assertEqual(self.post_webhook(body, headers)[0], 400)

    def test_six_events_at_once_for_one_payment_record_it_once(self):
        o = self.order()
        checkout = self.start(o)['checkout']
        results = []

        def go(n):
            body, headers = self.rzp.webhook('payment.captured', checkout['orderId'], 'pay_race', checkout['amount'], f'evt_race_{n}')
            results.append(self.post_webhook(body, headers)[0])
        threads = [threading.Thread(target=go, args=(n,)) for n in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results, [200] * 6)
        outcomes = sorted(r['outcome'] for r in self.db.all("SELECT outcome FROM payment_events WHERE provider_event_id LIKE 'evt_race_%'"))
        self.assertEqual(outcomes, ['already_paid'] * 5 + ['paid'])

    def test_a_second_charge_for_an_order_is_flagged_for_a_refund(self):
        o = self.order()
        checkout, pid = self.pay(o)
        self.ok('POST', f"/api/orders/{o['order']['id']}/payments/verify", self.verify_body(checkout, pid), o['buyer'])
        self.db.write("INSERT INTO payments(order_id, payer_id, provider_order_id, amount_paise, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                      (o['order']['id'], o['bu']['id'], 'order_second', checkout['amount'], now_ms(), now_ms()))
        body, headers = self.rzp.webhook('payment.captured', 'order_second', 'pay_second', checkout['amount'], 'evt_second_charge')
        self.assertEqual(self.post_webhook(body, headers)[0], 200)
        row = self.db.one("SELECT status, failure FROM payments WHERE provider_order_id = 'order_second'")
        self.assertEqual(row['status'], 'failed')
        self.assertIn('refund', row['failure'])
        self.assertEqual(self.db.one('SELECT outcome FROM payment_events WHERE provider_event_id = ?', ('evt_second_charge',))['outcome'], 'duplicate_needs_refund')


class Reconciling(PaymentCase):
    def age(self, order_id, minutes):
        self.db.write('UPDATE payments SET created_at = ? WHERE order_id = ?', (now_ms() - minutes * 60_000, order_id))

    def test_a_payment_whose_webhook_never_came_is_found_at_razorpay(self):
        o = self.order()
        self.pay(o)
        self.age(o['order']['id'], 10)
        self.assertEqual(payments.reconcile(self.httpd.app)['paid'], 1)
        self.assertEqual(self.advance(o)['status'], 'paid')
        self.assertEqual(payments.reconcile(self.httpd.app)['paid'], 0, 'a second run finds nothing more to do')

    def test_a_very_recent_payment_is_left_for_its_webhook(self):
        o = self.order()
        self.pay(o)
        self.assertEqual(payments.reconcile(self.httpd.app)['paid'], 0)
        self.assertEqual(self.advance(o)['status'], 'due')

    def test_an_authorised_but_not_captured_payment_is_not_counted(self):
        o = self.order()
        checkout = self.start(o)['checkout']
        self.rzp.capture(checkout['orderId'], status='authorized')
        self.age(o['order']['id'], 10)
        self.assertEqual(payments.reconcile(self.httpd.app)['paid'], 0)
        self.assertEqual(self.advance(o)['status'], 'due')

    def test_a_captured_payment_of_another_amount_is_not_counted(self):
        o = self.order()
        checkout = self.start(o)['checkout']
        self.rzp.capture(checkout['orderId'], amount=checkout['amount'] - 1)
        self.age(o['order']['id'], 10)
        self.assertEqual(payments.reconcile(self.httpd.app)['paid'], 0)

    def test_an_unpaid_payment_is_closed_after_a_day(self):
        o = self.order()
        self.start(o)
        self.age(o['order']['id'], 25 * 60)
        self.assertEqual(payments.reconcile(self.httpd.app)['expired'], 1)
        self.assertEqual(self.db.one('SELECT status FROM payments WHERE order_id = ?', (o['order']['id'],))['status'], 'expired')
        self.start(o)          # the buyer can begin again

    def test_when_razorpay_cannot_be_asked_nothing_is_decided(self):
        o = self.order()
        self.start(o)
        self.age(o['order']['id'], 25 * 60)
        self.rzp.fail_with = 503
        out = payments.reconcile(self.httpd.app)
        self.assertEqual((out['paid'], out['expired']), (0, 0))
        self.assertEqual(self.db.one('SELECT status FROM payments WHERE order_id = ?', (o['order']['id'],))['status'], 'created')


class NotSetUp(ApiTestCase):
    def test_without_keys_there_is_no_advance_and_the_routes_say_so(self):
        farmer, _, _ = self.register('farmer')
        buyer, _, _ = self.register('buyer', company='No Payments')
        lot = self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 5, 'grade': 'Grade A'}, farmer, 201)['lot']
        offer = self.ok('POST', '/api/offers', {'lotId': lot['id'], 'farmerLotId': lot['id'], 'price': 1000, 'quantity': 5}, buyer, 201)['offer']
        order = self.ok('POST', f"/api/lots/{lot['id']}/accept", {'optionId': offer['id'], 'offerId': offer['id'], 'buyer': 'No Payments', 'rate': 1000}, farmer, 201)['order']
        self.assertIsNone(order['advance'])
        self.ok('POST', f"/api/orders/{order['id']}/stage", {'stage': 1}, farmer)
        self.err('POST', f"/api/orders/{order['id']}/payments", {}, buyer, 503, 'payments_unavailable')
        self.assertEqual(self.call('POST', '/api/payments/razorpay/webhook', raw=b'{}')[0], 503)
        self.assertFalse(self.ok('GET', '/api/health')['features']['payments'])


if __name__ == '__main__':
    unittest.main()
