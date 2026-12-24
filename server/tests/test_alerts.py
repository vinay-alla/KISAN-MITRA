"""Price alerts: matching, when they fire (once), forecasts, and Web Push against a stand-in push service."""
import base64
import hashlib
import hmac
import json
import tempfile
import threading
import time
import unittest
import urllib.parse
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from server import alerts, forecasts, places, webpush
from server.config import Config
from server.tests.helpers import ApiTestCase
from server.tests.test_realtime import Stream

ADMIN = {'X-Admin-Key': 'test-admin'}
HAS_CRYPTO = webpush.available()


def day(offset=0):
    return (alerts.today_ist() + timedelta(days=offset)).isoformat()


class AlertCase(ApiTestCase):
    def setUp(self):
        self.httpd.app.db.write('DELETE FROM mandi_prices')
        self.httpd.app.db.write('DELETE FROM price_alerts')       # every test starts with nothing being watched
        self.token, self.user, _ = self.register('farmer')

    def make(self, token=None, status=201, **body):
        body = {'crop': 'Onion', 'mandi': 'Lasalgaon Mandi', 'targetPrice': 2000, 'watchRise': False, **body}
        return self.ok('POST', '/api/alerts', body, token or self.token, status=status)

    def feed(self, price, mandi='Lasalgaon', crop='Onion', date=None):
        s, d, _ = self.call('POST', '/api/admin/mandi-prices', {'records': [{'crop': crop, 'mandi': mandi, 'price': price, 'date': date or day()}]}, headers=ADMIN)
        self.assertEqual(s, 200, d)
        return d

    def view(self, token=None):
        return self.ok('GET', '/api/alerts', token=token or self.token)

    def notes(self, token=None):
        return [n for n in self.ok('GET', '/api/notifications', token=token or self.token)['notifications'] if n['kind'] == 'alert']


class Matching(AlertCase):
    def test_input_is_validated(self):
        for body, code in (({'crop': 'Gold'}, 'invalid_crop'), ({'targetPrice': None}, 'nothing_to_watch'), ({'mandi': 'Atlantis'}, 'unknown_mandi'),
                           ({'targetPrice': -5}, 'invalid_input'), ({'watchRise': 'yes'}, 'invalid_input'), ({'mandi': ''}, 'invalid_input'),
                           ({'mandi': None, 'radiusKm': 5, 'lat': 10.0, 'lon': 70.0}, 'no_mandi_in_range'), ({'mandi': None, 'radiusKm': 0, 'lat': 20, 'lon': 74}, 'invalid_input')):
            d = self.err('POST', '/api/alerts', {'crop': 'Onion', 'mandi': 'Nashik', 'targetPrice': 2000, 'watchRise': False, **body}, self.token, 400)
            self.assertEqual(d['error']['code'], code, body)
        self.assertEqual(self.view()['alerts'], [])

    def test_fires_once_when_reached_and_again_only_after_a_drop(self):
        self.make()
        self.assertEqual(self.feed(1999)['triggered'], 0)
        self.assertEqual(self.feed(2000)['triggered'], 1)
        self.assertEqual(self.feed(2100)['triggered'], 0, 'still above: do not repeat')
        self.assertEqual(self.feed(1500)['triggered'], 0)
        self.assertEqual(self.feed(2200, date=day(1))['triggered'], 1)
        history = self.view()['history']
        self.assertEqual([(h['kind'], h['price']) for h in history], [('price_reached', 2200), ('price_reached', 2000)])
        note = self.notes()[0]
        self.assertIn('Onion', note['title'])
        self.assertIn('₹2,200', note['body'])
        self.assertEqual(note['link'], '#/alerts')

    def test_old_prices_and_other_crops_or_markets_never_fire(self):
        self.make()
        for price, mandi, crop, date in ((5000, 'Lasalgaon', 'Onion', day(-5)), (5000, 'Pune Market Yard', 'Onion', day()), (5000, 'Lasalgaon', 'Wheat', day())):
            self.assertEqual(self.feed(price, mandi, crop, date)['triggered'], 0)

    def test_spellings_of_one_market_are_the_same_market(self):
        self.make(mandi='Nashik APMC')
        self.assertEqual(self.feed(2500, mandi='Nasik')['triggered'], 1)
        self.assertEqual(places.key('Lasalgaon(Niphad)'), places.key('Niphad Mandi'))

    def test_distance_alert_uses_any_market_in_range(self):
        near = self.make(mandi=None, radiusKm=60, lat=19.9975, lon=73.7898, near='Nashik')['alert']
        self.assertEqual((near['mandi'], near['radiusKm'], near['near']), (None, 60, 'Nashik'))
        self.assertEqual(self.feed(2500, mandi='Pune')['triggered'], 0, 'Pune is far outside 60 km')
        self.assertEqual(self.feed(2500, mandi='Lasalgaon')['triggered'], 1)
        self.assertEqual(self.view()['alerts'][0]['latest'], {'mandi': 'Lasalgaon', 'price': 2500, 'date': day()})

    def test_message_is_in_the_farmers_language(self):
        self.ok('PATCH', '/api/me', {'language': 'मराठी'}, self.token)
        self.make()
        self.feed(2400)
        self.assertIn('कांदा', self.notes()[0]['title'])

    def test_a_new_alert_fires_at_once_if_the_price_is_already_there(self):
        self.feed(3000)
        self.assertEqual(self.make()['triggered'], 1)

    def test_pause_resume_change_delete_and_history_survives(self):
        aid = self.make()['alert']['id']
        self.ok('PATCH', f'/api/alerts/{aid}', {'status': 'paused'}, self.token)
        self.assertEqual(self.feed(2500)['triggered'], 0)
        resumed = self.ok('PATCH', f'/api/alerts/{aid}', {'status': 'active'}, self.token)['alert']
        self.assertEqual(resumed['status'], 'active')
        self.assertEqual(len(self.view()['history']), 1, 'resuming checks straight away')
        self.err('PATCH', f'/api/alerts/{aid}', {'status': 'gone'}, self.token, 400)
        self.ok('PATCH', f'/api/alerts/{aid}', {'targetPrice': 9000}, self.token)
        self.ok('DELETE', f'/api/alerts/{aid}', token=self.token)
        view = self.view()
        self.assertEqual((view['alerts'], len(view['history'])), ([], 1))

    def test_alerts_are_private_and_for_farmers(self):
        aid = self.make()['alert']['id']
        other, _, _ = self.register('farmer')
        self.assertEqual(self.view(other)['alerts'], [])
        self.err('PATCH', f'/api/alerts/{aid}', {'status': 'paused'}, other, 404)
        self.err('DELETE', f'/api/alerts/{aid}', None, other, 404)
        self.err('DELETE', '/api/alerts/99999999999999999999', None, other, 404)
        buyer, _, _ = self.register('buyer')
        self.err('GET', '/api/alerts', None, buyer, 403)

    def test_at_most_twenty_alerts(self):
        for _ in range(20):
            self.make()
        d = self.make(status=409)
        self.assertEqual(d['error']['code'], 'too_many_alerts')

    def test_the_price_feed_needs_admin_rights_and_skips_bad_rows(self):
        s, _, _ = self.call('POST', '/api/admin/mandi-prices', {'records': [{'crop': 'Onion', 'mandi': 'Pune', 'price': 1}]})
        self.assertIn(s, (401, 403))
        s, d, _ = self.call('POST', '/api/admin/mandi-prices', {'records': [
            {'crop': 'Onion', 'mandi': 'Pune', 'price': 1500}, {'crop': 'Gold', 'mandi': 'Pune', 'price': 1}, {'crop': 'Onion', 'mandi': '', 'price': 1},
            {'crop': 'Onion', 'mandi': 'Pune', 'price': 'NR'}, {'crop': 'Onion', 'mandi': 'Pune', 'price': 5, 'date': day(30)}]}, headers=ADMIN)
        self.assertEqual((s, d['stored'], d['skipped']), (200, 1, 4))

    def test_the_farmer_is_told_live(self):
        self.make()
        ticket = self.ok('POST', '/api/stream/ticket', {}, self.token)['ticket']
        stream = Stream(self.base, ticket)
        try:
            stream.wait_for('hello')
            self.feed(2600)
            self.assertIn('reached your price', stream.wait_for('notification')['title'])
        finally:
            stream.close()


FORECAST_DIR = tempfile.TemporaryDirectory()
FORECAST = Path(FORECAST_DIR.name) / 'forecasts.json'


def write_forecast(peak, last=1000, through=None, peak_day=3):
    points = [{'date': day(i), 'price': peak if i == peak_day else last, 'low': 1, 'high': 99999} for i in range(1, 15)]
    FORECAST.write_text(json.dumps({'schema': 1, 'dataThrough': through or day(), 'series': [
        {'crop': 'Onion', 'mandi': 'Lasalgaon Mandi', 'method': 'model', 'lastDate': through or day(), 'lastPrice': last, 'points': points}]}), encoding='utf-8')
    app = _forecast_app[0]
    app.db.write('DELETE FROM forecast_runs')
    forecasts.import_file(app.db, FORECAST)            # what the server does when it starts or the load job runs


_forecast_app = []


class Forecasts(AlertCase):
    cfg_overrides = {'forecast_path': FORECAST}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _forecast_app[:] = [cls.httpd.app]

    def watch(self, **body):
        return self.make(**{'targetPrice': None, 'watchRise': True, **body})

    def test_a_rise_above_eight_percent_within_seven_days(self):
        write_forecast(1100)
        self.assertEqual(self.watch()['triggered'], 1)
        h = self.view()['history'][0]
        self.assertEqual((h['kind'], h['risePct'], h['price']), ('forecast_rise', 10.0, 1100))
        self.assertEqual(alerts.evaluate(self.httpd.app), 0, 'one alert per forecast, not one per check')
        self.assertTrue(self.view()['forecast']['current'])

    def test_eight_percent_or_less_or_after_seven_days_is_not_enough(self):
        write_forecast(1080)
        self.assertEqual(self.watch()['triggered'], 0)
        write_forecast(2000, peak_day=9)
        self.assertEqual(self.watch()['triggered'], 0)

    def test_an_out_of_date_forecast_never_fires(self):
        write_forecast(2000, through=day(-30))
        self.assertEqual(self.watch()['triggered'], 0)
        self.assertFalse(self.view()['forecast']['current'])

    def test_a_forecast_that_reaches_the_target_is_labelled_as_a_forecast(self):
        write_forecast(1050)
        self.assertEqual(self.watch(targetPrice=1040, watchRise=False)['triggered'], 1)
        self.assertEqual(self.view()['history'][0]['kind'], 'forecast_target')
        self.assertIn('not a price yet', self.notes()[0]['body'])


class Push:
    """A stand-in push service that keeps what it receives."""

    def __init__(self):
        self.received, self.status = [], 201
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
                outer.received.append({'path': self.path, 'headers': {k.lower(): v for k, v in self.headers.items()}, 'body': body})
                self.send_response(outer.status)
                self.send_header('Content-Length', '0')
                self.end_headers()

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.httpd.daemon_threads = True
        self.url = f'http://127.0.0.1:{self.httpd.server_address[1]}'
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def wait(self, count=1, limit=5):
        end = time.time() + limit
        while len(self.received) < count and time.time() < end:
            time.sleep(0.02)
        return len(self.received) >= count


class Browser:
    """What a browser holds for one push subscription, and how it opens a message (RFC 8291)."""

    def __init__(self, endpoint):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        self.endpoint = endpoint
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.public = self.key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.auth = b'0123456789abcdef'

    def subscription(self):
        return {'endpoint': self.endpoint, 'keys': {'p256dh': webpush.b64(self.public), 'auth': webpush.b64(self.auth)}}

    def open(self, body):
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        mac = lambda k, d: hmac.new(k, d, hashlib.sha256).digest()
        salt, size, length = body[:16], int.from_bytes(body[16:20], 'big'), body[20]
        sender, sealed = body[21:21 + length], body[21 + length:]
        shared = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender))
        ikm = mac(mac(self.auth, shared), b'WebPush: info\x00' + self.public + sender + b'\x01')
        prk = mac(salt, ikm)
        plain = AESGCM(mac(prk, b'Content-Encoding: aes128gcm\x00\x01')[:16]).decrypt(mac(prk, b'Content-Encoding: nonce\x00\x01')[:12], sealed, None)
        assert size == 4096 and plain.endswith(b'\x02')
        return json.loads(plain[:-1])


push_service = Push()
PUBLIC, PRIVATE = webpush.generate_keys() if HAS_CRYPTO else ('', '')


@unittest.skipUnless(HAS_CRYPTO, 'needs the cryptography package')
class WebPush(AlertCase):
    cfg_overrides = {'vapid_public': PUBLIC, 'vapid_private': PRIVATE, 'vapid_subject': 'mailto:test@example.org', 'push_allowed_hosts': ['127.0.0.1']}

    def setUp(self):
        super().setUp()
        push_service.received.clear()
        push_service.status = 201
        self.httpd.app.db.write('DELETE FROM push_subscriptions')

    def subscribe(self, browser, token=None):
        return self.ok('POST', '/api/push/subscription', browser.subscription(), token or self.token, status=201)

    def count(self):
        return self.httpd.app.db.one('SELECT COUNT(*) AS n FROM push_subscriptions')['n']

    def test_the_public_key_is_offered_and_the_private_one_never(self):
        d = self.ok('GET', '/api/push/key', token=self.token)
        self.assertEqual(d, {'enabled': True, 'publicKey': PUBLIC})

    def test_the_browser_receives_an_encrypted_signed_message(self):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec, utils
        browser = Browser(push_service.url + '/sub/abc')
        self.subscribe(browser)
        self.make()
        self.feed(2300)
        self.assertTrue(push_service.wait())
        got = push_service.received[0]
        self.assertEqual((got['path'], got['headers']['content-encoding']), ('/sub/abc', 'aes128gcm'))
        self.assertNotIn(b'Onion', got['body'], 'the push service cannot read the message')
        message = browser.open(got['body'])
        self.assertIn('Onion', message['title'])
        self.assertEqual(message['url'], './#/alerts')
        # VAPID: a JWT for this push service, signed with our private key
        scheme, rest = got['headers']['authorization'].split(' ', 1)
        parts = dict(p.strip().split('=', 1) for p in rest.split(','))
        self.assertEqual((scheme, parts['k']), ('vapid', PUBLIC))
        head, claims, signature = parts['t'].split('.')
        payload = json.loads(webpush.unb64(claims))
        self.assertEqual((payload['aud'], payload['sub']), (push_service.url, 'mailto:test@example.org'))
        self.assertTrue(time.time() < payload['exp'] <= time.time() + 86400)
        raw = webpush.unb64(signature)
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), webpush.unb64(PUBLIC))
        key.verify(utils.encode_dss_signature(int.from_bytes(raw[:32], 'big'), int.from_bytes(raw[32:], 'big')), f'{head}.{claims}'.encode(), ec.ECDSA(hashes.SHA256()))

    def test_a_dead_subscription_is_removed(self):
        self.subscribe(Browser(push_service.url + '/sub/gone'))
        push_service.status = 410
        self.make()
        self.feed(2300)
        self.assertTrue(push_service.wait())
        end = time.time() + 5
        while self.count() and time.time() < end:
            time.sleep(0.02)
        self.assertEqual(self.count(), 0)

    def test_one_browser_belongs_to_whoever_signed_in_last(self):
        browser = Browser(push_service.url + '/sub/shared')
        self.subscribe(browser)
        other, _, _ = self.register('farmer')
        self.subscribe(browser, other)
        self.make()
        self.feed(2300)
        time.sleep(0.3)
        self.assertEqual(push_service.received, [])
        self.ok('DELETE', '/api/push/subscription', {'endpoint': browser.endpoint}, self.token)
        self.assertEqual(self.count(), 1, "nobody can remove another person's subscription")
        self.ok('DELETE', '/api/push/subscription', {'endpoint': browser.endpoint}, other)
        self.assertEqual(self.count(), 0)

    def test_only_real_push_services_and_valid_keys_are_accepted(self):
        good = Browser(push_service.url + '/sub/x').subscription()
        for endpoint in ('https://evil.example/hook', 'http://169.254.169.254/latest', 'file:///etc/passwd', 'https://user@127.0.0.1/x', 5):
            d = self.err('POST', '/api/push/subscription', {**good, 'endpoint': endpoint}, self.token, 400)
            self.assertEqual(d['error']['code'], 'invalid_endpoint', endpoint)
        for keys in ({}, {'p256dh': 'abc', 'auth': good['keys']['auth']}, {'p256dh': good['keys']['p256dh'], 'auth': 'AAAA'},
                     {'p256dh': webpush.b64(b'\x04' + bytes(64)), 'auth': good['keys']['auth']}):
            d = self.err('POST', '/api/push/subscription', {**good, 'keys': keys}, self.token, 400)
            self.assertEqual(d['error']['code'], 'invalid_keys', keys)

    def test_the_shared_demo_account_cannot_subscribe(self):
        d = self.err('POST', '/api/push/subscription', Browser(push_service.url + '/s').subscription(), self.demo('farmer'), 403)
        self.assertEqual(d['error']['code'], 'demo_locked')


class PushOff(AlertCase):
    def test_without_keys_push_is_off_and_alerts_still_work(self):
        self.assertEqual(self.ok('GET', '/api/push/key', token=self.token), {'enabled': False, 'publicKey': None})
        self.err('POST', '/api/push/subscription', {'endpoint': 'https://fcm.googleapis.com/x', 'keys': {}}, self.token, 503)
        self.make()
        self.assertEqual(self.feed(2300)['triggered'], 1)


class EndpointRules(unittest.TestCase):
    def test_the_default_list_only_reaches_known_push_services_over_https(self):
        cfg = Config()
        for ok in ('https://fcm.googleapis.com/fcm/send/abc', 'https://updates.push.services.mozilla.com/wpush/v2/x', 'https://web.push.apple.com/QA', 'https://wns2-pn1p.notify.windows.com/w/?t=x'):
            self.assertTrue(webpush.valid_endpoint(cfg, ok), ok)
        for bad in ('http://fcm.googleapis.com/x', 'https://fcm.googleapis.com.evil.example/x', 'https://evilfcm.googleapis.co/x', 'https://127.0.0.1/x',
                    'https://localhost/x', 'https://fcm.googleapis.com:8443/x', 'https://fcm.googleapis.com@evil.example/x', 'https://fcm.googleapis.com:abc/x', None):
            self.assertFalse(webpush.valid_endpoint(cfg, bad), bad)


class LiveFeed(AlertCase):
    """The background check reads data.gov.in when there is a key."""

    @classmethod
    def setUpClass(cls):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                rows = [{'market': 'Lasalgaon', 'modal_price': '2750', 'arrival_date': alerts.today_ist().strftime('%d/%m/%Y')}] if q['filters[commodity]'][0] == 'Onion' else []
                data = json.dumps({'records': rows}).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        cls.feed_server = ThreadingHTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=cls.feed_server.serve_forever, daemon=True).start()
        cls.cfg_overrides = {'mandi_api_key': 'k', 'mandi_base_url': f'http://127.0.0.1:{cls.feed_server.server_address[1]}'}
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.feed_server.shutdown()
        cls.feed_server.server_close()

    def test_check_once_stores_todays_prices_and_fires(self):
        self.make()
        self.assertEqual(alerts.check_once(self.httpd.app), 1)
        self.assertEqual(self.view()['alerts'][0]['latest']['price'], 2750)
        self.httpd.app.db.release()


if __name__ == '__main__':
    unittest.main()
