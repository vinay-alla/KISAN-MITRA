"""A rehearsal of real use on this machine: demo mode off, consent required, phone codes, the web server, worker and scheduler all running.

    python scripts/rehearsal.py --database postgresql+psycopg://km@127.0.0.1:5432/km_rehearsal --redis redis://127.0.0.1:6379/1

The database must exist and be empty (the script runs the migrations). It starts its own processes and stops them at the end. Phone codes go to a
temporary file instead of SMS (KM_SMS_PROVIDER=file, development only). A farmer signs up, lists a lot, a buyer signs up and bids while the farmer's
live connection is open, and the sale is taken to the end; then data download and account deletion. Each line is a check; the exit status says if all held.
"""
import argparse
import http.client
import json
import os
import queue
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8820
BASE = f'http://127.0.0.1:{PORT}'
failed = []


def note(what, ok, detail=''):
    print(f'{"ok  " if ok else "FAIL"} {what}' + (f': {detail}' if detail else ''), flush=True)
    if not ok:
        failed.append(what)


def call(method, path, body=None, token=None):
    request = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None, method=method)
    if body is not None:
        request.add_header('Content-Type', 'application/json')
    if token:
        request.add_header('Authorization', f'Bearer {token}')
    try:
        with urllib.request.urlopen(request, timeout=30) as r:
            return r.status, json.loads(r.read() or b'null')
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except ValueError:
            return e.code, None


def code_for(sms_file, phone, seen):
    for _ in range(100):
        lines = sms_file.read_text(encoding='utf-8').splitlines() if sms_file.exists() else []
        mine = [m for m in (json.loads(x) for x in lines if x.strip()) if m['phone'] == phone]
        if len(mine) > seen:
            return mine[-1]['code']
        time.sleep(0.1)
    raise SystemExit(f'no code arrived for {phone}')


class Stream(threading.Thread):
    """The farmer's open page: reads the live event stream and keeps what arrives."""

    def __init__(self, token):
        super().__init__(daemon=True)
        status, data = call('POST', '/api/stream/ticket', {}, token)
        self.ticket = data['ticket']
        self.ready, self.events = threading.Event(), queue.Queue()

    def run(self):
        connection = http.client.HTTPConnection('127.0.0.1', PORT, timeout=60)
        connection.request('GET', f'/api/stream?ticket={self.ticket}')
        response, event = connection.getresponse(), None
        try:
            while True:
                line = response.fp.readline()
                if not line:
                    return
                line = line.decode().rstrip('\r\n')
                if line.startswith('event:'):
                    event = line[6:].strip()
                elif line.startswith('data:'):
                    if event == 'hello':
                        self.ready.set()
                    elif event == 'notification':
                        self.events.put((time.perf_counter(), json.loads(line[5:])))
        except OSError:
            return


def sign_up(sms_file, role, name, phone, policy, **extra):
    status, data = call('POST', '/api/auth/otp/request', {'phone': phone, 'purpose': 'signup'})
    note(f'{role}: a code is sent', status == 200, str(status))
    code = code_for(sms_file, phone[-10:], 0)
    status, data = call('POST', '/api/auth/otp/verify', {'phone': phone, 'purpose': 'signup', 'code': code})
    note(f'{role}: the code is accepted', status == 200, str(status))
    body = {'role': role, 'fullName': name, 'phone': phone, 'password': 'rehearsal-pass-1', 'proof': data['proof'], 'acceptPolicy': policy, **extra}
    status, data = call('POST', '/api/auth/register', body)
    note(f'{role}: the account is made', status == 201, str(status) if status == 201 else json.dumps(data)[:200])
    return data['token']


def story(sms_file):
    status, health = call('GET', '/api/health')
    features = health['features']
    note('demo mode is off, codes and consent are required', not health['demoMode'] and features['otpRequired'] and health['policy']['required'])
    policy = health['policy']['version']

    status, data = call('POST', '/api/auth/register', {'role': 'farmer', 'fullName': 'No Code', 'phone': '9000000009', 'password': 'rehearsal-pass-1', 'acceptPolicy': policy})
    note('sign-up without a phone code is refused', status == 400 and data['error']['code'] == 'phone_not_verified', str(status))
    status, data = call('POST', '/api/auth/login', {'phone': '9876543210', 'password': 'demo123'})
    note('the demo password does not work', status == 401, str(status))

    farmer = sign_up(sms_file, 'farmer', 'Rekha Rehearsal', '9000000001', policy, location='Sinnar, Nashik')
    buyer = sign_up(sms_file, 'buyer', 'Bharat Rehearsal', '9000000002', policy, company='Rehearsal Traders', location='Pune')

    status, data = call('GET', '/api/market/lots', token=buyer)
    note('the marketplace starts empty (no sample listings)', status == 200 and data['lots'] == [], str(data.get('total')))
    status, data = call('GET', '/api/sync', token=farmer)
    text = json.dumps(data)
    note('no sample people or lots in what the farmer is sent', not any(m in text for m in ('Suresh Jadhav', 'AgroFresh', 'LOT-2201', 'Sharma Trading')))

    stream = Stream(farmer)
    stream.start()
    note("the farmer's live connection opens", stream.ready.wait(10))

    status, data = call('POST', '/api/lots', {'crop': 'Onion', 'quantity': 20, 'grade': 'Grade A', 'location': 'Sinnar', 'askingPrice': 2100}, farmer)
    note('the farmer lists a lot', status == 201, str(status))
    lot = data['lot']['id']
    sent = time.perf_counter()
    status, data = call('POST', '/api/offers', {'lotId': lot, 'farmerLotId': lot, 'price': 2000, 'quantity': 20}, buyer)
    note('the buyer bids', status == 201, str(status))
    offer = data['offer']
    try:
        arrived, event = stream.events.get(timeout=10)
        note('the bid reaches the farmer live', True, f'{(arrived - sent) * 1000:.0f} ms')
    except queue.Empty:
        note('the bid reaches the farmer live', False, 'nothing in 10 s')

    status, data = call('POST', f'/api/lots/{lot}/accept', {'optionId': offer['id'], 'offerId': offer['id'], 'buyer': 'Rehearsal Traders', 'rate': 2000}, farmer)
    note('the farmer accepts and an order is made', status == 201, str(status))
    order = data['order']
    note('no advance is asked (payments are off)', order['advance'] is None)
    for stage, who in ((1, farmer), (2, buyer), (3, farmer), (4, farmer)):
        status, data = call('POST', f"/api/orders/{order['id']}/stage", {'stage': stage}, who)
        note(f'order stage {stage}', status == 200, str(status))

    status, data = call('POST', f"/api/orders/{order['id']}/rating", {'stars': 5, 'paidOnTime': True}, farmer)
    note('the farmer rates the buyer', status == 201, str(status))
    status, data = call('POST', '/api/ai/chat', {'message': 'hello'}, farmer)
    note('the assistant says plainly that AI is off', status == 503 and data['error']['code'] == 'ai_disabled', str(status))
    status, data = call('GET', '/api/mandi', token=farmer)
    note('live prices say plainly that they are off', status == 503 and data['error']['code'] == 'mandi_disabled', str(status))

    status, data = call('GET', '/api/me/export', token=farmer)
    note('the farmer downloads their data', status == 200 and data['account']['full_name'] == 'Rekha Rehearsal', str(status))
    status, data = call('DELETE', '/api/me', {'password': 'rehearsal-pass-1'}, farmer)
    note('the farmer deletes the account', status == 200, str(status))
    status, data = call('GET', '/api/auth/me', token=farmer)
    note('the old session is dead', status == 401, str(status))
    status, data = call('GET', f"/api/orders/{order['id']}", token=buyer)
    note("the buyer keeps the finished order", status == 200 and data['order']['stage'] == 4, str(status))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--database', required=True, help='SQLAlchemy URL of an empty database')
    parser.add_argument('--redis', required=True, help='a Redis database nothing else uses')
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix='km-rehearsal-'))
    sms_file = work / 'sms.jsonl'
    env = {**os.environ, 'KM_DATABASE_URL': args.database, 'KM_REDIS_URL': args.redis, 'KM_DEMO_MODE': '0', 'KM_REQUIRE_CONSENT': '1',
           'KM_REQUIRE_OTP': '1', 'KM_SMS_PROVIDER': 'file', 'KM_SMS_FILE': str(sms_file), 'KM_DEV_SMS': '1', 'KM_LOG_FORMAT': 'json',
           'KM_SECRET': secrets.token_urlsafe(48), 'KM_DATA_KEYS': secrets.token_urlsafe(32), 'KM_ADMIN_KEY': '', 'KM_METRICS_TOKEN': '', 'ANTHROPIC_API_KEY': '', 'DATA_GOV_IN_API_KEY': '',
           'PYTHONIOENCODING': 'utf-8'}
    subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], cwd=ROOT, env=env, check=True, capture_output=True)
    processes, logs = [], {}
    try:
        for name, command in (('web', ['devserver.py', str(PORT)]), ('worker', ['-m', 'server.worker']), ('scheduler', ['-m', 'server.scheduler'])):
            logs[name] = work / f'{name}.log'
            with open(logs[name], 'wb') as out:
                processes.append((name, subprocess.Popen([sys.executable, *command], cwd=ROOT, env=env, stdout=out, stderr=out)))
        for _ in range(100):
            try:
                if call('GET', '/readyz')[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(0.2)
        else:
            raise SystemExit('the server never became ready; see ' + str(logs['web']))
        story(sms_file)
        time.sleep(2)
        for name, process in processes:
            note(f'the {name} process is still running', process.poll() is None)
        errors = [line for p in logs.values() for line in p.read_text(encoding='utf-8', errors='replace').splitlines() if '"level": "error"' in line or '"level":"error"' in line or 'Traceback' in line]
        note('no errors in the three logs', not errors, errors[0][:300] if errors else '')
    finally:
        for _name, process in processes:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=20)
    print(f'logs: {work}')
    print('RESULT:', 'PASS' if not failed else 'FAIL: ' + '; '.join(failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
