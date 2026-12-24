"""scripts/verify_live.py: what it reports for each outside service, against stand-ins. It must never print a key, never send a message
nobody asked for, and never call something a pass that was not tried."""
import contextlib
import io
import json
import smtplib
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from scripts import verify_live
from server.config import Config
from server.tests.razorpay_standin import StandInRazorpay
from server.tests.s3 import BUCKET, StandInS3

BLANK = {'demo_mode': True, 'mandi_api_key': '', 'ai_key': '', 'msg91_auth_key': '', 'msg91_template_id': '', 'razorpay_key_id': '', 'razorpay_key_secret': '',
         'razorpay_webhook_secret': '', 'smtp_password': '', 's3_bucket': '', 's3_access_key': '', 's3_secret_key': '', 'mail_provider': '', 'sms_provider': ''}


def cfg(**kw):
    return Config(**{**BLANK, **kw})


class Web:
    """Answers every request with what the test says, and remembers what was asked."""

    def __init__(self, status=200, body=None):
        self.status, self.body, self.seen = status, body if body is not None else {}, []

    def __enter__(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self):
                data = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                outer.seen.append((self.command, self.path, data))
                out = json.dumps(outer.body).encode()
                self.send_response(outer.status)
                self.send_header('Content-Length', str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            do_GET = do_POST = answer

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}'
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()


class FakeSmtp:
    log, refuse = [], False

    def __init__(self, host, port, **kw):
        self.log.append(('connect', host, port))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def starttls(self, context=None):
        self.log.append(('starttls',))

    def login(self, user, password):
        self.log.append(('login', user))
        if self.refuse:
            raise smtplib.SMTPAuthenticationError(535, f'bad password {password}'.encode())

    def noop(self):
        return 250, b'ok'

    def send_message(self, message):
        self.log.append(('send', message['To']))


class VerifyLive(unittest.TestCase):
    def run_it(self, c, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = verify_live.main(list(args), cfg=c)
        lines = out.getvalue().splitlines()
        return code, {name: next(line for line in lines if line.startswith(name)) for name, _ in verify_live.CHECKS}, out.getvalue()

    def test_without_keys_every_service_says_no_key_and_nothing_fails(self):
        code, lines, _ = self.run_it(cfg())
        self.assertEqual(code, 0)
        self.assertEqual(list(lines), ['data.gov.in', 'Claude', 'MSG91', 'Razorpay', 'Email', 'S3'])
        for line in lines.values():
            self.assertIn('no key', line)

    def test_prices(self):
        records = {'records': [{'market': 'Lasalgaon', 'modal_price': '1500', 'arrival_date': '20/12/2026', 'commodity': 'Onion'}]}
        with Web(body=records) as web:
            code, lines, _ = self.run_it(cfg(mandi_api_key='secret-mandi', mandi_base_url=web.url))
            self.assertIn('pass', lines['data.gov.in'])
            self.assertIn('1 price', lines['data.gov.in'])
        for body in ({'records': []}, {'records': [{'something': 'else'}]}, {'error': 'x'}):
            with Web(body=body) as web:
                code, lines, _ = self.run_it(cfg(mandi_api_key='secret-mandi', mandi_base_url=web.url))
                self.assertEqual(code, 1, body)
                self.assertIn('fail', lines['data.gov.in'])

    def test_claude(self):
        with Web(body={'content': [{'type': 'text', 'text': 'ok'}], 'usage': {'input_tokens': 12, 'output_tokens': 4}}) as web:
            code, lines, _ = self.run_it(cfg(ai_key='sk-secret', ai_base_url=web.url))
            self.assertEqual(code, 0)
            self.assertIn('pass', lines['Claude'])
            self.assertIn('16 tokens', lines['Claude'])
            self.assertLessEqual(json.loads(web.seen[0][2])['max_tokens'], 16)
        with Web(status=401, body={'error': 'sk-secret is bad'}) as web:
            code, lines, out = self.run_it(cfg(ai_key='sk-secret', ai_base_url=web.url))
            self.assertEqual(code, 1)
            self.assertIn('fail', lines['Claude'])
            self.assertNotIn('sk-secret', out)

    def test_a_text_message_goes_out_only_to_a_number_that_was_given(self):
        with Web(body={'type': 'success'}) as web:
            c = cfg(msg91_auth_key='secret-sms', msg91_template_id='tmpl', sms_provider='file', sms_base_url=web.url)
            code, lines, _ = self.run_it(c)
            self.assertEqual((code, web.seen), (0, []))
            self.assertIn('not sent', lines['MSG91'])
            self.assertNotIn('pass', lines['MSG91'])
            code, lines, _ = self.run_it(c, '--sms-to', '9876543210')
            self.assertEqual(len(web.seen), 1)
            self.assertIn('pass', lines['MSG91'])
            self.assertNotIn('9876543210', lines['MSG91'])
        code, lines, _ = self.run_it(cfg(msg91_auth_key='secret-sms'))
        self.assertIn('fail', lines['MSG91'])
        self.assertIn('MSG91_TEMPLATE_ID', lines['MSG91'])

    def test_razorpay_uses_test_keys_only(self):
        rzp = StandInRazorpay()
        rzp.start()
        self.addCleanup(rzp.stop)
        code, lines, _ = self.run_it(cfg(**rzp.config()))
        self.assertEqual(code, 0, lines['Razorpay'])
        self.assertIn('pass', lines['Razorpay'])
        with Web() as web:
            code, lines, _ = self.run_it(cfg(razorpay_key_id='rzp_live_abc', razorpay_key_secret='x', razorpay_live=True, razorpay_base_url=web.url))
            self.assertEqual((code, web.seen), (1, []), 'a live key is never used')
            self.assertIn('live key', lines['Razorpay'])
        code, lines, _ = self.run_it(cfg(**{**rzp.config(), 'razorpay_key_secret': 'wrong-secret'}))
        self.assertIn('fail', lines['Razorpay'])

    def test_email_signs_in_but_sends_nothing_unless_an_address_was_given(self):
        FakeSmtp.log, FakeSmtp.refuse = [], False
        c = cfg(mail_provider='smtp', smtp_host='mail.example', smtp_user='me', smtp_password='secret-mail', mail_from='a@example.org')
        with mock.patch.object(smtplib, 'SMTP', FakeSmtp):
            code, lines, _ = self.run_it(c)
            self.assertEqual([x[0] for x in FakeSmtp.log], ['connect', 'starttls', 'login'])
            self.assertEqual(code, 0)
            self.assertIn('not sent', lines['Email'])
            code, lines, _ = self.run_it(c, '--email-to', 'someone@example.org')
            self.assertIn(('send', 'someone@example.org'), FakeSmtp.log)
            self.assertIn('pass', lines['Email'])
            FakeSmtp.refuse = True
            code, lines, out = self.run_it(c)
            self.assertEqual(code, 1)
            self.assertIn('fail', lines['Email'])
            self.assertNotIn('secret-mail', out)

    def test_storage_writes_reads_and_removes_its_own_object(self):
        s3 = StandInS3()
        s3.start()
        self.addCleanup(s3.stop)
        s3.client().put_object(Bucket=BUCKET, Key='someone/elses-photo', Body=b'x')      # and in one long run, the photos of other tests
        before = s3.keys()
        self.assertIn('someone/elses-photo', before)
        code, lines, _ = self.run_it(cfg(**s3.config()))
        self.assertEqual(code, 0, lines['S3'])
        self.assertIn('pass', lines['S3'])
        self.assertEqual(s3.keys(), before, 'its own object is gone, and nothing else is touched')
        code, lines, _ = self.run_it(cfg(**{**s3.config(), 's3_bucket': 'no-such-bucket'}))
        self.assertIn('fail', lines['S3'])

    def test_no_key_reaches_the_screen_even_if_a_service_repeats_it(self):
        c = cfg(ai_key='sk-very-secret')
        with mock.patch.object(verify_live, 'CHECKS', [('Claude', lambda c, a: (_ for _ in ()).throw(RuntimeError(f'refused {c.ai_key}')))]):
            code, _, out = self.run_it(c)
        self.assertEqual(code, 1)
        self.assertIn('fail', out)
        self.assertNotIn('sk-very-secret', out)
