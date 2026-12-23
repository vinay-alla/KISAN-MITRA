"""The API contract of the current server, one test per route (see README.md in this folder).

    python tests/contract/run_local.py                      # boot a throwaway server and compare
    KM_CONTRACT_BASE_URL=http://host python -m unittest discover -s tests/contract
"""
import http.client
import json
import os
import random
import socket
import sys
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import harness
from harness import (ADMIN_KEY, ADMIN_PASSWORD, BASE, IMAGE, PASSWORD, PAYMENTS, RAZORPAY_KEY_SECRET, RAZORPAY_WEBHOOK_SECRET, RECORD, SNAPSHOTS, STORAGE, STUBS, ContractCase, demo_only, features, one_time_code, only,
                     push_enabled, request, save_snapshots, today, uid_text)
from routes import ROLES, ROUTES

# A valid P-256 public key (public values, no private half kept) and a made-up 16-byte auth value.
PUSH_KEYS = {'p256dh': 'BITKIP0xfHoYTaRP2Ptqt4xEBf1balPT_IIE-UcuF_am94iYATGi7s9XKXvbi8mRU1p5KkHDA9Etsw8YlKirH_w',
             'auth': 'AAAAAAAAAAAAAAAAAAAAAA'}


def tearDownModule():
    save_snapshots()


class Base(ContractCase):
    def needs_stubs(self, on):
        if not (STUBS and on):
            self.skipTest('success shape is recorded only with the local stand-in service')

    def needs_off(self, on):
        if on:
            self.skipTest('this server has the feature switched on')


# ====================================================================== who may call what

class Access(Base):
    def test_anonymous_and_wrong_role(self):
        for route, rule in ROUTES.items():
            if rule in ('public', 'ticket'):
                continue
            method, template = route.split(' ', 1)
            with self.subTest(route=route):
                path = template.format(id='0')
                body = {} if method in ('POST', 'PUT', 'PATCH', 'DELETE') else None
                seen = {'anonymous': self._refusal(request(method, path, body=body))}
                if rule == 'admin':
                    allowed, others = (), ROLES
                else:
                    allowed = ROLES if rule == 'user' else rule
                    others = [r for r in ROLES if r not in allowed]
                for role in others:
                    seen[role] = self._refusal(request(method, path, body=body, token=self.shared(role).token))
                self.assertEqual(seen['anonymous'][0], 401, seen)
                for role in others:
                    self.assertEqual(seen[role][0], 403, f'{role}: {seen}')
                self.snapshot(f'{route} [access]', {'allowed': 'admin' if rule == 'admin' else sorted(allowed), 'refused': seen})

    def _refusal(self, r):
        return [r.status, r.body['error']['code'] if isinstance(r.body, dict) and 'error' in r.body else None]

    def test_routes_match_the_server(self):
        """While the standard-library server is still here, no route may be left out of this suite."""
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        try:
            import server.app  # noqa: F401  (registers the routes)
            from server.core import ROUTER
        except ImportError:
            self.skipTest('the standard-library server is gone')
        have = set()
        for method, regex, *_ in ROUTER.routes:
            pattern = regex.pattern.strip('^$')
            pattern = __import__('re').sub(r'\(\?P<\w+>\[\^/\]\+\)', '{id}', pattern)
            have.add(f'{method} {pattern}')
        have.add('GET /api/stream')
        self.assertEqual(sorted(have - set(ROUTES)), [], 'routes with no contract test')
        self.assertEqual(sorted(set(ROUTES) - have), [], 'contract tests for routes that no longer exist')

    def test_every_route_has_a_recorded_shape(self):
        if RECORD:
            self.skipTest('checked when comparing')
        recorded = json.loads(SNAPSHOTS.read_text(encoding='utf-8'))
        covered = {key.rsplit(' [', 1)[0] for key in recorded if not key.endswith(' [access]')}
        self.assertEqual(sorted(set(ROUTES) - covered), [])


class Conventions(Base):
    def test_unknown_endpoint(self):
        self.check('GET /api/no-such-thing', status=404)

    def test_wrong_method(self):
        self.check('DELETE /api/health', status=405)

    def test_body_not_json(self):
        self.check('POST /api/auth/login', case='bad-json', raw=b'{nope', status=400)

    def test_wrong_content_type(self):
        self.check('POST /api/auth/login', case='not-json-type', raw=b'a=1', headers={'Content-Type': 'text/plain'}, status=415)

    def test_body_too_large(self):
        """Only the size is declared: a server that answers without reading would otherwise reset a client mid-upload."""
        target = urllib.parse.urlsplit(BASE)
        kind = http.client.HTTPSConnection if target.scheme == 'https' else http.client.HTTPConnection
        conn = kind(target.hostname, target.port, timeout=15)
        try:
            conn.putrequest('POST', '/api/auth/login')
            conn.putheader('Content-Type', 'application/json')
            conn.putheader('Content-Length', str(3 * 1024 * 1024))
            conn.endheaders()
            r = conn.getresponse()
            body = json.loads(r.read())
        finally:
            conn.close()
        self.snapshot('POST /api/auth/login [too-large]', {
            'request': {'auth': 'none', 'query': [], 'body': 'over the 2 MB limit'},
            'response': {'status': r.status, 'errorCode': body['error']['code'], 'body': harness.shape(body)}})
        self.assertEqual(r.status, 413)

    def test_bad_token(self):
        self.check('GET /api/auth/me', case='bad-token', headers={'Authorization': 'Bearer nonsense'}, status=401)

    def test_validation_error(self):
        self.check('POST /api/lots', self.farmer(), case='invalid', body={'crop': 'Mango', 'quantity': 1, 'grade': 'Grade A'}, status=400)

    def test_login_rate_limit(self):
        u = self.farmer()
        wrong = {'phone': u.phone, 'password': 'wrong-password'}
        for _ in range(5):
            self.need('POST', '/api/auth/login', wrong, status=401)
        self.check('POST /api/auth/login', case='rate-limited', body=wrong, status=429)


# ====================================================================== accounts

class _ChunkedLines:
    """Reads lines from a chunked HTTP/1.1 body, as any HTTP client does for the application."""

    def __init__(self, raw):
        self.raw, self.buffer = raw, b''

    def readline(self):
        while b'\n' not in self.buffer:
            size = self.raw.readline().strip()
            if not size or int(size, 16) == 0:
                break
            self.buffer += self.raw.read(int(size, 16))
            self.raw.readline()                                    # the CRLF after each chunk
        line, found, self.buffer = self.buffer.partition(b'\n')
        return line + found


class Accounts(Base):
    def test_health(self):
        self.check('GET /api/health')

    @demo_only
    def test_catalog(self):
        self.check('GET /api/catalog')

    def test_register(self):
        phone = '8' + str(random.randrange(10 ** 9)).zfill(9)
        body = {'role': 'buyer', 'fullName': 'Contract Register', 'phone': phone, 'password': PASSWORD,
                'location': 'Pune', 'company': 'Example Traders', 'language': 'English', 'proof': harness.get_proof(phone)}
        self.check('POST /api/auth/register', body=body, status=201)
        self.check('POST /api/auth/register', case='phone-taken', body=body, status=409)

    def test_otp_signup(self):
        phone = '7' + str(random.randrange(10 ** 9)).zfill(9)
        self.check('POST /api/auth/otp/request', body={'phone': phone, 'purpose': 'signup'})
        code = harness.inbox(phone)[-1]
        wrong = '000000' if code != '000000' else '111111'
        self.check('POST /api/auth/otp/verify', case='wrong-code', body={'phone': phone, 'purpose': 'signup', 'code': wrong}, status=400)
        proof = self.check('POST /api/auth/otp/verify', body={'phone': phone, 'purpose': 'signup', 'code': code})['proof']
        self.check('POST /api/auth/register', case='with-proof', status=201, body={
            'role': 'farmer', 'fullName': 'Code Person', 'phone': phone, 'password': PASSWORD, 'proof': proof, 'session': 'cookie'})
        self.check('POST /api/auth/otp/request', case='phone-taken', body={'phone': phone, 'purpose': 'signup'}, status=409)

    def test_otp_bad_requests(self):
        self.check('POST /api/auth/otp/request', case='bad-phone', body={'phone': '123', 'purpose': 'signup'}, status=400)
        self.check('POST /api/auth/otp/request', case='bad-purpose', body={'phone': '9876500000', 'purpose': 'verify'}, status=400)
        self.check('POST /api/auth/register', case='no-proof', status=400, body={
            'role': 'farmer', 'fullName': 'No Proof', 'phone': '9876500001', 'password': PASSWORD, 'proof': 'nonsense'})

    def test_otp_login(self):
        u = self.farmer()
        self.check('POST /api/auth/otp/request', case='login', body={'phone': u.phone, 'purpose': 'login'})
        code = harness.inbox(u.phone)[-1]
        self.check('POST /api/auth/otp/verify', case='login', body={'phone': u.phone, 'purpose': 'login', 'code': code, 'role': 'farmer'})
        self.check('POST /api/auth/otp/verify', case='login-no-account', body={'phone': '9876500002', 'purpose': 'login', 'code': '123456'}, status=400)

    def test_password_reset(self):
        u = self.farmer()
        self.check('POST /api/auth/otp/request', case='reset', body={'phone': u.phone, 'purpose': 'reset'})
        proof = self.need('POST', '/api/auth/otp/verify', {'phone': u.phone, 'purpose': 'reset', 'code': harness.inbox(u.phone)[-1]})['proof']
        self.check('POST /api/auth/password/reset', body={'phone': u.phone, 'proof': proof, 'password': 'reset-pass-3'})
        self.check('POST /api/auth/password/reset', case='used-proof-wrong-password', body={'phone': u.phone, 'proof': proof, 'password': 'x'}, status=400)
        self.check('GET /api/auth/me', u, case='after-reset', status=401)

    def test_verify_the_number_on_an_account(self):
        u = self.farmer()
        self.check('POST /api/me/phone/request', u, case='already-verified', status=409)
        self.database('UPDATE users SET phone_verified_at = NULL WHERE id = %s', u.id)
        self.check('POST /api/me/phone/request', u)
        self.check('POST /api/me/phone/verify', u, case='wrong-code', body={'code': '000000' if harness.inbox(u.phone)[-1] != '000000' else '111111'}, status=400)
        self.check('POST /api/me/phone/verify', u, body={'code': harness.inbox(u.phone)[-1]})

    def test_email_for_sign_in_codes(self):
        if not harness.MAIL_FILE:
            self.skipTest('needs the server to write its emails to a file (run_local.py does)')
        u = self.farmer()
        address = f'{u.phone}@example.org'
        self.check('POST /api/me/email/request', u, case='bad-address', body={'email': 'nope', 'password': PASSWORD}, status=400)
        self.check('POST /api/me/email/request', u, case='wrong-password', body={'email': address, 'password': 'not-it-at-all'}, status=403)
        self.check('POST /api/me/email/request', u, body={'email': address, 'password': PASSWORD})
        code = harness.mail_inbox(address)[-1]
        self.check('POST /api/me/email/verify', u, case='wrong-code', body={'email': address, 'code': '000000' if code != '000000' else '111111'}, status=400)
        self.check('POST /api/me/email/verify', u, body={'email': address, 'code': code})
        self.check('GET /api/auth/me', u, case='with-email')
        self.check('POST /api/auth/otp/request', case='login-by-email', body={'phone': u.phone, 'purpose': 'login', 'channel': 'email'})
        self.check('POST /api/auth/otp/verify', case='login-by-email', body={'phone': u.phone, 'purpose': 'login', 'channel': 'email',
                                                                             'code': harness.mail_inbox(address)[-1], 'role': 'farmer'})
        self.check('DELETE /api/me/email', u, body={'password': PASSWORD})

    def test_onboarding(self):
        f = self.farmer()
        self.check('POST /api/me/onboarding', f, case='no-location', body={}, status=400)
        self.check('POST /api/me/onboarding', f, body={'location': 'Sinnar, Nashik, Maharashtra', 'fpo': 'Sinnar Growers'})
        self.check('POST /api/me/onboarding', self.buyer(), case='buyer-needs-company', body={'location': 'Pune'}, status=400)

    def test_login(self):
        u = self.farmer()
        self.check('POST /api/auth/login', body={'phone': u.phone, 'password': PASSWORD, 'role': 'farmer'})
        self.check('POST /api/auth/login', case='wrong-password', body={'phone': u.phone, 'password': 'nope-nope'}, status=401)
        self.check('POST /api/auth/login', case='wrong-role', body={'phone': u.phone, 'password': PASSWORD, 'role': 'buyer'}, status=403)

    def test_logout(self):
        u = self.farmer()
        self.check('POST /api/auth/logout', u)
        self.check('GET /api/auth/me', u, case='after-logout', status=401)

    def test_logout_all(self):
        self.check('POST /api/auth/logout-all', self.farmer())

    def test_me(self):
        self.check('GET /api/auth/me', self.farmer())

    def test_update_profile(self):
        self.check('PATCH /api/me', self.operator(), body={'fullName': 'Renamed Person', 'location': 'Latur', 'language': 'हिंदी',
                                                         'designation': 'Manager', 'weather': 28})

    def test_change_password(self):
        self.check('POST /api/me/password', self.farmer(), body={'currentPassword': PASSWORD, 'newPassword': 'another-one-2'})

    def test_delete_account(self):
        self.check('DELETE /api/me', self.farmer(), body={'password': PASSWORD})

    def test_export_my_data(self):
        f = self.farmer()
        self.need('POST', '/api/lots', {'crop': 'Onion', 'quantity': 4, 'grade': 'Grade A'}, f, status=201)
        self.check('GET /api/me/export', f)

    def test_accept_the_privacy_notice(self):
        f = self.farmer()
        version = self.need('GET', '/api/health', None, None)['policy']['version']
        self.check('POST /api/me/policy', f, case='old-version', body={'version': 'an-older-version'}, status=400)
        self.check('POST /api/me/policy', f, body={'version': version})

    @demo_only
    def test_sync_farmer(self):
        farmer, buyer = self.farmer(), self.buyer()
        self.order(farmer, buyer)
        self.grievance(farmer)
        self.need('POST', '/api/bookings', {'type': 'transport', 'name': self._provider('transportProviders')}, farmer)
        self.check('GET /api/sync', farmer, case='farmer')

    @demo_only
    def test_sync_buyer(self):
        farmer, buyer = self.farmer(), self.buyer()
        self.offer(buyer, self.lot(farmer))
        mine = self.lot(self.farmer())
        self.check('GET /api/sync', buyer, case='buyer', focus=only('marketLots', 'id', mine['id']))

    def _provider(self, kind):
        return self.need('GET', '/api/catalog')[kind][0]['name']

    def test_stream_ticket(self):
        self.check('POST /api/stream/ticket', self.farmer())

    def test_stream(self):
        farmer, buyer = self.farmer(), self.buyer()
        lot = self.lot(farmer)
        ticket = self.need('POST', '/api/stream/ticket', who=farmer)['ticket']
        target = urllib.parse.urlsplit(BASE)
        if target.scheme != 'http':
            self.skipTest('the stream check speaks plain HTTP')
        with socket.create_connection((target.hostname, target.port or 80), timeout=15) as sock:
            sock.sendall(f'GET /api/stream?ticket={urllib.parse.quote(ticket)} HTTP/1.1\r\nHost: {target.netloc}\r\n\r\n'.encode())
            stream = sock.makefile('rb')
            status = int(stream.readline().split()[1])
            headers = {}
            while (line := stream.readline().strip()):
                name, _, value = line.decode().partition(':')
                headers[name.lower()] = value.strip()
            if headers.get('transfer-encoding') == 'chunked':      # how a streamed HTTP/1.1 body may be framed; clients decode it
                stream = _ChunkedLines(stream)
            retry = stream.readline().decode().strip()
            hello = self._event(stream, 'hello')
            self.offer(buyer, lot)
            notification = self._event(stream, 'notification')
        self.assertEqual(status, 200)
        self.snapshot('GET /api/stream [ok]', {
            'request': {'auth': 'ticket', 'query': ['ticket'], 'body': None},
            'response': {'status': status, 'type': headers.get('content-type', '').split(';')[0], 'retry': retry,
                         'events': {'hello': harness.shape(hello), 'notification': harness.shape(notification)}}})
        self.check('GET /api/stream', case='bad-ticket', query={'ticket': 'nonsense'}, status=401)

    def _event(self, stream, wanted):
        name = None
        for _ in range(200):
            line = stream.readline().decode().rstrip('\r\n')
            if line.startswith('event: '):
                name = line[7:]
            elif line.startswith('data: ') and name == wanted:
                return json.loads(line[6:])
        self.fail(f'no {wanted} event on the stream')


# ====================================================================== marketplace

class Lots(Base):
    def test_create(self):
        self.check('POST /api/lots', self.farmer(), status=201, body={
            'crop': 'Tomato', 'quantity': 12, 'grade': 'Premium Quality', 'harvestDate': 'Today', 'location': 'Pune',
            'askingPrice': 2000, 'photo': IMAGE})

    def test_list(self):
        f = self.farmer()
        self.lot(f, photo=IMAGE)
        self.check('GET /api/lots', f)

    def test_get(self):
        f = self.farmer()
        lot = self.lot(f)
        self.check('GET /api/lots/{id}', self.buyer(), params={'id': lot['id']})
        self.check('GET /api/lots/{id}', f, case='not-found', params={'id': 'LOT-000000'}, status=404)

    def test_update(self):
        f = self.farmer()
        self.check('PATCH /api/lots/{id}', f, params={'id': self.lot(f)['id']}, body={'quantity': 25, 'askingPrice': 1700})

    def test_delete(self):
        f = self.farmer()
        self.check('DELETE /api/lots/{id}', f, params={'id': self.lot(f)['id']})

    def test_market(self):
        lot = self.lot(self.farmer())
        self.check('GET /api/market/lots', self.buyer(), query={'crop': 'Onion', 'limit': 100}, focus=only('lots', 'id', lot['id']))


class Demands(Base):
    def post(self, buyer, **extra):
        return self.need('POST', '/api/demands', {'crop': 'Wheat', 'quantity': 30, 'price': 2500, **extra}, buyer)['demand']

    def test_create(self):
        self.check('POST /api/demands', self.buyer(), status=201,
                   body={'crop': 'Wheat', 'quantity': 30, 'price': 2500, 'grade': 'Any', 'neededBy': today(20), 'note': 'Clean grain'})

    def test_list_as_buyer(self):
        b = self.buyer()
        self.post(b, neededBy=today(20))
        self.check('GET /api/demands', b, case='buyer')

    def test_list_as_farmer(self):
        b, f = self.buyer(), self.farmer()
        d = self.post(b, neededBy=today(20))
        self.lot(f, crop='Wheat')
        self.check('GET /api/demands', f, case='farmer', query={'crop': 'Wheat'}, focus=only('demands', 'id', d['id']))

    def test_respond(self):
        d, f = self.post(self.buyer()), self.farmer()
        lot = self.lot(f, crop='Wheat')
        self.check('POST /api/demands/{id}/respond', f, params={'id': d['id']}, body={'lotId': lot['id']}, status=201)

    def test_close(self):
        b = self.buyer()
        self.check('POST /api/demands/{id}/close', b, params={'id': self.post(b)['id']})


class Offers(Base):
    def test_create(self):
        lot = self.lot(self.farmer())
        buyer = self.buyer()
        body = {'lotId': lot['id'], 'price': 1650, 'quantity': 5}
        self.check('POST /api/offers', buyer, status=201, body=body)
        self.check('POST /api/offers', buyer, case='duplicate', body=body, status=409)

    def test_list(self):
        farmer, buyer = self.farmer(), self.buyer()
        self.offer(buyer, self.lot(farmer))
        self.check('GET /api/offers', buyer, case='buyer')
        self.check('GET /api/offers', farmer, case='farmer')

    def test_withdraw(self):
        buyer = self.buyer()
        offer = self.offer(buyer, self.lot(self.farmer()))
        self.check('POST /api/offers/{id}/withdraw', buyer, params={'id': offer['id']})

    def test_decline(self):
        farmer = self.farmer()
        offer = self.offer(self.buyer(), self.lot(farmer))
        self.check('POST /api/offers/{id}/decline', farmer, params={'id': offer['id']})

    def test_accept_bid(self):
        farmer = self.farmer()
        lot = self.lot(farmer)
        offer = self.offer(self.buyer(), lot)
        self.check('POST /api/lots/{id}/accept', farmer, params={'id': lot['id']}, status=201,
                   body={'optionId': offer['id'], 'offerId': offer['id']})

    @demo_only
    def test_accept_computed_option(self):
        farmer = self.farmer()
        lot = self.lot(farmer)
        self.check('POST /api/lots/{id}/accept', farmer, case='computed-option', params={'id': lot['id']}, status=201,
                   body={'optionId': 'mandi:Lasalgaon', 'buyer': 'Lasalgaon Mandi', 'rate': 1550})

    def test_cancel_accept(self):
        farmer, _, lot, _, _ = self.order()
        self.check('POST /api/lots/{id}/cancel-accept', farmer, params={'id': lot['id']}, body={'revertStatus': 'Recommendation Ready'})


class Orders(Base):
    def test_list(self):
        farmer, buyer, *_ = self.order()
        self.check('GET /api/orders', farmer, case='farmer')
        self.check('GET /api/orders', buyer, case='buyer')

    def test_get(self):
        farmer, _, _, _, order = self.order(stage=1)
        self.check('GET /api/orders/{id}', farmer, params={'id': order['id']})

    def test_stage(self):
        farmer, buyer, _, _, order = self.order()
        self.check('POST /api/orders/{id}/stage', buyer, params={'id': order['id']}, body={'stage': 1})
        self.check('POST /api/orders/{id}/stage', farmer, case='skips-a-step', params={'id': order['id']}, body={'stage': 4}, status=409)

    def test_rating(self):
        farmer, _, _, _, order = self.order(stage=4)
        self.check('POST /api/orders/{id}/rating', farmer, params={'id': order['id']}, status=201,
                   body={'stars': 5, 'paidOnTime': True, 'comment': 'Paid the same day'})

    def test_reputation(self):
        farmer, buyer, _, _, order = self.order(stage=4)
        self.check('GET /api/users/{id}/reputation', farmer, case='unrated', params={'id': buyer.id})
        self.need('POST', f"/api/orders/{order['id']}/rating", {'stars': 4, 'paidOnTime': True}, farmer)
        self.check('GET /api/users/{id}/reputation', farmer, case='rated', params={'id': buyer.id})


# ====================================================================== community

class Grievances(Base):
    def test_create(self):
        self.check('POST /api/grievances', self.farmer(), status=201,
                   body={'type': 'Quality dispute', 'description': 'The grade was disputed at pickup.', 'ref': 'ORD-12345'})

    def test_list(self):
        f = self.farmer()
        self.grievance(f)
        self.check('GET /api/grievances', f)

    def test_get(self):
        f = self.farmer()
        self.check('GET /api/grievances/{id}', f, params={'id': self.grievance(f)['id']})

    def test_advance_outside_demo_mode(self):
        if features()['demoMode']:
            self.skipTest('this server is in demo mode')
        f = self.farmer()
        self.check('POST /api/grievances/{id}/advance', f, case='demo-off', params={'id': self.grievance(f)['id']}, body={}, status=403)

    def test_advance_in_demo_mode(self):
        if not features()['demoMode']:
            self.skipTest('this server is not in demo mode')
        f = self.farmer()
        self.check('POST /api/grievances/{id}/advance', f, case='demo-on', params={'id': self.grievance(f)['id']}, body={})


class PoolsTripsBookings(Base):
    def pool(self, who):
        return self.need('GET', '/api/pools', who=who)['pools'][0]

    def trip(self, who):
        trips = self.need('GET', '/api/trips', who=who)['trips']
        return max(trips, key=lambda t: t['seatsLeft'])

    @demo_only
    def test_pools(self):
        f = self.farmer()
        self.check('GET /api/pools', f, focus=lambda b: {'pools': b['pools'][:1]})

    @demo_only
    def test_contribution(self):
        f = self.farmer()
        pool = self.pool(f)
        self.lot(f, crop=pool['crop'])
        self.check('PUT /api/pools/{id}/contribution', f, params={'id': pool['id']}, body={'qty': 1})
        self.check('DELETE /api/pools/{id}/contribution', f, params={'id': pool['id']})

    @demo_only
    def test_trips(self):
        f = self.farmer()
        trip = self.trip(f)
        self.check('GET /api/trips', f, focus=only('trips', 'id', trip['id']))

    @demo_only
    def test_book_trip(self):
        f = self.farmer()
        trip = self.trip(f)
        self.check('POST /api/trips/{id}/book', f, params={'id': trip['id']}, body={'qty': 1}, status=201)
        self.check('DELETE /api/trips/{id}/book', f, params={'id': trip['id']})

    def provider(self):
        return self.need('GET', '/api/catalog')['storageFacilities'][0]['name']

    @demo_only
    def test_create_booking(self):
        self.check('POST /api/bookings', self.farmer(), body={'type': 'storage', 'name': self.provider()}, status=201)

    @demo_only
    def test_list_bookings(self):
        f = self.farmer()
        self.need('POST', '/api/bookings', {'type': 'storage', 'name': self.provider()}, f)
        self.check('GET /api/bookings', f)

    @demo_only
    def test_delete_booking(self):
        f = self.farmer()
        booking = self.need('POST', '/api/bookings', {'type': 'storage', 'name': self.provider()}, f)['booking']
        self.check('DELETE /api/bookings/{id}', f, params={'id': booking['id']})


class NotificationsReportsFeedback(Base):
    def notified_farmer(self):
        f = self.farmer()
        self.offer(self.buyer(), self.lot(f))
        return f

    def test_notifications(self):
        self.check('GET /api/notifications', self.notified_farmer(), query={'unread': '1', 'limit': 5})

    def test_mark_read(self):
        f = self.notified_farmer()
        first = self.need('GET', '/api/notifications', who=f)['notifications'][0]
        self.check('POST /api/notifications/read', f, body={'ids': [first['id']]})

    def test_price_report(self):
        self.check('POST /api/price-reports', self.farmer(), status=201,
                   body={'crop': 'Onion', 'mandi': 'Lasalgaon', 'price': 1500, 'quantity': 8})

    def test_price_reports(self):
        f = self.farmer()
        mandi = f'Report {uid_text()}'.title()
        self.need('POST', '/api/price-reports', {'crop': 'Onion', 'mandi': mandi, 'price': 1500}, f)
        shown = ' '.join(w.capitalize() for w in mandi.split(' '))
        self.check('GET /api/price-reports', f, query={'crop': 'Onion', 'days': 3}, focus=only('mandis', 'mandi', shown))

    def test_feedback(self):
        self.check('POST /api/feedback', self.farmer(), status=201,
                   body={'rating': 4, 'category': 'Idea', 'message': 'Show the nearest mandi first.', 'page': '#/market'})


# ====================================================================== prices

class Prices(Base):
    def test_mandi_off(self):
        self.needs_off(features()['livePrices'])
        self.check('GET /api/mandi', case='disabled', query={'commodity': 'Onion'}, status=503)

    def test_mandi_on(self):
        self.needs_stubs(features()['livePrices'])
        self.check('GET /api/mandi', query={'commodity': 'Onion', 'state': 'Maharashtra'})

    def test_trend_off(self):
        self.needs_off(features()['livePrices'])
        self.check('GET /api/mandi/trend', case='disabled', query={'commodity': 'Onion'}, status=503)

    def test_trend_on(self):
        self.needs_stubs(features()['livePrices'])
        self.check('GET /api/mandi/trend', query={'commodity': 'Onion', 'state': 'Maharashtra'})

    def test_forecast(self):
        everything = request('GET', '/api/forecast').body
        if not everything.get('series'):
            self.skipTest('this server has no forecast file')
        series = everything['series'][0]
        self.check('GET /api/forecast', query={'crop': series['crop'], 'mandi': series['mandi']})
        self.check('GET /api/forecast', case='no-match', query={'crop': 'Mango'})


# ====================================================================== KYC and admin

class Kyc(Base):
    BUYER = {'pan': 'ABCDE1234F', 'gstin': '27ABCDE1234F1Z5', 'fssai': '12345678901234'}

    def test_submit(self):
        b, o = self.buyer(), self.operator()
        self.attach(b), self.attach(o, 'registration')
        self.check('PUT /api/kyc', b, body=self.BUYER)
        self.check('PUT /api/kyc', o, case='fpo', body={'registration': 'REG-12345'})

    def test_read(self):
        b = self.buyer()
        self.check('GET /api/kyc', b, case='none')
        self.submit_kyc(b, self.BUYER)
        self.check('GET /api/kyc', b)

    def test_admin_queue(self):
        b = self.buyer()
        self.submit_kyc(b, self.BUYER)
        # the queue is oldest-first and capped at 200, which a throwaway database never reaches
        self.check('GET /api/admin/kyc', self.admin(), query={'status': 'pending'}, focus=only('applications', 'userId', b.id))

    def test_admin_decision(self):
        b = self.buyer()
        version = self.submit_kyc(b, self.BUYER)['application']['version']
        self.check('POST /api/admin/kyc/{id}/decision', self.admin(), params={'id': b.id}, body={'decision': 'approve', 'version': version, 'note': ''})


class SecondFactor(Base):
    def test_status_setup_confirm_verify_and_new_recovery_codes(self):
        """Runs through a change of authenticator app, ending with the admin signed in as before."""
        a = self.admin()
        self.check('GET /api/admin/2fa', a)
        self.check('POST /api/admin/2fa/setup', a, case='wrong-password', body={'password': 'not-it'}, status=403)
        secret = self.check('POST /api/admin/2fa/setup', a, body={'password': ADMIN_PASSWORD})['secret']
        self.check('POST /api/admin/2fa/confirm', a, case='wrong-code', body={'code': 'x'}, status=403)
        self.check('POST /api/admin/2fa/confirm', a, body={'code': one_time_code(secret, -1)})
        codes = self.check('POST /api/admin/2fa/recovery', a, body={'code': one_time_code(secret, 0)})['recoveryCodes']
        self.check('POST /api/admin/2fa/verify', a, case='wrong-code', body={'code': 'x'}, status=403)
        self.check('POST /api/admin/2fa/verify', a, body={'code': codes.pop()})
        type(self)._recovery[:] = codes


class KycDocuments(Base):
    def test_attach_list_read_remove(self):
        import base64
        b = self.buyer()
        png = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]) + b'contract-test-image'
        sent = base64.b64encode(png).decode()
        doc = self.check('POST /api/kyc/documents', b, status=201, body={'kind': 'pan', 'filename': 'pan card.png', 'data': sent})['document']
        self.check('GET /api/kyc/documents', b)
        got = self.check('GET /api/kyc/documents/{id}', b, params={'id': doc['id']})
        self.assertEqual(got['data'], sent)
        self.check('DELETE /api/kyc/documents/{id}', b, params={'id': doc['id']})
        self.check('GET /api/kyc/documents/{id}', b, case='removed', params={'id': doc['id']}, status=404)

    def test_refusals(self):
        import base64
        b = self.buyer()
        png = base64.b64encode(bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]) + b'x').decode()
        self.check('POST /api/kyc/documents', b, case='bad-kind', status=400, body={'kind': 'passport', 'data': png})
        self.check('POST /api/kyc/documents', b, case='not-base64', status=400, body={'kind': 'pan', 'data': '!!not base64!!'})
        self.check('POST /api/kyc/documents', b, case='wrong-type', status=415, body={'kind': 'pan', 'data': base64.b64encode(b'<html></html>').decode()})
        big = base64.b64encode(bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]) + b'0' * 1_100_000).decode()
        self.check('POST /api/kyc/documents', b, case='too-large', status=413, body={'kind': 'pan', 'data': big})

    def test_a_document_belongs_to_its_owner(self):
        a, b = self.buyer(), self.buyer()
        doc = self.attach(a)
        self.check('GET /api/kyc/documents/{id}', b, case='not-yours', params={'id': doc['id']}, status=404)

    def test_admin_reads_documents(self):
        b = self.buyer()
        doc = self.attach(b)
        admin = self.admin()
        self.check('GET /api/admin/kyc/{id}/documents', admin, params={'id': b.id}, focus=only('documents', 'id', doc['id']))
        self.check('GET /api/admin/kyc/documents/{id}', admin, params={'id': doc['id']})
        self.check('GET /api/admin/kyc/documents/{id}', admin, case='missing', params={'id': 999999999}, status=404)


class Admin(Base):
    def test_outbox(self):
        self.check('GET /api/admin/outbox', self.admin())
        self.check('POST /api/admin/outbox/{id}/retry', self.admin(), case='unknown', params={'id': '999999999'}, body={}, status=404)

    def test_stats(self):
        self.order()
        self.grievance(self.farmer())
        self.buyer(), self.operator()
        self.check('GET /api/admin/stats', self.admin())

    def test_stats_with_admin_key(self):
        if not ADMIN_KEY:
            self.skipTest('set KM_CONTRACT_ADMIN_KEY')
        self.buyer(), self.operator(), self.farmer()
        self.check('GET /api/admin/stats', case='admin-key', headers={'X-Admin-Key': ADMIN_KEY}, auth='admin-key')

    def test_feedback(self):
        text = f'Feedback marker {uid_text()}'
        self.need('POST', '/api/feedback', {'rating': 5, 'category': 'Praise', 'message': text, 'page': '#/home'}, self.farmer())
        self.check('GET /api/admin/feedback', self.admin(), focus=only('feedback', 'message', text))

    def test_grievances(self):
        self.history()
        g = self.grievance(self.farmer())
        self.check('GET /api/admin/grievances', self.admin(), query={'status': 'open'},
                   focus=lambda b: {**only('grievances', 'id', g['id'])(b), 'admins': b['admins'][:1]})

    def test_assign(self):
        g = self.grievance(self.farmer())
        self.check('POST /api/admin/grievances/{id}/assign', self.admin(), params={'id': g['id']}, body={})

    def test_escalate(self):
        g = self.grievance(self.farmer())
        self.check('POST /api/admin/grievances/{id}/escalate', self.admin(), params={'id': g['id']}, body={'note': 'Needs a second look.'})

    def test_resolve(self):
        g = self.grievance(self.farmer())
        self.check('POST /api/admin/grievances/{id}/resolve', self.admin(), params={'id': g['id']}, body={'note': 'Payment was traced and sent.'})

    def test_advance(self):
        g = self.grievance(self.farmer())
        self.check('POST /api/admin/grievances/{id}/advance', self.admin(), params={'id': g['id']}, body={})

    def test_contract_claims(self):
        cid = self.disputed_contract()
        self.check('GET /api/admin/contract-claims', self.admin(), focus=only('claims', 'id', cid))

    def test_decide_claim(self):
        cid = self.disputed_contract()
        self.check('POST /api/admin/contract-claims/{id}/decide', self.admin(), params={'id': cid},
                   body={'decision': 'reject', 'note': 'Both sides agreed to a later date.'})

    def test_decide_claim_not_found(self):
        self.check('POST /api/admin/contract-claims/{id}/decide', self.admin(), case='not-found', params={'id': 'CON-000000'},
                   body={'decision': 'reject', 'note': 'There is no such claim.'}, status=404)

    def disputed_contract(self):
        self.admin()
        farmer, buyer, c = self.contract(accept=True)
        self.backdate_contract(c['id'], -10, -2)
        self.need('GET', f"/api/contracts/{c['id']}", who=farmer)
        self.need('POST', f"/api/contracts/{c['id']}/claim-default", {'reason': 'Goods were not delivered.'}, buyer)
        self.need('POST', f"/api/contracts/{c['id']}/dispute", {'reason': 'The buyer did not send a truck.'}, farmer)
        return c['id']

    def report(self):
        farmer, buyer, chat = self.chat()
        self.say(buyer, chat)
        self.say(farmer, chat, 'Yes, on Monday.')
        self.need('POST', f"/api/chats/{chat['id']}/report", {'reason': 'Rude and abusive messages.'}, farmer)
        reports = self.need('GET', '/api/admin/chat-reports', who=self.admin())['reports']
        return next(r['id'] for r in reports if r['chatId'] == chat['id'])

    def test_chat_reports(self):
        rid = self.report()
        self.check('GET /api/admin/chat-reports', self.admin(), query={'status': 'open'}, focus=only('reports', 'id', rid))

    def test_chat_report(self):
        rid = self.report()
        self.check('GET /api/admin/chat-reports/{id}', self.admin(), params={'id': rid})

    def test_review_chat_report(self):
        rid = self.report()
        self.check('POST /api/admin/chat-reports/{id}/review', self.admin(), params={'id': rid},
                   body={'action': 'warn', 'note': 'Please keep messages polite.'})

    def test_users(self):
        b = self.buyer()
        self.check('GET /api/admin/users', self.admin(), query={'q': b.profile['company']}, focus=only('users', 'id', b.id))

    def test_suspend_and_unsuspend(self):
        u = self.farmer()
        self.check('POST /api/admin/users/{id}/suspend', self.admin(), params={'id': u.id}, body={'reason': 'Contract test suspension.'})
        self.check('GET /api/auth/me', u, case='suspended', status=403)
        self.check('POST /api/admin/users/{id}/unsuspend', self.admin(), params={'id': u.id}, body={})

    def test_metrics(self):
        self.history()
        # which alert kinds have fired depends on what else has run, so that map is recorded in test_populated.py
        self.check('GET /api/admin/metrics', self.admin(),
                   focus=lambda b: {**b, 'metrics': {**b['metrics'], 'alertTriggers': {**b['metrics']['alertTriggers'], 'byKind': {}},
                                                      'assistant': {**b['metrics']['assistant'], 'byKind': {}}}})

    def test_audit(self):
        u = self.farmer()
        self.need('POST', f'/api/admin/users/{u.id}/suspend', {'reason': 'Audit log check.'}, self.admin())
        self.check('GET /api/admin/audit', self.admin(), query={'limit': 1})

    def test_mandi_prices(self):
        self.check('POST /api/admin/mandi-prices', self.admin(),
                   body={'records': [{'crop': 'Onion', 'mandi': f'Feed {uid_text()}', 'price': 1500, 'date': today(), 'state': 'Maharashtra'}]})


# ====================================================================== chat

class Chat(Base):
    def test_open(self):
        _, buyer, _, _, order = self.order()
        self.check('POST /api/chats', buyer, body={'orderId': order['id']}, status=201)

    def test_list(self):
        farmer, buyer, chat = self.chat()
        self.say(buyer, chat)
        self.check('GET /api/chats', farmer)

    def test_read_chat(self):
        farmer, buyer, chat = self.chat()
        self.say(buyer, chat)
        self.check('GET /api/chats/{id}', farmer, params={'id': chat['id']}, query={'after': 0})

    def test_mark_read(self):
        farmer, buyer, chat = self.chat()
        self.say(buyer, chat)
        self.check('POST /api/chats/{id}/read', farmer, params={'id': chat['id']}, body={})

    def test_send(self):
        _, buyer, chat = self.chat()
        body = {'clientId': uid_text(), 'body': 'Is the lot ready?', 'quick': 'send_photo', 'image': IMAGE}
        self.check('POST /api/chats/{id}/messages', buyer, params={'id': chat['id']}, body=body, status=201)
        self.check('POST /api/chats/{id}/messages', buyer, case='retry', params={'id': chat['id']}, body=body, status=200)

    def test_report(self):
        farmer, _, chat = self.chat()
        self.check('POST /api/chats/{id}/report', farmer, params={'id': chat['id']}, status=201,
                   body={'reason': 'Asked me to pay outside the app.', 'block': False})

    def test_block_and_unblock(self):
        farmer, _, chat = self.chat()
        self.check('POST /api/chats/{id}/block', farmer, params={'id': chat['id']}, body={})
        self.check('DELETE /api/chats/{id}/block', farmer, params={'id': chat['id']})


# ====================================================================== AI and crop health

class AI(Base):
    def test_status_off(self):
        self.needs_off(features()['ai'])
        self.check('GET /api/ai/status', self.farmer(), case='disabled')

    def test_status_on(self):
        self.needs_stubs(features()['ai'])
        self.check('GET /api/ai/status', self.farmer())

    def test_chat_off(self):
        self.needs_off(features()['ai'])
        self.check('POST /api/ai/chat', self.farmer(), case='disabled', body={'message': 'Where should I sell?'}, status=503)

    def test_chat_on(self):
        self.needs_stubs(features()['ai'])
        self.check('POST /api/ai/chat', self.farmer(), body={
            'message': 'List 10 quintals of onion, and tell me about PM-KISAN.',
            'history': [{'role': 'user', 'text': 'Hello'}, {'role': 'assistant', 'text': 'Hello, how can I help?'}]})

    def test_grade_off(self):
        self.needs_off(features()['ai'])
        self.check('POST /api/ai/grade', self.farmer(), case='disabled', body={'image': IMAGE, 'crop': 'Onion'}, status=503)

    def test_grade_on(self):
        self.needs_stubs(features()['ai'])
        self.check('POST /api/ai/grade', self.farmer(), body={'image': IMAGE, 'crop': 'Onion'})

    def test_parse_lot_off(self):
        self.needs_off(features()['ai'])
        self.check('POST /api/ai/parse-lot', self.farmer(), case='disabled', body={'text': 'twenty quintals of onion'}, status=503)

    def test_parse_lot_on(self):
        self.needs_stubs(features()['ai'])
        self.check('POST /api/ai/parse-lot', self.farmer(), body={'text': 'twenty quintals of onion, grade A, from Nashik, ready tomorrow'})


class CropHealth(Base):
    BODY = {'crop': 'Onion', 'image': IMAGE, 'thumbnail': IMAGE}

    @demo_only
    def test_check_without_ai(self):
        self.needs_off(features()['ai'])
        self.check('POST /api/crop-health', self.farmer(), case='demo-result', body=self.BODY, status=201)

    def test_check_with_ai(self):
        self.needs_stubs(features()['ai'])
        self.check('POST /api/crop-health', self.farmer(), body=self.BODY, status=201)

    def mine(self):
        if features()['ai'] and not STUBS:
            self.skipTest('would send an image to a real AI service')
        f = self.farmer()
        return f, self.need('POST', '/api/crop-health', self.BODY, f)['check']

    @demo_only
    def test_history(self):
        f, _ = self.mine()
        self.check('GET /api/crop-health', f)

    @demo_only
    def test_delete(self):
        f, check = self.mine()
        self.check('DELETE /api/crop-health/{id}', f, params={'id': check['id']})


# ====================================================================== alerts and push

class Alerts(Base):
    def alert(self):
        mandi = self.price(price=1750)
        f = self.farmer()
        alert = self.need('POST', '/api/alerts', {'crop': 'Onion', 'mandi': mandi, 'targetPrice': 1700, 'watchRise': False}, f)['alert']
        return f, alert

    def test_create(self):
        mandi = self.price(price=1750)
        self.check('POST /api/alerts', self.farmer(), status=201,
                   body={'crop': 'Onion', 'mandi': mandi, 'targetPrice': 1700, 'watchRise': False})

    def test_create_by_distance(self):
        self.check('POST /api/alerts', self.farmer(), case='by-distance', status=201,
                   body={'crop': 'Soybean', 'radiusKm': 500, 'lat': 20.0, 'lon': 73.79, 'near': 'Nashik', 'targetPrice': 900000, 'watchRise': False})

    def test_list(self):
        f, _ = self.alert()
        self.check('GET /api/alerts', f)

    def test_places(self):
        self.price()
        self.check('GET /api/alerts/places', self.farmer())

    def test_update(self):
        f, alert = self.alert()
        self.check('PATCH /api/alerts/{id}', f, params={'id': alert['id']}, body={'status': 'paused', 'targetPrice': 1900})

    def test_delete(self):
        f, alert = self.alert()
        self.check('DELETE /api/alerts/{id}', f, params={'id': alert['id']})


class Push(Base):
    def endpoint(self):
        return f'{os.environ.get("KM_CONTRACT_PUSH_ENDPOINT", "https://fcm.googleapis.com/fcm/send")}/{uid_text()}'

    def test_key_off(self):
        f = self.farmer()
        self.needs_off(push_enabled(f.token))
        self.check('GET /api/push/key', f, case='disabled')

    def test_key_on(self):
        f = self.farmer()
        self.needs_stubs(push_enabled(f.token))
        self.check('GET /api/push/key', f)

    def test_subscribe_off(self):
        f = self.farmer()
        self.needs_off(push_enabled(f.token))
        self.check('POST /api/push/subscription', f, case='disabled', body={'endpoint': self.endpoint(), 'keys': PUSH_KEYS}, status=503)

    def test_subscribe_on(self):
        f = self.farmer()
        self.needs_stubs(push_enabled(f.token))
        self.check('POST /api/push/subscription', f, body={'endpoint': self.endpoint(), 'keys': PUSH_KEYS}, status=201)

    def test_unsubscribe(self):
        self.check('DELETE /api/push/subscription', self.farmer(), body={'endpoint': self.endpoint()})


# ====================================================================== advance payments and pictures (P7)

class Payments(Base):
    def needs_payments(self):
        if not PAYMENTS:
            self.skipTest('advance payments are recorded only in the pass that switches them on, against a local stand-in for Razorpay')

    def needs_no_payments(self):
        if PAYMENTS:
            self.skipTest('this server has advance payments switched on')

    def test_off(self):
        self.needs_no_payments()
        farmer, buyer, _, _, order = self.order()
        self.check('POST /api/orders/{id}/payments', buyer, case='disabled', params={'id': order['id']}, body={}, status=503)
        self.check('POST /api/orders/{id}/payments/verify', buyer, case='disabled', params={'id': order['id']}, status=503,
                   body={'razorpayOrderId': 'order_x', 'razorpayPaymentId': 'pay_x', 'razorpaySignature': 'x'})
        self.check('POST /api/payments/razorpay/webhook', None, case='disabled', raw=b'{}', status=503)
        self.check('GET /api/orders/{id}/payments', farmer, case='none', params={'id': order['id']})

    def started(self):
        self.needs_payments()
        farmer, buyer, _, _, order = self.order()
        return farmer, buyer, order

    def test_order_carries_the_advance(self):
        farmer, buyer, order = self.started()
        self.assertEqual(order['advance']['status'], 'due')
        self.check('GET /api/orders/{id}', buyer, case='with-advance', params={'id': order['id']})

    def test_pickup_waits_for_the_advance(self):
        farmer, buyer, order = self.started()
        self.check('POST /api/orders/{id}/stage', farmer, case='advance-unpaid', params={'id': order['id']}, body={'stage': 1}, status=409)

    def test_start_and_resume(self):
        farmer, buyer, order = self.started()
        self.check('POST /api/orders/{id}/payments', buyer, params={'id': order['id']}, body={}, status=201)
        self.check('POST /api/orders/{id}/payments', buyer, case='resumed', params={'id': order['id']}, body={})
        self.check('POST /api/orders/{id}/payments', farmer, case='not-the-buyer', params={'id': order['id']}, body={}, status=403)
        self.check('GET /api/orders/{id}/payments', farmer, params={'id': order['id']})

    def checkout_signature(self, provider_order, provider_payment, secret=None):
        import hashlib, hmac
        return hmac.new((secret or RAZORPAY_KEY_SECRET).encode(), f'{provider_order}|{provider_payment}'.encode(), hashlib.sha256).hexdigest()

    def test_verify(self):
        farmer, buyer, order = self.started()
        made = self.need('POST', f"/api/orders/{order['id']}/payments", {}, buyer, status=201)['checkout']
        body = {'razorpayOrderId': made['orderId'], 'razorpayPaymentId': 'pay_contract1', 'razorpaySignature': 'wrong'}
        self.check('POST /api/orders/{id}/payments/verify', buyer, case='bad-signature', params={'id': order['id']}, body=body, status=400)
        body['razorpaySignature'] = self.checkout_signature(made['orderId'], 'pay_contract1')
        self.check('POST /api/orders/{id}/payments/verify', buyer, params={'id': order['id']}, body=body)
        self.need('POST', f"/api/orders/{order['id']}/stage", {'stage': 1}, farmer)

    def webhook(self, event, provider_order, payment_id, amount, event_id, secret=None):
        import hashlib, hmac
        raw = json.dumps({'entity': 'event', 'event': event, 'payload': {'payment': {'entity': {'id': payment_id, 'order_id': provider_order, 'amount': amount, 'currency': 'INR'}}}}).encode()
        sig = hmac.new((secret or RAZORPAY_WEBHOOK_SECRET).encode(), raw, hashlib.sha256).hexdigest()
        return raw, {'X-Razorpay-Signature': sig, 'X-Razorpay-Event-Id': event_id, 'Content-Type': 'application/json'}

    def test_webhook(self):
        farmer, buyer, order = self.started()
        made = self.need('POST', f"/api/orders/{order['id']}/payments", {}, buyer, status=201)['checkout']
        event_id = f'evt_contract_{uid_text()}'
        raw, headers = self.webhook('payment.captured', made['orderId'], 'pay_contract2', made['amount'], event_id)
        self.check('POST /api/payments/razorpay/webhook', None, raw=raw, headers=headers)
        self.check('POST /api/payments/razorpay/webhook', None, case='replayed', raw=raw, headers=headers)
        raw2, headers2 = self.webhook('payment.captured', made['orderId'], 'pay_contract2', made['amount'], f'evt_contract_{uid_text()}', secret='another')
        self.check('POST /api/payments/razorpay/webhook', None, case='bad-signature', raw=raw2, headers=headers2, status=400)
        self.assertEqual(self.need('GET', f"/api/orders/{order['id']}", None, buyer)['order']['advance']['status'], 'paid')
        self.check('GET /api/orders/{id}/payments', buyer, case='paid', params={'id': order['id']})


class Files(Base):
    def test_unknown_or_unsigned_address(self):
        self.check('GET /api/files/{id}', None, case='unsigned', params={'id': 'FIL-doesnotexist'}, query={'e': '9999999999', 's': 'a' * 32}, status=404)

    def test_picture_address(self):
        if not STORAGE:
            self.skipTest('picture addresses are recorded only in the pass that switches on object storage, against a local stand-in for S3')
        farmer = self.farmer()
        lot = self.need('POST', '/api/lots', {'crop': 'Onion', 'quantity': 20, 'grade': 'Grade A', 'location': 'Nashik', 'photo': IMAGE}, farmer, status=201)['lot']
        address = lot['userPhoto']
        self.assertTrue(address.startswith('api/files/'), address)
        path, query = address.split('?', 1)
        q = dict(part.split('=', 1) for part in query.split('&'))
        self.check('GET /api/files/{id}', None, params={'id': path.rsplit('/', 1)[1]}, query=q)
        self.check('GET /api/files/{id}', None, case='tampered', params={'id': path.rsplit('/', 1)[1]}, query={**q, 's': '0' * 32}, status=404)
        self.check('GET /api/lots/{id}', farmer, case='stored-picture', params={'id': lot['id']})


# ====================================================================== forward contracts

class Contracts(Base):
    def test_markets(self):
        mandi = self.price(crop='Wheat', price=2400)
        self.check('GET /api/contract-markets', self.buyer(), query={'crop': 'Wheat'},
                   focus=lambda b: {'markets': [m for m in b['markets'] if m['mandi'].lower() == mandi.lower()]})

    def test_create(self):
        lot = self.lot(self.farmer())
        self.check('POST /api/contracts', self.buyer(), body={'lotId': lot['id'], **self.terms()}, status=201)

    def test_create_formula(self):
        mandi = self.price(price=1750)
        lot = self.lot(self.farmer())
        terms = self.terms(priceType='formula', mandi=mandi, pct=5)
        del terms['price']
        self.check('POST /api/contracts', self.buyer(), case='formula', body={'lotId': lot['id'], **terms}, status=201)

    def test_list(self):
        farmer, _, _ = self.contract()
        self.check('GET /api/contracts', farmer)

    def test_get(self):
        farmer, _, c = self.contract()
        self.check('GET /api/contracts/{id}', farmer, params={'id': c['id']})

    def test_accept(self):
        farmer, _, c = self.contract()
        self.check('POST /api/contracts/{id}/accept', farmer, params={'id': c['id']}, body={'version': c['version']})

    def test_counter(self):
        farmer, _, c = self.contract()
        self.check('POST /api/contracts/{id}/counter', farmer, params={'id': c['id']}, body=self.terms(price=1950))

    def test_decline(self):
        farmer, _, c = self.contract()
        self.check('POST /api/contracts/{id}/decline', farmer, params={'id': c['id']}, body={})

    def test_withdraw(self):
        _, buyer, c = self.contract()
        self.check('POST /api/contracts/{id}/withdraw', buyer, params={'id': c['id']}, body={})

    def test_cancel(self):
        _, buyer, c = self.contract(accept=True)
        self.check('POST /api/contracts/{id}/cancel', buyer, params={'id': c['id']}, body={'reason': 'Plans changed.'})

    def test_claim_too_early(self):
        _, buyer, c = self.contract(accept=True)
        self.check('POST /api/contracts/{id}/claim-default', buyer, case='too-early', params={'id': c['id']},
                   body={'reason': 'Goods were not delivered.'}, status=409)

    def test_claim_default(self):
        farmer, buyer, c = self.contract(accept=True)
        self.backdate_contract(c['id'], -10, -2)
        self.need('GET', f"/api/contracts/{c['id']}", who=farmer)
        self.check('POST /api/contracts/{id}/claim-default', buyer, params={'id': c['id']}, body={'reason': 'Goods were not delivered.'})

    def test_dispute_without_claim(self):
        farmer, _, c = self.contract(accept=True)
        self.check('POST /api/contracts/{id}/dispute', farmer, case='nothing-to-dispute', params={'id': c['id']},
                   body={'reason': 'There is no claim yet.'}, status=409)

    def test_dispute(self):
        farmer, buyer, c = self.contract(accept=True)
        self.backdate_contract(c['id'], -10, -2)
        self.need('GET', f"/api/contracts/{c['id']}", who=farmer)
        self.need('POST', f"/api/contracts/{c['id']}/claim-default", {'reason': 'Goods were not delivered.'}, buyer)
        self.check('POST /api/contracts/{id}/dispute', farmer, params={'id': c['id']}, body={'reason': 'The buyer did not send a truck.'})


# ====================================================================== earnings

class Earnings(Base):
    def test_farmer(self):
        farmer = self.farmer()
        self.price(crop='Onion', price=1500)
        self.order(farmer, stage=4)
        self.order(farmer, stage=1)
        self.check('GET /api/earnings', farmer, case='farmer')

    def test_buyer(self):
        buyer = self.buyer()
        self.order(buyer=buyer, stage=4)
        self.order(buyer=buyer, stage=1)
        self.check('GET /api/earnings', buyer, case='buyer')

    def test_operator_unverified(self):
        self.check('GET /api/earnings', self.operator(), case='fpo-unverified')

    def test_operator_verified(self):
        operator = self.operator()
        farmer = self.farmer(fpo=operator.profile['fpo'])
        self.need('PUT', '/api/earnings/fpo-share', {'share': True}, farmer)
        self.order(farmer, stage=4)
        version = self.submit_kyc(operator, {'registration': 'REG-12345'})['application']['version']
        self.need('POST', f'/api/admin/kyc/{operator.id}/decision', {'decision': 'approve', 'version': version}, self.admin())
        self.check('GET /api/earnings', operator, case='fpo-verified', focus=lambda b: {**b, 'pools': b['pools'][:1]})

    def test_share(self):
        self.check('PUT /api/earnings/fpo-share', self.farmer(fpo='Example FPO'), body={'share': True})


if __name__ == '__main__':
    unittest.main()
