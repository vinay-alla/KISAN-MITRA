"""Two-step sign-in for admins: a code from an authenticator app, or a recovery code, on top of the password."""
import sys
import time
from pathlib import Path

from server import totp
from server.tests import helpers

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import make_admin  # noqa: E402

KEY = {'X-Admin-Key': 'test-admin'}


class Codes(helpers.unittest.TestCase):
    def test_the_published_test_values(self):
        """RFC 6238, appendix B (SHA-1), cut to six digits."""
        secret = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'
        for at, code in ((59, '287082'), (1111111109, '081804'), (1111111111, '050471'), (1234567890, '005924'), (2000000000, '279037'), (20000000000, '353130')):
            self.assertEqual(totp.code_at(secret, at // 30), code)

    def test_a_code_is_good_for_its_own_half_minute_and_one_either_side(self):
        secret, now = totp.new_secret(), 1_800_000_000
        step = now // 30
        for off, good in ((-2, False), (-1, True), (0, True), (1, True), (2, False)):
            self.assertEqual(totp.matching_step(secret, totp.code_at(secret, step + off), now), step + off if good else None)


class SecondFactor(helpers.ApiTestCase):
    cfg_overrides = {'require_admin_2fa': True}

    def admin(self):
        token, user, body = self.register('farmer')
        make_admin.set_admin(self.httpd.app.db, body['phone'])
        return token, user, body

    def login(self, body):
        return self.ok('POST', '/api/auth/login', {'phone': body['phone'], 'password': body['password']})['token']

    def forget_last_code(self, uid):
        """As if half a minute had gone by, so that the same code may be used again."""
        self.httpd.app.db.write('UPDATE admin_totp SET last_step = 0 WHERE user_id = ?', (uid,))

    def enrol(self):
        token, user, body = self.admin()
        secret = self.ok('POST', '/api/admin/2fa/setup', {'password': body['password']}, token)['secret']
        codes = self.ok('POST', '/api/admin/2fa/confirm', {'code': totp.code_at(secret, int(time.time()) // 30)}, token)['recoveryCodes']
        self.forget_last_code(user['id'])
        return token, user, body, secret, codes

    def now(self, secret):
        return totp.code_at(secret, int(time.time()) // 30)

    def test_an_admin_without_it_must_set_it_up_before_anything_else(self):
        token, user, body = self.admin()
        for method, path in (('GET', '/api/admin/stats'), ('GET', '/api/admin/users'), ('POST', '/api/admin/users/1/suspend')):
            self.err(method, path, {} if method == 'POST' else None, token, 403, 'second_factor_setup_required')
        self.assertEqual(self.ok('GET', '/api/admin/2fa', token=token), {'required': True, 'enabled': False, 'verified': False, 'recoveryCodesLeft': 0})
        self.err('POST', '/api/admin/2fa/setup', {'password': 'not-this-one'}, token, 403, 'invalid_credentials')
        made = self.ok('POST', '/api/admin/2fa/setup', {'password': body['password']}, token)
        self.assertIn(made['secret'], made['uri'])
        self.assertTrue(made['uri'].startswith('otpauth://totp/'))
        self.err('POST', '/api/admin/2fa/confirm', {'code': '12345x'}, token, 403, 'invalid_code')
        self.err('GET', '/api/admin/stats', None, token, 403, 'second_factor_setup_required')
        done = self.ok('POST', '/api/admin/2fa/confirm', {'code': self.now(made['secret'])}, token)
        self.assertEqual(len(set(done['recoveryCodes'])), 10)
        self.ok('GET', '/api/admin/stats', token=token)
        self.assertEqual(self.ok('GET', '/api/admin/2fa', token=token), {'required': True, 'enabled': True, 'verified': True, 'recoveryCodesLeft': 10})

    def test_every_new_sign_in_needs_a_code_and_a_code_works_once(self):
        _, user, body, secret, _ = self.enrol()
        token = self.login(body)
        self.err('GET', '/api/admin/stats', None, token, 403, 'second_factor_required')
        self.ok('GET', '/api/lots', token=token)                      # the rest of the app is not affected
        code = self.now(secret)
        self.ok('POST', '/api/admin/2fa/verify', {'code': code[:3] + ' ' + code[3:]}, token)
        self.ok('GET', '/api/admin/stats', token=token)
        other = self.login(body)
        self.err('POST', '/api/admin/2fa/verify', {'code': code}, other, 403, 'invalid_code')      # seen over a shoulder
        self.err('GET', '/api/admin/stats', None, other, 403, 'second_factor_required')

    def test_it_is_asked_for_again_after_some_hours(self):
        token, user, *_ = self.enrol()
        self.ok('GET', '/api/admin/stats', token=token)
        hours = self.httpd.app.cfg.admin_2fa_hours
        self.httpd.app.db.write('UPDATE sessions SET second_factor_at = ? WHERE user_id = ?', (int(time.time() * 1000) - hours * 3_600_000 - 1000, user['id']))
        self.err('GET', '/api/admin/stats', None, token, 403, 'second_factor_required')

    def test_a_recovery_code_works_once_and_new_ones_replace_the_old(self):
        _, user, body, secret, codes = self.enrol()
        token = self.login(body)
        self.ok('POST', '/api/admin/2fa/verify', {'code': codes[0].lower().replace('-', ' ')}, token)
        self.assertEqual(self.ok('GET', '/api/admin/2fa', token=token)['recoveryCodesLeft'], 9)
        other = self.login(body)
        self.err('POST', '/api/admin/2fa/verify', {'code': codes[0]}, other, 403, 'invalid_code')
        self.err('POST', '/api/admin/2fa/recovery', {'code': self.now(secret)}, other, 403, 'second_factor_required')
        fresh = self.ok('POST', '/api/admin/2fa/recovery', {'code': self.now(secret)}, token)['recoveryCodes']
        self.assertFalse(set(fresh) & set(codes))
        self.err('POST', '/api/admin/2fa/verify', {'code': codes[1]}, other, 403, 'invalid_code')
        self.ok('POST', '/api/admin/2fa/verify', {'code': fresh[0]}, other)

    def test_guessing_is_stopped(self):
        _, user, body, secret, _ = self.enrol()
        token = self.login(body)
        for _ in range(5):
            self.err('POST', '/api/admin/2fa/verify', {'code': '000000' if self.now(secret) != '000000' else '111111'}, token, 403, 'invalid_code')
        s, d, h = self.call('POST', '/api/admin/2fa/verify', {'code': self.now(secret)}, token)
        self.assertEqual((s, d['error']['code']), (429, 'rate_limited'))
        self.assertGreater(int(h['Retry-After']), 0)

    def test_a_new_phone_needs_the_second_step_first_and_signs_other_sessions_out_of_the_panel(self):
        token, user, body, secret, codes = self.enrol()
        other = self.login(body)
        self.err('POST', '/api/admin/2fa/setup', {'password': body['password']}, other, 403, 'second_factor_required')
        self.ok('POST', '/api/admin/2fa/verify', {'code': codes[0]}, other)
        made = self.ok('POST', '/api/admin/2fa/setup', {'password': body['password']}, other)
        self.ok('GET', '/api/admin/stats', token=token)               # the old key counts until the new one is proved
        self.ok('POST', '/api/admin/2fa/confirm', {'code': self.now(made['secret'])}, other)
        self.err('GET', '/api/admin/stats', None, token, 403, 'second_factor_required')
        self.err('POST', '/api/admin/2fa/verify', {'code': self.now(secret)}, token, 403, 'invalid_code')

    def test_only_admins_reach_it_and_the_script_key_is_not_a_person(self):
        token, *_ = self.register('farmer')
        for method, path in (('GET', ''), ('POST', '/setup'), ('POST', '/confirm'), ('POST', '/verify'), ('POST', '/recovery')):
            self.err(method, f'/api/admin/2fa{path}', {} if method == 'POST' else None, token, 403, 'forbidden')
        self.assertEqual(self.call('GET', '/api/admin/2fa', headers=KEY)[0], 401)
        self.assertEqual(self.call('GET', '/api/admin/stats', headers=KEY)[0], 200)

    def test_nothing_secret_is_stored_readable_logged_or_exported(self):
        token, user, body, secret, codes = self.enrol()
        db = self.httpd.app.db
        rows = [dict(r) for t in ('admin_totp', 'admin_recovery_codes', 'admin_audit', 'audit_log') for r in db.all(f'SELECT * FROM {t}')]
        self.assertNotIn(secret, str(rows))
        for code in codes:
            self.assertNotIn(code, str(rows))
            self.assertNotIn(code.replace('-', ''), str(rows))
        self.assertIn('second_factor_confirm', [r['action'] for r in db.all('SELECT action FROM admin_audit WHERE admin_id = ?', (user['id'],))])
        mine = self.ok('GET', '/api/me/export', token=token)
        self.assertEqual(len(mine['adminSecondFactor']), 1)
        self.assertNotIn('secret', mine['adminSecondFactor'][0])
        self.assertNotIn('code_hash', str(mine['adminRecoveryCodes']))

    def test_someone_with_the_server_can_reset_it_for_a_lost_phone(self):
        token, user, body, *_ = self.enrol()
        make_admin.set_admin(self.httpd.app.db, body['phone'], reset_2fa=True)
        self.err('GET', '/api/admin/stats', None, token, 403, 'second_factor_setup_required')
        self.assertEqual(self.httpd.app.db.one('SELECT COUNT(*) AS n FROM admin_recovery_codes WHERE user_id = ?', (user['id'],))['n'], 0)
        with self.assertRaises(ValueError):
            make_admin.set_admin(self.httpd.app.db, self.register('farmer')[2]['phone'], reset_2fa=True)

    def test_taking_the_role_away_removes_the_key_too(self):
        _, user, body, *_ = self.enrol()
        make_admin.set_admin(self.httpd.app.db, body['phone'], revoke=True)
        self.assertIsNone(self.httpd.app.db.one('SELECT 1 FROM admin_totp WHERE user_id = ?', (user['id'],)))


class WhereItIsNotRequired(helpers.ApiTestCase):
    """A demo server does not insist, but someone who has turned it on is always asked."""

    def test_optional_until_turned_on(self):
        token, user, body = self.register('farmer')
        make_admin.set_admin(self.httpd.app.db, body['phone'])
        self.ok('GET', '/api/admin/stats', token=token)
        self.assertFalse(self.ok('GET', '/api/admin/2fa', token=token)['required'])
        secret = self.ok('POST', '/api/admin/2fa/setup', {'password': body['password']}, token)['secret']
        self.ok('GET', '/api/admin/stats', token=token)               # not locked out half way through
        self.ok('POST', '/api/admin/2fa/confirm', {'code': totp.code_at(secret, int(time.time()) // 30)}, token)
        again = self.ok('POST', '/api/auth/login', {'phone': body['phone'], 'password': body['password']})['token']
        self.err('GET', '/api/admin/stats', None, again, 403, 'second_factor_required')


class TheDefault(helpers.unittest.TestCase):
    def test_a_real_server_requires_it(self):
        from server.config import Config
        self.assertTrue(Config(demo_mode=False).require_admin_2fa)
        self.assertFalse(Config(demo_mode=True).require_admin_2fa)
