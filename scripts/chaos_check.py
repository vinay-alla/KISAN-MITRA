"""Break the parts one at a time and see what the server does. Run it on a development machine with Docker; it touches nothing else.

    python scripts/chaos_check.py                 # prints what happened, writes docs/CHAOS.md when --write is given
    python scripts/chaos_check.py --write docs/CHAOS.md

It starts its own PostgreSQL 16 (port 55432) and Redis 7 (port 56379) containers, a server on port 8830, and then, in turn:
  1. checks that everything works;
  2. stops Redis, tries the endpoints, starts Redis again, and measures how long the server takes to be ready again, with no restart;
  3. stops PostgreSQL, the same;
  4. kills the server process and starts a new one: sessions and data must still be there;
  5. pauses PostgreSQL (the network still answers, nothing does): requests must come back with an error and not hang for ever.
Each line of the report is a measurement from that run. Expectations are checked and the exit status says whether they held. The containers and the
server are removed at the end. Numbers are from one machine and say nothing about another.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PG, REDIS = 'km-chaos-pg', 'km-chaos-redis'
PG_PORT, REDIS_PORT, SERVER_PORT = 55432, 56379, 8830
BASE = f'http://127.0.0.1:{SERVER_PORT}'
DOCKER = 'docker'


def sh(*args, check=True, timeout=120):
    done = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and done.returncode != 0:
        raise SystemExit(f'{" ".join(args)} failed: {done.stderr.strip()[:300]}')
    return done


def call(method, path, body=None, token=None, timeout=15):
    """(status, parsed body or None, seconds). Never raises: a connection failure is status 0."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        request.add_header('Content-Type', 'application/json')
    if token:
        request.add_header('Authorization', f'Bearer {token}')
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            payload, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        payload, status = e.read(), e.code
    except Exception:
        return 0, None, time.time() - started
    try:
        return status, json.loads(payload), time.time() - started
    except ValueError:
        return status, None, time.time() - started


def wait_ready(seconds=90):
    started = time.time()
    while time.time() - started < seconds:
        if call('GET', '/readyz', timeout=3)[0] == 200:
            return time.time() - started
        time.sleep(0.5)
    return None


class Run:
    def __init__(self):
        self.rows, self.failed = [], []
        self.server = None
        self.env = {**os.environ, 'KM_DATABASE_URL': f'postgresql+psycopg://km@127.0.0.1:{PG_PORT}/kisan_mitra', 'KM_REDIS_URL': f'redis://127.0.0.1:{REDIS_PORT}/0',
                    'KM_DEMO_MODE': '0', 'KM_REQUIRE_OTP': '0', 'KM_REGISTER_LIMIT': '1000', 'KM_JOBS_INLINE': '1', 'KM_LOG_FORMAT': 'json'}

    def note(self, scenario, what, value, expected=None, ok=None):
        ok = True if ok is None else ok
        self.rows.append((scenario, what, value, expected, ok))
        print(f'{"ok  " if ok else "FAIL"} [{scenario}] {what}: {value}' + (f'  (expected {expected})' if expected else ''), flush=True)
        if not ok:
            self.failed.append(f'{scenario}: {what}')

    # ---- setup and teardown
    def start_containers(self):
        for name in (PG, REDIS):
            sh(DOCKER, 'rm', '-f', name, check=False)
        sh(DOCKER, 'run', '-d', '--name', PG, '-p', f'127.0.0.1:{PG_PORT}:5432', '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', '-e', 'POSTGRES_USER=km', '-e', 'POSTGRES_DB=kisan_mitra', 'postgres:16')
        sh(DOCKER, 'run', '-d', '--name', REDIS, '-p', f'127.0.0.1:{REDIS_PORT}:6379', 'redis:7')
        for _ in range(60):
            if sh(DOCKER, 'exec', PG, 'pg_isready', '-U', 'km', '-d', 'kisan_mitra', check=False).returncode == 0 and sh(DOCKER, 'exec', REDIS, 'redis-cli', 'ping', check=False).stdout.strip() == 'PONG':
                time.sleep(2)
                return
            time.sleep(1)
        raise SystemExit('the containers did not become ready')

    def migrate(self):
        subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], cwd=ROOT, env=self.env, check=True, capture_output=True)

    def start_server(self):
        self.log = open(Path(tempfile.gettempdir()) / 'km-chaos-server.log', 'ab')
        self.server = subprocess.Popen([sys.executable, 'devserver.py', str(SERVER_PORT)], cwd=ROOT, env=self.env, stdout=self.log, stderr=self.log)

    def kill_server(self):
        if self.server and self.server.poll() is None:
            self.server.kill()
            self.server.wait(timeout=20)

    def cleanup(self):
        self.kill_server()
        for name in (PG, REDIS):
            sh(DOCKER, 'rm', '-f', name, check=False)

    # ---- scenarios
    def baseline(self):
        t = wait_ready()
        self.note('baseline', 'server ready after start', f'{t:.1f} s' if t is not None else 'never', ok=t is not None)
        if t is None:
            raise SystemExit('the server never became ready; see ' + str(Path(tempfile.gettempdir()) / 'km-chaos-server.log'))
        s, d, _ = call('POST', '/api/auth/register', {'role': 'farmer', 'fullName': 'Chaos Farmer', 'phone': '9000000001', 'password': 'secret1'})
        self.note('baseline', 'sign-up', s, 201, s == 201)
        self.token = d['token']
        s, d, _ = call('POST', '/api/lots', {'crop': 'Onion', 'quantity': 5, 'grade': 'Grade A'}, self.token)
        self.note('baseline', 'create a lot', s, 201, s == 201)
        self.lot = d['lot']['id']
        self.lots = 1

    def outage(self, scenario, container, redis=False):
        sh(DOCKER, 'stop', '-t', '2', container)
        time.sleep(1)
        s, _d, secs = call('GET', '/healthz')
        self.note(scenario, '/healthz while it is down', f'{s} in {secs:.2f} s', 200, s == 200)
        s, d, secs = call('GET', '/readyz', timeout=30)
        self.note(scenario, '/readyz while it is down', f'{s} in {secs:.2f} s', 503, s == 503 and secs < 20)
        s, d, secs = call('GET', '/api/lots', token=self.token, timeout=40)
        if redis:
            self.note(scenario, 'reading lots (needs the database, not Redis)', f'{s} in {secs:.2f} s', 200, s == 200)
            s, d, secs = call('POST', '/api/auth/login', {'phone': '9000000001', 'password': 'secret1'})
            self.note(scenario, 'signing in (rate limits fall back to this process)', f'{s} in {secs:.2f} s', 200, s == 200)
        else:
            body = json.dumps(d)[:120] if d else ''
            self.note(scenario, 'reading lots', f'{s} in {secs:.2f} s', '503 database_unavailable within 30 s, no stack trace', s == 503 and (d or {}).get('error', {}).get('code') == 'database_unavailable' and secs < 30 and 'Traceback' not in body and 'psycopg' not in body)
        sh(DOCKER, 'start', container)
        started = time.time()
        back = wait_ready(120)
        self.note(scenario, 'ready again after the restart, with no restart of the server', f'{back:.1f} s' if back is not None else 'never', 'under 60 s', back is not None and back < 60)
        s, d, _ = call('GET', '/api/lots', token=self.token)
        self.note(scenario, 'every lot made before is still there', f'{s}, {len((d or {}).get("lots", []))} lot(s)', f'status 200, {self.lots} lots', s == 200 and len((d or {}).get('lots', [])) == self.lots)
        s, _d, _ = call('POST', '/api/lots', {'crop': 'Wheat', 'quantity': 2, 'grade': 'Grade A'}, self.token)
        self.note(scenario, 'writing works again', s, 201, s == 201)
        self.lots += 1 if s == 201 else 0
        return time.time() - started

    def server_killed(self):
        self.kill_server()
        s, _d, _ = call('GET', '/healthz', timeout=2)
        self.note('server killed', 'nothing answers', s, 0, s == 0)
        started = time.time()
        self.start_server()
        t = wait_ready(60)
        self.note('server killed', 'a new process is ready', f'{t:.1f} s' if t is not None else 'never', 'under 30 s', t is not None and t < 30)
        s, d, _ = call('GET', '/api/auth/me', token=self.token)
        self.note('server killed', 'the old session still works', s, 200, s == 200)
        s, d, _ = call('GET', '/api/lots', token=self.token)
        self.note('server killed', 'lots are all there', f'{len((d or {}).get("lots", []))}', self.lots, s == 200 and len((d or {}).get('lots', [])) == self.lots)

    def database_frozen(self):
        sh(DOCKER, 'pause', PG)
        s, _d, secs = call('GET', '/api/lots', token=self.token, timeout=90)
        self.note('database frozen', 'a request while nothing answers', f'{s} after {secs:.1f} s', '503 timeout in about 30 s', s == 503 and (_d or {}).get('error', {}).get('code') in ('timeout', 'database_unavailable') and secs < 45)
        s2, _d, secs2 = call('GET', '/healthz', timeout=10)
        self.note('database frozen', '/healthz while the database is frozen', f'{s2} in {secs2:.2f} s', 200, s2 == 200)
        s3, _d, secs3 = call('GET', '/readyz', timeout=20)
        self.note('database frozen', '/readyz while the database is frozen', f'{s3} in {secs3:.2f} s', '503 within 10 s', s3 == 503 and secs3 < 10)
        sh(DOCKER, 'unpause', PG)
        back = wait_ready(90)
        self.note('database frozen', 'ready again after it thaws', f'{back:.1f} s' if back is not None else 'never', 'under 60 s', back is not None and back < 60)
        s, _d, _ = call('GET', '/api/lots', token=self.token)
        self.note('database frozen', 'a request works again', s, 200, s == 200)


def report(rows, failed):
    lines = ['# Chaos check', '',
             f'Run on {time.strftime("%d %B %Y")} by `python scripts/chaos_check.py` (one development machine, PostgreSQL 16 and Redis 7 in Docker, one server process). '
             'Every line is a measurement from that run; the last column says whether it met what the script expected. Other machines and real traffic will differ.', '',
             '| Scenario | What was looked at | Result | Expected | Met |', '|---|---|---|---|---|']
    for scenario, what, value, expected, ok in rows:
        lines.append(f'| {scenario} | {what} | {value} | {expected if expected is not None else ""} | {"yes" if ok else "**NO**"} |')
    lines += ['', f'{len(rows) - len(failed)} of {len(rows)} expectations met.' + (f' Not met: {"; ".join(failed)}.' if failed else ''), '',
              '## What this does not show', '',
              '- One server process. With several, a stopped Redis or PostgreSQL affects all of them the same way, but nothing here measured that.',
              '- The worker and scheduler were not running, so queued jobs and their retry were not exercised (they are tested with a real Redis in `server/tests/test_jobs.py`).',
              '- Outages of seconds to a minute. A day-long outage, a full disk, a slow disk, and a database restore are not covered (the restore is in `scripts/restore_check.py`).',
              '- Nothing about the network between the server and its users, the proxy in front of it, or object storage.']
    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--write', help='write the report to this file (for example docs/CHAOS.md)')
    args = ap.parse_args()
    run = Run()
    try:
        run.start_containers()
        run.migrate()
        run.start_server()
        run.baseline()
        run.outage('Redis stopped', REDIS, redis=True)
        run.outage('PostgreSQL stopped', PG)
        run.server_killed()
        run.database_frozen()
    finally:
        run.cleanup()
    text = report(run.rows, run.failed)
    if args.write:
        Path(args.write).write_text(text, encoding='utf-8')
        print(f'wrote {args.write}')
    print('RESULT:', 'PASS' if not run.failed else 'FAIL: ' + '; '.join(run.failed))
    return 0 if not run.failed else 1


if __name__ == '__main__':
    sys.exit(main())
