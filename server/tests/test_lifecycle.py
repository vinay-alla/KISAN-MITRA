"""A whole life on one server: sign up with consent, trade, pay an advance, deliver, rate, complain, chat, download the data, leave.

Every step uses the real API against a real PostgreSQL and a stand-in for Razorpay. It is the same story the browser tests tell, told without a browser,
so that a break in the middle of it names the step."""
import json

from server.schema import metadata
from server.tests import test_payments as tp


class Lifecycle(tp.PaymentCase):
    cfg_overrides = {'require_consent': True, 'policy_version': 'v-life', 'export_per_hour': 50}

    def sign_up(self, role, name, phone, **extra):
        body = {'role': role, 'fullName': name, 'phone': phone, 'password': 'secret1', 'acceptPolicy': 'v-life', **extra}
        got = self.ok('POST', '/api/auth/register', body, status=201)
        return got['token'], got['user']

    def leftovers(self, needle):
        db, found = self.db, {}
        for table in metadata.tables.values():
            for column in table.columns:
                if str(column.type) in ('TEXT', 'VARCHAR'):
                    n = db.one(f'SELECT count(*) AS n FROM {table.name} WHERE {column.name} LIKE ?', (f'%{needle}%',))['n']
                    if n:
                        found[f'{table.name}.{column.name}'] = n
        return found

    def test_the_whole_life_of_a_sale(self):
        # 1. two people join, having accepted the notice
        self.err('POST', '/api/auth/register', {'role': 'farmer', 'fullName': 'No Consent', 'phone': '9333333330', 'password': 'secret1'}, status=400, code='policy_not_accepted')
        farmer, fu = self.sign_up('farmer', 'Lila Lifecycle', '9333333331', location='Nashik')
        buyer, bu = self.sign_up('buyer', 'Bhanu Lifecycle', '9333333332', company='Lifecycle Traders', location='Pune')
        self.assertEqual((fu['policyVersion'], bu['policyVersion']), ('v-life', 'v-life'))

        # 2. a lot, a bid, an accepted bid: an order that asks for an advance
        lot = self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 20, 'grade': 'Grade A', 'location': 'Nashik', 'askingPrice': 2100}, farmer, 201)['lot']
        offer = self.ok('POST', '/api/offers', {'lotId': lot['id'], 'farmerLotId': lot['id'], 'price': 2000, 'quantity': 20}, buyer, 201)['offer']
        order = self.ok('POST', f"/api/lots/{lot['id']}/accept", {'optionId': offer['id'], 'offerId': offer['id'], 'buyer': 'Lifecycle Traders', 'rate': 2000}, farmer, 201)['order']
        self.assertEqual(order['advance'], {'amount': 4000.0, 'status': 'due', 'paidAt': None})

        # 3. pickup waits for the advance; the buyer pays; pickup goes ahead
        self.err('POST', f"/api/orders/{order['id']}/stage", {'stage': 1}, farmer, status=409, code='advance_unpaid')
        checkout = self.ok('POST', f"/api/orders/{order['id']}/payments", {}, buyer, 201)['checkout']
        payment = self.rzp.capture(checkout['orderId'])
        self.ok('POST', f"/api/orders/{order['id']}/payments/verify",
                {'razorpayOrderId': checkout['orderId'], 'razorpayPaymentId': payment, 'razorpaySignature': self.rzp.checkout_signature(checkout['orderId'], payment)}, buyer)
        for stage in (1, 2, 3):
            self.ok('POST', f"/api/orders/{order['id']}/stage", {'stage': stage}, farmer if stage != 2 else buyer)

        # 4. they talk, rate each other, and one complains
        chat = self.ok('POST', '/api/chats', {'orderId': order['id']}, buyer, 201)['chat']
        self.ok('POST', f"/api/chats/{chat['id']}/messages", {'body': 'Pickup at 9 tomorrow', 'clientId': 'life-1'}, buyer, 201)
        self.ok('POST', f"/api/orders/{order['id']}/rating", {'stars': 5, 'comment': 'on time'}, buyer, 201)
        self.ok('POST', f"/api/orders/{order['id']}/rating", {'stars': 4}, farmer, 201)
        self.ok('POST', '/api/grievances', {'type': 'Payment delay', 'description': 'The balance was a day late, please look at it.', 'ref': order['id']}, farmer, 201)

        # 5. leaving is refused until the sale is finished, then the farmer is paid and may go
        self.err('DELETE', '/api/me', {'password': 'secret1'}, farmer, status=409, code='open_orders')
        self.err('DELETE', '/api/me', {'password': 'secret1'}, buyer, status=409, code='open_orders')
        self.ok('POST', f"/api/orders/{order['id']}/stage", {'stage': 4}, farmer)

        # 6. before leaving, the farmer downloads everything
        mine = self.ok('GET', '/api/me/export', token=farmer)
        self.assertEqual(mine['account']['full_name'], 'Lila Lifecycle')
        self.assertEqual([o['id'] for o in mine['orders']], [order['id']])
        self.assertEqual(len(mine['ratingsReceived']), 1)
        self.assertEqual(len(mine['grievances']), 1)
        self.assertEqual(len(mine['lots']), 1)
        self.assertNotIn('secret1', json.dumps(mine))
        self.assertNotIn(buyer, json.dumps(mine))

        # 7. the farmer leaves: nothing about them is left but what the buyer's records need
        self.ok('DELETE', '/api/me', {'password': 'secret1'}, farmer)
        self.err('GET', '/api/auth/me', token=farmer, status=401)
        self.err('POST', '/api/auth/login', {'phone': '9333333331', 'password': 'secret1'}, status=401)
        self.assertEqual(self.leftovers('9333333331'), {})
        seen = self.ok('GET', f"/api/orders/{order['id']}", token=buyer)['order']
        self.assertEqual((seen['stage'], seen['advance']['status']), (4, 'paid'), 'the buyer keeps the finished sale and the advance record')
        self.assertEqual(len(self.ok('GET', '/api/orders', token=buyer)['orders']), 1)

        # 8. the buyer leaves too; the number can be used again by someone new
        self.ok('DELETE', '/api/me', {'password': 'secret1'}, buyer)
        self.assertEqual(self.leftovers('9333333332'), {})
        again, user = self.sign_up('farmer', 'Someone New', '9333333331')
        self.assertTrue(again)
        self.assertEqual(self.ok('GET', '/api/orders', token=again)['orders'], [])
