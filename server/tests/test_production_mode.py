"""With demo mode off the server shows and accepts only real things: no sample prices, listings, providers, pools or trips,
no estimate built from invented numbers, and "no recent data" instead of a made-up fallback."""
import json
import time
import types
import unittest
from datetime import timedelta

from server import net_returns, seed, tools
from server.alerts import today_ist
from server.tests.helpers import ApiTestCase
from server.tests.test_crop_health import TINY_JPEG

SAMPLE_LISTING = 'LOT-2242'          # a built-in sample listing (js/data.js, server/seed.json)


class Production(ApiTestCase):
    cfg_overrides = {'demo_mode': False, 'require_otp': False}      # these tests are not about the phone code

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.farmer, cls.farmer_user, _ = cls.register_one('farmer')
        cls.buyer, _, _ = cls.register_one('buyer', company='Real Buyers Ltd')

    @classmethod
    def register_one(cls, role, **extra):
        inst = cls('run')           # (ApiTestCase helpers are instance methods)
        return inst.register(role, **extra)

    def put_price(self, crop, market, price, age=0):
        day = today_ist() - timedelta(days=age)
        self.httpd.app.db.write("INSERT INTO mandi_prices(crop, mandi_key, mandi, state, price_date, price, source, fetched_at) VALUES (?,?,?,'Maharashtra',?,?,'data.gov.in',?)"
                                " ON CONFLICT DO NOTHING", (crop, market.lower(), market, day.isoformat(), price, int(time.time() * 1000)))

    def ctx(self):
        app = self.httpd.app
        return types.SimpleNamespace(cfg=app.cfg, db=app.db, user={'id': 1})

    # -- what is seeded -------------------------------------------------------
    def test_nothing_sample_is_in_the_database(self):
        db = self.httpd.app.db
        self.assertEqual(db.one('SELECT COUNT(*) AS n FROM pools')['n'], 0)
        self.assertEqual(db.one('SELECT COUNT(*) AS n FROM shared_trips')['n'], 0)
        self.assertEqual(db.one('SELECT COUNT(*) AS n FROM users WHERE is_demo = 1')['n'], 0)
        self.assertEqual(self.ok('GET', '/api/pools', token=self.farmer)['pools'], [])
        self.assertEqual(self.ok('GET', '/api/trips', token=self.farmer)['trips'], [])

    def test_the_catalogue_has_structure_but_no_invented_figures(self):
        cat = self.ok('GET', '/api/catalog')
        self.assertEqual((cat['buyers'], cat['transportProviders'], cat['storageFacilities']), ([], [], []))
        self.assertEqual(len(cat['orderStages']), 5)
        self.assertTrue(cat['commodities'])
        for c in cat['commodities']:
            self.assertEqual((c['mandis'], c['trend'], c['forecast']), ([], [], None), c['name'])

    def test_health_says_it_is_not_a_demo(self):
        h = self.ok('GET', '/api/health')
        self.assertFalse(h['demoMode'])
        self.assertFalse(h['features']['demoAccounts'])

    # -- bids -------------------------------------------------------------------
    def test_a_bid_on_a_sample_listing_is_refused_clearly(self):
        before = self.httpd.app.db.one('SELECT COUNT(*) AS n FROM offers')['n']
        s, d, _ = self.call('POST', '/api/offers', {'lotId': SAMPLE_LISTING, 'price': 1600, 'quantity': 5}, self.buyer)
        self.assertEqual((s, d['error']['code']), (404, 'sample_listing'))
        self.assertEqual(self.httpd.app.db.one('SELECT COUNT(*) AS n FROM offers')['n'], before, 'no offer may be created that reaches nobody')

    def test_a_bid_on_a_real_lot_still_works(self):
        lot = self.ok('POST', '/api/lots', {'crop': 'Wheat', 'quantity': 20, 'grade': 'Grade A'}, self.farmer, status=201)['lot']
        offer = self.ok('POST', '/api/offers', {'lotId': lot['id'], 'farmerLotId': lot['id'], 'price': 2300, 'quantity': 10}, self.buyer, status=201)['offer']
        self.assertEqual(offer['farmerLotId'], lot['id'])

    def test_an_unknown_listing_is_just_not_found(self):
        self.err('POST', '/api/offers', {'lotId': 'LOT-9999999', 'price': 1600, 'quantity': 5}, self.buyer, status=404, code='not_found')

    def test_an_order_cannot_be_made_up_without_a_buyers_bid(self):
        lot = self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 10, 'grade': 'Grade A'}, self.farmer, status=201)['lot']
        self.err('POST', f"/api/lots/{lot['id']}/accept", {'optionId': 'mandi-0', 'buyer': 'Nashik APMC', 'rate': 1700}, self.farmer, code='offer_required')
        offer = self.ok('POST', '/api/offers', {'lotId': lot['id'], 'farmerLotId': lot['id'], 'price': 1800, 'quantity': 10}, self.buyer, status=201)['offer']
        order = self.ok('POST', f"/api/lots/{lot['id']}/accept", {'optionId': f"offer-{offer['id']}", 'offerId': offer['id']}, self.farmer, status=201)
        self.assertEqual(order['order']['buyer'], 'Real Buyers Ltd')

    # -- providers ----------------------------------------------------------------
    def test_there_are_no_sample_providers_to_book(self):
        for kind in ('transport', 'storage'):
            self.err('POST', '/api/bookings', {'type': kind, 'name': 'Patil Logistics'}, self.farmer, status=404)

    # -- the estimate and the assistant's tools --------------------------------------
    def test_no_net_return_estimate_exists(self):
        self.assertEqual(net_returns.options('Onion', 'Grade A', self.httpd.app.cfg), [])
        result, summary = tools.compare_net_returns(self.ctx(), {'crop': 'Onion', 'quantity': 10})
        self.assertFalse(result['available'])
        self.assertNotIn('rankedByNet', result)
        self.assertEqual(summary['count'], 0)

    def test_the_price_tool_says_no_recent_data_instead_of_sample_prices(self):
        self.httpd.app.db.write('DELETE FROM mandi_prices')
        result, _ = tools.get_mandi_prices(self.ctx(), {'crop': 'Onion'})
        self.assertFalse(result['available'])
        self.assertNotIn('mandis', result)
        self.assertNotIn('SAMPLE', json.dumps(result))

    def test_the_price_tool_uses_stored_real_prices(self):
        self.httpd.app.db.write('DELETE FROM mandi_prices')
        self.put_price('Onion', 'Lasalgaon', 2750)
        self.put_price('Onion', 'Pune', 2000, age=9)           # too old: left out
        result, _ = tools.get_mandi_prices(self.ctx(), {'crop': 'Onion'})
        self.assertEqual([(m['market'], m['modalPrice']) for m in result['mandis']], [('Lasalgaon', 2750.0)])
        self.assertIn('stored', result['source'])

    def test_a_price_report_is_not_checked_against_sample_prices(self):
        self.httpd.app.db.write('DELETE FROM mandi_prices')
        self.httpd.app.db.write('DELETE FROM price_reports')
        body = {'crop': 'Onion', 'mandi': 'Lasalgaon', 'price': 90_000, 'quantity': 5}
        self.ok('POST', '/api/price-reports', body, self.farmer, status=201)      # nothing real to compare with: accepted, not judged by a made-up figure

    def test_a_price_report_is_checked_against_stored_real_prices(self):
        self.httpd.app.db.write('DELETE FROM price_reports')
        self.put_price('Wheat', 'Pune', 2400)
        self.err('POST', '/api/price-reports', {'crop': 'Wheat', 'mandi': 'Pune', 'price': 90_000, 'quantity': 5}, self.farmer, status=422, code='implausible')
        self.ok('POST', '/api/price-reports', {'crop': 'Wheat', 'mandi': 'Pune', 'price': 2300, 'quantity': 5}, self.farmer, status=201)

    # -- crop health ---------------------------------------------------------------
    def test_crop_health_without_an_ai_key_is_unavailable_not_an_example(self):
        s, d, _ = self.call('POST', '/api/crop-health', {'crop': 'Tomato', 'image': TINY_JPEG}, self.farmer)
        self.assertEqual((s, d['error']['code']), (503, 'ai_unavailable'))
        self.assertEqual(self.ok('GET', '/api/crop-health', token=self.farmer)['checks'], [])

    # -- what stays ----------------------------------------------------------------
    def test_stored_forecasts_and_prices_are_still_served(self):
        self.assertIn('available', self.ok('GET', '/api/forecast'))
        self.put_price('Cotton', 'Akola', 7000)
        self.assertTrue(self.ok('GET', '/api/prices?crop=Cotton')['available'])


class StartingOnADatabaseThatHadTheSamples(unittest.TestCase):
    """A deployment that ran in demo mode and is switched to production keeps no sample pools or trips, unless real people used them."""

    def test_unused_sample_pools_and_trips_are_removed_and_used_ones_kept(self):
        from server.app import App
        from server.config import Config
        from server.tests.testdb import TestSchema
        schema = TestSchema()
        self.addCleanup(schema.drop)
        cat = seed.catalogue()
        kept_pool, kept_trip = cat['pools'][0]['id'], cat['sharedTrips'][0]['id']
        demo = App(Config(**schema.config(), quiet=True, secret='s', demo_mode=True))
        try:
            db, now = demo.db, int(time.time() * 1000)
            self.assertEqual(db.one('SELECT COUNT(*) AS n FROM pools')['n'], len(cat['pools']))
            db.write("INSERT INTO users(phone, phone_display, role, full_name, name, password_hash, created_at) VALUES ('9111111111','9111111111','farmer','Real Farmer','Real','x',?)", (now,))
            farmer = db.one("SELECT id FROM users WHERE phone = '9111111111'")['id']
            db.write('INSERT INTO pool_contributions(pool_id, user_id, qty, updated_at) VALUES (?,?,?,?)', (kept_pool, farmer, 5, now))
            db.write('INSERT INTO trip_bookings(trip_id, user_id, qty, per_qtl, my_cost, created_at) VALUES (?,?,?,?,?,?)', (kept_trip, farmer, 5, 10, 50, now))
        finally:
            demo.close()
        production = App(Config(**schema.config(), quiet=True, secret='s', demo_mode=False))
        try:
            self.assertEqual([r['id'] for r in production.db.all('SELECT id FROM pools')], [kept_pool], 'only the pool someone contributed to remains')
            self.assertEqual([r['id'] for r in production.db.all('SELECT id FROM shared_trips')], [kept_trip], 'only the trip someone booked remains')
        finally:
            production.close()


class DemoAccountsAreClosedInProduction(unittest.TestCase):
    """The demo accounts have a published password. A database that ran in demo mode must not keep them when switched to production."""

    def test_switching_to_production_closes_them_and_leaves_real_users(self):
        from server.app import App
        from server.config import Config
        from server.tests.testdb import TestSchema
        schema = TestSchema()
        self.addCleanup(schema.drop)
        demo = App(Config(**schema.config(), quiet=True, secret='s', demo_mode=True))
        try:
            demo.db.write("INSERT INTO users(phone, phone_display, role, full_name, name, password_hash, created_at) VALUES ('9222222222','9222222222','buyer','Real Buyer','Real','x',?)", (int(time.time() * 1000),))
            self.assertEqual(demo.db.one('SELECT COUNT(*) AS n FROM users WHERE is_demo = 1 AND deleted_at IS NULL')['n'], 3)
        finally:
            demo.close()
        production = App(Config(**schema.config(), quiet=True, secret='s', demo_mode=False))
        try:
            self.assertEqual(production.db.one('SELECT COUNT(*) AS n FROM users WHERE is_demo = 1 AND deleted_at IS NULL')['n'], 0)
            closed = production.db.all('SELECT phone, password_hash, full_name FROM users WHERE is_demo = 1')
            self.assertEqual({r['password_hash'] for r in closed}, {''}, 'no password is left to guess')
            self.assertTrue(all(r['phone'].startswith('deleted:') for r in closed))
            self.assertEqual(production.db.one("SELECT full_name FROM users WHERE phone = '9222222222'")['full_name'], 'Real Buyer')
        finally:
            production.close()


class CatalogueHelper(unittest.TestCase):
    def test_demo_mode_keeps_everything_and_production_keeps_structure_only(self):
        from server.config import Config
        demo, real = seed.catalogue_for(Config(demo_mode=True)), seed.catalogue_for(Config(demo_mode=False))
        self.assertTrue(demo['buyers'] and demo['availableLots'] and demo['commodities'][0]['mandis'])
        for name in seed.SAMPLE_LISTS:
            self.assertEqual(real[name], [], name)
        self.assertEqual([c['name'] for c in real['commodities']], [c['name'] for c in demo['commodities']])
        self.assertEqual(real['orderStages'], demo['orderStages'])
        self.assertTrue(seed.catalogue()['buyers'], 'the original is not touched')


if __name__ == '__main__':
    unittest.main()
