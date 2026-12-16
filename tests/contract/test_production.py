"""What a server with demo mode off answers differently since P5: no sample catalogue, and no sample data anywhere.
These run only against such a server (run_local.py starts one); the demo-mode passes cover the sample-catalogue cases.
Also the two routes P5 added, `GET /api/prices` and `GET /api/admin/ingestion`, which exist in both modes."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from harness import ADMIN_KEY, ContractCase, IMAGE, features, request, save_snapshots


def tearDownModule():
    save_snapshots()


class Prices(ContractCase):
    def test_prices_with_nothing_stored(self):
        self.check('GET /api/prices', query={'crop': 'Onion'})

    def test_prices_rejects_other_crops(self):
        self.check('GET /api/prices', case='bad-crop', query={'crop': 'Gold'}, status=400)
        self.check('GET /api/prices', case='no-crop', status=400)

    def test_prices_with_data(self):
        admin = {'X-Admin-Key': ADMIN_KEY}
        if not ADMIN_KEY:
            self.skipTest('set KM_CONTRACT_ADMIN_KEY')
        r = request('POST', '/api/admin/mandi-prices', body={'records': [{'crop': 'Wheat', 'mandi': 'Pune', 'price': 2400}]}, headers=admin)
        self.assertLess(r.status, 300, r.body)
        body = self.check('GET /api/prices', case='with-data', query={'crop': 'Wheat'})
        self.assertTrue(body['available'])

    def test_ingestion_runs(self):
        if not ADMIN_KEY:
            self.skipTest('set KM_CONTRACT_ADMIN_KEY')
        self.check('GET /api/admin/ingestion', headers={'X-Admin-Key': ADMIN_KEY}, auth='admin-key')


class ProductionMode(ContractCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if features()['demoMode']:
            raise unittest.SkipTest('this server is in demo mode')

    def test_catalog_has_structure_only(self):
        body = self.check('GET /api/catalog', case='production')
        self.assertEqual((body['buyers'], body['transportProviders'], body['storageFacilities']), ([], [], []))

    def test_no_sample_pools_or_trips(self):
        f = self.farmer()
        self.assertEqual(self.check('GET /api/pools', f, case='production')['pools'], [])
        self.assertEqual(self.check('GET /api/trips', f, case='production')['trips'], [])

    def test_a_bid_on_a_sample_listing_is_refused(self):
        self.check('POST /api/offers', self.buyer(), case='sample-listing', body={'lotId': 'LOT-2242', 'price': 1600, 'quantity': 5}, status=404)

    def test_an_order_needs_a_buyers_bid(self):
        f = self.farmer()
        lot = self.lot(f)
        self.check('POST /api/lots/{id}/accept', f, case='computed-option-production', params={'id': lot['id']}, status=400,
                   body={'optionId': 'mandi:Lasalgaon', 'buyer': 'Lasalgaon Mandi', 'rate': 1550})

    def test_there_are_no_providers_to_book(self):
        self.check('POST /api/bookings', self.farmer(), case='production', body={'type': 'storage', 'name': 'Anyone'}, status=404)

    def test_crop_health_without_ai(self):
        if features().get('ai'):
            self.skipTest('this server has the AI service')
        self.check('POST /api/crop-health', self.farmer(), case='production-no-ai', body={'crop': 'Tomato', 'image': IMAGE}, status=503)

    def test_health_says_it_is_not_a_demo(self):
        self.assertFalse(request('GET', '/api/health').body['demoMode'])


if __name__ == '__main__':
    unittest.main()
