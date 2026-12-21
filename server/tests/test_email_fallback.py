"""The optional email address a sign-in code can be sent to, when a text message does not arrive."""
import re
import unittest

from server import mail, sms
from server.tests.test_otp import OtpCase, number


class EmailCase(OtpCase):
    cfg_overrides = {**OtpCase.cfg_overrides, 'mail_provider': 'memory'}

    def setUp(self):
        super().setUp()
        mail.OUTBOX.clear()

    def emailed(self, to):
        body = [m['body'] for m in mail.OUTBOX if m['to'] == to][-1]
        return re.search(r'\d{6}', body).group()

    def add_email(self, token, address, password='secret1'):
        self.ok('POST', '/api/me/email/request', {'email': address, 'password': password}, token)
        return self.ok('POST', '/api/me/email/verify', {'email': address, 'code': self.emailed(address)}, token)

    def ask_by_email(self, phone, status=200):
        s, d, _ = self.call('POST', '/api/auth/otp/request', {'phone': phone, 'purpose': 'login', 'channel': 'email'})
        self.assertEqual(s, status, d)
        return d


class Adding(EmailCase):
    def test_an_address_is_kept_only_after_the_code_sent_to_it_is_entered(self):
        token, user, _ = self.signup()
        self.assertIsNone(self.ok('GET', '/api/auth/me', token=token)['user']['email'])
        self.ok('POST', '/api/me/email/request', {'email': 'Ramesh@Example.org', 'password': 'secret1'}, token)
        self.assertIsNone(self.ok('GET', '/api/auth/me', token=token)['user']['email'])
        done = self.ok('POST', '/api/me/email/verify', {'email': 'ramesh@example.org', 'code': self.emailed('ramesh@example.org')}, token)
        self.assertEqual(done['email'], 'ramesh@example.org')
        self.assertEqual(self.ok('GET', '/api/auth/me', token=token)['user']['email'], 'ramesh@example.org')

    def test_a_code_sent_to_one_address_cannot_prove_another(self):
        token, _, _ = self.signup()
        self.ok('POST', '/api/me/email/request', {'email': 'mine@example.org', 'password': 'secret1'}, token)
        self.err('POST', '/api/me/email/verify', {'email': 'somebody.else@example.org', 'code': self.emailed('mine@example.org')}, token, code='invalid_code')

    def test_the_password_is_needed_to_add_or_remove_it(self):
        token, _, _ = self.signup()
        self.err('POST', '/api/me/email/request', {'email': 'a@example.org', 'password': 'wrong-one'}, token, code='invalid_credentials', status=403)
        self.assertEqual(mail.OUTBOX, [])
        self.add_email(token, 'a@example.org')
        self.err('DELETE', '/api/me/email', {'password': 'wrong-one'}, token, code='invalid_credentials', status=403)
        self.assertIsNone(self.ok('DELETE', '/api/me/email', {'password': 'secret1'}, token)['email'])

    def test_an_address_that_is_not_one_is_refused(self):
        token, _, _ = self.signup()
        for bad in ('', 'plain', 'a@b', 'a b@example.org', 'a@example.org\nBcc: x@example.org', 'x' * 250 + '@example.org'):
            self.err('POST', '/api/me/email/request', {'email': bad, 'password': 'secret1'}, token, code='invalid_email')
        self.assertEqual(mail.OUTBOX, [])

    def test_the_message_is_in_the_persons_language(self):
        token, _, _ = self.signup(language='हिंदी')
        self.ok('POST', '/api/me/email/request', {'email': 'h@example.org', 'password': 'secret1'}, token)
        self.assertIn('कोड', mail.OUTBOX[-1]['subject'])


class SigningIn(EmailCase):
    def test_a_code_by_email_signs_in_and_does_not_count_as_proof_of_the_phone(self):
        token, _, body = self.signup()
        self.add_email(token, 'in@example.org')
        self.db().write('UPDATE users SET phone_verified_at = NULL WHERE phone = ?', (body['phone'],))
        sms.OUTBOX.clear()
        mail.OUTBOX.clear()
        self.ask_by_email(body['phone'])
        self.assertEqual(sms.OUTBOX, [])
        d, _ = self.verify(body['phone'], self.emailed('in@example.org'), 'login', channel='email')
        self.assertFalse(d['user']['phoneVerified'])
        self.assertEqual(d['user']['email'], 'in@example.org')

    def test_the_answer_is_the_same_with_or_without_an_account_or_an_address(self):
        _, _, body = self.signup()                      # an account with no address
        with_account = self.ask_by_email(body['phone'])
        without = self.ask_by_email(number())
        self.assertEqual(with_account, without)
        self.assertEqual(mail.OUTBOX, [])

    def test_an_email_code_is_not_accepted_as_a_text_code_or_the_other_way(self):
        token, _, body = self.signup()
        self.add_email(token, 'x@example.org')
        mail.OUTBOX.clear()
        self.ask_by_email(body['phone'])
        self.verify(body['phone'], self.emailed('x@example.org'), 'login', status=400)

    def test_email_is_only_for_signing_in(self):
        for purpose in ('signup', 'reset'):
            s, d, _ = self.call('POST', '/api/auth/otp/request', {'phone': number(), 'purpose': purpose, 'channel': 'email'})
            self.assertEqual((s, d['error']['code']), (400, 'email_login_only'), d)

    def test_resetting_the_password_by_text_removes_the_address(self):
        token, user, body = self.signup()
        self.add_email(token, 'theirs@example.org')
        self.ask(body['phone'], 'reset')
        proof = self.verify(body['phone'], self.last_code(body['phone']), 'reset')[0]['proof']
        self.ok('POST', '/api/auth/password/reset', {'phone': body['phone'], 'proof': proof, 'password': 'new-secret-1'})
        self.assertIsNone(self.db().one('SELECT email FROM users WHERE id = ?', (user['id'],))['email'])
        mail.OUTBOX.clear()
        self.ask_by_email(body['phone'])
        self.assertEqual(mail.OUTBOX, [])

    def test_deleting_the_account_removes_the_address(self):
        token, user, _ = self.signup()
        self.add_email(token, 'gone@example.org')
        self.ok('DELETE', '/api/me', {'password': 'secret1'}, token)
        row = self.db().one('SELECT email, email_verified_at FROM users WHERE id = ?', (user['id'],))
        self.assertEqual((row['email'], row['email_verified_at']), (None, None))

    def test_the_address_is_in_the_persons_data_download(self):
        token, _, _ = self.signup()
        self.add_email(token, 'mine@example.org')
        self.assertIn('mine@example.org', str(self.ok('GET', '/api/me/export', token=token)))


class NoMailServer(OtpCase):
    def test_without_a_mail_server_the_fallback_says_so(self):
        self.assertFalse(self.ok('GET', '/api/health')['features']['emailCodes'])
        s, d, _ = self.call('POST', '/api/auth/otp/request', {'phone': number(), 'purpose': 'login', 'channel': 'email'})
        self.assertEqual((s, d['error']['code']), (503, 'email_unavailable'), d)


del OtpCase     # imported for its setup only; its own tests are in test_otp.py

if __name__ == '__main__':
    unittest.main()
