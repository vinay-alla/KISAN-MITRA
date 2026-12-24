"""The FastAPI layer: health endpoints, unknown paths and methods, path handling, headers, CORS, worker threads
and connections, streams and shutdown. (What the routes do is tested elsewhere.)"""
import gzip
import http.client
import json
import tempfile
import threading
import time
import unittest
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from server import web
from server.app import create_server
from server.config import ROOT, Config
from server.tests.helpers import ApiTestCase
from server.tests.testdb import TestSchema


class Endpoints(ApiTestCase):
    def test_liveness_and_readiness(self):
        status, body, _ = self.call('GET', '/healthz')
        self.assertEqual((status, body), (200, {'status': 'ok'}))
        status, body, _ = self.call('GET', '/readyz')
        self.assertEqual((status, body), (200, {'status': 'ready'}))

    def test_not_ready_when_the_database_cannot_be_reached(self):
        with mock.patch.object(self.httpd.app.db, 'check_ready', side_effect=RuntimeError('connection refused')):
            status, body, _ = self.call('GET', '/readyz')
        self.assertEqual(status, 503)
        self.assertEqual(body['status'], 'not_ready')
        self.assertIn('connection refused', body['reason'])
        self.assertEqual(self.call('GET', '/healthz')[0], 200, 'the process itself is still alive')

    def test_unknown_api_paths_and_wrong_methods_keep_the_json_shape(self):
        status, body, _ = self.call('GET', '/api/nothing-here')
        self.assertEqual((status, body['error']['code']), (404, 'not_found'))
        status, body, headers = self.call('DELETE', '/api/health')
        self.assertEqual((status, body['error']['code']), (405, 'method_not_allowed'))
        self.assertEqual({k.lower(): v for k, v in headers.items()}['allow'], 'GET')     # header names are case-insensitive
        status, body, _ = self.call('GET', '/not/a/page.html')
        self.assertEqual((status, body['error']), (404, {'code': 'not_found', 'message': 'Not found.'}))
        self.assertEqual(self.call('POST', '/index.html', {})[0], 404, 'only GET and HEAD serve files')

    def test_the_interactive_docs_are_not_published(self):
        for path in ('/docs', '/redoc', '/openapi.json'):
            self.assertEqual(self.call('GET', path)[0], 404, path)

    def test_a_trailing_slash_is_not_a_redirect(self):
        status, body, _ = self.call('GET', '/api/health/')
        self.assertEqual((status, body['status']), (200, 'ok'))

    def test_a_path_is_matched_as_written_not_percent_decoded(self):
        token, _, _ = self.register('farmer')
        status, body, _ = self.call('GET', '/api/lots/LOT%2F1', token=token)
        self.assertEqual((status, body['error']['message']), (404, 'Lot not found.'), 'the route ran, with the id %2F1 as sent')

    def test_responses_carry_the_security_headers_and_a_request_id(self):
        _, _, headers = self.call('GET', '/api/health')
        headers = {k.lower(): v for k, v in headers.items()}
        self.assertEqual(headers['cache-control'], 'no-store')
        self.assertEqual(headers['x-content-type-options'], 'nosniff')
        self.assertEqual(headers['x-frame-options'], 'DENY')
        self.assertEqual(len(headers['x-request-id']), 12)
        self.assertNotIn('access-control-allow-origin', headers, 'no CORS unless it is configured')
        self.assertTrue(headers['content-type'].startswith('application/json'))

    def test_a_static_file_is_served_with_its_type(self):
        status, body, headers = self.call('GET', '/manifest.json')
        self.assertEqual(status, 200)
        self.assertIn('name', body)
        status, _, headers = self.call('GET', '/js/app.js')
        self.assertEqual((status, {k.lower(): v for k, v in headers.items()}['content-type']), (200, 'text/javascript; charset=utf-8'))
        self.assertEqual(self.call('GET', '/server/app.py')[0], 404, 'server code is never served')
        self.assertEqual(self.call('GET', '/%2e%2e/server/app.py')[0], 404)

    def fetch(self, path, **headers):
        conn = http.client.HTTPConnection(*self.httpd.server_address[:2], timeout=10)
        try:
            conn.request('GET', path, headers=headers)
            res = conn.getresponse()
            return res.status, res.read(), {k.lower(): v for k, v in res.getheaders()}
        finally:
            conn.close()

    def test_the_apps_files_are_compressed_for_browsers_that_ask(self):
        plain = (ROOT / 'js' / 'app.js').read_bytes()
        status, body, headers = self.fetch('/js/app.js', **{'Accept-Encoding': 'gzip, br'})
        self.assertEqual((status, headers['content-encoding']), (200, 'gzip'))
        self.assertEqual(gzip.decompress(body), plain)
        self.assertLess(len(body), len(plain) / 2)
        self.assertEqual(int(headers['content-length']), len(body))
        self.assertIn('Accept-Encoding', headers['vary'])
        status, body, headers = self.fetch('/js/app.js')
        self.assertNotIn('content-encoding', headers)
        self.assertEqual(body, plain)
        for path, kind in (('/assets/fonts/nunito-latin.woff2', 'font/woff2'), ('/assets/small/field-hero.webp', 'image/webp')):
            status, body, headers = self.fetch(path, **{'Accept-Encoding': 'gzip'})
            self.assertEqual((status, headers['content-type']), (200, kind))
            self.assertNotIn('content-encoding', headers, 'compressed already')

    def test_an_unchanged_file_is_not_sent_again_and_a_changed_one_always_is(self):
        _, _, headers = self.fetch('/js/app.js', **{'Accept-Encoding': 'gzip'})
        self.assertEqual(headers['cache-control'], 'no-cache')        # a browser may keep it, and must ask every time
        status, body, again = self.fetch('/js/app.js', **{'Accept-Encoding': 'gzip', 'If-None-Match': headers['etag']})
        self.assertEqual((status, body, again['etag']), (304, b'', headers['etag']))
        self.assertIn('content-security-policy', again)
        status, body, _ = self.fetch('/js/app.js', **{'If-None-Match': '"another"'})
        self.assertEqual((status, len(body) > 0), (200, True))
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'a.js'
            file.write_text('one', encoding='utf-8')
            before = web.static_file(file)
            file.write_text('two!', encoding='utf-8')
            self.assertNotEqual(web.static_file(file).etag, before.etag)
        self.assertEqual(self.call('GET', '/api/health')[2]['Cache-Control'], 'no-store', 'answers of the API are never kept')

    def test_head_on_a_static_file_has_no_body(self):
        conn = http.client.HTTPConnection(*self.httpd.server_address[:2], timeout=5)
        self.addCleanup(conn.close)
        conn.request('HEAD', '/manifest.json')
        response = conn.getresponse()
        self.assertEqual((response.status, response.read()), (200, b''))
        self.assertGreater(int(response.getheader('Content-Length')), 0)


class Cors(ApiTestCase):
    cfg_overrides = {'cors_origin': 'https://example.github.io'}

    def test_a_preflight_is_answered_for_any_path(self):
        status, _, headers = self.call('OPTIONS', '/api/offers')
        headers = {k.lower(): v for k, v in headers.items()}
        self.assertEqual(status, 204)
        self.assertEqual(headers['access-control-allow-origin'], 'https://example.github.io')
        self.assertIn('X-Admin-Key', headers['access-control-allow-headers'])

    def test_api_answers_name_the_allowed_origin(self):
        _, _, headers = self.call('GET', '/api/health')
        self.assertEqual({k.lower(): v for k, v in headers.items()}['access-control-allow-origin'], 'https://example.github.io')


class Connections(ApiTestCase):
    def pool_in_use(self):
        return self.httpd.app.db.engine.pool.checkedout()

    def test_no_database_connection_is_kept_after_requests_on_many_threads(self):
        tokens = [self.register('farmer')[0] for _ in range(4)]

        def hit(i):
            token = tokens[i % 4]
            return [self.call('GET', path, token=token)[0] for path in ('/api/sync', '/api/sync', '/api/market/lots', '/api/nothing')]

        with ThreadPoolExecutor(24) as pool:
            statuses = [s for batch in pool.map(hit, range(48)) for s in batch]
        self.assertEqual(set(statuses), {200, 404})
        deadline = time.time() + 3
        while self.pool_in_use() and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(self.pool_in_use(), 0, 'worker threads must give their connection back')

    def test_an_open_stream_does_not_hold_a_connection_or_block_other_requests(self):
        token, _, _ = self.register('farmer')
        ticket = self.ok('POST', '/api/stream/ticket', {}, token)['ticket']
        conn = http.client.HTTPConnection(*self.httpd.server_address[:2], timeout=5)
        self.addCleanup(conn.close)
        conn.request('GET', f'/api/stream?ticket={urllib.parse.quote(ticket)}')
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        self.assertIn(b'retry: 3000', response.fp.readline() + response.fp.readline())
        started = time.time()
        for _ in range(10):
            self.ok('GET', '/api/sync', token=token)
        self.assertLess(time.time() - started, 5)
        self.assertEqual(self.pool_in_use(), 0)

    def test_the_sixth_stream_of_one_account_is_refused(self):
        token, _, _ = self.register('farmer')
        open_streams = []
        for _ in range(5):
            conn = http.client.HTTPConnection(*self.httpd.server_address[:2], timeout=5)
            self.addCleanup(conn.close)
            conn.request('GET', '/api/stream?ticket=' + urllib.parse.quote(self.ok('POST', '/api/stream/ticket', {}, token)['ticket']))
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            open_streams.append((conn, response))      # a dropped response closes its socket, which would end the stream
        conn = http.client.HTTPConnection(*self.httpd.server_address[:2], timeout=5)
        self.addCleanup(conn.close)
        conn.request('GET', '/api/stream?ticket=' + urllib.parse.quote(self.ok('POST', '/api/stream/ticket', {}, token)['ticket']))
        response = conn.getresponse()
        self.assertEqual(response.status, 429)
        self.assertEqual(json.loads(response.read())['error']['code'], 'too_many_streams')


class Shutdown(unittest.TestCase):
    def test_the_server_stops_promptly_even_with_a_stream_open(self):
        schema = TestSchema()
        self.addCleanup(schema.drop)
        cfg = Config(**schema.config(jobs_inline=True), quiet=True, secret='s', price_check_minutes=0, contract_sweep_minutes=0, register_limit=1000)
        httpd = create_server(cfg, port=0)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        host, port = httpd.server_address[:2]
        conn = http.client.HTTPConnection(host, port, timeout=5)
        self.addCleanup(conn.close)
        body = json.dumps({'role': 'farmer', 'fullName': 'Stream Holder', 'phone': '9000000777', 'password': 'secret1'})
        conn.request('POST', '/api/auth/register', body, {'Content-Type': 'application/json'})
        token = json.loads(conn.getresponse().read())['token']
        conn.request('POST', '/api/stream/ticket', '{}', {'Content-Type': 'application/json', 'Authorization': f'Bearer {token}'})
        ticket = json.loads(conn.getresponse().read())['ticket']
        live = http.client.HTTPConnection(host, port, timeout=5)
        self.addCleanup(live.close)
        live.request('GET', '/api/stream?ticket=' + urllib.parse.quote(ticket))
        self.assertEqual(live.getresponse().status, 200)
        started = time.time()
        httpd.shutdown()
        thread.join(10)
        self.assertFalse(thread.is_alive(), 'the server did not stop')
        self.assertLess(time.time() - started, 1.5, 'open streams are told to end, not waited out')
        httpd.server_close()
        httpd.app.close()


if __name__ == '__main__':
    unittest.main()
