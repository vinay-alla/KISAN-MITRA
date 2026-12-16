"""Two server processes' worth of behaviour, in one test: two servers on one database and one Redis.

This is the proof that nothing important lives in a single process's memory: an event, a rate limit, a stream limit and the
online count are the same whichever instance a request or a connection happens to reach.
"""
import http.client
import json
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

from server.app import create_server
from server.config import Config
from server.tests.testdb import TestSchema

PASSWORD = 'secret1'


class Instance:
    def __init__(self, schema, **overrides):
        cfg = Config(**schema.config(jobs_inline=True), quiet=True, admin_key='test-admin', secret='test-secret', register_limit=10_000,
                     price_check_minutes=0, contract_sweep_minutes=0, **overrides)
        self.httpd = create_server(cfg, port=0)
        self.port = self.httpd.server_address[1]
        self.base = f'http://127.0.0.1:{self.port}'
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.httpd.app.close()

    def call(self, method, path, body=None, token=None):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode() if body is not None else None, method=method)
        req.add_header('Content-Type', 'application/json')
        if token:
            req.add_header('Authorization', f'Bearer {token}')
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())


class Stream:
    """A Server-Sent-Events connection that remembers the id of each event."""

    def __init__(self, instance, ticket, last=None, timeout=6):
        query = f'ticket={ticket}' + (f'&last={last}' if last else '')
        self.conn = http.client.HTTPConnection('127.0.0.1', instance.port, timeout=timeout)
        self.conn.request('GET', f'/api/stream?{query}')
        self.resp = self.conn.getresponse()
        self.status = self.resp.status

    def next_event(self):
        event, data, ident = None, None, None
        while True:
            line = self.resp.fp.readline()
            if not line:
                return None
            line = line.decode().rstrip('\r\n')
            if line.startswith('id:'):
                ident = line[3:].strip()
            elif line.startswith('event:'):
                event = line[6:].strip()
            elif line.startswith('data:'):
                data = json.loads(line[5:].strip())
            elif line == '' and event:
                return event, data, ident

    def wait_for(self, wanted, limit=8):
        end = time.time() + limit
        while time.time() < end:
            try:
                got = self.next_event()
            except (TimeoutError, OSError):
                return None
            if got is None:
                return None
            if got[0] == wanted:
                return got
        return None

    def close(self):
        self.resp.close()          # the response holds the socket open too
        self.conn.close()


class TwoInstances(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = TestSchema()
        cls.a = Instance(cls.schema)
        cls.b = Instance(cls.schema)
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        cls.a.stop()
        cls.b.stop()
        cls.schema.drop()

    def register(self, role='farmer', **extra):
        type(self).n += 1
        body = {'role': role, 'fullName': f'Two {role} {self.n}', 'phone': f'9{700000000 + self.n:09d}', 'password': PASSWORD, **extra}
        status, data = self.a.call('POST', '/api/auth/register', body)
        self.assertEqual(status, 201, data)
        return data['token'], data['user'], body

    def ticket(self, instance, token):
        return instance.call('POST', '/api/stream/ticket', {}, token)[1]['ticket']

    def lot_and_bid(self, instance, farmer, buyer, price):
        status, data = instance.call('POST', '/api/lots', {'crop': 'Wheat', 'quantity': 20, 'grade': 'Grade A'}, farmer)
        self.assertEqual(status, 201, data)
        lot = data['lot']
        status, data = instance.call('POST', '/api/offers', {'lotId': lot['id'], 'farmerLotId': lot['id'], 'price': price, 'quantity': 10}, buyer)
        self.assertEqual(status, 201, data)

    # -- events ---------------------------------------------------------------
    def test_a_bid_made_through_one_instance_reaches_a_stream_held_by_the_other(self):
        farmer, _, _ = self.register('farmer')
        buyer, _, _ = self.register('buyer', company='Two Co')
        s = Stream(self.b, self.ticket(self.b, farmer))                 # the farmer is connected to B ...
        try:
            self.assertEqual(s.status, 200)
            self.assertIsNotNone(s.wait_for('hello'))
            self.lot_and_bid(self.a, farmer, buyer, 2300)               # ... and the buyer bids through A
            got = s.wait_for('notification')
            self.assertIsNotNone(got, 'the event must cross from one server instance to the other')
            self.assertIn('New bid', got[1]['title'])
            self.assertRegex(got[2], r'^\d+-\d+$', 'every event carries its Redis stream id, which a reconnecting client sends back')
        finally:
            s.close()

    def test_an_event_goes_to_its_user_only(self):
        farmer, _, _ = self.register('farmer')
        other, _, _ = self.register('farmer')
        buyer, _, _ = self.register('buyer', company='Two Co')
        mine, theirs = Stream(self.a, self.ticket(self.a, farmer)), Stream(self.b, self.ticket(self.b, other))
        try:
            mine.wait_for('hello')
            theirs.wait_for('hello')
            self.lot_and_bid(self.b, farmer, buyer, 2310)
            self.assertIsNotNone(mine.wait_for('notification'))
            theirs.resp.fp.raw._sock.settimeout(1.5)                    # nothing may arrive on the other farmer's stream
            self.assertIsNone(theirs.wait_for('notification', limit=1.5))
        finally:
            mine.close()
            theirs.close()

    def test_a_reconnecting_client_is_sent_what_it_missed(self):
        farmer, _, _ = self.register('farmer')
        buyer, _, _ = self.register('buyer', company='Two Co')
        first = Stream(self.a, self.ticket(self.a, farmer))
        first.wait_for('hello')
        self.lot_and_bid(self.a, farmer, buyer, 2320)
        seen = first.wait_for('notification')
        self.assertIsNotNone(seen)
        first.close()                                                   # connection lost (a tunnel, a phone going to sleep)
        self.lot_and_bid(self.b, farmer, buyer, 2330)                   # happens while the farmer is away
        again = Stream(self.b, self.ticket(self.b, farmer), last=seen[2])
        try:
            self.assertIsNotNone(again.wait_for('hello'))
            missed = again.wait_for('notification')
            self.assertIsNotNone(missed, 'what happened while disconnected is replayed')
            self.assertNotEqual(missed[2], seen[2], 'and what was already seen is not sent again')
            self.assertIn('2,330', json.dumps(missed[1]) .replace('2330', '2,330'))
        finally:
            again.close()

    # -- limits ---------------------------------------------------------------
    def test_the_login_limit_is_shared_by_both_instances(self):
        _, _, body = self.register('farmer')
        wrong = {'phone': body['phone'], 'password': 'not-it-at-all', 'role': 'farmer'}
        for instance in (self.a, self.a, self.a, self.b, self.b):       # five wrong passwords, split over both
            self.assertEqual(instance.call('POST', '/api/auth/login', wrong)[0], 401)
        for instance in (self.a, self.b):
            status, data = instance.call('POST', '/api/auth/login', {**wrong, 'password': PASSWORD})
            self.assertEqual((status, data['error']['code']), (429, 'rate_limited'), 'the right password is refused too until the window passes')

    def test_the_stream_limit_counts_connections_on_both_instances(self):
        farmer, _, _ = self.register('farmer')
        held = []
        try:
            for instance in (self.a, self.b, self.a, self.b, self.a):
                s = Stream(self.a if instance is self.a else self.b, self.ticket(instance, farmer))
                self.assertEqual(s.status, 200)
                held.append(s)
            sixth = Stream(self.b, self.ticket(self.b, farmer))
            self.assertEqual(sixth.status, 429)
            sixth.close()
        finally:
            for s in held:
                s.close()

    def test_the_online_count_includes_people_connected_to_the_other_instance(self):
        farmer, _, _ = self.register('farmer')
        s = Stream(self.a, self.ticket(self.a, farmer))
        try:
            s.wait_for('hello')
            status, health = self.b.call('GET', '/api/health')
            self.assertEqual(status, 200)
            self.assertGreaterEqual(health['online'], 1)
        finally:
            s.close()

    def test_a_closed_stream_stops_counting(self):
        farmer, _, _ = self.register('farmer')
        held = [Stream(self.a, self.ticket(self.a, farmer)) for _ in range(5)]
        for s in held:
            self.assertEqual(s.status, 200)
        for s in held:
            s.close()
        deadline = time.time() + 6
        status = 429
        while status == 429 and time.time() < deadline:                 # the server notices the close a moment later
            again = Stream(self.b, self.ticket(self.b, farmer))
            status = again.status
            again.close()
            time.sleep(0.3)
        self.assertEqual(status, 200)

    def test_both_instances_report_ready(self):
        for instance in (self.a, self.b):
            with urllib.request.urlopen(instance.base + '/readyz', timeout=5) as r:
                self.assertEqual(r.status, 200)


if __name__ == '__main__':
    unittest.main()


class SharedSecret(unittest.TestCase):
    def test_servers_that_start_together_without_a_secret_agree_on_one(self):
        from server.app import App
        schema = TestSchema()
        self.addCleanup(schema.drop)
        apps, errors = [], []

        def start():
            try:
                apps.append(App(Config(**schema.config(), quiet=True, demo_mode=False)))      # no KM_SECRET
            except Exception as e:           # pragma: no cover - would fail the assertion below
                errors.append(e)

        threads = [threading.Thread(target=start) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.addCleanup(lambda: [a.close() for a in apps])
        self.assertEqual(errors, [])
        token = apps[0].signer.sign({'sub': 1, 'exp': time.time() + 60})
        for other in apps[1:]:
            self.assertIsNotNone(other.signer.verify(token), 'a token signed by one instance must verify on every other')
