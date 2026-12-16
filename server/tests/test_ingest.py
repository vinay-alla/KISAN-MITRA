"""Price ingestion, against a stand-in for data.gov.in that serves recorded-style responses.

NOT a test against the live API: there was no API key. These tests prove what the code does with the answers it is
given, including bad ones. They cannot prove the real service answers in this shape.
"""
import json
import threading
import time
import unittest
import urllib.parse
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from server import ingest
from server.alerts import today_ist
from server.tests.helpers import ApiTestCase


def fmt(day):
    return day if isinstance(day, str) else day.strftime('%d/%m/%Y')


class Feed:
    """A stand-in for the two data.gov.in resources. `rows` maps (resource, commodity, day or None) to records."""

    def __init__(self):
        outer = self
        self.rows, self.calls, self.fail_commodities, self.garbage = {}, [], set(), False

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                url = urllib.parse.urlparse(self.path)
                q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
                resource = url.path.rsplit('/', 1)[-1]
                commodity = q.get('filters[commodity]') or q.get('filters[Commodity]')
                day = q.get('filters[Arrival_Date]')
                outer.calls.append((resource, commodity, day, int(q.get('offset', 0)), int(q.get('limit', 0)), q.get('api-key')))
                if commodity in outer.fail_commodities:
                    self.send_response(500)
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                records = outer.rows.get((resource, commodity, day), [])
                page = records[int(q.get('offset', 0)): int(q.get('offset', 0)) + int(q.get('limit', 10))]
                data = b'<html>not json</html>' if outer.garbage else json.dumps({'total': len(records), 'count': len(page), 'records': page}).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reset(self):
        self.rows.clear()
        self.calls.clear()
        self.fail_commodities.clear()
        self.garbage = False

    def live(self, commodity, records):
        self.rows[(ingest.LIVE_RESOURCE, commodity, None)] = records

    def history(self, commodity, day, records):
        self.rows[(ingest.HISTORY_RESOURCE, commodity, fmt(day))] = records


feed = Feed()


def rec(market, price, day, **extra):
    return {'state': 'Maharashtra', 'market': market, 'modal_price': str(price), 'arrival_date': fmt(day), **extra}


class IngestCase(ApiTestCase):
    cfg_overrides = {'mandi_api_key': 'test-key', 'mandi_base_url': feed.url}

    def setUp(self):
        feed.reset()
        self.db = self.httpd.app.db
        self.db.write('DELETE FROM mandi_prices')
        self.db.write('DELETE FROM ingestion_runs')
        self.today = today_ist()

    def run_ingest(self, **kw):
        return ingest.ingest(self.db, self.httpd.app.cfg, today=self.today, **kw)

    def stored(self):
        return self.db.one('SELECT COUNT(*) AS n FROM mandi_prices')['n']


class Daily(IngestCase):
    def test_a_run_stores_what_it_fetched_and_records_the_counts(self):
        feed.live('Onion', [rec('Lasalgaon', 2750, self.today), rec('Pune', 2600, self.today)])
        feed.live('Tomato', [rec('Nashik', 1500, self.today)])
        run = self.run_ingest()
        self.assertEqual((run['status'], run['trigger'], run['rowsFetched'], run['rowsStored'], run['rowsSkipped']), ('ok', 'scheduled', 3, 3, 0))
        self.assertEqual((run['failedRequests'], run['newestPriceDate'], run['error']), (0, self.today.isoformat(), None))
        self.assertIsNotNone(run['finishedAt'])
        self.assertEqual(self.stored(), 3)
        self.assertEqual(self.db.one('SELECT COUNT(*) AS n FROM ingestion_runs')['n'], 1)

    def test_every_crop_is_asked_for_in_the_feeds_spelling_with_the_key(self):
        self.run_ingest()
        asked = {c[1] for c in feed.calls}
        self.assertEqual(asked, {'Tomato', 'Onion', 'Wheat', 'Cotton', 'Soyabean'})
        self.assertEqual({c[5] for c in feed.calls}, {'test-key'})
        self.assertEqual({c[0] for c in feed.calls}, {ingest.LIVE_RESOURCE})

    def test_bad_rows_are_counted_as_skipped_and_never_stored(self):
        feed.live('Onion', [rec('Lasalgaon', 2750, self.today), rec('Pune', 'n/a', self.today), rec('Nagpur', -5, self.today),
                            rec('Solapur', 2400, self.today + timedelta(days=30)), rec('', 2000, self.today), rec('Latur', 2300, '31/02/2026'),
                            'not a record'])
        run = self.run_ingest()
        self.assertEqual(run['rowsStored'], 1)
        self.assertEqual(run['rowsFetched'] - run['rowsStored'], run['rowsSkipped'])
        self.assertEqual(self.stored(), 1)

    def test_other_key_styles_are_read(self):
        feed.live('Wheat', [{'State': 'Maharashtra', 'Market': 'Pune', 'Modal_Price': '2400', 'Arrival_Date': fmt(self.today)}])
        self.assertEqual(self.run_ingest()['rowsStored'], 1)

    def test_running_twice_does_not_duplicate_prices(self):
        feed.live('Onion', [rec('Lasalgaon', 2750, self.today)])
        self.run_ingest()
        feed.live('Onion', [rec('Lasalgaon', 2800, self.today)])
        self.run_ingest()
        self.assertEqual(self.stored(), 1)
        self.assertEqual(float(self.db.one('SELECT price FROM mandi_prices')['price']), 2800.0, 'the newer figure for the same day replaces the old')
        self.assertEqual(self.db.one('SELECT COUNT(*) AS n FROM ingestion_runs')['n'], 2)

    def test_every_page_is_read(self):
        old = ingest.PAGE
        ingest.PAGE = 3
        self.addCleanup(setattr, ingest, 'PAGE', old)
        feed.live('Onion', [rec(f'Market{i}', 2000 + i, self.today) for i in range(8)])
        run = self.run_ingest()
        self.assertEqual(run['rowsStored'], 8)
        offsets = [c[3] for c in feed.calls if c[1] == 'Onion']
        self.assertEqual(offsets, [0, 3, 6], 'three pages: a short last page ends it')

    def test_a_feed_that_never_ends_is_cut_off(self):
        old = (ingest.PAGE, ingest.MAX_PAGES)
        ingest.PAGE, ingest.MAX_PAGES = 1, 4
        self.addCleanup(lambda: (setattr(ingest, 'PAGE', old[0]), setattr(ingest, 'MAX_PAGES', old[1])))
        feed.live('Onion', [rec(f'M{i}', 2000 + i, self.today) for i in range(50)])
        self.run_ingest()
        self.assertEqual(len([c for c in feed.calls if c[1] == 'Onion']), 4)

    def test_without_a_key_nothing_happens_and_nothing_is_recorded(self):
        from server.config import Config
        cfg = Config(**self._schema.config(), mandi_api_key='', quiet=True)
        self.assertIsNone(ingest.ingest(self.db, cfg, today=self.today))
        self.assertEqual(feed.calls, [])
        self.assertEqual(self.db.one('SELECT COUNT(*) AS n FROM ingestion_runs')['n'], 0)


class Failures(IngestCase):
    def test_one_crop_failing_gives_a_partial_run_and_no_invented_rows_for_it(self):
        feed.live('Onion', [rec('Lasalgaon', 2750, self.today)])
        feed.live('Tomato', [rec('Nashik', 1500, self.today)])
        feed.fail_commodities.add('Tomato')
        run = self.run_ingest()
        self.assertEqual(run['status'], 'partial')
        self.assertEqual(run['failedRequests'], ingest.REQUEST_TRIES, 'the failing crop is tried twice')
        self.assertIn('HTTPError', run['error'])
        self.assertEqual(self.db.one("SELECT COUNT(*) AS n FROM mandi_prices WHERE crop = 'Tomato'")['n'], 0)
        self.assertEqual(self.db.one("SELECT COUNT(*) AS n FROM mandi_prices WHERE crop = 'Onion'")['n'], 1)

    def test_every_request_failing_is_a_failed_run_with_the_reason(self):
        feed.fail_commodities.update({'Tomato', 'Onion', 'Wheat', 'Cotton', 'Soyabean'})
        run = self.run_ingest()
        self.assertEqual((run['status'], run['rowsStored']), ('failed', 0))
        self.assertTrue(run['error'])
        self.assertNotIn('test-key', json.dumps(run), 'the API key must never reach the record')

    def test_an_answer_that_is_not_json_is_a_failure_not_a_crash(self):
        feed.garbage = True
        run = self.run_ingest()
        self.assertEqual(run['status'], 'failed')
        self.assertEqual(self.stored(), 0)

    def test_a_crash_in_the_middle_is_recorded_and_raised(self):
        def boom(cfg, crop, state, day, counters):
            raise RuntimeError('disk on fire')
        with self.assertRaises(RuntimeError):
            self.run_ingest(fetch=boom)
        row = self.db.one('SELECT * FROM ingestion_runs')
        self.assertEqual(row['status'], 'failed')
        self.assertIn('disk on fire', row['error'])
        self.assertIsNotNone(row['finished_at'])

    def test_a_run_that_never_finished_is_marked_failed_by_the_next_one(self):
        self.db.write("INSERT INTO ingestion_runs(source, trigger, started_at, status, first_day, last_day) VALUES ('data.gov.in', 'scheduled', ?, 'running', ?, ?)",
                      (int(time.time() * 1000) - 2 * 3600 * 1000, self.today.isoformat(), self.today.isoformat()))
        self.run_ingest()
        old = self.db.one('SELECT status, error FROM ingestion_runs ORDER BY id LIMIT 1')
        self.assertEqual(old['status'], 'failed')
        self.assertIn('did not finish', old['error'])


class Backfill(IngestCase):
    def test_a_backfill_asks_the_history_resource_for_each_day_and_crop(self):
        for back in (0, 2):
            day = self.today - timedelta(days=back)
            feed.history('Onion', day, [rec('Lasalgaon', 2700 + back, day)])
        run = self.run_ingest(days=3, trigger='backfill')
        self.assertEqual((run['trigger'], run['status'], run['rowsStored']), ('backfill', 'ok', 2))
        self.assertEqual((run['firstDay'], run['lastDay']), ((self.today - timedelta(days=2)).isoformat(), self.today.isoformat()))
        self.assertEqual({c[0] for c in feed.calls}, {ingest.HISTORY_RESOURCE})
        self.assertEqual(len(feed.calls), 3 * 5, 'one request per crop per day')
        self.assertEqual({c[2] for c in feed.calls}, {fmt(self.today - timedelta(days=i)) for i in range(3)})
        self.assertEqual(self.stored(), 2, 'a day with no reports adds nothing')


class WhatTheAppMayShow(IngestCase):
    def put(self, crop, market, price, age):
        day = self.today - timedelta(days=age)
        self.db.write("INSERT INTO mandi_prices(crop, mandi_key, mandi, state, price_date, price, source, fetched_at) VALUES (?,?,?,'Maharashtra',?,?,'data.gov.in',?)",
                      (crop, market.lower(), market, day.isoformat(), price, int(time.time() * 1000)))

    def test_recent_prices_exclude_anything_older_than_the_limit(self):
        self.put('Onion', 'Lasalgaon', 2750, 0)
        self.put('Onion', 'Pune', 2600, 3)
        self.put('Onion', 'Nagpur', 2500, 4)
        names = [m['name'] for m in ingest.recent_prices(self.db, self.httpd.app.cfg, 'Onion', self.today)]
        self.assertEqual(names, ['Lasalgaon', 'Pune'])

    def test_the_newest_price_of_a_market_wins(self):
        self.put('Onion', 'Lasalgaon', 2500, 2)
        self.put('Onion', 'Lasalgaon', 2750, 0)
        prices = ingest.recent_prices(self.db, self.httpd.app.cfg, 'Onion', self.today)
        self.assertEqual([(m['name'], m['price']) for m in prices], [('Lasalgaon', 2750.0)])

    def test_status_says_when_there_is_no_fresh_price(self):
        self.assertEqual(ingest.price_status(self.db, self.httpd.app.cfg, self.today), {'newest': None, 'ageDays': None, 'fresh': False})
        self.put('Onion', 'Lasalgaon', 2750, 10)
        status = ingest.price_status(self.db, self.httpd.app.cfg, self.today)
        self.assertEqual((status['ageDays'], status['fresh']), (10, False))
        self.put('Onion', 'Lasalgaon', 2750, 1)
        self.assertTrue(ingest.price_status(self.db, self.httpd.app.cfg, self.today)['fresh'])

    def test_history_is_a_median_per_day_with_gaps_left_out(self):
        for market, price in (('A', 100), ('B', 200), ('C', 900)):
            self.put('Wheat', market, price, 1)
        self.put('Wheat', 'A', 400, 5)
        history = ingest.price_history(self.db, 'Wheat', 14, self.today)
        self.assertEqual([(h['price'], h['markets']) for h in history], [(400, 1), (200, 3)])

    def test_the_prices_endpoint(self):
        self.put('Onion', 'Lasalgaon', 2750, 0)
        self.put('Onion', 'Pune', 2600, 1)
        d = self.ok('GET', '/api/prices?crop=Onion')
        self.assertTrue(d['available'])
        self.assertEqual([m['name'] for m in d['mandis']], ['Lasalgaon', 'Pune'])
        self.assertEqual(d['asOf'], self.today.isoformat())
        self.assertEqual(len(d['days']), 2)
        self.assertEqual(d['unit'], 'rupees per quintal')

    def test_with_no_recent_price_the_endpoint_says_so_and_shows_nothing(self):
        self.put('Onion', 'Lasalgaon', 2750, 20)
        d = self.ok('GET', '/api/prices?crop=Onion')
        self.assertEqual((d['available'], d['reason'], d['mandis']), (False, 'no_recent_data', []))
        self.assertEqual(d['newestPriceDate'], (self.today - timedelta(days=20)).isoformat(), 'the date is given so the app can say how old')
        self.assertFalse(self.ok('GET', '/api/prices?crop=Tomato')['available'])

    def test_the_prices_endpoint_refuses_other_crops(self):
        self.err('GET', '/api/prices?crop=Gold', status=400)
        self.err('GET', '/api/prices', status=400)

    def test_the_admin_list_shows_runs_and_needs_an_admin(self):
        feed.live('Onion', [rec('Lasalgaon', 2750, self.today)])
        self.run_ingest()
        self.err('GET', '/api/admin/ingestion', status=401)
        token, _, _ = self.register('farmer')
        self.err('GET', '/api/admin/ingestion', token=token, status=403)
        s, d, _ = self.call('GET', '/api/admin/ingestion', headers={'X-Admin-Key': 'test-admin'})
        self.assertEqual(s, 200, d)
        self.assertEqual(d['runs'][0]['status'], 'ok')
        self.assertTrue(d['configured'])
        self.assertTrue(d['prices']['fresh'])


if __name__ == '__main__':
    unittest.main()
