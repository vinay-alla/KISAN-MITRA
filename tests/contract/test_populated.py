"""The same routes again with every optional part filled in, so that a field which is usually null or empty
still has its type recorded: ratings, FPO names, photos, contract orders and claims, grievance handling."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from harness import IMAGE, PASSWORD, ContractCase, demo_only, only, save_snapshots, today, uid_text


def tearDownModule():
    save_snapshots()


class Populated(ContractCase):
    def rated_pair(self, farmer=None, buyer=None):
        """Two people with a delivered, paid order who have rated each other."""
        farmer = farmer or self.farmer(fpo=f'FPO {uid_text()}')
        buyer = buyer or self.buyer(company=self.need('GET', '/api/catalog')['buyers'][0]['name'])
        *_, order = self.order(farmer, buyer, stage=4)
        self.need('POST', f"/api/orders/{order['id']}/rating", {'stars': 5, 'paidOnTime': True, 'comment': 'Good'}, farmer)
        self.need('POST', f"/api/orders/{order['id']}/rating", {'stars': 4}, buyer)
        return farmer, buyer, order

    @demo_only
    def test_lots_and_market(self):
        farmer, buyer, _ = self.rated_pair()
        lot = self.lot(farmer, photo=IMAGE)
        self.check('GET /api/lots/{id}', buyer, case='populated', params={'id': lot['id']})
        self.check('GET /api/market/lots', buyer, case='populated', query={'q': 'Nashik', 'limit': 100}, focus=only('lots', 'id', lot['id']))

    @demo_only
    def test_offers_and_demands(self):
        farmer, buyer, _ = self.rated_pair()
        lot = self.lot(farmer)
        self.offer(buyer, lot)
        self.check('GET /api/offers', buyer, case='populated')
        demand = self.need('POST', '/api/demands', {'crop': 'Onion', 'quantity': 30, 'price': 2500, 'neededBy': today(20), 'note': 'Dry'}, buyer)['demand']
        self.need('POST', f"/api/demands/{demand['id']}/respond", {'lotId': lot['id']}, farmer)
        self.check('GET /api/demands', farmer, case='populated', query={'crop': 'Onion'}, focus=only('demands', 'id', demand['id']))

    @demo_only
    def test_trip_and_pool_membership(self):
        farmer = self.farmer()
        trip = max(self.need('GET', '/api/trips', who=farmer)['trips'], key=lambda t: t['seatsLeft'])
        self.need('POST', f"/api/trips/{trip['id']}/book", {'qty': 1}, farmer)
        try:
            self.check('GET /api/trips', farmer, case='booked', focus=only('trips', 'id', trip['id']))
        finally:
            self.need('DELETE', f"/api/trips/{trip['id']}/book", who=farmer)
        pool = self.need('GET', '/api/pools', who=farmer)['pools'][0]
        first_tier = min(t['minQty'] for t in pool['tiers'])
        qty = max(1, first_tier - pool['pooledQty'])
        self.lot(farmer, crop=pool['crop'], quantity=qty)
        self.need('PUT', f"/api/pools/{pool['id']}/contribution", {'qty': qty}, farmer)
        try:
            self.check('GET /api/pools', farmer, case='tier-reached', focus=only('pools', 'id', pool['id']))
        finally:
            self.need('DELETE', f"/api/pools/{pool['id']}/contribution", who=farmer)

    def contracts_of_every_kind(self):
        farmer, buyer, _ = self.rated_pair()
        mandi = self.price(price=1750)
        _, _, offered = self.contract(farmer, buyer)
        formula = self.terms(priceType='formula', mandi=mandi, pct=5)
        del formula['price']
        self.need('POST', '/api/contracts', {'lotId': self.lot(farmer)['id'], **formula}, buyer)
        _, _, claimed = self.contract(farmer, buyer, accept=True)
        self.backdate_contract(claimed['id'], -10, -2)
        self.need('GET', f"/api/contracts/{claimed['id']}", who=farmer)
        self.need('POST', f"/api/contracts/{claimed['id']}/claim-default", {'reason': 'Goods were not delivered.'}, buyer)
        _, _, delivered = self.contract(farmer, buyer, accept=True)
        self.backdate_contract(delivered['id'], -1, 5)
        order = self.need('GET', f"/api/contracts/{delivered['id']}", who=farmer)['contract']['orderId']
        for stage in (1, 2, 3, 4):
            self.need('POST', f'/api/orders/{order}/stage', {'stage': stage}, farmer)
        _, _, cancelled = self.contract(farmer, buyer, accept=True)
        self.need('POST', f"/api/contracts/{cancelled['id']}/cancel", {'reason': 'Plans changed.'}, buyer)
        _, _, defaulted = self.contract(farmer, buyer, accept=True)
        self.backdate_contract(defaulted['id'], 3, 8)
        self.need('POST', f"/api/contracts/{defaulted['id']}/cancel", {'reason': 'Too late now.', 'acceptDefault': True}, buyer)
        return farmer, buyer, claimed

    @demo_only
    def test_contracts(self):
        self.admin()
        farmer, _, claimed = self.contracts_of_every_kind()
        self.check('GET /api/contracts', farmer, case='populated')
        self.check('GET /api/contracts/{id}', farmer, case='claimed', params={'id': claimed['id']})
        self.check('GET /api/earnings', farmer, case='populated')

    @demo_only
    def test_sync_farmer(self):
        self.admin()
        farmer, buyer, _ = self.contracts_of_every_kind()
        lot = self.lot(farmer, photo=IMAGE)
        self.offer(buyer, lot)
        self.need('POST', f"/api/lots/{self.lot(farmer)['id']}/accept", {'optionId': 'mandi:Lasalgaon', 'buyer': 'Lasalgaon Mandi', 'rate': 1550}, farmer)
        self.grievance(farmer)
        self.need('POST', '/api/bookings', {'type': 'storage', 'name': self.need('GET', '/api/catalog')['storageFacilities'][0]['name']}, farmer)
        pool = self.need('GET', '/api/pools', who=farmer)['pools'][0]
        trip = max(self.need('GET', '/api/trips', who=farmer)['trips'], key=lambda t: t['seatsLeft'])
        self.lot(farmer, crop=pool['crop'])
        self.need('PUT', f"/api/pools/{pool['id']}/contribution", {'qty': 1}, farmer)
        self.need('POST', f"/api/trips/{trip['id']}/book", {'qty': 1}, farmer)
        try:
            self.check('GET /api/sync', farmer, case='farmer-populated')
        finally:
            self.need('DELETE', f"/api/pools/{pool['id']}/contribution", who=farmer)
            self.need('DELETE', f"/api/trips/{trip['id']}/book", who=farmer)

    @demo_only
    def test_sync_buyer(self):
        self.admin()
        farmer, buyer, _ = self.contracts_of_every_kind()
        lot = self.lot(farmer, photo=IMAGE)
        self.offer(buyer, lot)
        self.grievance(buyer)
        self.need('POST', '/api/bookings', {'type': 'transport', 'name': self.need('GET', '/api/catalog')['transportProviders'][0]['name']}, buyer)
        self.check('GET /api/sync', buyer, case='buyer-populated', focus=only('marketLots', 'id', lot['id']))

    def test_chat(self):
        farmer, buyer, chat = self.chat()
        self.need('POST', f"/api/chats/{chat['id']}/messages", {'clientId': uid_text(), 'body': 'Photo attached', 'image': IMAGE}, buyer)
        self.need('POST', f"/api/chats/{chat['id']}/messages", {'clientId': uid_text(), 'quick': 'tomorrow'}, farmer)
        self.need('POST', f"/api/chats/{chat['id']}/read", {}, farmer)
        self.check('GET /api/chats/{id}', buyer, case='populated', params={'id': chat['id']})
        self.check('GET /api/chats', buyer, case='populated')

    def test_alerts(self):
        farmer = self.farmer()
        mandi = self.price(price=1750)
        self.need('POST', '/api/alerts', {'crop': 'Onion', 'mandi': mandi, 'targetPrice': 1700, 'watchRise': False}, farmer)
        self.need('POST', '/api/alerts', {'crop': 'Onion', 'radiusKm': 500, 'lat': 20.0, 'lon': 73.79, 'near': 'Nashik', 'targetPrice': 900000, 'watchRise': False}, farmer)
        self.check('GET /api/alerts', farmer, case='populated')
        self.history()
        # whether the AI stand-in was called depends on which tests ran before, so that map is not recorded
        self.check('GET /api/admin/metrics', self.admin(), case='populated',
                   focus=lambda b: {**b, 'metrics': {**b['metrics'], 'assistant': {**b['metrics']['assistant'], 'byKind': {}}}})

    def test_admin_grievances(self):
        admin = self.admin()
        owner = self.farmer()
        handled = self.grievance(owner)['id']
        self.need('POST', f'/api/admin/grievances/{handled}/assign', {}, admin)
        self.need('POST', f'/api/admin/grievances/{handled}/escalate', {'note': 'Needs a second look.'}, admin)
        self.need('POST', f'/api/admin/grievances/{handled}/resolve', {'note': 'Payment was traced and sent.'}, admin)
        farmer, buyer, chat = self.chat()
        self.say(buyer, chat)
        reported = self.need('POST', f"/api/chats/{chat['id']}/report", {'reason': 'Rude and abusive messages.', 'block': True}, farmer)['grievanceId']
        farmer2, buyer2, contract = self.contract(accept=True)
        self.backdate_contract(contract['id'], -10, -2)
        self.need('GET', f"/api/contracts/{contract['id']}", who=farmer2)
        self.need('POST', f"/api/contracts/{contract['id']}/claim-default", {'reason': 'Goods were not delivered.'}, buyer2)
        self.need('POST', f"/api/contracts/{contract['id']}/dispute", {'reason': 'The buyer did not send a truck.'}, farmer2)
        disputed = next(g['id'] for g in self.need('GET', '/api/grievances', who=farmer2)['grievances'])
        wanted = {handled, reported, disputed}

        def focus(body):
            found = [g for g in body['grievances'] if g['id'] in wanted]
            self.assertEqual(len(found), 3)
            return {**body, 'grievances': found, 'admins': body['admins'][:1]}

        self.check('GET /api/admin/grievances', admin, case='populated', query={'status': 'all'}, focus=focus)

    def test_admin_reviewed(self):
        admin = self.admin()
        buyer = self.buyer()
        version = self.submit_kyc(buyer, {'pan': 'ABCDE1234F', 'gstin': '27ABCDE1234F1Z5'})['application']['version']
        self.need('POST', f'/api/admin/kyc/{buyer.id}/decision', {'decision': 'approve', 'version': version, 'note': 'Checked.'}, admin)
        self.check('GET /api/admin/kyc', admin, case='approved', query={'status': 'approved'}, focus=only('applications', 'userId', buyer.id))
        self.check('GET /api/kyc', buyer, case='approved')
        self.need('POST', f'/api/admin/users/{buyer.id}/suspend', {'reason': 'Contract test suspension.'}, admin)
        self.check('GET /api/admin/users', admin, case='suspended', query={'q': buyer.profile['company']}, focus=only('users', 'id', buyer.id))
        farmer, other, chat = self.chat()
        self.say(other, chat)
        self.need('POST', f"/api/chats/{chat['id']}/report", {'reason': 'Rude and abusive messages.'}, farmer)
        rid = next(r['id'] for r in self.need('GET', '/api/admin/chat-reports', who=admin)['reports'] if r['chatId'] == chat['id'])
        self.need('POST', f'/api/admin/chat-reports/{rid}/review', {'action': 'dismiss', 'note': 'Nothing wrong here.'}, admin)
        self.check('GET /api/admin/chat-reports', admin, case='reviewed', query={'status': 'reviewed'}, focus=only('reports', 'id', rid))

    @demo_only
    def test_earnings_for_fpo_with_a_pool(self):
        admin = self.admin()
        operator = self.operator()
        farmer = self.farmer(fpo=operator.profile['fpo'])
        self.need('PUT', '/api/earnings/fpo-share', {'share': True}, farmer)
        self.price(crop='Onion', price=1500)      # so the sale has a same-day market price to be compared with
        self.order(farmer, stage=4)
        pool = self.need('GET', '/api/pools', who=farmer)['pools'][0]
        self.lot(farmer, crop=pool['crop'])
        self.need('PUT', f"/api/pools/{pool['id']}/contribution", {'qty': 1}, farmer)
        try:
            version = self.submit_kyc(operator, {'registration': 'REG-12345'})['application']['version']
            self.need('POST', f'/api/admin/kyc/{operator.id}/decision', {'decision': 'approve', 'version': version}, admin)
            self.check('GET /api/earnings', operator, case='fpo-populated', focus=lambda b: {**b, 'pools': b['pools'][:1]})
            self.check('GET /api/earnings', farmer, case='sharing')
        finally:
            self.need('DELETE', f"/api/pools/{pool['id']}/contribution", who=farmer)
