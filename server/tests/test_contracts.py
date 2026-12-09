"""Forward contracts: the price formula, the state changes and what happens as time passes."""
import unittest
from datetime import date, timedelta

from server import contracts
from server.alerts import today_ist
from server.events import discard_events
from server.seed import reset_demo_data
from server.tests.helpers import ApiTestCase
from server.tests.test_realtime import Stream
from server.util import now_ms

DAY_MS = 86_400_000


def iso_day(offset):
    return (today_ist() + timedelta(days=offset)).isoformat()


class PriceFormula(unittest.TestCase):
    def test_mandi_price_plus_or_minus_a_percentage_to_the_nearest_rupee(self):
        for modal, pct, expected in ((2000, -2, 1960), (2000, 0, 2000), (2000, 5, 2100), (1999, -2, 1959), (1250, 0.2, 1253), (1000, -50, 500)):
            with self.subTest(modal=modal, pct=pct):
                self.assertEqual(contracts.formula_price(modal, pct), expected)

    def test_an_offer_lapses_after_a_week_or_when_delivery_would_start(self):
        now = now_ms()
        self.assertEqual(contracts.expiry_for(iso_day(30), now), now + 7 * DAY_MS)
        self.assertLess(contracts.expiry_for(iso_day(3), now), now + 4 * DAY_MS)


class ContractCase(ApiTestCase):
    _market = 0

    def db(self):
        return self.httpd.app.db

    def pair(self, **lot):
        farmer, fu, fbody = self.register('farmer', location='Sinnar')
        buyer, bu, _ = self.register('buyer', company='Forward Foods')
        made = self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 40, 'grade': 'Grade A', 'location': 'Niphad', **lot}, farmer, 201)['lot']
        return {'farmer': farmer, 'buyer': buyer, 'fu': fu, 'bu': bu, 'lot': made, 'fbody': fbody}

    def terms(self, **over):
        return {'quantity': 50, 'grade': 'Grade A', 'priceType': 'fixed', 'price': 1800,
                'windowStart': iso_day(20), 'windowEnd': iso_day(30), **over}

    def offer(self, p, **over):
        return self.ok('POST', '/api/contracts', {'lotId': p['lot']['id'], **self.terms(**over)}, p['buyer'], 201)['contract']

    def get(self, p, cid, who='farmer'):
        return self.ok('GET', f'/api/contracts/{cid}', token=p[who])['contract']

    def act(self, p, cid, who, action, status=200, **body):
        return self.call('POST', f'/api/contracts/{cid}/{action}', body, p[who])[:2] if status is None else \
            self.ok('POST', f'/api/contracts/{cid}/{action}', body, p[who], status)['contract']

    def refused(self, p, cid, who, action, code, status=409, **body):
        self.err('POST', f'/api/contracts/{cid}/{action}', body, p[who], status, code)

    def accepted(self, p, **over):
        c = self.offer(p, **over)
        return self.act(p, c['id'], 'farmer', 'accept', version=c['version'])

    def sweep(self, offset=0, later_days=0):
        moved = contracts.sweep(self.db(), today=today_ist() + timedelta(days=offset), now=now_ms() + later_days * DAY_MS)
        discard_events()
        return moved

    def shift_window(self, cid, start, end):
        """Pretend time has passed by moving the delivery window instead of the clock."""
        self.db().write('UPDATE contracts SET window_start = ?, window_end = ? WHERE id = ?', (iso_day(start), iso_day(end), cid))

    def opened(self, p, **over):
        """An accepted contract whose delivery window opened today, so it has an order."""
        c = self.accepted(p, **over)
        self.shift_window(c['id'], 0, 10)
        return self.get(p, c['id'])

    def advance(self, p, order_id, *stages):
        for stage in stages:
            self.ok('POST', f'/api/orders/{order_id}/stage', {'stage': stage}, p['farmer'])

    def price(self, mandi, value, offset=0, crop='Onion'):
        self.db().write('INSERT INTO mandi_prices(crop, mandi_key, mandi, state, price_date, price, source, fetched_at) VALUES (?,?,?,?,?,?,?,?)'
                        ' ON CONFLICT(crop, mandi_key, price_date) DO UPDATE SET price = excluded.price, mandi = excluded.mandi, fetched_at = excluded.fetched_at',
                        (crop, mandi.lower(), mandi, 'Maharashtra', iso_day(offset), value, 'test', now_ms()))

    def market(self):
        ContractCase._market += 1
        return f'Testmandi{ContractCase._market}'


class Offers(ContractCase):
    def test_offer_counter_accept_with_history_and_notifications(self):
        p = self.pair()
        self.ok('PATCH', '/api/me', {'language': 'मराठी'}, p['farmer'])
        c = self.offer(p, note='Call me on 98765 43210')
        self.assertEqual((c['status'], c['crop'], c['yourSide'], c['yourTurn'], c['actions']), ('offered', 'Onion', 'buyer', False, ['withdraw']))
        self.assertNotIn('43210', c['note'])
        self.assertNotIn('phone', c['farmer'])
        seen = self.get(p, c['id'])
        self.assertEqual((seen['yourTurn'], seen['actions']), (True, ['accept', 'counter', 'decline']))
        notes = self.ok('GET', '/api/notifications', token=p['farmer'])['notifications']
        self.assertTrue(any('आगाऊ कराराचा प्रस्ताव' in n['title'] and 'कांदा' in n['title'] for n in notes), notes)

        self.refused(p, c['id'], 'buyer', 'accept', 'not_your_turn', version=c['version'])
        countered = self.act(p, c['id'], 'farmer', 'counter', **self.terms(price=1950))
        self.assertEqual((countered['status'], countered['price'], countered['yourTurn']), ('countered', 1950, False))
        self.refused(p, c['id'], 'buyer', 'accept', 'terms_changed', version=c['version'])     # the screen they saw is old
        done = self.act(p, c['id'], 'buyer', 'accept', version=countered['version'])
        self.assertEqual((done['status'], done['price'], done['orderId'], done['actions']), ('accepted', 1950, None, ['cancel']))
        history = self.get(p, c['id'])['history']
        self.assertEqual([(h['action'], h['by']) for h in history], [('offered', 'buyer'), ('countered', 'farmer'), ('accepted', 'buyer')])
        self.assertEqual([h['detail']['price'] for h in history], [1800, 1950, 1950])
        self.refused(p, c['id'], 'farmer', 'decline', 'not_open')

    def test_decline_and_withdraw_close_the_offer(self):
        p = self.pair()
        c = self.offer(p)
        self.refused(p, c['id'], 'buyer', 'decline', 'not_your_turn')
        self.refused(p, c['id'], 'farmer', 'withdraw', 'not_your_turn')
        self.assertEqual(self.act(p, c['id'], 'farmer', 'decline')['status'], 'declined')
        self.refused(p, c['id'], 'farmer', 'accept', 'not_open', version=c['version'])
        again = self.offer(p)
        self.assertEqual(self.act(p, again['id'], 'buyer', 'withdraw')['status'], 'withdrawn')

    def test_bad_terms_are_refused(self):
        p = self.pair()
        for over, code in (({'windowStart': iso_day(7)}, 'bad_window'), ({'windowStart': iso_day(271), 'windowEnd': iso_day(272)}, 'bad_window'),
                           ({'windowEnd': iso_day(19)}, 'bad_window'), ({'windowEnd': iso_day(51)}, 'bad_window'),
                           ({'windowStart': 'soon'}, None), ({'priceType': 'barter'}, None), ({'price': 0}, None), ({'quantity': 0}, None),
                           ({'grade': 'A'}, None), ({'priceType': 'formula', 'mandi': 'Nowhere', 'pct': -2}, 'no_price_data'),
                           ({'quantity': 100_000, 'price': 1_000_000}, 'total_too_large')):
            with self.subTest(over=over):
                self.err('POST', '/api/contracts', {'lotId': p['lot']['id'], **self.terms(**over)}, p['buyer'], 400, code)
        mandi = self.market()
        self.price(mandi, 2000)
        self.err('POST', '/api/contracts', {'lotId': p['lot']['id'], **self.terms(priceType='formula', mandi=mandi, pct=-60)}, p['buyer'])

    def test_who_may_offer_and_who_may_look(self):
        p = self.pair()
        self.err('POST', '/api/contracts', {'lotId': p['lot']['id'], **self.terms()}, p['farmer'], 403)
        self.err('POST', '/api/contracts', {'lotId': 'LOT-000000', **self.terms()}, p['buyer'], 404)
        c = self.offer(p)
        stranger, _, _ = self.register('buyer', company='Nosy Ltd')
        self.err('GET', f"/api/contracts/{c['id']}", token=stranger, status=404)
        self.err('POST', f"/api/contracts/{c['id']}/withdraw", {}, stranger, 404)
        self.err('GET', '/api/contracts', status=401)
        self.assertEqual(self.ok('GET', '/api/contracts', token=stranger)['contracts'], [])
        self.err('POST', '/api/contracts', {'lotId': p['lot']['id'], **self.terms()}, self.demo('buyer'), 403, 'demo_locked')

    def test_a_buyer_cannot_flood_farmers(self):
        p = self.pair()
        for _ in range(contracts.MAX_OPEN_PER_BUYER):
            self.offer(p)
        self.err('POST', '/api/contracts', {'lotId': p['lot']['id'], **self.terms()}, p['buyer'], 409, 'too_many_contracts')

    def test_both_sides_hear_changes_live_and_in_the_sync_snapshot(self):
        p = self.pair()
        ticket = self.ok('POST', '/api/stream/ticket', {}, p['farmer'])['ticket']
        stream = Stream(self.base, ticket)
        try:
            stream.wait_for('hello')
            c = self.offer(p)
            event = stream.wait_for('contracts')
            self.assertIn(c['id'], str(event))
        finally:
            stream.close()
        for who in ('farmer', 'buyer'):
            self.assertEqual([x['id'] for x in self.ok('GET', '/api/sync', token=p[who])['contracts']], [c['id']])


class Expiry(ContractCase):
    def test_an_unanswered_offer_expires(self):
        p = self.pair()
        c = self.offer(p)
        self.assertEqual(self.sweep(), 0)
        self.db().write('UPDATE contracts SET expires_at = ? WHERE id = ?', (now_ms() - 1, c['id']))
        self.refused(p, c['id'], 'farmer', 'accept', 'not_open', version=c['version'])
        self.assertEqual(self.get(p, c['id'])['status'], 'expired')
        self.assertEqual(self.get(p, c['id'])['history'][-1]['action'], 'expired')

    def test_it_also_expires_when_delivery_would_have_started(self):
        p = self.pair()
        c = self.offer(p)
        self.sweep(offset=20)
        self.assertEqual(self.get(p, c['id'])['status'], 'expired')

    def test_countering_restarts_the_clock(self):
        p = self.pair()
        c = self.offer(p)
        self.db().write('UPDATE contracts SET expires_at = ? WHERE id = ?', (now_ms() + 60_000, c['id']))
        countered = self.act(p, c['id'], 'farmer', 'counter', **self.terms(price=1900))
        self.assertGreater(countered['expiresAt'], iso_day(5))


class Delivery(ContractCase):
    def test_an_accepted_contract_becomes_an_order_when_the_window_opens(self):
        p = self.pair()
        c = self.accepted(p)
        self.sweep(offset=19)
        self.assertEqual(self.get(p, c['id'])['status'], 'accepted')
        self.sweep(offset=20)
        now = self.get(p, c['id'])
        self.assertEqual((now['status'], now['orderStage'], now['orderRate'], now['orderAmount'], now['provisional']), ('active', 0, 1800, 90000, False))
        for who in ('farmer', 'buyer'):
            orders = self.ok('GET', '/api/orders', token=p[who])['orders']
            self.assertEqual([(o['id'], o['quantity'], o['buyer']) for o in orders], [(now['orderId'], 50, 'Forward Foods')])
        lots = {l['id']: l for l in self.ok('GET', '/api/lots', token=p['farmer'])['lots']}
        made = next(l for i, l in lots.items() if i != p['lot']['id'])
        self.assertEqual((made['status'], made['quantity'], made['location']), ('Offer Accepted', 50, 'Niphad'))
        self.assertEqual(lots[p['lot']['id']]['status'], 'Recommendation Ready')      # the lot the buyer started from is untouched
        # the 24-hour "cancel acceptance" button must not undo a contract
        self.err('POST', f"/api/lots/{made['id']}/cancel-accept", {}, p['farmer'], 409, 'nothing_to_cancel')
        self.assertEqual(self.sweep(offset=20), 0)                                    # only once

    def test_reading_the_contract_opens_a_due_window_without_the_background_thread(self):
        p = self.pair()
        self.assertEqual(self.opened(p)['status'], 'active')

    def test_delivery_and_payment_complete_it_and_count_for_both(self):
        p = self.pair()
        c = self.opened(p)
        self.advance(p, c['orderId'], 1, 2, 3)
        self.assertEqual(self.get(p, c['id'])['deliveredOn'], iso_day(0))
        self.advance(p, c['orderId'], 4)
        done = self.get(p, c['id'])
        self.assertEqual((done['status'], done['actions']), ('completed', []))
        for side in ('farmer', 'buyer'):
            self.assertEqual(done[side]['reputation']['contractsCompleted'], 1)
            self.assertNotIn('contractsDefaulted', done[side]['reputation'])
            self.assertEqual(done[side]['reputation']['count'], 0)

    def test_a_formula_price_is_fixed_from_the_delivery_days_mandi_price(self):
        p, mandi = self.pair(), self.market()
        self.price(mandi, 2000, offset=-5)
        c = self.offer(p, priceType='formula', mandi=mandi, pct=-2)
        self.assertEqual((c['price'], c['mandi'], c['pct'], c['today']['price']), (None, mandi, -2, 1960))
        self.act(p, c['id'], 'farmer', 'accept', version=c['version'])
        self.shift_window(c['id'], 0, 10)
        opened = self.get(p, c['id'])
        self.assertEqual((opened['orderRate'], opened['provisional']), (1960, True))
        self.price(mandi, 2500, offset=0)
        self.advance(p, opened['orderId'], 1, 2, 3)
        priced = self.get(p, c['id'])
        self.assertEqual((priced['orderRate'], priced['orderAmount'], priced['provisional']), (2450, 2450 * 50, False))
        self.assertEqual(next(h for h in priced['history'] if h['action'] == 'priced')['detail'], {'price': 2450, 'modal': 2500, 'priceDate': iso_day(0)})

    def test_it_waits_for_the_delivery_days_price_before_using_an_earlier_one(self):
        p, mandi = self.pair(), self.market()
        self.price(mandi, 3000, offset=-1)
        c = self.opened(p, priceType='formula', mandi=mandi, pct=0)
        self.advance(p, c['orderId'], 1, 2, 3)
        self.assertTrue(self.get(p, c['id'])['provisional'])
        self.sweep(offset=2)
        self.assertTrue(self.get(p, c['id'])['provisional'])
        self.sweep(offset=3)
        priced = self.get(p, c['id'])
        self.assertEqual((priced['provisional'], priced['orderRate']), (False, 3000))

    def test_with_no_price_near_delivery_it_stays_provisional_and_paid_amounts_are_never_rewritten(self):
        p, mandi = self.pair(), self.market()
        self.price(mandi, 2000, offset=-30)
        c = self.opened(p, priceType='formula', mandi=mandi, pct=0)
        self.advance(p, c['orderId'], 1, 2, 3)
        self.sweep(offset=5)
        self.assertTrue(self.get(p, c['id'])['provisional'])
        self.advance(p, c['orderId'], 4)
        self.price(mandi, 9000, offset=0)
        self.sweep(offset=5)
        done = self.get(p, c['id'])
        self.assertEqual((done['status'], done['provisional'], done['orderRate']), ('completed', True, 2000))

    def test_markets_that_a_formula_can_use_are_listed(self):
        p, mandi = self.pair(), self.market()
        self.price(mandi, 2000, offset=-3)
        self.price(mandi, 2100, offset=-1)
        markets = self.ok('GET', '/api/contract-markets?crop=Onion', token=p['buyer'])['markets']
        self.assertEqual([m for m in markets if m['mandi'] == mandi], [{'mandi': mandi, 'price': 2100, 'priceDate': iso_day(-1)}])
        self.err('GET', '/api/contract-markets?crop=Mango', token=p['buyer'])


class CancelAndDefault(ContractCase):
    def reputation(self, p, who):
        uid = p['fu' if who == 'farmer' else 'bu']['id']
        return self.ok('GET', f'/api/users/{uid}/reputation', token=p['buyer'])['reputation']

    def test_free_cancellation_a_week_or_more_before_delivery(self):
        p = self.pair()
        c = self.accepted(p)
        self.assertEqual((c['lateCancel'], c['freeCancelUntil']), (False, iso_day(13)))
        out = self.act(p, c['id'], 'farmer', 'cancel', reason='Crop failed')
        self.assertEqual((out['status'], out['cancelledBy'], out['defaultedBy']), ('cancelled', 'you', None))
        self.assertNotIn('contractsDefaulted', self.reputation(p, 'farmer'))
        self.refused(p, c['id'], 'buyer', 'cancel', 'not_binding')

    def test_cancelling_late_is_a_default_and_must_be_confirmed(self):
        p = self.pair()
        c = self.accepted(p)
        self.shift_window(c['id'], 6, 12)
        self.refused(p, c['id'], 'buyer', 'cancel', 'late_cancel')
        self.refused(p, c['id'], 'buyer', 'cancel', 'late_cancel', acceptDefault='yes')
        out = self.act(p, c['id'], 'buyer', 'cancel', acceptDefault=True)
        self.assertEqual((out['status'], out['defaultedBy']), ('defaulted', 'you'))
        self.assertEqual(self.reputation(p, 'buyer')['contractsDefaulted'], 1)
        self.assertNotIn('contractsDefaulted', self.reputation(p, 'farmer'))

    def test_cancelling_after_the_window_opened_removes_the_untouched_order_but_not_a_started_one(self):
        p = self.pair()
        c = self.opened(p)
        self.assertEqual(self.act(p, c['id'], 'farmer', 'cancel', acceptDefault=True)['status'], 'defaulted')
        self.assertEqual(self.ok('GET', '/api/orders', token=p['farmer'])['orders'], [])
        self.assertEqual([l['id'] for l in self.ok('GET', '/api/lots', token=p['farmer'])['lots']], [p['lot']['id']])
        q = self.pair()
        started = self.opened(q)
        self.advance(q, started['orderId'], 1)
        self.refused(q, started['id'], 'buyer', 'cancel', 'pickup_started', acceptDefault=True)
        self.assertEqual(self.get(q, started['id'])['status'], 'active')

    def test_a_missed_window_can_be_claimed_and_becomes_a_default_if_unanswered(self):
        p = self.pair()
        c = self.opened(p)
        self.refused(p, c['id'], 'buyer', 'claim-default', 'cannot_claim', reason='Nothing was delivered at all')
        self.shift_window(c['id'], -12, -1)
        self.assertIn('claim-default', self.get(p, c['id'], 'buyer')['actions'])
        claimed = self.act(p, c['id'], 'buyer', 'claim-default', reason='Nothing was delivered at all')
        self.assertEqual((claimed['claim']['by'], claimed['claim']['disputed']), ('you', False))
        self.refused(p, c['id'], 'buyer', 'dispute', 'nothing_to_dispute', reason='I cannot answer my own claim')
        self.sweep(later_days=6)
        self.assertEqual(self.get(p, c['id'])['status'], 'active')
        self.sweep(later_days=8)
        out = self.get(p, c['id'])
        self.assertEqual((out['status'], out['defaultedBy']), ('defaulted', 'you'))
        self.assertEqual(self.reputation(p, 'farmer')['contractsDefaulted'], 1)
        self.assertEqual(self.ok('GET', '/api/orders', token=p['farmer'])['orders'], [])

    def test_a_disputed_claim_opens_a_grievance_and_does_not_decide_itself(self):
        p = self.pair()
        c = self.opened(p)
        self.shift_window(c['id'], -12, -1)
        self.act(p, c['id'], 'buyer', 'claim-default', reason='Nothing was delivered at all')
        out = self.act(p, c['id'], 'farmer', 'dispute', reason='The truck never came, call 9876543210')
        self.assertTrue(out['claim']['disputed'])
        mine = self.ok('GET', '/api/grievances', token=p['farmer'])['grievances']
        self.assertEqual([(g['type'], g['ref']) for g in mine], [('Contract dispute', c['orderId'])])
        self.assertNotIn('9876543210', mine[0]['description'])
        self.sweep(later_days=30)
        self.assertEqual(self.get(p, c['id'])['status'], 'active')

    def test_the_farmer_can_claim_non_payment_a_week_after_delivery(self):
        p = self.pair()
        c = self.opened(p)
        self.advance(p, c['orderId'], 1, 2, 3)
        self.assertNotIn('claim-default', self.get(p, c['id'])['actions'])
        self.db().write('UPDATE contracts SET delivered_on = ? WHERE id = ?', (iso_day(-8), c['id']))
        self.refused(p, c['id'], 'buyer', 'claim-default', 'cannot_claim', reason='I want to claim anyway')
        self.act(p, c['id'], 'farmer', 'claim-default', reason='Delivered but not paid')
        self.sweep(later_days=8)
        out = self.get(p, c['id'])
        self.assertEqual((out['status'], out['defaultedBy']), ('defaulted', 'them'))
        self.assertEqual(self.reputation(p, 'buyer')['contractsDefaulted'], 1)
        self.assertEqual(len(self.ok('GET', '/api/orders', token=p['farmer'])['orders']), 1)   # the delivered order remains

    def test_an_account_with_a_binding_contract_cannot_be_deleted(self):
        p = self.pair()
        c = self.accepted(p)
        self.err('DELETE', '/api/me', {'password': 'secret1'}, p['farmer'], 409, 'open_contracts')
        self.act(p, c['id'], 'farmer', 'cancel')
        self.ok('DELETE', '/api/me', {'password': 'secret1'}, p['farmer'])


class DemoContracts(ContractCase):
    def test_demo_accounts_can_try_it_and_are_reset(self):
        farmer, buyer = self.demo('farmer'), self.demo('buyer')
        lot = 'LOT-1042'                       # the demo farmer's lot on the demo buyer's marketplace
        self.ok('POST', '/api/contracts', {'lotId': lot, 'quantity': 10, 'grade': 'Grade A', 'priceType': 'fixed', 'price': 1500,
                                           'windowStart': iso_day(20), 'windowEnd': iso_day(25)}, buyer, 201)
        reset_demo_data(self.db())
        self.assertEqual(self.ok('GET', '/api/contracts', token=self.demo('farmer'))['contracts'], [])


class WindowDates(unittest.TestCase):
    def test_free_cancellation_ends_a_week_before_the_window(self):
        self.assertEqual(contracts.free_cancel_until({'window_start': '2027-01-20'}), date(2027, 1, 13))


if __name__ == '__main__':
    unittest.main()
