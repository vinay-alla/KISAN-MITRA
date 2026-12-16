"""Logs and metrics: what is written, and what is deliberately not."""
import contextlib
import io
import json
import unittest

from server import obs
from server.config import Config
from server.tests.helpers import ApiTestCase


class Capture:
    def __enter__(self):
        import sys
        self.saved, self.buffer = sys.stderr, io.StringIO()
        sys.stderr = self.buffer
        return self

    def __exit__(self, *_):
        import sys
        sys.stderr = self.saved

    def lines(self):
        return [json.loads(x) for x in self.buffer.getvalue().splitlines() if x.startswith('{')]


class Logs(unittest.TestCase):
    def cfg(self, **kw):
        return Config(log_format='json', quiet=False, **kw)

    def test_a_request_line_has_the_id_the_route_the_status_and_the_time_and_nothing_personal(self):
        with Capture() as c:
            obs.access(self.cfg(), 'abc123', 'POST', 'create_offer', 201, 0.0421, '/api/offers?phone=9876543210', '203.0.113.9')
        [one] = c.lines()
        self.assertEqual({k: one[k] for k in ('level', 'event', 'request_id', 'method', 'route', 'status', 'ms')},
                         {'level': 'info', 'event': 'request', 'request_id': 'abc123', 'method': 'POST', 'route': 'create_offer', 'status': 201, 'ms': 42})
        text = json.dumps(one)
        for secret in ('203.0.113.9', '9876543210', '/api/offers', 'phone'):
            self.assertNotIn(secret, text)

    def test_the_plain_format_is_the_old_one(self):
        with Capture() as c:
            obs.access(Config(quiet=False), 'abc123', 'GET', 'health', 200, 0.005, '/api/health', '127.0.0.1')
        self.assertEqual(c.buffer.getvalue(), 'abc123 127.0.0.1 GET /api/health -> 200 5ms\n')

    def test_quiet_writes_nothing(self):
        with Capture() as c:
            obs.access(Config(log_format='json', quiet=True), 'x', 'GET', 'health', 200, 0.001, '/api/health', '-')
            obs.error(Config(log_format='json', quiet=True), ValueError('x'))
            obs.event(Config(log_format='json', quiet=True), 'info', 'job', job='x')
        self.assertEqual(c.buffer.getvalue(), '')

    def test_an_error_line_names_the_request_and_the_type_but_not_the_message(self):
        secret = 'Failing row contains (9876543210, Ramesh Patil)'
        token = obs.REQUEST_ID.set('req-77')
        try:
            try:
                raise RuntimeError(secret)
            except RuntimeError as e:
                with Capture() as c:
                    obs.error(self.cfg(), e, route='create_lot')
        finally:
            obs.REQUEST_ID.reset(token)
        [one] = c.lines()
        self.assertEqual((one['event'], one['request_id'], one['type'], one['route']), ('unhandled_exception', 'req-77', 'RuntimeError', 'create_lot'))
        self.assertNotIn('9876543210', json.dumps(one))
        self.assertIn('test_observability', one['trace'], 'the frames are there, so the fault can be found')

    def test_the_message_can_be_switched_on_for_debugging(self):
        try:
            raise RuntimeError('visible when asked')
        except RuntimeError as e:
            with Capture() as c:
                obs.error(self.cfg(log_error_detail=True), e)
        self.assertIn('visible when asked', c.lines()[0]['trace'])

    def test_other_events_carry_only_the_fields_they_are_given(self):
        with Capture() as c:
            obs.event(self.cfg(), 'info', 'job', job='price_check', ok=True, seconds=1.5)
        [one] = c.lines()
        self.assertEqual((one['event'], one['job'], one['ok']), ('job', 'price_check', True))


class Counting(unittest.TestCase):
    def test_requests_are_counted_by_route_name_and_status_class_with_a_histogram(self):
        m = obs.Metrics()
        m.request('GET', 'list_lots', 200, 0.004)
        m.request('GET', 'list_lots', 200, 0.3)
        m.request('POST', 'create_lot', 503, 12)
        text = m.render({'km_outbox_pending': 3})
        self.assertIn('km_requests_total{method="GET",route="list_lots",status="2xx"} 2', text)
        self.assertIn('km_requests_total{method="POST",route="create_lot",status="5xx"} 1', text)
        self.assertIn('km_request_seconds_bucket{le="0.01"} 1', text)
        self.assertIn('km_request_seconds_bucket{le="0.5"} 2', text)
        self.assertIn('km_request_seconds_bucket{le="+Inf"} 3', text)
        self.assertIn('km_request_seconds_count 3', text)
        self.assertIn('km_server_errors_total 1', text)
        self.assertIn('km_outbox_pending 3', text)

    def test_jobs_are_counted_by_outcome(self):
        m = obs.Metrics()
        m.job('price_check', True, 1.0)
        m.job('price_check', False, 0.5)
        text = m.render()
        self.assertIn('km_jobs_total{job="price_check",outcome="ok"} 1', text)
        self.assertIn('km_jobs_total{job="price_check",outcome="failed"} 1', text)

    def test_a_label_cannot_break_the_format(self):
        m = obs.Metrics()
        m.request('GET', 'a"b\nc', 200, 0.001)
        self.assertNotIn('\nc"', m.render())


class MetricsEndpoint(ApiTestCase):
    cfg_overrides = {'metrics_token': 'm-token-for-tests'}

    def test_it_needs_the_token(self):
        self.err('GET', '/metrics', status=401)
        s, _d, _h = self.call('GET', '/metrics', headers={'Authorization': 'Bearer wrong'})
        self.assertEqual(s, 401)
        s, _d, _h = self.call('GET', '/metrics', headers={'X-Admin-Key': 'test-admin'})
        self.assertEqual(s, 401, 'the admin key is not the metrics token')

    def test_it_shows_what_happened_by_route_name_not_by_path_or_person(self):
        token, user, body = self.register('farmer')
        self.ok('GET', '/api/lots', token=token)
        self.err('GET', '/api/lots/LOT-NOPE', token=token, status=404)
        self.err('GET', '/api/nothing-here', status=404)
        s, text, headers = self.call('GET', '/metrics', headers={'Authorization': 'Bearer m-token-for-tests'})
        self.assertEqual(s, 200)
        text = text.decode()
        self.assertTrue(headers['Content-Type'].startswith('text/plain'))
        self.assertRegex(text, r'km_requests_total\{method="GET",route="[a-z_]*lots?[a-z_]*",status="2xx"\} \d')
        self.assertIn('route="unmatched"', text)
        self.assertIn('km_outbox_pending', text)
        self.assertIn('km_uptime_seconds', text)
        for private in (body['phone'], body['fullName'], 'LOT-NOPE', 'secret1'):
            self.assertNotIn(private, text)

    def test_every_answer_carries_a_request_id(self):
        _s, _d, headers = self.call('GET', '/api/health')
        self.assertRegex(headers['X-Request-Id'], r'^[0-9a-f]{12}$')
        _s, _d, again = self.call('GET', '/api/health')
        self.assertNotEqual(headers['X-Request-Id'], again['X-Request-Id'])


class DatabaseOutage(unittest.TestCase):
    """A database that cannot be reached is the service being down for a moment (503, try again), not a bug (500)."""

    def test_a_refused_connection_is_a_503_with_a_time_to_try_again(self):
        import psycopg
        from sqlalchemy import exc
        from server.db import database_error
        for error in (exc.OperationalError('SELECT 1', {}, psycopg.OperationalError('connection refused')),
                      psycopg.OperationalError('server closed the connection unexpectedly'),
                      exc.TimeoutError('QueuePool limit of size 10 overflow 30 reached')):
            got = database_error(error)
            self.assertEqual((got.status, got.code), (503, 'database_unavailable'), repr(error))
            self.assertEqual(got.headers['Retry-After'], '5')
            self.assertNotIn('refused', got.message, 'nothing about the database leaks to the caller')

    def test_a_real_bug_is_still_a_500(self):
        from sqlalchemy import exc
        from server.db import database_error
        self.assertIsNone(database_error(exc.ProgrammingError('SELECT nope', {}, Exception('column does not exist'))))
        self.assertIsNone(database_error(ValueError('x')))


class Startup(ApiTestCase):
    def test_a_connection_made_before_the_server_has_finished_starting_waits_instead_of_being_refused(self):
        import socket
        from server.app import create_server
        from server.config import Config
        from server.tests.helpers import TestSchema
        schema = TestSchema()
        httpd = create_server(Config(**schema.config(jobs_inline=True), quiet=True, secret='test-secret'), port=0)
        try:                                   # serve_forever() has not been called: this is the moment a slow machine is in while its first request arrives
            with socket.create_connection(httpd.server_address, timeout=3):
                pass
        finally:
            httpd.server_close()
            httpd.app.close()
            schema.drop()


class Deadline(ApiTestCase):
    cfg_overrides = {'request_timeout_s': 1}

    def test_a_request_that_never_finishes_is_answered_with_a_503_and_the_server_stays_up(self):
        import time
        from unittest import mock
        token, _user, _body = self.register('farmer')

        def stuck(fn, ctx, auth):
            time.sleep(4)
        app = self.httpd.app
        with mock.patch.object(app, 'invoke', stuck):
            started = time.time()
            s, data, headers = self.call('GET', '/api/lots', token=token)
            took = time.time() - started
            self.assertEqual((s, data['error']['code']), (503, 'timeout'))
            self.assertEqual(headers['Retry-After'], '5')
            self.assertLess(took, 3, 'answered at the deadline, not when the stuck work ended')
            started = time.time()
            self.assertEqual(self.call('GET', '/healthz')[0], 200)
            self.assertLess(time.time() - started, 1, 'the health check does not wait behind the stuck request')
        time.sleep(4)                                              # let the abandoned thread finish
        self.ok('GET', '/api/lots', token=token)                    # and the next request is normal


class MetricsOff(ApiTestCase):
    def test_without_a_token_there_is_no_endpoint(self):
        self.err('GET', '/metrics', status=404)
        s, _d, _h = self.call('GET', '/metrics', headers={'Authorization': 'Bearer '})
        self.assertEqual(s, 404)


if __name__ == '__main__':
    unittest.main()
