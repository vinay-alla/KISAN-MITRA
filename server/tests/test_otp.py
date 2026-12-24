"""Phone one-time codes, cookie sessions with CSRF, the first-run screens and KYC documents (P6)."""
import base64
import itertools
import json
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from server import sms
from server.config import Config
from server.tests.helpers import ApiTestCase
from server.util import now_ms

_numbers = itertools.count(9500000001)      # far from the numbers helpers.register hands out (9 + 100000001 upwards)
KEY = {'X-Admin-Key': 'test-admin'}


def number():
    return str(next(_numbers))


class OtpCase(ApiTestCase):
    """A server with demo mode off, so a verified phone is required to sign up, and a sender that keeps the codes in memory."""
    cfg_overrides = {'demo_mode': False, 'sms_provider': 'memory', 'dev_sms': True, 'otp_resend_s': 0}

    def setUp(self):
        sms.OUTBOX.clear()
        for bucket in ('otp-ip|127.0.0.1', 'otp-verify|127.0.0.1'):          # every test starts with no one rate limited
            self.httpd.app.limiter.clear(bucket)

    def db(self):
        return self.httpd.app.db

    def ask(self, phone, purpose='signup', status=200):
        s, d, h = self.call('POST', '/api/auth/otp/request', {'phone': phone, 'purpose': purpose})
        self.assertEqual(s, status, d)
        return d, h

    def last_code(self, phone):
        return [m['code'] for m in sms.OUTBOX if m['phone'] == phone][-1]

    def verify(self, phone, code, purpose='signup', status=200, **extra):
        s, d, h = self.call('POST', '/api/auth/otp/verify', {'phone': phone, 'purpose': purpose, 'code': code, **extra})
        self.assertEqual(s, status, d)
        return d, h

    def signup(self, role='farmer', phone=None, **extra):
        phone = phone or number()
        self.ask(phone)
        proof = self.verify(phone, self.last_code(phone))[0]['proof']
        body = {'role': role, 'fullName': 'Otp Person', 'phone': phone, 'password': 'secret1', 'proof': proof, **extra}
        d = self.ok('POST', '/api/auth/register', body, status=201)
        return d['token'], d['user'], body


class Codes(OtpCase):
    def test_a_verified_number_can_sign_up_and_is_marked_verified(self):
        token, user, body = self.signup()
        self.assertTrue(user['phoneVerified'])
        self.assertFalse(user['onboarded'])
        self.assertTrue(self.ok('GET', '/api/auth/me', token=token)['user']['phoneVerified'])

    def test_signing_up_without_a_proof_is_refused_when_codes_are_required(self):
        body = {'role': 'farmer', 'fullName': 'No Proof', 'phone': number(), 'password': 'secret1'}
        self.err('POST', '/api/auth/register', body, code='phone_not_verified')
        self.err('POST', '/api/auth/register', {**body, 'proof': 'nonsense'}, code='phone_not_verified')

    def test_a_proof_belongs_to_one_number_and_one_purpose(self):
        a, b = number(), number()
        self.ask(a)
        proof = self.verify(a, self.last_code(a))[0]['proof']
        body = {'role': 'farmer', 'fullName': 'Other Number', 'phone': b, 'password': 'secret1', 'proof': proof}
        self.err('POST', '/api/auth/register', body, code='phone_not_verified')
        self.ask(a, 'reset', status=200)                                   # no account for a: nothing is sent
        self.assertEqual([m for m in sms.OUTBOX if m['phone'] == a][1:], [])
        tampered = proof[:-2] + ('AA' if not proof.endswith('AA') else 'BB')
        self.err('POST', '/api/auth/register', {**body, 'phone': a, 'proof': tampered}, code='phone_not_verified')

    def test_the_code_is_six_digits_never_in_an_answer_and_only_a_keyed_hash_is_stored(self):
        phone = number()
        d, h = self.ask(phone)
        code = self.last_code(phone)
        self.assertRegex(code, r'^\d{6}$')
        self.assertNotIn(code, json.dumps(d))
        self.assertNotIn(code, str(dict(h.items())))
        row = self.db().one('SELECT * FROM otp_codes WHERE phone = ?', (phone,))
        self.assertNotEqual(row['code_hash'], code)
        self.assertNotIn(code, str(dict(row)))
        self.assertEqual((row['purpose'], row['attempts'], row['consumed_at']), ('signup', 0, None))
        self.assertEqual(row['expires_at'] - row['created_at'], 300_000)

    def test_a_code_works_once(self):
        phone = number()
        self.ask(phone)
        code = self.last_code(phone)
        self.verify(phone, code)
        self.assertEqual(self.verify(phone, code, status=400)[0]['error']['code'], 'invalid_code')

    def test_a_wrong_code_is_refused_and_five_wrong_guesses_kill_the_right_one(self):
        phone = number()
        self.ask(phone)
        code = self.last_code(phone)
        wrong = '000000' if code != '000000' else '111111'
        for _ in range(5):
            self.assertEqual(self.verify(phone, wrong, status=400)[0]['error']['code'], 'invalid_code')
        self.assertEqual(self.verify(phone, code, status=400)[0]['error']['code'], 'invalid_code')
        self.ask(phone)                                                     # a new code starts again
        self.verify(phone, self.last_code(phone))

    def test_guesses_made_at_the_same_moment_still_count_against_the_limit(self):
        phone = number()
        self.ask(phone)
        code = self.last_code(phone)
        wrong = '000000' if code != '000000' else '111111'
        results = []

        def guess():
            results.append(self.call('POST', '/api/auth/otp/verify', {'phone': phone, 'purpose': 'signup', 'code': wrong})[0])
        threads = [threading.Thread(target=guess) for _ in range(20)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(self.db().one('SELECT attempts FROM otp_codes WHERE phone = ?', (phone,))['attempts'], 5, 'no more than the allowed guesses were looked at')
        self.assertEqual(self.verify(phone, code, status=400)[0]['error']['code'], 'invalid_code', 'and the right code is now too late')

    def test_malformed_codes_are_refused_the_same_way(self):
        phone = number()
        self.ask(phone)
        for junk in (None, 123456, '12345', '1234567', 'abcdef', '12 456', ''):
            self.assertEqual(self.verify(phone, junk, status=400)[0]['error']['code'], 'invalid_code', junk)

    def test_an_expired_code_is_refused(self):
        phone = number()
        self.ask(phone)
        code = self.last_code(phone)
        self.db().write('UPDATE otp_codes SET expires_at = ? WHERE phone = ?', (now_ms() - 1000, phone))
        self.assertEqual(self.verify(phone, code, status=400)[0]['error']['code'], 'invalid_code')

    def test_asking_again_makes_the_older_code_useless(self):
        phone = number()
        self.ask(phone)
        first = self.last_code(phone)
        self.ask(phone)
        second = self.last_code(phone)
        if first != second:
            self.assertEqual(self.verify(phone, first, status=400)[0]['error']['code'], 'invalid_code')
        self.verify(phone, second)

    def test_a_code_for_one_purpose_does_not_work_for_another(self):
        phone = number()
        self.ask(phone)
        self.verify(phone, self.last_code(phone), purpose='reset', status=400)

    def test_the_same_code_used_twice_at_once_signs_in_only_one(self):
        token, user, body = self.signup()
        self.ask(body['phone'], 'login')
        code = self.last_code(body['phone'])
        results = []

        def go():
            results.append(self.call('POST', '/api/auth/otp/verify', {'phone': body['phone'], 'purpose': 'login', 'code': code})[0])
        threads = [threading.Thread(target=go) for _ in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(results), [200] + [400] * 5)

    def test_bad_numbers_and_purposes_are_refused(self):
        self.err('POST', '/api/auth/otp/request', {'phone': '12345', 'purpose': 'signup'}, code='invalid_phone')
        self.err('POST', '/api/auth/otp/request', {'phone': number(), 'purpose': 'verify'})
        self.err('POST', '/api/auth/otp/request', {'phone': number()})
        self.err('POST', '/api/auth/otp/verify', {'phone': number(), 'purpose': 'bogus', 'code': '123456'})
        self.assertEqual(sms.OUTBOX, [])

    def test_signing_up_with_a_number_that_has_an_account_is_refused(self):
        token, user, body = self.signup()
        s, d, _ = self.call('POST', '/api/auth/otp/request', {'phone': body['phone'], 'purpose': 'signup'})
        self.assertEqual((s, d['error']['code']), (409, 'phone_taken'))


class Limits(OtpCase):
    cfg_overrides = {**OtpCase.cfg_overrides, 'otp_resend_s': 30, 'otp_per_phone_hour': 3, 'otp_per_ip_hour': 5}

    def test_a_number_must_wait_between_codes(self):
        phone = number()
        self.ask(phone)
        s, d, h = self.call('POST', '/api/auth/otp/request', {'phone': phone, 'purpose': 'signup'})
        self.assertEqual((s, d['error']['code']), (429, 'otp_wait'))
        self.assertTrue(1 <= int(h['Retry-After']) <= 30)
        self.assertEqual(len(sms.OUTBOX), 1)

    def test_a_number_gets_only_a_few_codes_an_hour(self):
        phone = number()
        for _ in range(3):
            self.ask(phone)
            self.db().write("UPDATE otp_codes SET created_at = created_at - interval '1 minute' WHERE phone = ?", (phone,))      # the wait has passed
        s, d, h = self.call('POST', '/api/auth/otp/request', {'phone': phone, 'purpose': 'signup'})
        self.assertEqual((s, d['error']['code'], h['Retry-After']), (429, 'rate_limited', '3600'))

    def test_one_address_cannot_ask_for_codes_for_everyone(self):
        for _ in range(5):
            self.ask(number())
        self.assertEqual(self.call('POST', '/api/auth/otp/request', {'phone': number(), 'purpose': 'signup'})[0], 429)
        self.assertEqual(len(sms.OUTBOX), 5)

    def test_wrong_codes_from_one_address_are_limited_too(self):
        phone = number()
        self.ask(phone)
        statuses = [self.call('POST', '/api/auth/otp/verify', {'phone': number(), 'purpose': 'signup', 'code': '123456'})[0] for _ in range(32)]
        self.assertEqual(statuses[:30], [400] * 30)
        self.assertEqual(statuses[30:], [429, 429])


class SignInAndReset(OtpCase):
    def test_signing_in_with_a_code(self):
        token, user, body = self.signup()
        self.db().write('UPDATE users SET phone_verified_at = NULL WHERE id = ?', (user['id'],))
        self.ask(body['phone'], 'login')
        d, h = self.verify(body['phone'], self.last_code(body['phone']), 'login')
        self.assertEqual(d['user']['id'], user['id'])
        self.assertTrue(d['user']['phoneVerified'], 'a code sent to the number proves it')
        self.assertEqual(self.ok('GET', '/api/auth/me', token=d['token'])['user']['id'], user['id'])
        self.assertTrue(h.get_all('Set-Cookie'))

    def test_a_number_with_no_account_looks_the_same_and_gets_nothing(self):
        phone = number()
        d, _ = self.ask(phone, 'login')
        self.assertEqual((d['sent'], d['expiresIn']), (True, 300))
        self.assertEqual(sms.OUTBOX, [])
        self.assertEqual(self.verify(phone, '123456', 'login', status=400)[0]['error']['code'], 'invalid_code')

    def test_sign_in_by_code_keeps_the_role_check_and_suspension(self):
        token, user, body = self.signup('buyer', company='Code Traders')
        self.ask(body['phone'], 'login')
        d, _ = self.verify(body['phone'], self.last_code(body['phone']), 'login', status=403, role='farmer')
        self.assertEqual(d['error']['code'], 'role_mismatch')
        self.db().write('INSERT INTO suspensions(user_id, reason, created_at, by_admin) VALUES (?,?,?,?)', (user['id'], 'Fake bids repeatedly.', now_ms(), user['id']))
        self.ask(body['phone'], 'login')
        d, _ = self.verify(body['phone'], self.last_code(body['phone']), 'login', status=403)
        self.assertEqual(d['error']['code'], 'account_suspended')

    def test_a_forgotten_password_is_reset_with_a_code_and_signs_everyone_out(self):
        token, user, body = self.signup()
        self.ask(body['phone'], 'reset')
        proof = self.verify(body['phone'], self.last_code(body['phone']), 'reset')[0]['proof']
        self.ok('POST', '/api/auth/password/reset', {'phone': body['phone'], 'proof': proof, 'password': 'brand-new-1'})
        self.err('GET', '/api/auth/me', token=token, status=401)
        self.err('POST', '/api/auth/login', {'phone': body['phone'], 'password': 'secret1'}, status=401)
        self.ok('POST', '/api/auth/login', {'phone': body['phone'], 'password': 'brand-new-1'})

    def test_a_reset_needs_a_reset_proof_for_that_number(self):
        token, user, body = self.signup()
        self.ask(body['phone'], 'login')
        signup_proof = body['proof']
        for proof in (signup_proof, None, 'x'):
            self.err('POST', '/api/auth/password/reset', {'phone': body['phone'], 'proof': proof, 'password': 'brand-new-1'}, code='phone_not_verified')
        self.ask(body['phone'], 'reset')
        proof = self.verify(body['phone'], self.last_code(body['phone']), 'reset')[0]['proof']
        self.err('POST', '/api/auth/password/reset', {'phone': body['phone'], 'proof': proof, 'password': 'short'}, code='invalid_password')

    def test_verifying_the_number_on_an_account_that_has_not(self):
        token, user, body = self.signup()
        self.err('POST', '/api/me/phone/request', {}, token, status=409, code='already_verified')
        self.db().write('UPDATE users SET phone_verified_at = NULL WHERE id = ?', (user['id'],))
        self.ok('POST', '/api/me/phone/request', {}, token)
        self.err('POST', '/api/me/phone/verify', {'code': '000000' if self.last_code(body['phone']) != '000000' else '111111'}, token, code='invalid_code')
        self.assertTrue(self.ok('POST', '/api/me/phone/verify', {'code': self.last_code(body['phone'])}, token)['verified'])
        self.assertTrue(self.ok('GET', '/api/auth/me', token=token)['user']['phoneVerified'])
        self.err('POST', '/api/me/phone/request', {}, status=401)

    def test_a_lot_says_the_farmer_is_verified_only_when_the_phone_was(self):
        farmer, user, _ = self.signup()
        buyer = self.signup(role='buyer', company='Checking Mills')[0]
        lot = self.ok('POST', '/api/lots', {'crop': 'Cotton', 'quantity': 18, 'grade': 'Grade A'}, farmer, status=201)['lot']
        shown = lambda: next(item['verified'] for item in self.ok('GET', '/api/market/lots', token=buyer)['lots'] if item['id'] == lot['id'])      # noqa: E731
        self.assertTrue(shown())
        self.db().write('UPDATE users SET phone_verified_at = NULL WHERE id = ?', (user['id'],))
        self.assertFalse(shown())


class Cleanup(OtpCase):
    def test_the_daily_cleanup_removes_old_codes_and_keeps_recent_ones(self):
        from server import jobs
        old, recent = number(), number()
        self.ask(old)
        self.ask(recent)
        self.db().write("UPDATE otp_codes SET expires_at = expires_at - interval '3 days' WHERE phone = ?", (old,))
        jobs.clean_sessions(self.httpd.app)
        self.assertEqual(self.db().one('SELECT COUNT(*) AS n FROM otp_codes WHERE phone = ?', (old,))['n'], 0)
        self.assertEqual(self.db().one('SELECT COUNT(*) AS n FROM otp_codes WHERE phone = ?', (recent,))['n'], 1)

    def test_deleting_an_account_removes_the_codes_kept_for_its_number(self):
        token, user, body = self.signup()
        self.ask(body['phone'], 'login')
        self.assertGreater(self.db().one('SELECT COUNT(*) AS n FROM otp_codes WHERE phone = ?', (body['phone'],))['n'], 0)
        self.ok('DELETE', '/api/me', {'password': 'secret1'}, token)
        self.assertEqual(self.db().one('SELECT COUNT(*) AS n FROM otp_codes WHERE phone = ?', (body['phone'],))['n'], 0)


class NotAvailable(ApiTestCase):
    cfg_overrides = {'demo_mode': False}

    def test_without_a_sender_codes_are_unavailable_and_so_is_signing_up(self):
        self.err('POST', '/api/auth/otp/request', {'phone': '9300000001', 'purpose': 'signup'}, status=503, code='otp_unavailable')
        body = {'role': 'farmer', 'fullName': 'No Sender', 'phone': '9300000001', 'password': 'secret1'}
        self.err('POST', '/api/auth/register', body, status=503, code='otp_unavailable')
        health = self.ok('GET', '/api/health')['features']
        self.assertEqual((health['otp'], health['otpRequired']), (False, True))

    def test_a_password_account_still_signs_in(self):
        phone = '9300000002'
        self.app_register(phone)
        self.ok('POST', '/api/auth/login', {'phone': phone, 'password': 'secret1'})

    def app_register(self, phone):
        from server.security import hash_password
        self.httpd.app.db.write(
            "INSERT INTO users(phone, phone_display, role, full_name, name, password_hash, location, language, profile_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (phone, phone, 'farmer', 'Old User', 'Old', hash_password('secret1'), '', 'English', '{}', now_ms()))


class DevelopmentSendersAreRefusedInProduction(unittest.TestCase):
    def test_memory_console_and_file_need_demo_mode_or_the_development_flag(self):
        for provider in sms.DEV_PROVIDERS:
            extra = {'sms_file': 'codes.txt'} if provider == 'file' else {}
            self.assertFalse(sms.configured(Config(demo_mode=False, sms_provider=provider, **extra)), provider)
            self.assertTrue(sms.configured(Config(demo_mode=False, dev_sms=True, sms_provider=provider, **extra)), provider)
            self.assertTrue(sms.configured(Config(demo_mode=True, sms_provider=provider, **extra)), provider)
        self.assertFalse(sms.configured(Config(demo_mode=True, sms_provider='file')), 'a file sender needs a file')
        self.assertFalse(sms.configured(Config(demo_mode=True, sms_provider='')))
        self.assertFalse(sms.configured(Config(demo_mode=True, sms_provider='telegram')))

    def test_msg91_needs_its_key_and_template(self):
        self.assertFalse(sms.configured(Config(sms_provider='msg91')))
        self.assertFalse(sms.configured(Config(sms_provider='msg91', msg91_auth_key='k')))
        self.assertTrue(sms.configured(Config(sms_provider='msg91', msg91_auth_key='k', msg91_template_id='t')))


class StandIn:
    """A stand-in for MSG91's Send-OTP endpoint. Not the real service: it records what was sent to it."""

    def __init__(self):
        outer = self
        self.requests, self.answer = [], (200, {'type': 'success', 'message': 'queued'})

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                url = urllib.parse.urlparse(self.path)
                outer.requests.append({'path': url.path, 'query': {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()},
                                       'authkey': self.headers.get('authkey')})
                self.rfile.read(int(self.headers.get('Content-Length') or 0))
                status, body = outer.answer
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


standin = StandIn()


class Msg91(ApiTestCase):
    cfg_overrides = {'demo_mode': False, 'sms_provider': 'msg91', 'msg91_auth_key': 'secret-auth-key', 'msg91_template_id': 'tmpl-1',
                     'sms_base_url': standin.url, 'otp_resend_s': 0}

    def setUp(self):
        standin.requests.clear()
        standin.answer = (200, {'type': 'success', 'message': 'queued'})

    def test_the_code_is_sent_to_the_service_in_the_shape_we_expect(self):
        phone = number()
        self.ok('POST', '/api/auth/otp/request', {'phone': phone, 'purpose': 'signup'})
        sent = standin.requests[0]
        self.assertEqual(sent['path'], '/api/v5/otp')
        self.assertEqual(sent['authkey'], 'secret-auth-key')
        self.assertEqual((sent['query']['template_id'], sent['query']['mobile'], sent['query']['otp_expiry']), ('tmpl-1', '91' + phone, '5'))
        self.assertRegex(sent['query']['otp'], r'^\d{6}$')
        self.assertNotIn('authkey', sent['query'], 'the key travels in a header, not in a URL that logs record')
        d = self.ok('POST', '/api/auth/otp/verify', {'phone': phone, 'purpose': 'signup', 'code': sent['query']['otp']})
        self.assertIn('proof', d)

    def test_a_refusal_or_an_outage_is_a_clear_error_and_the_code_is_dead(self):
        for answer in ((200, {'type': 'error', 'message': 'template not approved'}), (401, {'type': 'error'}), (500, {})):
            standin.answer = answer
            phone = number()
            s, d, _ = self.call('POST', '/api/auth/otp/request', {'phone': phone, 'purpose': 'signup'})
            self.assertEqual((s, d['error']['code']), (502, 'sms_failed'), answer)
            self.assertNotIn('secret-auth-key', json.dumps(d))
            code = standin.requests[-1]['query']['otp']
            self.err('POST', '/api/auth/otp/verify', {'phone': phone, 'purpose': 'signup', 'code': code}, code='invalid_code')

    def test_an_unreachable_service_is_the_same_clear_error(self):
        self.httpd.app.cfg.sms_base_url = 'http://127.0.0.1:1'
        try:
            self.err('POST', '/api/auth/otp/request', {'phone': number(), 'purpose': 'signup'}, status=502, code='sms_failed')
        finally:
            self.httpd.app.cfg.sms_base_url = standin.url


# ------------------------------------------------------------------ cookie sessions and CSRF

def cookies_of(headers):
    out = {}
    for line in headers.get_all('Set-Cookie') or []:
        name, _, rest = line.partition('=')
        out[name] = {'value': rest.split(';')[0], 'attrs': [a.strip() for a in rest.split(';')[1:]]}
    return out


class Cookies(ApiTestCase):
    def login(self, **extra):
        token, user, body = self.register('farmer')
        s, d, h = self.call('POST', '/api/auth/login', {'phone': body['phone'], 'password': 'secret1', **extra})
        self.assertEqual(s, 200, d)
        return d, cookies_of(h), user

    def browser(self, cookies, csrf=True, **headers):
        sent = {'Cookie': f"km_session={cookies['km_session']['value']}; km_csrf={cookies['km_csrf']['value']}", **headers}
        if csrf:
            sent.setdefault('X-CSRF-Token', cookies['km_csrf']['value'])
        return sent

    def test_sign_in_sets_a_protected_session_cookie_and_a_readable_csrf_cookie(self):
        d, c, _ = self.login()
        self.assertIn('HttpOnly', c['km_session']['attrs'])
        self.assertIn('SameSite=Lax', c['km_session']['attrs'])
        self.assertIn('Path=/api', c['km_session']['attrs'])
        self.assertNotIn('HttpOnly', c['km_csrf']['attrs'])
        self.assertIn('SameSite=Lax', c['km_csrf']['attrs'])
        self.assertTrue(any(a.startswith('Max-Age=') for a in c['km_session']['attrs']))
        self.assertNotIn('Secure', c['km_session']['attrs'], 'plain HTTP on a test machine')
        self.assertEqual(c['km_session']['value'], d['token'])

    def test_a_browser_that_asks_for_a_cookie_session_is_never_given_the_token(self):
        d, c, _ = self.login(session='cookie')
        self.assertNotIn('token', d)
        self.assertIn('km_session', c)
        self.assertEqual(self.call('GET', '/api/auth/me', headers=self.browser(c))[0], 200)

    def test_reads_work_with_the_cookie_alone_but_writes_need_the_csrf_token(self):
        d, c, user = self.login()
        self.assertEqual(self.call('GET', '/api/auth/me', headers=self.browser(c, csrf=False))[0], 200)
        s, body, _ = self.call('PATCH', '/api/me', {'location': 'Nashik'}, headers=self.browser(c, csrf=False))
        self.assertEqual((s, body['error']['code']), (403, 'csrf'))
        s, body, _ = self.call('PATCH', '/api/me', {'location': 'Nashik'}, headers=self.browser(c, **{'X-CSRF-Token': 'x' * 43}))
        self.assertEqual((s, body['error']['code']), (403, 'csrf'))
        s, body, _ = self.call('PATCH', '/api/me', {'location': 'Nashik'}, headers=self.browser(c))
        self.assertEqual((s, body['user']['location']), (200, 'Nashik'))

    def test_a_csrf_token_from_another_session_does_not_work(self):
        _, mine, _ = self.login()
        _, theirs, _ = self.login()
        s, body, _ = self.call('PATCH', '/api/me', {'location': 'X'}, headers=self.browser(mine, **{'X-CSRF-Token': theirs['km_csrf']['value']}))
        self.assertEqual((s, body['error']['code']), (403, 'csrf'))

    def test_a_write_from_another_site_is_refused_even_with_the_token(self):
        _, c, _ = self.login()
        for origin in ('https://evil.example', 'http://localhost:1'):
            s, body, _ = self.call('PATCH', '/api/me', {'location': 'X'}, headers=self.browser(c, Origin=origin))
            self.assertEqual((s, body['error']['code']), (403, 'csrf'), origin)
        host = urllib.parse.urlsplit(self.base).netloc
        self.assertEqual(self.call('PATCH', '/api/me', {'location': 'X'}, headers=self.browser(c, Origin=f'http://{host}'))[0], 200)
        s, body, _ = self.call('PATCH', '/api/me', {'location': 'X'}, headers=self.browser(c, Referer='https://evil.example/page'))
        self.assertEqual(s, 403)

    def test_the_authorization_header_needs_no_csrf_token(self):
        token, _, _ = self.register('farmer')
        self.assertEqual(self.call('PATCH', '/api/me', {'location': 'Pune'}, token=token)[0], 200)

    def test_a_bad_cookie_is_signed_out_and_the_header_wins_over_it(self):
        d, c, _ = self.login()
        s, body, _ = self.call('GET', '/api/auth/me', headers={'Cookie': 'km_session=not-a-token'})
        self.assertEqual((s, body['error']['code']), (401, 'invalid_token'))
        s, body, _ = self.call('GET', '/api/auth/me', headers={'Cookie': 'km_session=' + c['km_session']['value'] + 'x'})
        self.assertEqual(s, 401)
        other, _, _ = self.register('buyer')
        s, body, _ = self.call('GET', '/api/auth/me', token=other, headers={'Cookie': f"km_session={c['km_session']['value']}"})
        self.assertEqual(body['user']['role'], 'buyer')

    def test_signing_out_ends_the_session_and_clears_the_cookies(self):
        d, c, _ = self.login()
        s, body, h = self.call('POST', '/api/auth/logout', {}, headers=self.browser(c))
        self.assertEqual(s, 200)
        cleared = cookies_of(h)
        self.assertIn('Max-Age=0', cleared['km_session']['attrs'])
        self.assertIn('Max-Age=0', cleared['km_csrf']['attrs'])
        self.assertEqual(self.call('GET', '/api/auth/me', headers=self.browser(c))[0], 401)

    def test_a_signed_in_browser_gets_a_stream_ticket_with_the_csrf_header(self):
        _, c, _ = self.login()
        self.assertEqual(self.call('POST', '/api/stream/ticket', {}, headers=self.browser(c, csrf=False))[0], 403)
        self.assertIn('ticket', self.call('POST', '/api/stream/ticket', {}, headers=self.browser(c))[1])

    def test_registering_also_signs_a_browser_in(self):
        n = next(_numbers)
        s, d, h = self.call('POST', '/api/auth/register', {'role': 'farmer', 'fullName': 'Cookie Person', 'phone': str(n), 'password': 'secret1', 'session': 'cookie'})
        self.assertEqual(s, 201)
        self.assertNotIn('token', d)
        self.assertEqual(self.call('GET', '/api/auth/me', headers=self.browser(cookies_of(h)))[1]['user']['fullName'], 'Cookie Person')

    def test_admin_routes_accept_a_cookie_session_too_with_the_same_csrf_rule(self):
        token, user, body = self.register('farmer')
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
        import make_admin
        make_admin.set_admin(self.httpd.app.db, body['phone'])
        s, d, h = self.call('POST', '/api/auth/login', {'phone': body['phone'], 'password': 'secret1'})
        c = cookies_of(h)
        self.assertEqual(self.call('GET', '/api/admin/stats', headers=self.browser(c, csrf=False))[0], 200)
        s, d, _ = self.call('POST', '/api/admin/users/1/suspend', {'reason': 'Fake bids repeatedly.'}, headers=self.browser(c, csrf=False))
        self.assertEqual((s, d['error']['code']), (403, 'csrf'))


class SecureCookies(ApiTestCase):
    cfg_overrides = {'cookie_secure': True}

    def test_the_secure_flag_can_be_forced(self):
        token, user, body = self.register('farmer')
        s, d, h = self.call('POST', '/api/auth/login', {'phone': body['phone'], 'password': 'secret1'})
        for name, cookie in cookies_of(h).items():
            self.assertIn('Secure', cookie['attrs'], name)


class SecureBehindAProxy(ApiTestCase):
    cfg_overrides = {'trust_proxy': True, 'proxy_hops': 1}

    def test_a_trusted_proxy_saying_https_makes_the_cookies_secure(self):
        token, user, body = self.register('farmer')
        for proto, expected in (('https', True), ('http', False)):
            s, d, h = self.call('POST', '/api/auth/login', {'phone': body['phone'], 'password': 'secret1'}, headers={'X-Forwarded-Proto': proto, 'X-Forwarded-For': '203.0.113.9'})
            self.assertEqual('Secure' in cookies_of(h)['km_session']['attrs'], expected, proto)


class CookiesBehindAProxy(ApiTestCase):
    cfg_overrides = {'trust_proxy': True, 'proxy_hops': 1}

    def test_the_public_host_a_proxy_reports_counts_as_this_site(self):
        token, user, body = self.register('farmer')
        s, d, h = self.call('POST', '/api/auth/login', {'phone': body['phone'], 'password': 'secret1'}, headers={'X-Forwarded-For': '203.0.113.9'})
        c = cookies_of(h)
        sent = {'Cookie': f"km_session={c['km_session']['value']}", 'X-CSRF-Token': c['km_csrf']['value'], 'X-Forwarded-For': '203.0.113.9'}
        same = self.call('PATCH', '/api/me', {'location': 'Pune'}, headers={**sent, 'Origin': 'https://app.example.org', 'X-Forwarded-Host': 'app.example.org'})
        self.assertEqual(same[0], 200)
        other = self.call('PATCH', '/api/me', {'location': 'Pune'}, headers={**sent, 'Origin': 'https://evil.example', 'X-Forwarded-Host': 'app.example.org'})
        self.assertEqual((other[0], other[1]['error']['code']), (403, 'csrf'))


# ------------------------------------------------------------------ the first-run screens

class Onboarding(ApiTestCase):
    def test_a_new_account_is_not_set_up_until_it_says_where_it_is(self):
        token, user, _ = self.register('farmer')
        self.assertFalse(user['onboarded'])
        self.err('POST', '/api/me/onboarding', {}, token, code='location_required')
        self.err('POST', '/api/me/onboarding', {'location': 'x'}, token, code='location_required')
        d = self.ok('POST', '/api/me/onboarding', {'location': 'Sinnar, Nashik, Maharashtra', 'language': 'हिंदी', 'fpo': 'Sinnar FPO'}, token)['user']
        self.assertEqual((d['onboarded'], d['location'], d['language'], d['fpo']), (True, 'Sinnar, Nashik, Maharashtra', 'हिंदी', 'Sinnar FPO'))
        self.assertTrue(self.ok('GET', '/api/auth/me', token=token)['user']['onboarded'])

    def test_a_buyer_needs_a_company_and_an_fpo_operator_an_fpo(self):
        token, _, _ = self.register('buyer')
        self.err('POST', '/api/me/onboarding', {'location': 'Pune'}, token, code='company_required')
        self.assertTrue(self.ok('POST', '/api/me/onboarding', {'location': 'Pune', 'company': 'Pune Traders'}, token)['user']['onboarded'])
        token, _, _ = self.register('fpo_operator')
        self.err('POST', '/api/me/onboarding', {'location': 'Pune'}, token, code='fpo_required')
        self.assertTrue(self.ok('POST', '/api/me/onboarding', {'location': 'Pune', 'fpo': 'Pune Growers'}, token)['user']['onboarded'])

    def test_doing_it_twice_keeps_the_first_time_and_other_fields_are_ignored(self):
        token, user, _ = self.register('farmer')
        self.ok('POST', '/api/me/onboarding', {'location': 'Pune', 'fullName': 'Hacked', 'role': 'buyer', 'phone': '9999999999'}, token)
        first = self.httpd.app.db.one('SELECT onboarded_at FROM users WHERE id = ?', (user['id'],))['onboarded_at']
        time.sleep(0.01)
        d = self.ok('POST', '/api/me/onboarding', {'location': 'Nashik'}, token)['user']
        self.assertEqual((d['location'], d['role'], d['fullName']), ('Nashik', 'farmer', user['fullName']))
        self.assertEqual(self.httpd.app.db.one('SELECT onboarded_at FROM users WHERE id = ?', (user['id'],))['onboarded_at'], first)

    def test_the_shared_demo_accounts_count_as_set_up_and_cannot_be_changed(self):
        token = self.demo('farmer')
        self.assertTrue(self.ok('GET', '/api/auth/me', token=token)['user']['onboarded'])
        self.err('POST', '/api/me/onboarding', {'location': 'Somewhere'}, token, status=403, code='demo_locked')


# ------------------------------------------------------------------ KYC documents

PNG = base64.b64encode(b'\x89PNG\r\n\x1a\n' + b'\x00' * 40).decode()
JPEG = base64.b64encode(b'\xff\xd8\xff\xe0' + b'\x01' * 40).decode()
PDF = base64.b64encode(b'%PDF-1.4\n' + b'0' * 40).decode()


class KycDocuments(ApiTestCase):
    cfg_overrides = {'kyc_max_bytes': 2000, 'kyc_max_documents': 3}

    def buyer(self):
        return self.register('buyer', company='Doc Traders')[0:2]

    def upload(self, token, data=PNG, kind='pan', status=201, **extra):
        return self.ok('POST', '/api/kyc/documents', {'kind': kind, 'filename': 'pan.png', 'data': data, **extra}, token, status)

    def test_a_buyer_attaches_a_document_and_reads_it_back_unchanged(self):
        token, user = self.buyer()
        doc = self.upload(token)['document']
        self.assertEqual((doc['kind'], doc['contentType'], doc['filename'], doc['size']), ('pan', 'image/png', 'pan.png', 48))
        listed = self.ok('GET', '/api/kyc/documents', token=token)
        self.assertEqual([d['id'] for d in listed['documents']], [doc['id']])
        self.assertNotIn('data', json.dumps(listed['documents']))
        self.assertEqual((listed['maxBytes'], listed['maxDocuments']), (2000, 3))
        got = self.ok('GET', f"/api/kyc/documents/{doc['id']}", token=token)
        self.assertEqual(got['data'], PNG)
        self.assertEqual(got['document'], doc)

    def test_the_type_comes_from_the_bytes_not_from_what_the_caller_says(self):
        token, _ = self.buyer()
        self.assertEqual(self.upload(token, JPEG, filename='scan.pdf', contentType='application/pdf')['document']['contentType'], 'image/jpeg')
        self.assertEqual(self.upload(token, PDF, kind='gstin', filename='../../etc/passwd')['document']['filename'], 'passwd')
        s, d, _ = self.call('POST', '/api/kyc/documents', {'kind': 'pan', 'data': base64.b64encode(b'<script>alert(1)</script>').decode()}, token)
        self.assertEqual((s, d['error']['code']), (415, 'unsupported_document'))
        s, d, _ = self.call('POST', '/api/kyc/documents', {'kind': 'pan', 'data': base64.b64encode(b'GIF89a' + b'0' * 20).decode()}, token)
        self.assertEqual(s, 415)

    def test_bad_requests_are_refused(self):
        token, _ = self.buyer()
        for body in ({'kind': 'passport', 'data': PNG}, {'kind': 'pan'}, {'kind': 'pan', 'data': ''}, {'kind': 'pan', 'data': 5},
                     {'kind': 'pan', 'data': '!!!not base64!!!'}):
            self.err('POST', '/api/kyc/documents', body, token)

    def test_a_document_over_the_limit_is_refused_before_it_is_stored(self):
        token, _ = self.buyer()
        big = base64.b64encode(b'\x89PNG\r\n\x1a\n' + b'\x00' * 2100).decode()
        self.err('POST', '/api/kyc/documents', {'kind': 'pan', 'data': big}, token, status=413, code='document_too_large')
        self.assertEqual(self.ok('GET', '/api/kyc/documents', token=token)['documents'], [])

    def test_a_few_documents_at_most_and_the_same_file_only_once(self):
        token, _ = self.buyer()
        self.upload(token, PNG)
        self.err('POST', '/api/kyc/documents', {'kind': 'pan', 'data': PNG}, token, status=409, code='duplicate_document')
        self.upload(token, JPEG)
        self.upload(token, PDF)
        extra = base64.b64encode(b'%PDF-1.7\n' + b'1' * 40).decode()
        self.err('POST', '/api/kyc/documents', {'kind': 'other', 'data': extra}, token, status=409, code='too_many_documents')

    def test_only_the_owner_reads_or_removes_a_document(self):
        token, _ = self.buyer()
        other, _ = self.buyer()
        farmer, _, _ = self.register('farmer')
        doc = self.upload(token)['document']
        self.err('GET', f"/api/kyc/documents/{doc['id']}", token=other, status=404)
        self.err('DELETE', f"/api/kyc/documents/{doc['id']}", token=other, status=404)
        self.err('GET', f"/api/kyc/documents/{doc['id']}", token=farmer, status=403)
        self.err('GET', f"/api/kyc/documents/{doc['id']}", status=401)
        self.err('GET', '/api/kyc/documents/abc', token=token, status=404)
        self.assertEqual(self.ok('GET', '/api/kyc/documents', token=other)['documents'], [])
        self.ok('DELETE', f"/api/kyc/documents/{doc['id']}", token=token)
        self.assertEqual(self.ok('GET', '/api/kyc/documents', token=token)['documents'], [])

    def test_an_approved_application_keeps_its_documents(self):
        token, user = self.buyer()
        doc = self.upload(token)['document']
        app = self.ok('PUT', '/api/kyc', {'pan': 'ABCDE1234F', 'gstin': '27ABCDE1234F1Z5'}, token)['application']
        s, d, _ = self.call('POST', f"/api/admin/kyc/{user['id']}/decision", {'decision': 'approve', 'version': app['version'], 'note': 'Looks fine'}, headers=KEY)
        self.assertEqual(s, 200, d)
        self.err('DELETE', f"/api/kyc/documents/{doc['id']}", token=token, status=409, code='kyc_locked')
        self.err('POST', '/api/kyc/documents', {'kind': 'gstin', 'data': JPEG}, token, status=409, code='kyc_locked')

    def test_admins_see_documents_and_every_look_is_written_down(self):
        token, user = self.buyer()
        doc = self.upload(token)['document']
        before = self.httpd.app.db.one('SELECT COUNT(*) AS n FROM admin_audit')['n']
        self.err('GET', f"/api/admin/kyc/{user['id']}/documents", token=token, status=403)
        s, d, _ = self.call('GET', f"/api/admin/kyc/{user['id']}/documents", headers=KEY)
        self.assertEqual([x['id'] for x in d['documents']], [doc['id']])
        s, d, _ = self.call('GET', f"/api/admin/kyc/documents/{doc['id']}", headers=KEY)
        self.assertEqual((s, d['data']), (200, PNG))
        self.assertEqual(self.httpd.app.db.one('SELECT COUNT(*) AS n FROM admin_audit')['n'], before + 2 + 1)      # two reads, and the refused attempt
        s, d, _ = self.call('GET', '/api/admin/kyc/documents/999999', headers=KEY)
        self.assertEqual(s, 404)

    def test_the_review_queue_says_how_many_documents_came_with_an_application(self):
        token, user = self.buyer()
        self.upload(token)
        self.upload(token, JPEG)
        self.ok('PUT', '/api/kyc', {'pan': 'ABCDE1234F', 'gstin': '27ABCDE1234F1Z5'}, token)
        s, d, _ = self.call('GET', '/api/admin/kyc', headers=KEY)
        mine = next(a for a in d['applications'] if a['userId'] == user['id'])
        self.assertEqual((mine['documents'], mine['phoneVerified']), (2, False))

    def test_the_shared_demo_accounts_cannot_send_documents(self):
        self.err('POST', '/api/kyc/documents', {'kind': 'pan', 'data': PNG}, self.demo('buyer'), status=403, code='demo_locked')

    def test_deleting_the_account_removes_its_documents(self):
        token, user = self.buyer()
        self.upload(token)
        self.ok('DELETE', '/api/me', {'password': 'secret1'}, token)
        self.assertEqual(self.httpd.app.db.one('SELECT COUNT(*) AS n FROM kyc_documents WHERE user_id = ?', (user['id'],))['n'], 0)


class KycNeedsADocumentInProduction(ApiTestCase):
    cfg_overrides = {'demo_mode': False, 'require_otp': False}

    def test_an_application_without_a_document_is_refused_and_with_one_is_accepted(self):
        token, user, _ = self.register('buyer', company='Prod Traders')
        form = {'pan': 'ABCDE1234F', 'gstin': '27ABCDE1234F1Z5'}
        self.err('PUT', '/api/kyc', form, token, status=409, code='documents_required')
        self.ok('POST', '/api/kyc/documents', {'kind': 'gstin', 'data': PNG}, token, 201)
        self.assertEqual(self.ok('PUT', '/api/kyc', form, token)['application']['status'], 'pending')


if __name__ == '__main__':
    unittest.main()
