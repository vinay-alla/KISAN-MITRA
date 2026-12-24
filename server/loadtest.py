"""Load test: many buyers bidding at the same moment while farmers listen on the live stream.

    python -m server.loadtest                          # 50 buyers, 10 farmers; prints the results
    python -m server.loadtest --write docs/PERFORMANCE.md
    python -m server.loadtest --in-process             # server inside this process (they then share one GIL)

Starts a throw-away server on this machine (its own process by default), signs everyone up (not measured), then
releases all buyers at once. Measures request latency for bids and marketplace reads, and how long a bid takes to reach the
farmer's open Server-Sent-Events connection. Load generator and server share one machine, so treat the
figures as a floor for that machine, not a production capacity number.
"""
import argparse
import http.client
import json
import os
import platform
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from .simulate import Client, Stats, audit_database


def percentile(values, p):
    if not values:
        return 0.0
    v = sorted(values)
    pos = (len(v) - 1) * p / 100
    lo = int(pos)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


class Listener(threading.Thread):
    """Holds a farmer's live stream open and notes when each "new bid" notification arrives."""

    def __init__(self, base, ticket):
        super().__init__(daemon=True)
        u = urllib.parse.urlparse(base)
        self.conn = http.client.HTTPConnection(u.hostname, u.port, timeout=60)
        self.conn.request('GET', f'/api/stream?ticket={ticket}')
        self.response = self.conn.getresponse()
        self.arrivals = []          # (time received, price in the notification)
        self.ready = threading.Event()

    def run(self):
        event = None
        try:
            while True:
                line = self.response.fp.readline()
                if not line:
                    return
                line = line.decode().rstrip('\r\n')
                if line.startswith('event:'):
                    event = line[6:].strip()
                elif line.startswith('data:') and event == 'hello':
                    self.ready.set()
                elif line.startswith('data:') and event == 'notification':
                    body = json.loads(line[5:]).get('body', '')
                    if '₹' in body:
                        self.arrivals.append((time.perf_counter(), body.split('₹')[1].split('/')[0]))
        except (OSError, ValueError):
            return


def run(base, db, buyers=50, farmers=10, bids_each=6):
    setup = Stats()
    farmer_clients, lots, listeners = [], [], []
    for i in range(farmers):
        c = Client(base, setup)
        _, d = c.call('POST', '/api/auth/register', {'role': 'farmer', 'fullName': f'Load Farmer {i}', 'phone': f'9{200000000 + i:09d}', 'password': 'loadtest1'})
        c.token = d['token']
        farmer_clients.append(c)
        for _ in range(max(1, bids_each)):
            _, d = c.call('POST', '/api/lots', {'crop': 'Onion', 'quantity': 100, 'grade': 'Grade A'})
            lots.append(d['lot'])
        _, t = c.call('POST', '/api/stream/ticket', {})
        listener = Listener(base, t['ticket'])
        listener.start()
        listeners.append(listener)
    for listener in listeners:
        if not listener.ready.wait(10):
            raise RuntimeError('a live stream did not open')
    buyer_clients = []
    for i in range(buyers):
        c = Client(base, setup)
        _, d = c.call('POST', '/api/auth/register', {'role': 'buyer', 'fullName': f'Load Buyer {i}', 'phone': f'8{200000000 + i:09d}', 'password': 'loadtest1'})
        c.token = d['token']
        buyer_clients.append(c)

    bids, reads, sent, errors = [], [], {}, []
    lock = threading.Lock()
    gate = threading.Barrier(buyers + 1)

    def timed(client, bucket, method, path, body=None):
        t0 = time.perf_counter()
        status, data = client.call(method, path, body)
        dt = (time.perf_counter() - t0) * 1000
        with lock:
            bucket.append(dt)
            if status >= 500 or status == 0:
                errors.append(f'{method} {path} -> {status}')
        return status, data, t0

    def buyer(n, client):
        gate.wait()
        for k in range(bids_each):
            lot = lots[(n * 7 + k) % len(lots)]
            timed(client, reads, 'GET', '/api/market/lots?limit=50')
            price = 10_000 + n * 100 + k            # unique, so each notification can be matched to its bid
            t0 = time.perf_counter()
            with lock:
                sent[str(price)] = t0
            status, _, _ = timed(client, bids, 'POST', '/api/offers', {'lotId': lot['id'], 'farmerLotId': lot['id'], 'price': price, 'quantity': 5})
            if status != 201:
                with lock:
                    sent.pop(str(price), None)
                    errors.append(f'bid -> {status}')

    threads = [threading.Thread(target=buyer, args=(n, c)) for n, c in enumerate(buyer_clients)]
    for t in threads:
        t.start()
    started = time.perf_counter()
    gate.wait()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - started
    deadline = time.time() + 15
    while time.time() < deadline and sum(len(x.arrivals) for x in listeners) < len(sent):
        time.sleep(0.05)
    delays = [(at - sent[price]) * 1000 for x in listeners for at, price in x.arrivals if price in sent]
    for x in listeners:
        x.conn.close()
    summary = lambda v: {'count': len(v), 'p50_ms': round(percentile(v, 50), 1), 'p95_ms': round(percentile(v, 95), 1), 'max_ms': round(max(v), 1) if v else 0}
    return {
        'buyers': buyers, 'farmers': farmers, 'bidsPerBuyer': bids_each, 'seconds': round(elapsed, 2),
        'requestsPerSecond': round((len(bids) + len(reads)) / elapsed, 1),
        'placeBid': summary(bids), 'readMarketplace': summary(reads), 'bidToFarmerScreen': summary(delays),
        'notificationsExpected': len(sent), 'errors': errors[:10], 'invariantViolations': audit_database(db),
    }


KEEP = '<!-- page speed: written by hand, kept when the load test rewrites this file -->'


def with_page_speed(new, old):
    """The new load report, followed by what the old file held from the marker on."""
    return new + '\n' + old[old.index(KEEP):] if KEEP in old else new


def report(result):
    rows = [('Place a bid (`POST /api/offers`)', result['placeBid']), ('Read the marketplace (`GET /api/market/lots`)', result['readMarketplace']),
            ('Bid sent to farmer notified (live stream)', result['bidToFarmerScreen'])]
    machine = f'{platform.system()} {platform.release()}, {os.cpu_count()} logical CPUs, Python {platform.python_version()}'
    lines = ['# Performance', '', '## Server under load', '', f"Generated by `python -m server.loadtest --write docs/PERFORMANCE.md` on {datetime.now(timezone.utc):%Y-%m-%d} ({machine}).", '',
             f"{result['buyers']} buyers released at the same moment, each reading the marketplace and bidding {result['bidsPerBuyer']} times, "
             f"while {result['farmers']} farmers held live connections open.", '',
             '| Operation | Count | p50 | p95 | Slowest |', '|---|---:|---:|---:|---:|']
    lines += [f"| {name} | {s['count']} | {s['p50_ms']} ms | {s['p95_ms']} ms | {s['max_ms']} ms |" for name, s in rows]
    lines += ['', f"- Throughput during the burst: **{result['requestsPerSecond']} requests/second** over {result['seconds']} s.",
              f"- Notifications delivered: {result['bidToFarmerScreen']['count']} of {result['notificationsExpected']}.",
              f"- Server errors: {len(result['errors'])}. Broken data invariants: {len(result['invariantViolations'])}.", '',
              f"The server ran in {result.get('serverProcess', 'an unrecorded process')}. The load generator, the server and the PostgreSQL 16 database (a Docker container on the development machine) all share the CPUs, over the loopback network;",
              'every database statement crosses that network, which adds time to each request.',
              'These figures show behaviour under contention on that machine; they are not a production capacity estimate.',
              'A longer mixed-action consistency test is `python -m server.simulate --farmers 100 --buyers 80`.', '']
    return '\n'.join(lines)


def run_separate(schema, args):
    """The server as `python devserver.py` in its own process, as in production, so it has a GIL of its own."""
    from .db import Database
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    env = {**os.environ, **schema.env(), 'KM_DEMO_MODE': '0', 'KM_REQUIRE_OTP': '0', 'KM_REGISTER_LIMIT': '10000',
           'KM_PRICE_CHECK_MINUTES': '0', 'KM_CONTRACT_SWEEP_MINUTES': '0', 'PYTHONIOENCODING': 'utf-8'}
    root = Path(__file__).resolve().parent.parent
    server = subprocess.Popen([sys.executable, str(root / 'devserver.py'), str(port)], cwd=root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    db = Database(schema.url, schema=schema.name)
    try:
        for _ in range(100):
            if server.poll() is not None:
                raise SystemExit('the server process stopped while starting')
            try:
                http.client.HTTPConnection('127.0.0.1', port, timeout=1).request('GET', '/api/health')
                break
            except OSError:
                time.sleep(0.2)
        return run(f'http://127.0.0.1:{port}', db, args.buyers, args.farmers, args.bids)
    finally:
        db.close()
        server.terminate()
        try:
            server.wait(10)
        except subprocess.TimeoutExpired:
            server.kill()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--buyers', type=int, default=50)
    ap.add_argument('--farmers', type=int, default=10)
    ap.add_argument('--bids', type=int, default=6)
    ap.add_argument('--write', help='write a markdown report to this file')
    ap.add_argument('--in-process', action='store_true', help='run the server in this process instead of its own')
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        getattr(stream, 'reconfigure', lambda **_: None)(encoding='utf-8', errors='replace')
    from .app import create_server
    from .config import Config
    from .tests.testdb import TestSchema      # a private, empty set of tables in the PostgreSQL named by KM_TEST_DATABASE_URL
    schema = TestSchema()
    try:
        if args.in_process:
            httpd = create_server(Config(**schema.config(jobs_inline=True), quiet=True, register_limit=10_000, demo_mode=False, require_otp=False), port=0)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                result = run(f'http://127.0.0.1:{httpd.server_address[1]}', httpd.app.db, args.buyers, args.farmers, args.bids)
            finally:
                httpd.shutdown()
                httpd.app.close()
        else:
            result = run_separate(schema, args)
        result['serverProcess'] = 'the same process as the load generator' if args.in_process else 'its own process'
    finally:
        schema.drop()
    print(json.dumps(result, indent=2))
    ok = not result['errors'] and not result['invariantViolations'] and result['bidToFarmerScreen']['count'] == result['notificationsExpected']
    if args.write and ok:
        target = Path(args.write)
        old = target.read_text(encoding='utf-8') if target.exists() else ''
        target.write_text(with_page_speed(report(result), old), encoding='utf-8')
        Path(args.write).with_suffix('.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
        print(f'wrote {args.write}')
    print('RESULT:', 'PASS' if ok else 'FAIL')
    raise SystemExit(0 if ok else 1)


if __name__ == '__main__':
    main()
