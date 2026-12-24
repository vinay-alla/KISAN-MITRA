"""Headers, the content-security policy, and the start-up settings check."""
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from server import settings_check
from server.config import Config
from server.tests.helpers import ApiTestCase
from server.web import PAGE_CSP, PAYING_PAGE_CSP

ROOT = Path(__file__).resolve().parents[2]


class Headers(ApiTestCase):
    def test_the_page_gets_a_strict_policy_with_no_inline_script(self):
        s, _, h = self.call('GET', '/')
        csp = h['Content-Security-Policy']
        self.assertEqual(s, 200)
        script = next(p for p in csp.split('; ') if p.startswith('script-src'))
        self.assertNotIn("'unsafe-inline'", script)
        self.assertNotIn("'unsafe-eval'", script)
        self.assertNotIn('unsafe', csp)                 # nor inline styles
        self.assertNotIn('google', csp)
        self.assertNotIn('razorpay', csp)               # this server takes no online payments
        self.assertIn("object-src 'none'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("base-uri 'self'", csp)
        self.assertEqual(h['X-Frame-Options'], 'DENY')
        self.assertEqual(h['Cross-Origin-Opener-Policy'], 'same-origin-allow-popups')
        self.assertIn('payment=', h['Permissions-Policy'])

    def test_the_api_may_load_nothing(self):
        for path in ('/api/health', '/api/nothing-here'):
            _, _, h = self.call('GET', path)
            self.assertTrue(h['Content-Security-Policy'].startswith("default-src 'none'"), path)

    def test_a_picture_keeps_its_own_sandbox(self):
        _, _, h = self.call('GET', '/api/files/FIL-nothing?e=1&s=' + 'a' * 32)
        self.assertTrue(h['Content-Security-Policy'].startswith("default-src 'none'"))

    def test_hsts_only_over_https(self):
        self.assertNotIn('Strict-Transport-Security', self.call('GET', '/api/health')[2])

    def test_the_repositorys_docs_are_not_served(self):
        for path in ('/docs/PRODUCTION_PLAN.md', '/docs/API.md', '/docs/PROGRESS.md'):
            self.assertEqual(self.call('GET', path)[0], 404, path)


class HstsBehindProxy(ApiTestCase):
    cfg_overrides = {'trust_proxy': True}

    def test_hsts_when_the_proxy_says_https(self):
        _, _, h = self.call('GET', '/api/health', headers={'X-Forwarded-Proto': 'https'})
        self.assertIn('max-age=31536000', h['Strict-Transport-Security'])
        self.assertNotIn('Strict-Transport-Security', self.call('GET', '/api/health', headers={'X-Forwarded-Proto': 'http'})[2])


class Page(unittest.TestCase):
    """The page itself must fit the policy it is served under."""

    def test_no_inline_script_and_no_script_from_a_cdn(self):
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        for tag in re.findall(r'<script\b[^>]*>', html):
            self.assertIn('src="./', tag, f'a script that is not one of ours: {tag}')
        self.assertNotRegex(html, r'<script[^>]*>\s*[^<\s]')              # no <script> with a body
        self.assertNotIn('cdn.tailwindcss.com', html)
        self.assertNotRegex(html, r'\son[a-z]+="')                  # no onclick="..." handlers

    def test_every_outside_host_the_scripts_use_is_in_the_policy(self):
        hosts = set()
        for path in list((ROOT / 'js').rglob('*.js')) + [ROOT / 'index.html']:
            for url in re.findall(r'https://([a-z0-9.-]+)', path.read_text(encoding='utf-8')):
                hosts.add(url)
        # hosts only used as links people click (not loaded by the page) need no entry
        links_only = {'www.pib.gov.in', 'kvk.icar.gov.in', 'www.w3.org', 'github.com', 'vinay-alla.github.io'}
        for host in sorted(hosts - links_only):
            self.assertTrue(host in PAYING_PAGE_CSP or host.split('.', 1)[1] in PAYING_PAGE_CSP, f'{host} is used by the app but not allowed by the policy')

    def test_only_a_server_that_takes_payments_allows_what_razorpay_needs(self):
        self.assertIn("style-src 'self' 'unsafe-inline'", PAYING_PAGE_CSP)
        self.assertNotIn("'unsafe-inline'", next(p for p in PAYING_PAGE_CSP.split('; ') if p.startswith('script-src')))
        self.assertIn('https://checkout.razorpay.com', PAYING_PAGE_CSP)
        self.assertEqual({'unsafe-eval' in p for p in (PAGE_CSP, PAYING_PAGE_CSP)}, {False})

    def test_the_built_stylesheet_has_every_class_the_page_uses(self):
        css = (ROOT / 'css' / 'tailwind.css').read_text(encoding='utf-8')
        for cls in ('bg-primary', 'text-muted-foreground', 'rounded-xl', 'md\\:hidden', 'sticky', 'backdrop-blur', 'bg-card\\/95'):
            self.assertIn(cls, css, cls)


def cfg(**kw):
    return Config(**{'demo_mode': False, 'data_keys': ('d' * 32,), **kw})


class Settings(unittest.TestCase):
    def errors(self, **kw):
        return settings_check.check(cfg(**kw))[0]

    def warnings(self, **kw):
        return settings_check.check(cfg(**kw))[1]

    def test_a_plain_real_setup_has_no_errors(self):
        self.assertEqual(self.errors(), [])

    def test_a_star_origin_is_refused(self):
        self.assertTrue(any('KM_CORS_ORIGIN' in e for e in self.errors(cors_origin='*')))
        self.assertEqual(self.errors(cors_origin='https://you.github.io'), [])

    def test_a_short_admin_key_or_secret_is_refused_in_real_mode_only(self):
        self.assertTrue(any('KM_ADMIN_KEY' in e for e in self.errors(admin_key='short')))
        self.assertTrue(any('KM_SECRET' in e for e in self.errors(secret='short')))
        self.assertEqual(settings_check.check(cfg(demo_mode=True, admin_key='short'))[0], [])
        self.assertEqual(self.errors(admin_key='x' * 24, secret='y' * 32), [])

    def test_a_real_server_needs_a_key_for_what_it_encrypts(self):
        with mock.patch.dict(os.environ, {'KM_DATA_KEYS': ''}):
            self.assertTrue(any('KM_DATA_KEYS' in e for e in self.errors(data_keys=())))
            self.assertEqual(settings_check.check(cfg(demo_mode=True, data_keys=()))[0], [])
        self.assertTrue(any('KM_DATA_KEYS' in e for e in self.errors(data_keys=('d' * 32, 'short'))))      # an old key counts too
        self.assertEqual(self.errors(data_keys=('d' * 32, 'e' * 32)), [])

    def test_half_set_up_services_are_refused(self):
        self.assertTrue(any('storage' in e for e in self.errors(s3_bucket='b')))
        self.assertTrue(any('Razorpay' in e for e in self.errors(razorpay_key_id='rzp_test_x')))
        self.assertTrue(any('Web Push' in e for e in self.errors(vapid_public='k')))
        self.assertTrue(any('MSG91' in e for e in self.errors(sms_provider='msg91')))
        self.assertTrue(any('KM_ADVANCE_PERCENT' in e for e in self.errors(advance_percent=150)))

    def test_service_addresses_must_be_http(self):
        self.assertTrue(any('KM_AI_BASE_URL' in e for e in self.errors(ai_base_url='file:///etc/passwd')))
        self.assertTrue(any('plain http' in w for w in self.warnings(sms_base_url='http://sms.example.org')))
        self.assertEqual(self.errors(razorpay_base_url='http://127.0.0.1:8814'), [])

    def test_live_payments_need_the_webhook_secret(self):
        live = dict(razorpay_key_id='rzp_live_x', razorpay_key_secret='s', razorpay_live=True)
        self.assertTrue(any('WEBHOOK' in e for e in self.errors(**live)))
        self.assertEqual(self.errors(**live, razorpay_webhook_secret='w'), [])

    def test_warnings_say_what_to_change(self):
        text = ' '.join(self.warnings())
        self.assertIn('KM_TRUST_PROXY', text)
        self.assertIn('DATA_GOV_IN_API_KEY', text)
        self.assertIn('KM_SMS_PROVIDER', text)
        self.assertIn('KM_REQUIRE_CONSENT', text)
        self.assertNotIn('KM_REQUIRE_CONSENT', ' '.join(self.warnings(require_consent=True)))
        self.assertTrue(any('KM_METRICS_TOKEN' in e for e in self.errors(metrics_token='short')))
        self.assertTrue(any('Demo mode is on' in w for w in settings_check.check(cfg(demo_mode=True, razorpay_key_id='rzp_test_x', razorpay_key_secret='s'))[1]))

    def test_enforce_stops_with_every_error_listed(self):
        with self.assertRaises(SystemExit) as stop:
            settings_check.enforce(cfg(cors_origin='*', admin_key='short', quiet=True))
        self.assertIn('KM_CORS_ORIGIN', str(stop.exception))
        self.assertIn('KM_ADMIN_KEY', str(stop.exception))


class NoSharedErrors(unittest.TestCase):
    def test_an_error_object_is_made_when_it_is_raised(self):
        """One kept at module level collects a traceback, with everything the request held, each time it is raised."""
        import ast
        from pathlib import Path
        shared = []
        for path in sorted((Path(__file__).resolve().parents[1]).glob('*.py')):
            for node in ast.parse(path.read_text(encoding='utf-8')).body:
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and getattr(node.value.func, 'id', '').endswith(('Error', 'bad', 'conflict', 'forbidden')):
                    shared.append(f'{path.name}:{node.lineno}')
        self.assertEqual(shared, [])


if __name__ == '__main__':
    unittest.main()
