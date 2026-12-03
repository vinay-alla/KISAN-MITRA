import unittest

from server import routes_chat
from server.seed import reset_demo_data
from server.tests.helpers import ApiTestCase
from server.tests.test_realtime import Stream

PHOTO = 'data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQ=='


class MaskTests(unittest.TestCase):
    def test_numbers_are_masked_however_they_are_typed(self):
        for text in ('call 9876543210', 'my no +91 98765 43210 ok', '098765-43210', '(98765) 43210', '9.8.7.6.5.4.3.2.1.0',
                     'फोन ९८७६५४३२१० करा', '+९१ ९८७६५ ४३२१०', '919876543210'):
            with self.subTest(text=text):
                out, masked = routes_chat.mask_phones(text)
                self.assertTrue(masked, out)
                self.assertNotRegex(out, r'\d{5}')

    def test_prices_quantities_and_dates_are_left_alone(self):
        for text in ('₹1645 per quintal for 120 qtl', 'total 197400 rupees', 'deliver on 12-12-2026', 'order ORD-12345678', '1234567890'):
            with self.subTest(text=text):
                self.assertEqual(routes_chat.mask_phones(text), (text, False))


class ChatTests(ApiTestCase):
    _n = 0

    def pair(self):
        farmer, fu, fbody = self.register('farmer')
        buyer, bu, bbody = self.register('buyer', company='Chat Traders')
        lot = self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 40, 'grade': 'Grade A', 'location': 'Nashik'}, farmer, 201)['lot']
        offer = self.ok('POST', '/api/offers', {'lotId': lot['id'], 'farmerLotId': lot['id'], 'price': 1600, 'quantity': 40}, buyer, 201)['offer']
        return {'farmer': farmer, 'buyer': buyer, 'fu': fu, 'bu': bu, 'lot': lot, 'offer': offer, 'fphone': fbody['phone'], 'bphone': bbody['phone']}

    def open(self, p, who='buyer', **target):
        return self.ok('POST', '/api/chats', target or {'offerId': p['offer']['id']}, p[who], 201)['chat']

    def say(self, token, chat_id, status=201, **message):
        ChatTests._n += 1
        message.setdefault('clientId', f'MSG-test-{ChatTests._n}')
        return self.ok('POST', f'/api/chats/{chat_id}/messages', message, token, status)

    def accept(self, p):
        return self.ok('POST', f"/api/lots/{p['lot']['id']}/accept", {'optionId': p['offer']['id'], 'offerId': p['offer']['id'], 'buyer': 'Chat Traders', 'rate': 1600}, p['farmer'], 201)['order']

    # ------------------------------------------------------------ who may start a chat

    def test_both_sides_of_a_bid_reach_the_same_chat(self):
        p = self.pair()
        a = self.open(p, 'buyer')
        b = self.open(p, 'farmer')
        c = self.open(p, 'buyer', lotId=p['lot']['id'])
        self.assertEqual({a['id'], b['id'], c['id']}, {a['id']})
        self.assertEqual((a['with'], b['with']), (p['fu']['fullName'], 'Chat Traders'))

    def test_a_stranger_cannot_open_or_read_someone_elses_chat(self):
        p = self.pair()
        chat = self.open(p)
        other, _, _ = self.register('buyer', company='Nosy Ltd')
        self.err('POST', '/api/chats', {'offerId': p['offer']['id']}, other, 404)
        self.err('GET', f"/api/chats/{chat['id']}", token=other, status=404)
        self.err('POST', f"/api/chats/{chat['id']}/messages", {'clientId': 'MSG-x-1', 'body': 'hi'}, other, 404)
        self.err('POST', f"/api/chats/{chat['id']}/read", {}, other, 404)
        self.err('POST', f"/api/chats/{chat['id']}/report", {'reason': 'not my chat at all'}, other, 404)
        self.err('GET', '/api/chats', status=401)

    def test_a_farmer_cannot_message_a_buyer_who_never_showed_interest(self):
        farmer, _, _ = self.register('farmer')
        lot = self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 5, 'grade': 'Grade A'}, farmer, 201)['lot']
        self.err('POST', '/api/chats', {'lotId': lot['id']}, farmer, 403)
        self.err('POST', '/api/chats', {}, farmer, 400)
        operator, _, _ = self.register('fpo_operator', fpo='Test FPO')
        self.err('GET', '/api/chats', token=operator, status=403)

    # ------------------------------------------------------------ messages and unread counts

    def test_messages_unread_counts_and_read_receipts(self):
        p = self.pair()
        chat = self.open(p)
        cid = chat['id']
        self.say(p['buyer'], cid, body='Is the onion dry?')
        self.say(p['buyer'], cid, quick='send_photo')
        inbox = self.ok('GET', '/api/chats', token=p['farmer'])
        self.assertEqual((inbox['unread'], inbox['chats'][0]['unread'], inbox['chats'][0]['last']['quick']), (2, 2, 'send_photo'))
        self.assertEqual(self.ok('GET', '/api/sync', token=p['farmer'])['unreadChats'], 2)
        self.assertEqual(self.ok('GET', '/api/chats', token=p['buyer'])['unread'], 0)
        # one notification for the burst, not one per message
        notes = [n for n in self.ok('GET', '/api/notifications', token=p['farmer'])['notifications'] if n['link'] == f'#/chats/{cid}']
        self.assertEqual(len(notes), 1)

        self.assertEqual(self.ok('POST', f'/api/chats/{cid}/read', {}, p['farmer'])['unread'], 0)
        seen = self.ok('GET', f'/api/chats/{cid}', token=p['buyer'])
        self.assertEqual([m['read'] for m in seen['messages']], [True, True])
        self.assertEqual(seen['chat']['readUpTo'], seen['messages'][-1]['id'])
        newer = self.ok('GET', f"/api/chats/{cid}?after={seen['messages'][0]['id']}", token=p['farmer'])
        self.assertEqual([m['quick'] for m in newer['messages']], ['send_photo'])
        self.assertEqual([m['mine'] for m in newer['messages']], [False])

    def test_a_retried_message_is_stored_once(self):
        p = self.pair()
        cid = self.open(p)['id']
        first = self.say(p['buyer'], cid, body='once', clientId='MSG-retry-1')['message']
        again = self.say(p['buyer'], cid, status=200, body='once', clientId='MSG-retry-1')['message']
        self.assertEqual(first['id'], again['id'])
        self.assertEqual(len(self.ok('GET', f'/api/chats/{cid}', token=p['farmer'])['messages']), 1)

    def test_bad_messages_are_refused(self):
        p = self.pair()
        cid = self.open(p)['id']
        path = f'/api/chats/{cid}/messages'
        self.err('POST', path, {'body': 'no id'}, p['buyer'], 400)
        self.err('POST', path, {'clientId': 'MSG-bad-001'}, p['buyer'], 400, 'empty_message')
        self.err('POST', path, {'clientId': 'MSG-bad-002', 'quick': 'free_money'}, p['buyer'], 400)
        self.err('POST', path, {'clientId': 'MSG-bad-003', 'quick': ['tomorrow']}, p['buyer'], 400)
        self.err('POST', path, {'clientId': 'MSG-bad-004', 'image': 'https://example.com/a.jpg'}, p['buyer'], 400, 'invalid_image')
        self.err('POST', path, {'clientId': 'MSG-bad-005', 'image': 'data:image/svg+xml;base64,PHN2Zz4='}, p['buyer'], 400, 'invalid_image')
        self.err('POST', path, {'clientId': 'MSG-bad-006', 'image': 'data:image/jpeg;base64,' + 'A' * 500_000}, p['buyer'], 400, 'invalid_image')
        self.err('POST', path, {'clientId': 'MSG-bad-007', 'body': 'x' * 1001}, p['buyer'], 400)

    def test_a_photo_is_delivered(self):
        p = self.pair()
        cid = self.open(p)['id']
        self.say(p['farmer'], cid, image=PHOTO)
        got = self.ok('GET', f'/api/chats/{cid}', token=p['buyer'])['messages'][0]
        self.assertEqual((got['image'], got['body']), (PHOTO, ''))

    def test_messages_are_rate_limited(self):
        p = self.pair()
        cid = self.open(p)['id']
        for i in range(routes_chat.PER_MINUTE):
            self.say(p['buyer'], cid, body=f'message {i}')
        self.err('POST', f'/api/chats/{cid}/messages', {'clientId': 'MSG-too-many', 'body': 'again'}, p['buyer'], 429, 'rate_limited')

    def test_live_delivery_carries_no_content(self):
        p = self.pair()
        cid = self.open(p)['id']
        stream = Stream(self.base, self.ok('POST', '/api/stream/ticket', {}, p['farmer'])['ticket'])
        try:
            self.assertEqual(stream.status, 200)
            self.say(p['buyer'], cid, body='secret words')
            self.assertEqual(stream.wait_for('chat'), {'chatId': cid})
        finally:
            stream.close()

    # ------------------------------------------------------------ phone numbers

    def test_phone_numbers_stay_hidden_until_an_order_exists(self):
        p = self.pair()
        chat = self.open(p)
        cid = chat['id']
        self.assertIsNone(chat['phone'])
        sent = self.say(p['buyer'], cid, body=f"ring me on {p['bphone']}")
        self.assertTrue(sent['masked'])
        self.assertNotIn(p['bphone'], sent['message']['body'])
        everything = str(self.ok('GET', f'/api/chats/{cid}', token=p['farmer'])) + str(self.ok('GET', '/api/chats', token=p['farmer'])) + str(self.ok('GET', '/api/notifications', token=p['farmer']))
        self.assertNotIn(p['bphone'], everything)

        order = self.accept(p)
        now = self.ok('GET', f'/api/chats/{cid}', token=p['farmer'])['chat']
        self.assertEqual(now['phone'], p['bphone'])
        self.assertEqual(self.ok('GET', f'/api/chats/{cid}', token=p['buyer'])['chat']['phone'], p['fphone'])
        after = self.say(p['buyer'], cid, body=f"ring me on {p['bphone']}")
        self.assertEqual((after['masked'], after['message']['body']), (False, f"ring me on {p['bphone']}"))
        by_order = self.open(p, 'farmer', orderId=order['id'])
        self.assertEqual((by_order['kind'], by_order['ref'], by_order['phone']), ('order', order['id'], p['bphone']))

    def test_an_order_with_someone_else_does_not_reveal_a_number(self):
        p = self.pair()
        rival, _, _ = self.register('buyer', company='Rival Ltd')
        theirs = self.ok('POST', '/api/offers', {'lotId': p['lot']['id'], 'farmerLotId': p['lot']['id'], 'price': 1500, 'quantity': 10}, rival, 201)['offer']
        cid = self.ok('POST', '/api/chats', {'offerId': theirs['id']}, rival, 201)['chat']['id']
        self.accept(p)                                            # the other buyer wins
        self.assertIsNone(self.ok('GET', f'/api/chats/{cid}', token=rival)['chat']['phone'])

    # ------------------------------------------------------------ report and block

    def test_report_creates_a_grievance_and_blocking_stops_messages(self):
        p = self.pair()
        cid = self.open(p)['id']
        self.say(p['buyer'], cid, body='pay me first')
        self.err('POST', f'/api/chats/{cid}/report', {'reason': 'short'}, p['farmer'], 400)
        self.err('POST', f'/api/chats/{cid}/report', {'reason': 'asking for money up front', 'block': 'yes'}, p['farmer'], 400)
        out = self.ok('POST', f'/api/chats/{cid}/report', {'reason': 'asking for money up front'}, p['farmer'], 201)
        mine = self.ok('GET', '/api/grievances', token=p['farmer'])['grievances']
        self.assertEqual([(g['id'], g['type']) for g in mine], [(out['grievanceId'], 'Chat report')])
        flagged = self.httpd.app.db.all('SELECT * FROM chat_reports WHERE conversation_id = ?', (cid,))
        self.assertEqual(len(flagged), 1)
        self.err('POST', f'/api/chats/{cid}/report', {'reason': 'asking for money up front'}, p['farmer'], 409, 'already_reported')

        blocked = self.ok('POST', f'/api/chats/{cid}/block', {}, p['farmer'])['chat']
        self.assertEqual((blocked['blocked'], blocked['blockedByMe']), (True, True))
        for token in (p['buyer'], p['farmer']):
            self.err('POST', f'/api/chats/{cid}/messages', {'clientId': 'MSG-blocked-1', 'body': 'hello'}, token, 403, 'chat_blocked')
        theirs = self.ok('GET', f'/api/chats/{cid}', token=p['buyer'])['chat']
        self.assertEqual((theirs['blocked'], theirs['blockedByMe']), (True, False))
        # a new thread about another lot is refused too
        lot = self.ok('POST', '/api/lots', {'crop': 'Wheat', 'quantity': 5, 'grade': 'Grade A'}, p['farmer'], 201)['lot']
        self.err('POST', '/api/chats', {'lotId': lot['id']}, p['buyer'], 403, 'chat_blocked')
        # only the person who blocked can lift it
        self.ok('DELETE', f'/api/chats/{cid}/block', token=p['buyer'])
        self.err('POST', f'/api/chats/{cid}/messages', {'clientId': 'MSG-blocked-2', 'body': 'hello'}, p['buyer'], 403, 'chat_blocked')
        self.ok('DELETE', f'/api/chats/{cid}/block', token=p['farmer'])
        self.say(p['buyer'], cid, body='sorry')

    def test_reporting_can_block_at_the_same_time_and_hides_the_number(self):
        p = self.pair()
        cid = self.open(p)['id']
        self.accept(p)
        out = self.ok('POST', f'/api/chats/{cid}/report', {'reason': 'rude messages every night', 'block': True}, p['farmer'], 201)
        self.assertEqual((out['chat']['blockedByMe'], out['chat']['phone']), (True, None))

    # ------------------------------------------------------------ demo accounts

    def test_demo_accounts_only_chat_among_themselves_and_send_no_photos(self):
        farmer, buyer = self.demo('farmer'), self.demo('buyer')
        offers = self.ok('GET', '/api/offers', token=farmer)['offers']
        offer = next(o for o in offers if o['farmerLotId'] == 'LOT-1042')
        cid = self.ok('POST', '/api/chats', {'offerId': offer['id']}, farmer, 201)['chat']['id']
        self.err('POST', f'/api/chats/{cid}/messages', {'clientId': 'MSG-demo-img', 'image': PHOTO}, farmer, 403, 'demo_locked')
        self.say(farmer, cid, quick='price_final')

        real_buyer, _, _ = self.register('buyer', company='Real Co')
        self.err('POST', '/api/chats', {'lotId': 'LOT-1042'}, real_buyer, 403, 'demo_locked')
        self.assertIsNotNone(buyer)
        reset_demo_data(self.httpd.app.db)
        self.assertEqual(self.ok('GET', '/api/chats', token=self.demo('farmer'))['chats'], [])


if __name__ == '__main__':
    unittest.main()
