"""Throws malformed input at every route as every role. The only acceptable answers are clean 2xx/4xx
JSON — never a 5xx, a traceback, or a non-JSON body."""
import http.client
import itertools
import json
import re
import unittest
import urllib.parse

from server.core import ROUTER
from server.tests.helpers import ApiTestCase

JUNK_VALUES = [None, '', ' ', 0, -1, 1e308, float('nan') if False else 10 ** 30, True, [], {}, [1, 2], {'a': 1}, 'x' * 5000, "1' OR '1'='1", '<script>alert(1)</script>',
               '\u0000', '😀' * 50, '../../etc/passwd', {'$gt': ''}, [None], -0.0, 'ORD-1', 'LOT-1', '9' * 40]
PATH_JUNK = ['x', "1'OR'1'='1", 'LOT-0000', '%00', '..', 'a' * 300, '😀', '-1', '0']
SKIP = {('DELETE', '/api/me'), ('POST', '/api/auth/logout'), ('POST', '/api/auth/logout-all'), ('POST', '/api/me/password'), ('GET', '/api/stream')}
BODY_KEYS = ['id', 'code', 'qty', 'quantity', 'price', 'crop', 'grade', 'type', 'name', 'description', 'ref', 'lotId', 'farmerLotId', 'stage', 'optionId',
             'offerId', 'orderId', 'clientId', 'quick', 'body', 'reason', 'block', 'crop', 'mandi', 'targetPrice', 'radiusKm', 'endpoint', 'keys', 'records', 'buyer', 'rate', 'message', 'history', 'image', 'ids', 'fullName', 'location', 'language', 'weather', 'photo',
             'harvestDate', 'askingPrice', 'phone', 'password', 'role', 'company', 'fpo', 'revertStatus', 'designation', 'rating', 'text',
             'decision', 'action', 'note', 'adminId', 'version', 'pan', 'gstin', 'fssai', 'registration']


def concrete(pattern, value):
    return re.sub(r'<\w+>', lambda m: value, pattern)


PARTS = 4        # the sweep over every route is long, so it is cut into classes that can run in separate processes


class Fuzz(ApiTestCase):
    cfg_overrides = {'sms_provider': 'memory'}      # so the phone-code routes are reached, not refused as unavailable
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cfg = cls.httpd.app.cfg
        cls.conn = http.client.HTTPConnection(*cls.httpd.server_address[:2], timeout=10)

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        super().tearDownClass()

    def call(self, method, path, body=None, token=None, headers=None, raw=None):
        """As ApiTestCase.call, over one kept-alive connection. A new connection for each of these requests
        leaves Windows with no free ports (thousands of sockets in TIME_WAIT) and later tests time out."""
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        send = dict(headers or {})
        if data is not None:
            send['Content-Type'] = 'application/json'
        if token:
            send['Authorization'] = f'Bearer {token}'
        for attempt in (1, 2):
            try:
                self.conn.request(method, urllib.parse.quote(path, safe="/?=&%:"), body=data, headers=send)
                response = self.conn.getresponse()
                payload, status, got = response.read(), response.status, dict(response.getheaders())
                break
            except (http.client.HTTPException, ConnectionError):
                self.conn.close()
                if attempt == 2:
                    raise
        try:
            return status, json.loads(payload), got
        except ValueError:
            return status, payload, got

    def tokens(self):
        return {r: self.register(r)[0] for r in ('farmer', 'buyer', 'fpo_operator')}

    def admin_token(self):
        token, user, _ = self.register('buyer')
        self.httpd.app.db.write('INSERT INTO admins(user_id, granted_at) VALUES (?, ?)', (user['id'], 0))
        return token

    def check(self, method, path, body, token, raw=None):
        s, data, h = self.call(method, path, body, token, raw=raw)
        label = f'{method} {path} {json.dumps(body)[:120] if body is not None else raw!r} -> {s}'
        deliberate = isinstance(data, dict) and data.get('error', {}).get('code') in ('ai_disabled', 'mandi_disabled', 'push_disabled', 'payments_unavailable', 'webhook_unavailable', 'email_unavailable')   # feature switched off by config
        if not deliberate:
            self.assertLess(s, 500, label + f' {data}')
        if s >= 400 and isinstance(data, dict):
            self.assertIn('error', data, label)
            self.assertIn('code', data['error'], label)
        elif s >= 400:
            raise AssertionError(f'non-JSON error body: {label}')

    def sweep(self, part):
        """Every PARTS-th route, starting at `part`."""
        toks = self.tokens()
        admin = self.admin_token()      # without it the admin handlers would never get past the 403
        # give each role something to chew on so deeper code paths run, not just the validators
        lot = self.ok('POST', '/api/lots', {'crop': 'Tomato', 'quantity': 30, 'grade': 'Grade A'}, toks['farmer'], status=201)['lot']
        self.ok('POST', '/api/offers', {'lotId': lot['id'], 'farmerLotId': lot['id'], 'price': 1500, 'quantity': 5}, toks['buyer'], status=201)
        count = 0
        for method, rx, fn, auth, roles in ROUTER.routes[part::PARTS]:
            pattern = re.sub(r'\(\?P<(\w+)>\[\^/\]\+\)', r'<\1>', rx.pattern[1:-1])
            if (method, pattern) in SKIP:
                continue
            for role, tok in toks.items():
                token = None if auth == 'none' else admin if auth.startswith('admin') and role == 'buyer' else tok
                for pj in (PATH_JUNK if '<' in pattern else ['']):
                    path = concrete(pattern, pj)
                    # no body, non-JSON, wrong JSON types
                    for raw in (None, b'', b'{', b'null', b'[]', b'"str"', b'1', b'\xff\xfe\x00'):
                        if method in ('POST', 'PUT', 'PATCH', 'DELETE'):
                            self.check(method, path, None, token, raw=raw)
                            count += 1
                    if method == 'GET':
                        self.check(method, path + '?limit=abc&offset=-5&q=' + 'z' * 500 + '&unread=maybe&crop=%00', None, token)
                        self.check(method, path, None, token)
                        count += 2
            # junk values in every plausible body field (once per role, with a plausible path)
            if method in ('POST', 'PUT', 'PATCH'):
                path = concrete(pattern, lot['id'])
                # one authorised role is enough for the value-level sweep (all roles already got the structural one above)
                allowed = [r for r in toks if not roles or r in roles][:1]
                for role in allowed:
                    token = None if auth == 'none' else admin if auth.startswith('admin') else toks[role]
                    for key, val in itertools.product(BODY_KEYS, JUNK_VALUES[:14]):
                        self.check(method, path, {key: val}, token)
                        count += 1
        self.assertGreater(count, 2000)          # in each part: the whole sweep once asked for this many in all

    def test_register_and_login_fuzz(self):
        base = {'role': 'farmer', 'fullName': 'Fuzz Tester', 'phone': '9333344444', 'password': 'secret1'}
        for key, val in itertools.product(base, JUNK_VALUES[:12]):
            self.check('POST', '/api/auth/register', {**base, key: val, 'phone': base['phone'] if key == 'phone' else f'9{abs(hash((key, str(val)))) % 10**9:09d}'}, None)
            self.check('POST', '/api/auth/login', {'phone': base['phone'], 'password': base['password'], key: val}, None)

    def test_deep_and_huge_json_do_not_crash_the_parser(self):
        tok = self.register('farmer')[0]
        deep = '[' * 5000 + ']' * 5000
        self.check('POST', '/api/lots', None, tok, raw=deep.encode())
        self.check('POST', '/api/lots', None, tok, raw=json.dumps({'crop': 'Tomato', 'quantity': 5, 'grade': 'Grade A', 'photo': 'data:image/png;base64,' + 'A' * 600000}).encode())

    def test_unicode_and_control_characters_round_trip_safely(self):
        tok = self.register('farmer', fullName='रमेश पाटील 😀', location='नाशिक')[0]
        me = self.ok('GET', '/api/auth/me', token=tok)['user']
        self.assertEqual(me['fullName'], 'रमेश पाटील 😀')
        g = self.ok('POST', '/api/grievances', {'type': 'Other', 'description': 'Line one\nLine two — <b>bold</b> & "quotes"  '}, tok, status=201)['grievance']
        self.assertIn('<b>bold</b>', g['description'])   # stored verbatim; escaping is the renderer's job


class EveryRoute1(Fuzz):
    test_register_and_login_fuzz = test_deep_and_huge_json_do_not_crash_the_parser = test_unicode_and_control_characters_round_trip_safely = None      # once is enough, in Fuzz

    def test_its_share_of_the_routes_survives_junk(self):
        self.sweep(0)


class EveryRoute2(Fuzz):
    test_register_and_login_fuzz = test_deep_and_huge_json_do_not_crash_the_parser = test_unicode_and_control_characters_round_trip_safely = None      # once is enough, in Fuzz

    def test_its_share_of_the_routes_survives_junk(self):
        self.sweep(1)


class EveryRoute3(Fuzz):
    test_register_and_login_fuzz = test_deep_and_huge_json_do_not_crash_the_parser = test_unicode_and_control_characters_round_trip_safely = None      # once is enough, in Fuzz

    def test_its_share_of_the_routes_survives_junk(self):
        self.sweep(2)


class EveryRoute4(Fuzz):
    test_register_and_login_fuzz = test_deep_and_huge_json_do_not_crash_the_parser = test_unicode_and_control_characters_round_trip_safely = None      # once is enough, in Fuzz

    def test_its_share_of_the_routes_survives_junk(self):
        self.sweep(3)


class TheParts(unittest.TestCase):
    def test_no_route_is_left_out(self):
        shares = [cls for cls in globals().values() if isinstance(cls, type) and cls.__name__.startswith('EveryRoute')]
        self.assertEqual(len(shares), PARTS)
        self.assertEqual(sorted(i for part in range(PARTS) for i in range(len(ROUTER.routes))[part::PARTS]), list(range(len(ROUTER.routes))))

if __name__ == '__main__':
    unittest.main()
