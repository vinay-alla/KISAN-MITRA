"""The earnings dashboard: totals, market comparison, savings, pending payments, buyer and FPO views."""
from datetime import datetime, timezone

from server.net_returns import options
from server.seed import reset_demo_data
from server.tests.helpers import ApiTestCase


def ms(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp() * 1000)


class EarningsCase(ApiTestCase):
    def setUp(self):
        db = self.httpd.app.db
        db.write('DELETE FROM mandi_prices')
        db.write('DELETE FROM pool_contributions')

    def db(self):
        return self.httpd.app.db

    def people(self, **farmer_extra):
        farmer, fu, _ = self.register('farmer', **farmer_extra)
        buyer, bu, _ = self.register('buyer', company='Ledger Foods')
        return {'farmer': farmer, 'buyer': buyer, 'fu': fu, 'bu': bu}

    def sale(self, p, crop='Onion', quantity=10, rate=1650, stages=4, agreed='2026-05-10T06:00', paid=None, buyer='buyer'):
        """A bid accepted and taken as far as `stages`, dated as asked."""
        lot = self.ok('POST', '/api/lots', {'crop': crop, 'quantity': quantity, 'grade': 'Grade A'}, p['farmer'], 201)['lot']
        offer = self.ok('POST', '/api/offers', {'lotId': lot['id'], 'farmerLotId': lot['id'], 'price': rate, 'quantity': quantity}, p[buyer], 201)['offer']
        order = self.ok('POST', f"/api/lots/{lot['id']}/accept", {'optionId': offer['id'], 'offerId': offer['id']}, p['farmer'], 201)['order']
        for stage in range(1, stages + 1):
            self.ok('POST', f"/api/orders/{order['id']}/stage", {'stage': stage}, p['farmer'])
        self.db().write('UPDATE orders SET created_at = ?, updated_at = ? WHERE id = ?', (ms(agreed), ms(paid or agreed), order['id']))
        self.db().write('UPDATE order_events SET at = ? WHERE order_id = ? AND stage = 4', (ms(paid or agreed), order['id']))
        return order['id']

    def price(self, crop, day, *prices):
        for n, price in enumerate(prices):
            self.db().write('INSERT INTO mandi_prices(crop, mandi_key, mandi, state, price_date, price, source, fetched_at) VALUES (?,?,?,?,?,?,?,?)',
                            (crop, f'market{n}', f'Market{n}', 'Maharashtra', day, price, 'test', 0))

    def earnings(self, token):
        return self.ok('GET', '/api/earnings', token=token)


class FarmerTotals(EarningsCase):
    def test_nothing_sold_yet(self):
        e = self.earnings(self.register('farmer')[0])
        self.assertEqual((e['totals']['sales'], e['totals']['amount'], e['totals']['averageRate'], e['byMonth']), (0, 0, None, []))
        self.assertEqual((e['market'], e['savings']['count'], e['pending']['sales']), ({'of': 0, 'compared': 0, 'byCrop': []}, 0, 0))

    def test_totals_per_crop_and_month_count_only_confirmed_payments(self):
        p = self.people()
        self.sale(p, 'Onion', 10, 1500, paid='2026-05-12T06:00')
        self.sale(p, 'Onion', 20, 1800, paid='2026-05-31T20:00')      # already 1 June in India
        self.sale(p, 'Wheat', 5, 2200, paid='2026-06-15T06:00')
        waiting = self.sale(p, 'Wheat', 8, 2300, stages=3)
        e = self.earnings(p['farmer'])
        self.assertEqual((e['totals']['amount'], e['totals']['quantity'], e['totals']['sales']), (15000 + 36000 + 11000, 35, 3))
        self.assertEqual([(c['crop'], c['amount'], c['quantity'], c['averageRate']) for c in e['byCrop']], [('Onion', 51000, 30, 1700), ('Wheat', 11000, 5, 2200)])
        self.assertEqual([(m['month'], m['amount']) for m in e['byMonth']], [('2026-05', 15000), ('2026-06', 47000)])
        self.assertEqual((e['pending']['amount'], [(s['id'], s['stage'], s['party']) for s in e['pending']['items']]), (18400, [(waiting, 3, 'Ledger Foods')]))
        self.assertEqual(len(e['sales']), 4)

    def test_did_i_beat_the_market_on_the_same_day(self):
        p = self.people()
        self.price('Onion', '2026-05-10', 1500, 1700)        # average 1600
        self.price('Onion', '2026-05-11', 1600)
        self.price('Onion', '2026-05-09', 9000)              # a neighbouring day is never used
        big = self.sale(p, quantity=30, rate=1550, agreed='2026-05-11T06:00')
        self.sale(p, quantity=10, rate=1650, agreed='2026-05-10T06:00')
        none = self.sale(p, quantity=10, rate=1700, agreed='2026-05-20T06:00')
        e = self.earnings(p['farmer'])
        m = e['market']
        self.assertEqual((m['compared'], m['of'], m['received'], m['mandiAverage'], m['difference'], m['diffPct']), (2, 3, 1575, 1600, -1000, -1.6))
        self.assertEqual([(c['crop'], c['compared']) for c in m['byCrop']], [('Onion', 2)])
        by_id = {s['id']: s for s in e['sales']}
        self.assertEqual((by_id[big]['mandiAverage'], by_id[big]['markets']), (1600, 1))
        self.assertEqual((by_id[none]['mandiAverage'], by_id[none]['markets']), (None, 0))

    def test_a_forward_contract_is_compared_on_its_delivery_day(self):
        p = self.people()
        order = self.sale(p, agreed='2026-05-10T06:00')
        self.db().write("INSERT INTO contracts(id, buyer_id, farmer_id, crop, quantity, grade, price_type, price, window_start, window_end, status, expires_at, order_id, delivered_on, created_at, updated_at)"
                        " VALUES ('CON-1', ?, ?, 'Onion', 10, 'Grade A', 'fixed', 1650, '2026-06-01', '2026-06-05', 'completed', ?, ?, '2026-06-02', ?, ?)",
                        (p['bu']['id'], p['fu']['id'], 0, order, 0, 0))
        self.price('Onion', '2026-05-10', 9000)
        self.price('Onion', '2026-06-02', 1500)
        sale = self.earnings(p['farmer'])['sales'][0]
        self.assertEqual((sale['priceDay'], sale['mandiAverage'], sale['contractId']), ('2026-06-02', 1500, 'CON-1'))

    def test_savings_come_only_from_picks_out_of_the_compare_list(self):
        p = self.people()
        listed = options('Onion', 'Grade A', self.httpd.app.cfg)
        nearest = min((o for o in listed if o['id'].startswith('mandi-')), key=lambda o: o['transport'])
        best = listed[0]

        def pick(option_id):
            lot = self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 10, 'grade': 'Grade A'}, p['farmer'], 201)['lot']
            self.ok('POST', f"/api/lots/{lot['id']}/accept", {'optionId': option_id, 'buyer': best['label'], 'rate': 99999}, p['farmer'], 201)
            return lot['id']

        lot = pick(best['id'])
        pick('something-else')
        self.sale(p)                                     # a buyer's bid records nothing
        s = self.earnings(p['farmer'])['savings']
        expected = (best['net'] - nearest['net']) * 10   # from the server's own estimates, not the rate the client sent
        self.assertEqual((s['count'], s['total'], s['items'][0]['baseline']), (1, expected, nearest['label']))
        self.ok('POST', f'/api/lots/{lot}/cancel-accept', {}, p['farmer'])
        self.assertEqual(self.earnings(p['farmer'])['savings']['count'], 0)

    def test_each_person_sees_only_their_own(self):
        a, b = self.people(), self.people()
        self.sale(a)
        self.assertEqual(self.earnings(b['farmer'])['sales'], [])
        self.assertEqual(self.earnings(b['buyer'])['sales'], [])
        self.err('GET', '/api/earnings', status=401)


class BuyerSpend(EarningsCase):
    def test_spend_per_crop_and_supplier(self):
        a, b = self.people(), self.people()
        b['buyer'] = a['buyer']                          # one buyer, two suppliers
        self.sale(a, 'Onion', 10, 1500)
        self.sale(a, 'Wheat', 10, 2000)
        self.sale(b, 'Onion', 30, 1600)
        self.sale(b, 'Onion', 5, 1000, stages=1)
        e = self.earnings(a['buyer'])
        self.assertEqual((e['role'], e['totals']['amount'], e['pending']['amount']), ('buyer', 15000 + 20000 + 48000, 5000))
        self.assertEqual([(c['crop'], c['amount']) for c in e['byCrop']], [('Onion', 63000), ('Wheat', 20000)])
        self.assertEqual([(s['supplier'], s['amount']) for s in e['bySupplier']], [(b['fu']['fullName'], 48000), (a['fu']['fullName'], 35000)])


class FpoView(EarningsCase):
    def operator(self, fpo):
        token, user, _ = self.register('fpo_operator', fpo=fpo)
        self.ok('PATCH', '/api/me', {'fpo': fpo}, token)
        return token, user

    def member(self, fpo, share=True, **sale):
        p = self.people()
        self.ok('PATCH', '/api/me', {'fpo': fpo}, p['farmer'])
        if share:
            self.ok('PUT', '/api/earnings/fpo-share', {'share': True}, p['farmer'])
        self.sale(p, **sale)
        return p

    def verify(self, user, fpo):
        self.db().write('INSERT INTO fpo_verifications(user_id, fpo, verified_at) VALUES (?,?,?)'
                             ' ON CONFLICT(user_id) DO UPDATE SET fpo = excluded.fpo, verified_at = excluded.verified_at', (user['id'], fpo, 0))

    def test_an_unverified_operator_sees_nobody(self):
        self.member('Hill FPO')
        token, _ = self.operator('Hill FPO')
        e = self.earnings(token)
        self.assertEqual((e['verified'], e['members'], e['totals']['amount']), (False, [], 0))

    def test_only_members_who_chose_to_share_are_counted_with_expected_pool_premiums(self):
        one = self.member('River FPO', quantity=10, rate=1000)
        two = self.member('River FPO', quantity=20, rate=2000, crop='Wheat')
        self.member('River FPO', share=False)
        self.member('Other FPO')
        self.ok('POST', '/api/lots', {'crop': 'Tomato', 'quantity': 40, 'grade': 'Premium Quality'}, one['farmer'], 201)
        self.ok('PUT', '/api/pools/P1/contribution', {'qty': 40}, one['farmer'])
        token, user = self.operator('River FPO')
        self.verify(user, 'River FPO')
        e = self.earnings(token)
        self.assertEqual([(m['name'], m['amount'], m['pooledQty']) for m in e['members']],
                         [(two['fu']['fullName'], 40000, 0), (one['fu']['fullName'], 10000, 40)])
        self.assertEqual((e['totals']['amount'], e['totals']['sales'], [c['crop'] for c in e['byCrop']]), (50000, 2, ['Wheat', 'Onion']))
        # pool P1 starts at 70 qtl; 40 more passes the 100 qtl tier (+40 a quintal), not the 150 qtl one
        self.assertEqual(e['pools'], [{'id': 'P1', 'crop': 'Tomato', 'buyer': 'AgroFresh Exports Pvt Ltd', 'pooledQty': 110, 'memberQty': 40, 'uplift': 40, 'expectedPremium': 1600}])
        self.assertEqual((e['expectedPremium'], e['members'][1]['expectedPremium']), (1600, 1600))
        self.assertNotIn('phone', str(e))

        self.ok('PUT', '/api/earnings/fpo-share', {'share': False}, one['farmer'])
        self.assertEqual(len(self.earnings(token)['members']), 1)

    def test_consent_and_verification_are_tied_to_the_fpo_named_at_the_time(self):
        p = self.member('Lake FPO')
        token, user = self.operator('Lake FPO')
        self.verify(user, 'Lake FPO')
        self.assertEqual(len(self.earnings(token)['members']), 1)
        self.ok('PATCH', '/api/me', {'fpo': 'Dune FPO'}, p['farmer'])
        self.assertEqual(self.earnings(token)['members'], [])
        self.assertFalse(self.earnings(p['farmer'])['share']['shared'])
        self.ok('PATCH', '/api/me', {'fpo': 'Dune FPO'}, token)
        self.assertFalse(self.earnings(token)['verified'])

    def test_sharing_needs_an_fpo_and_a_real_answer(self):
        farmer = self.register('farmer')[0]
        self.err('PUT', '/api/earnings/fpo-share', {'share': True}, farmer, 409, 'no_fpo')
        self.err('PUT', '/api/earnings/fpo-share', {'share': 'yes'}, farmer)
        self.err('PUT', '/api/earnings/fpo-share', {'share': True}, self.register('buyer', company='X Co')[0], 403)

    def test_the_demo_operator_sees_the_demo_farmer_only_and_reset_restores_it(self):
        self.member('Nashik Valley Farmers FPO')                # a real account naming the same FPO
        operator = self.demo('fpo_operator')
        e = self.earnings(operator)
        self.assertEqual((e['verified'], [m['name'] for m in e['members']]), (True, ['Ramesh Patil']))
        self.ok('PUT', '/api/earnings/fpo-share', {'share': False}, self.demo('farmer'))
        self.assertEqual(self.earnings(operator)['members'], [])
        reset_demo_data(self.db())
        self.assertEqual(len(self.earnings(self.demo('fpo_operator'))['members']), 1)
