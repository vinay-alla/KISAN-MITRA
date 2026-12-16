"""The live 7-day trend and the live mandi list, against a stand-in for data.gov.in. No network or key is used."""
import json
import threading
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from server import routes_mandi
from server.tests.helpers import ApiTestCase

KEY = 'test-data-gov-key'


def today():
    return datetime.now(timezone.utc).date()


def fmt(day):
    return day.strftime('%d/%m/%Y')


class Upstream:
    """Answers like data.gov.in: one price list per arrival date, or an error."""

    def __init__(self):
        self.calls, self.by_date, self.fail_days, self.ignore_date_filter = [], {}, set(), False
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                outer.calls.append({k: v[0] for k, v in query.items()})
                day = query.get('filters[Arrival_Date]', [''])[0]
                if day in outer.fail_days:
                    self.send_response(500)
                    self.end_headers()
                    return
                if outer.ignore_date_filter:
                    records = [r for rows in outer.by_date.values() for r in rows]
                else:
                    records = outer.by_date.get(day, [])
                body = json.dumps({'records': records, 'total': len(records)}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.httpd.daemon_threads = True
        self.url = f'http://127.0.0.1:{self.httpd.server_address[1]}'
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def record(self, day, price, **extra):
        return {'State': 'Maharashtra', 'Commodity': 'Onion', 'Market': 'Lasalgaon', 'Arrival_Date': fmt(day), 'Modal_Price': str(price), **extra}

    def reset(self):
        self.calls.clear()
        self.by_date.clear()
        self.fail_days.clear()
        self.ignore_date_filter = False


up = Upstream()


class Trend(ApiTestCase):
    cfg_overrides = {'mandi_api_key': KEY, 'mandi_base_url': up.url}

    def setUp(self):
        up.reset()
        self.httpd.app.cache.clear()

    def trend(self, crop='Onion', status=200, extra=''):
        s, d, _ = self.call('GET', f'/api/mandi/trend?commodity={crop}{extra}')
        self.assertEqual(s, status, d)
        return d

    def test_median_per_day_and_missing_days_are_left_out(self):
        t = today()
        up.by_date[fmt(t)] = [up.record(t, 1500), up.record(t, 1700), up.record(t, 1600, Market='Pune')]
        up.by_date[fmt(t - timedelta(days=2))] = [up.record(t - timedelta(days=2), 1400)]
        d = self.trend()
        self.assertEqual([(x['date'], x['price'], x['markets']) for x in d['days']],
                         [((t - timedelta(days=2)).isoformat(), 1400, 1), (t.isoformat(), 1600, 3)])
        self.assertEqual((d['commodity'], d['state']), ('Onion', 'Maharashtra'))
        self.assertIn('median', d['method'])

    def test_it_asks_for_seven_separate_days_with_the_key_the_state_and_the_commodity_name_the_service_uses(self):
        self.trend('Soybean')
        self.assertEqual(len(up.calls), 7)
        self.assertEqual({c['filters[Arrival_Date]'] for c in up.calls}, {fmt(today() - timedelta(days=i)) for i in range(7)})
        self.assertTrue(all(c['api-key'] == KEY and c['filters[Commodity]'] == 'Soyabean' and c['filters[State]'] == 'Maharashtra' for c in up.calls))

    def test_records_for_other_days_are_ignored_if_the_service_ignores_the_date_filter(self):
        t = today()
        up.ignore_date_filter = True
        up.by_date['x'] = [up.record(t, 1500), up.record(t - timedelta(days=60), 9999), {'Arrival_Date': 'garbage', 'Modal_Price': '1'}]
        d = self.trend()
        self.assertEqual([x['price'] for x in d['days']], [1500])

    def test_bad_prices_and_odd_field_names_are_handled(self):
        t = today()
        up.by_date[fmt(t)] = [{'state': 'Maharashtra', 'arrival_date': fmt(t), 'modal_price': '2000'}, up.record(t, 'NR'), up.record(t, 0),
                              up.record(t, '-5'), 'not a record', None]
        self.assertEqual([x['price'] for x in self.trend()['days']], [2000])

    def test_the_answer_is_cached_so_visitors_do_not_cost_upstream_calls(self):
        self.trend()
        self.trend()
        self.assertEqual(len(up.calls), 7)

    def test_one_failed_day_gives_a_partial_answer_that_is_not_cached(self):
        t = today()
        up.by_date[fmt(t)] = [up.record(t, 1500)]
        up.fail_days.add(fmt(t - timedelta(days=1)))
        self.assertEqual(len(self.trend()['days']), 1)
        self.trend()
        self.assertEqual(len(up.calls), 14)

    def test_if_the_service_is_down_the_app_gets_an_error_to_fall_back_on(self):
        up.fail_days.update(fmt(today() - timedelta(days=i)) for i in range(7))
        s, d, _ = self.call('GET', '/api/mandi/trend?commodity=Onion')
        self.assertEqual((s, d['error']['code']), (502, 'upstream_error'))
        self.assertNotIn(KEY, json.dumps(d))

    def test_bad_input_is_rejected_before_any_upstream_call(self):
        for q in ('commodity=Gold', 'commodity=', 'commodity=Onion&state=' + 'x' * 60, 'commodity=Onion&state=<script>', 'commodity=Onion&state=Pune%0d%0aX'):
            s, d, _ = self.call('GET', '/api/mandi/trend?' + q)
            self.assertEqual((s, d['error']['code']), (400, 'invalid_input'), q)
        self.assertEqual(up.calls, [])

    def test_cached_answers_expire_by_themselves(self):
        # The cache lives in Redis with a time limit, so it cannot grow without bound however many states are asked about.
        t = today()
        up.by_date[fmt(t)] = [up.record(t, 1500)]
        self.trend()
        redis, prefix = self.httpd.app.hub.redis, self.httpd.app.cache.prefix
        keys = redis.keys(prefix + 'trend:*')
        self.assertEqual(len(keys), 1)
        self.assertTrue(0 < redis.ttl(keys[0]) <= routes_mandi.CACHE_SECONDS)


class TrendWithoutAKey(ApiTestCase):
    def test_disabled_without_a_key(self):
        s, d, _ = self.call('GET', '/api/mandi/trend?commodity=Onion')
        self.assertEqual((s, d['error']['code']), (503, 'mandi_disabled'))
        s, d, _ = self.call('GET', '/api/health')
        self.assertFalse(d['features']['livePrices'])


class LiveList(ApiTestCase):
    """/api/mandi, the list behind the price cards, now goes through the same configurable base URL."""
    cfg_overrides = {'mandi_api_key': KEY, 'mandi_base_url': up.url}

    def test_the_price_cards_come_from_the_upstream_service(self):
        up.reset()
        t = today()
        up.by_date[fmt(t)] = [{'market': 'Lasalgaon', 'modal_price': '1650', 'arrival_date': fmt(t)}]
        up.ignore_date_filter = True
        s, d, _ = self.call('GET', '/api/mandi?commodity=Onion&state=Maharashtra')
        self.assertEqual((s, d['records'][0]['market']), (200, 'Lasalgaon'))
        self.assertEqual(up.calls[0]['api-key'], KEY)
        s, d, _ = self.call('GET', '/api/health')
        self.assertTrue(d['features']['livePrices'])


if __name__ == '__main__':
    unittest.main()
