"""HTTP client, throwaway test data and the record/compare step behind test_contract.py.

Everything goes through the public API of the server at KM_CONTRACT_BASE_URL. The one exception is moving a
forward contract's delivery window into the past (see backdate_contract), which no route can do.
"""
import base64
import functools
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shapes import differences, shape

BASE = os.environ.get('KM_CONTRACT_BASE_URL', '').rstrip('/')
ADMIN_PHONE = os.environ.get('KM_CONTRACT_ADMIN_PHONE', '')
ADMIN_PASSWORD = os.environ.get('KM_CONTRACT_ADMIN_PASSWORD', '')
ADMIN_KEY = os.environ.get('KM_CONTRACT_ADMIN_KEY', '')
DB_URL = os.environ.get('KM_CONTRACT_DATABASE_URL', '')      # the server's PostgreSQL, when we may reach it
DB_SCHEMA = os.environ.get('KM_CONTRACT_DB_SCHEMA', '')
STUBS = os.environ.get('KM_CONTRACT_STUBS') == '1'      # AI, price and push services are the local stand-ins
PAYMENTS = os.environ.get('KM_CONTRACT_PAYMENTS') == '1'      # advance payments are on, against a local stand-in for Razorpay
STORAGE = os.environ.get('KM_CONTRACT_STORAGE') == '1'      # pictures are kept in a local stand-in for S3
RAZORPAY_KEY_SECRET = os.environ.get('KM_CONTRACT_RAZORPAY_KEY_SECRET', '')
RAZORPAY_WEBHOOK_SECRET = os.environ.get('KM_CONTRACT_RAZORPAY_WEBHOOK_SECRET', '')
RECORD = os.environ.get('KM_CONTRACT_RECORD') == '1'
SMS_FILE = os.environ.get('KM_CONTRACT_SMS_FILE', '')      # where the server's development sender writes each code (run_local.py sets it)
MAIL_FILE = os.environ.get('KM_CONTRACT_MAIL_FILE', '')    # the same for email
SNAPSHOTS = Path(__file__).with_name('snapshots.json')

PASSWORD = 'contract-test-1'      # a made-up password for the accounts these tests create
IST = timezone(timedelta(hours=5, minutes=30))
# A 1x1 transparent PNG: a valid image data URL that holds nothing.
IMAGE = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='

_recorded = json.loads(SNAPSHOTS.read_text(encoding='utf-8')) if SNAPSHOTS.exists() else {}
_features = None


def today(offset=0):
    return (datetime.now(IST).date() + timedelta(days=offset)).isoformat()


def uid_text():
    return secrets.token_hex(5)


def one_time_code(secret, half_minutes=0):
    """What an authenticator app shows for this key (RFC 6238), written here again so that it does not lean on the server's own code."""
    digest = hmac.new(base64.b32decode(secret), (int(time.time()) // 30 + half_minutes).to_bytes(8, 'big'), hashlib.sha1).digest()
    at = digest[-1] & 15
    return str((int.from_bytes(digest[at:at + 4], 'big') & 0x7FFFFFFF) % 1_000_000).zfill(6)


class Response:
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body


def request(method, path, body=None, token=None, headers=None, raw=None, query=None):
    url = BASE + urllib.parse.quote(path)
    if query:
        url += '?' + urllib.parse.urlencode(query)
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None and not (headers or {}).get('Content-Type'):
        req.add_header('Content-Type', 'application/json')
    if token:
        req.add_header('Authorization', f'Bearer {token}')
    for name, value in (headers or {}).items():
        req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            status, hdrs, payload = r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        with e:
            status, hdrs, payload = e.code, e.headers, e.read()
    try:
        parsed = json.loads(payload)
    except ValueError:
        parsed = payload.decode('utf-8', 'replace')
    return Response(status, {k.lower(): v for k, v in hdrs.items()}, parsed)


def features():
    global _features
    if _features is None:
        health = request('GET', '/api/health').body
        _features = {**health['features'], 'demoMode': health['demoMode'], 'push': None}
    return _features


def inbox(phone):
    """The codes the server "sent" to this number, oldest first (it writes them to a file instead of sending an SMS)."""
    if not SMS_FILE or not os.path.exists(SMS_FILE):
        return []
    with open(SMS_FILE, encoding='utf-8') as f:
        return [m['code'] for m in map(json.loads, filter(None, (line.strip() for line in f))) if m['phone'] == phone]


def mail_inbox(address):
    """The codes the server "emailed" to this address, oldest first."""
    if not MAIL_FILE or not os.path.exists(MAIL_FILE):
        return []
    with open(MAIL_FILE, encoding='utf-8') as f:
        messages = [json.loads(line) for line in f if line.strip()]
    return [re.search(r'\d{6}', m['body']).group() for m in messages if m['to'] == address]


def get_proof(phone):
    """Asks for a sign-up code, reads it from the inbox and trades it for the proof that registration takes."""
    asked = request('POST', '/api/auth/otp/request', {'phone': phone, 'purpose': 'signup'})
    assert asked.status == 200, asked.body
    done = request('POST', '/api/auth/otp/verify', {'phone': phone, 'purpose': 'signup', 'code': inbox(phone)[-1]})
    assert done.status == 200, done.body
    return done.body['proof']


def demo_only(test):
    """For a case that needs the built-in sample catalogue (pools, trips, providers, buyers, sample prices), which a server with
    demo mode off no longer has (P5). It runs in the demo-mode passes; tests/contract/test_production.py covers the other mode."""
    @functools.wraps(test)
    def run(self, *args, **kwargs):
        if not features()['demoMode']:
            self.skipTest('needs the sample catalogue: demo mode only')
        return test(self, *args, **kwargs)
    return run


def push_enabled(token):
    if features()['push'] is None:
        features()['push'] = request('GET', '/api/push/key', token=token).body['enabled']
    return features()['push']


class User:
    def __init__(self, role, token, profile, phone):
        self.role, self.token, self.id, self.profile, self.phone = role, token, profile['id'], profile, phone


def save_snapshots():
    if RECORD:
        SNAPSHOTS.write_text(json.dumps(_recorded, indent=1, sort_keys=True, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')


class ContractCase(unittest.TestCase):
    """Each test makes its own users and data, so tests do not depend on each other or on run order."""
    maxDiff = None
    _shared = {}
    _recovery = []           # the shared admin's unused recovery codes

    @classmethod
    def setUpClass(cls):
        if not BASE:
            raise unittest.SkipTest('set KM_CONTRACT_BASE_URL (or run tests/contract/run_local.py)')

    # -- the record / compare step --------------------------------------
    def snapshot(self, key, entry):
        if RECORD:
            old = _recorded.get(key)
            if old is None:
                _recorded[key] = entry
                return
        else:
            old = _recorded.get(key)
            if old is None:
                self.fail(f'{key}: no recorded shape. Record against the current server with KM_CONTRACT_RECORD=1.')
        found = differences(old, entry)
        if found:
            self.fail(f'{key} differs from the recorded contract:\n  ' + '\n  '.join(found))

    def check(self, route, who=None, *, case='ok', params=None, query=None, body=None, status=200, focus=None,
              headers=None, raw=None, auth=None):
        """Call `route` ("METHOD /api/path/{id}"), require `status`, then record or compare the shapes.

        `focus` narrows a list that other tests also add to down to the items this test made."""
        method, template = route.split(' ', 1)
        path = template.format(**(params or {}))
        r = request(method, path, body=body, token=who.token if who else None, headers=headers, raw=raw, query=query)
        self.assertEqual(r.status, status, f'{method} {path} -> {r.status} {r.body}')
        out = focus(r.body) if focus else r.body
        response = {'status': r.status, 'type': r.headers.get('content-type', '').split(';')[0],
                    'cacheControl': r.headers.get('cache-control'), 'requestId': 'x-request-id' in r.headers,
                    'body': shape(out)}
        if r.status >= 400:
            response['errorCode'] = r.body['error']['code']
            response['retryAfter'] = 'retry-after' in r.headers
        sent = {'auth': auth or (who.role if who else 'none'), 'query': sorted(query or {}),
                'body': shape(body) if body is not None else None}
        self.snapshot(f'{route} [{case}]', {'request': sent, 'response': response})
        return r.body

    def need(self, method, path, body=None, who=None, status=None, headers=None, query=None):
        """A setup step: must succeed, records nothing."""
        r = request(method, path, body=body, token=who.token if who else None, headers=headers, query=query)
        if status:
            self.assertEqual(r.status, status, f'{method} {path} -> {r.status} {r.body}')
        else:
            self.assertLess(r.status, 300, f'{method} {path} -> {r.status} {r.body}')
        return r.body

    # -- people ----------------------------------------------------------
    def user(self, role='farmer', **extra):
        phone = '9' + ''.join(secrets.choice('0123456789') for _ in range(9))
        body = {'role': role, 'fullName': f'Contract {role.split("_")[0].title()}', 'phone': phone, 'password': PASSWORD,
                'location': 'Nashik, Maharashtra', **extra}
        if features().get('otp'):          # a code first, as a person does; always, so the request has the same shape in every pass
            body['proof'] = get_proof(phone)
        d = self.need('POST', '/api/auth/register', body, status=201)
        return User(role, d['token'], d['user'], phone)

    def farmer(self, **extra):
        return self.user('farmer', **extra)

    def buyer(self, **extra):
        return self.user('buyer', **{'company': f'Buyer {uid_text()}', **extra})

    def operator(self, **extra):
        return self.user('fpo_operator', **{'fpo': f'FPO {uid_text()}', **extra})

    def shared(self, role):
        if role not in self._shared:
            self._shared[role] = getattr(self, {'fpo_operator': 'operator'}.get(role, role))()
        return self._shared[role]

    def admin(self):
        if not (ADMIN_PHONE and ADMIN_PASSWORD):
            self.skipTest('set KM_CONTRACT_ADMIN_PHONE and KM_CONTRACT_ADMIN_PASSWORD (an account with the admin role)')
        if 'admin' not in self._shared:
            d = self.need('POST', '/api/auth/login', {'phone': ADMIN_PHONE, 'password': ADMIN_PASSWORD})
            admin = self._shared['admin'] = User('admin', d['token'], d['user'], ADMIN_PHONE)
            if self.need('GET', '/api/admin/2fa', None, admin)['enabled']:
                self.need('POST', '/api/admin/2fa/verify', {'code': ContractCase._recovery.pop()}, admin)
            else:
                secret = self.need('POST', '/api/admin/2fa/setup', {'password': ADMIN_PASSWORD}, admin)['secret']
                ContractCase._recovery = self.need('POST', '/api/admin/2fa/confirm', {'code': one_time_code(secret)}, admin)['recoveryCodes']
        return self._shared['admin']

    # -- things ----------------------------------------------------------
    def lot(self, farmer, **extra):
        body = {'crop': 'Onion', 'quantity': 20, 'grade': 'Grade A', 'location': 'Nashik', 'askingPrice': 1500, **extra}
        return self.need('POST', '/api/lots', body, farmer)['lot']

    def offer(self, buyer, lot, **extra):
        return self.need('POST', '/api/offers', {'lotId': lot['id'], 'price': 1600, 'quantity': 10, **extra}, buyer)['offer']

    def order(self, farmer=None, buyer=None, stage=0):
        """A lot, a bid on it and the farmer's acceptance; optionally moved on to `stage`."""
        farmer, buyer = farmer or self.farmer(), buyer or self.buyer()
        lot = self.lot(farmer)
        offer = self.offer(buyer, lot)
        order = self.need('POST', f"/api/lots/{lot['id']}/accept", {'optionId': offer['id'], 'offerId': offer['id']}, farmer)['order']
        for step in range(1, stage + 1):
            order = self.need('POST', f"/api/orders/{order['id']}/stage", {'stage': step}, farmer)['order']
        return farmer, buyer, lot, offer, order

    def terms(self, **extra):
        return {'quantity': 15, 'grade': 'Grade A', 'priceType': 'fixed', 'price': 1800,
                'windowStart': today(30), 'windowEnd': today(40), 'note': 'Bagged', **extra}

    def contract(self, farmer=None, buyer=None, accept=False):
        farmer, buyer = farmer or self.farmer(), buyer or self.buyer()
        lot = self.lot(farmer)
        c = self.need('POST', '/api/contracts', {'lotId': lot['id'], **self.terms()}, buyer)['contract']
        if accept:
            c = self.need('POST', f"/api/contracts/{c['id']}/accept", {'version': c['version']}, farmer)['contract']
        return farmer, buyer, c

    def backdate_contract(self, cid, start, end):
        """Move an accepted contract's delivery window. No route can do this; it needs the server's database."""
        if not DB_URL:
            self.skipTest('set KM_CONTRACT_DATABASE_URL (the PostgreSQL the server uses) to reach contract states that need time to pass')
        import psycopg
        url = DB_URL.replace('postgresql+psycopg://', 'postgresql://', 1)
        with psycopg.connect(url, autocommit=True, options=f'-c search_path={DB_SCHEMA}' if DB_SCHEMA else None) as db:
            db.execute('UPDATE contracts SET window_start = %s, window_end = %s WHERE id = %s', (today(start), today(end), cid))

    def database(self, sql, *args):
        """For what no route can do (see backdate_contract)."""
        if not DB_URL:
            self.skipTest('set KM_CONTRACT_DATABASE_URL (the PostgreSQL the server uses)')
        import psycopg
        url = DB_URL.replace('postgresql+psycopg://', 'postgresql://', 1)
        with psycopg.connect(url, autocommit=True, options=f'-c search_path={DB_SCHEMA}' if DB_SCHEMA else None) as db:
            db.execute(sql, args)

    def attach(self, who, kind='pan'):
        """A business verification in production needs a document attached first. Each call sends a different file."""
        import base64
        png = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]) + secrets.token_bytes(24)
        return self.need('POST', '/api/kyc/documents', {'kind': kind, 'filename': 'proof.png', 'data': base64.b64encode(png).decode()}, who, status=201)['document']

    def submit_kyc(self, who, body):
        self.attach(who)
        return self.need('PUT', '/api/kyc', body, who)

    def price(self, mandi=None, crop='Onion', price=1750, day=0):
        mandi = mandi or f'Contract Market {uid_text()}'
        self.need('POST', '/api/admin/mandi-prices',
                  {'records': [{'crop': crop, 'mandi': mandi, 'price': price, 'date': today(day), 'state': 'Maharashtra'}]}, self.admin())
        return mandi

    def chat(self):
        farmer, buyer, lot, offer, order = self.order()
        chat = self.need('POST', '/api/chats', {'orderId': order['id']}, buyer)['chat']
        return farmer, buyer, chat

    def say(self, who, chat, text='Can you bring it on Monday?'):
        return self.need('POST', f"/api/chats/{chat['id']}/messages", {'clientId': uid_text(), 'body': text}, who)

    def history(self):
        """Admin summaries average over the whole database. This makes sure there is something of each kind
        to average, so the shapes do not depend on which tests happened to run first."""
        admin = self.admin()
        self.buyer(), self.operator()
        self.order()
        done = self.grievance(self.farmer())['id']
        self.need('POST', f'/api/admin/grievances/{done}/resolve', {'note': 'Payment was traced and sent.'}, admin)

    def grievance(self, who):
        return self.need('POST', '/api/grievances', {'type': 'Payment delay', 'description': 'Payment has not arrived yet.'}, who)['grievance']


def only(key, field, value):
    """focus= helper: keep just the items of body[key] whose `field` is `value`."""
    def focus(body):
        found = [item for item in body[key] if item[field] == value]
        if not found:
            raise AssertionError(f'no item in {key!r} with {field}={value!r}: {body[key][:3]}')
        return {**body, key: found}
    return focus
