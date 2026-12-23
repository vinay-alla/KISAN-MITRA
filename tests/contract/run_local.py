"""Boot a throwaway copy of the server and run the contract tests against it.

    python tests/contract/run_local.py              # compare with snapshots.json
    python tests/contract/run_local.py --record     # rewrite snapshots.json from this server

Two passes: one with the AI, price and push services pointed at local stand-ins (stubs.py), one with no keys
at all, so both the success shapes and the "not set up" answers are covered. Nothing leaves this machine and
the database schema it creates is dropped afterwards. Needs PostgreSQL 16 (KM_TEST_DATABASE_URL, see server/tests/testdb.py). Push is covered only if the `cryptography` package is installed.
"""
import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT)]

import stubs      # noqa: E402

# Settings that would change what the server does, cleared so a developer's own environment cannot leak in.
CLEARED = ('ANTHROPIC_API_KEY', 'DATA_GOV_IN_API_KEY', 'KM_VAPID_PUBLIC_KEY', 'KM_VAPID_PRIVATE_KEY', 'KM_VAPID_SUBJECT',
           'KM_PUSH_ALLOWED_HOSTS', 'KM_AI_BASE_URL', 'KM_MANDI_BASE_URL', 'KM_WEATHER_BASE_URL', 'KM_AI_MODEL', 'KM_AI_PER_HOUR',
           'KM_CORS_ORIGIN', 'KM_TRUST_PROXY', 'KM_PROXY_HOPS', 'KM_CLIENT_IP_HEADER', 'KM_FORECAST_PATH', 'KM_FORECAST_MAX_AGE_DAYS', 'KM_ALLOW_SYNTHETIC_FORECAST', 'KM_TOKEN_TTL',
           'KM_MAIL_PROVIDER', 'KM_MAIL_FILE', 'KM_SMTP_HOST', 'KM_SMTP_PORT', 'KM_SMTP_USER', 'KM_SMTP_PASSWORD', 'KM_MAIL_FROM', 'KM_SMS_PROVIDER', 'KM_DEV_SMS', 'KM_SMS_FILE', 'KM_SMS_BASE_URL', 'MSG91_AUTH_KEY', 'MSG91_TEMPLATE_ID', 'KM_REQUIRE_OTP', 'KM_OTP_TTL',
           'KM_OTP_RESEND', 'KM_OTP_PER_PHONE_HOUR', 'KM_OTP_PER_IP_HOUR', 'KM_COOKIE_SECURE', 'KM_KYC_MAX_BYTES',
           'KM_S3_ENDPOINT', 'KM_S3_BUCKET', 'KM_S3_REGION', 'KM_S3_ACCESS_KEY', 'KM_S3_SECRET_KEY', 'KM_RAZORPAY_KEY_ID', 'KM_RAZORPAY_KEY_SECRET',
           'KM_RAZORPAY_WEBHOOK_SECRET', 'KM_RAZORPAY_BASE_URL', 'KM_RAZORPAY_LIVE', 'KM_ADVANCE_PERCENT')


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def wait_for(base, process):
    for _ in range(150):
        if process.poll() is not None:
            raise SystemExit('the server stopped while starting')
        try:
            with urllib.request.urlopen(base + '/api/health', timeout=1):
                return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            time.sleep(0.2)
    raise SystemExit('the server did not answer')


def post(base, path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def make_admin(base, url, schema, sms_file):
    phone, password = '9' + ''.join(secrets.choice('0123456789') for _ in range(9)), secrets.token_urlsafe(12)
    post(base, '/api/auth/otp/request', {'phone': phone, 'purpose': 'signup'})
    code = [json.loads(l)['code'] for l in Path(sms_file).read_text(encoding='utf-8').splitlines() if l.strip() and json.loads(l)['phone'] == phone][-1]
    proof = post(base, '/api/auth/otp/verify', {'phone': phone, 'purpose': 'signup', 'code': code})['proof']
    post(base, '/api/auth/register', {'role': 'farmer', 'fullName': 'Contract Admin', 'phone': phone, 'password': password, 'proof': proof})
    subprocess.run([sys.executable, str(ROOT / 'scripts' / 'make_admin.py'), phone], check=True, stdout=subprocess.DEVNULL,
                   env={**os.environ, 'KM_DATABASE_URL': url, 'KM_DB_SCHEMA': schema})
    return phone, password


def one_pass(name, with_stubs, record, pattern, demo, payments=False):
    env = {k: v for k, v in os.environ.items() if k not in CLEARED and not k.startswith('KM_CONTRACT_')}
    stub = None
    from server.tests.testdb import TestSchema
    private = TestSchema()          # empty tables of its own, so a pass never sees another pass's data
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        port, admin_key = free_port(), secrets.token_urlsafe(18)
        sms_file = str(Path(tmp) / 'sms.jsonl')      # the server's development sender writes each code here, and the tests read it back
        env.update(KM_SMS_PROVIDER='file', KM_DEV_SMS='1', KM_SMS_FILE=sms_file, KM_OTP_RESEND='0', KM_MAIL_PROVIDER='file', KM_MAIL_FILE=str(Path(tmp) / 'mail.jsonl'), KM_OTP_PER_IP_HOUR='100000', KM_OTP_PER_PHONE_HOUR='100000')
        env.update(**private.env(), KM_JOBS_INLINE='1', KM_DEMO_MODE='1' if demo else '0', KM_REGISTER_LIMIT='100000', KM_ADMIN_KEY=admin_key, KM_DATA_KEYS=secrets.token_urlsafe(32),
                   KM_PRICE_CHECK_MINUTES='0', KM_CONTRACT_SWEEP_MINUTES='0', PYTHONIOENCODING='utf-8')
        extra = {}
        s3 = None
        if payments:      # the pass that switches on advance payments and picture storage, against local stand-ins for Razorpay and S3
            stub, stub_url = stubs.start()
            env.update(KM_RAZORPAY_KEY_ID='rzp_test_standin', KM_RAZORPAY_KEY_SECRET='standin_key_secret', KM_RAZORPAY_WEBHOOK_SECRET='standin_webhook_secret',
                       KM_RAZORPAY_BASE_URL=stub_url, KM_ADVANCE_PERCENT='10')
            extra = {'KM_CONTRACT_PAYMENTS': '1', 'KM_CONTRACT_RAZORPAY_KEY_SECRET': 'standin_key_secret', 'KM_CONTRACT_RAZORPAY_WEBHOOK_SECRET': 'standin_webhook_secret'}
            try:
                from server.tests.s3 import StandInS3
                s3 = StandInS3().start()
                env.update({f'KM_{k.upper()}': v for k, v in s3.config().items()})
                extra['KM_CONTRACT_STORAGE'] = '1'
            except ImportError:
                print('note: boto3, Pillow or moto is not installed, so the storage cases are skipped')
        if with_stubs:
            stub, stub_url = stubs.start()
            env.update(ANTHROPIC_API_KEY='stand-in', KM_AI_BASE_URL=stub_url, DATA_GOV_IN_API_KEY='stand-in',
                       KM_MANDI_BASE_URL=stub_url, KM_WEATHER_BASE_URL=stub_url)
            extra = {'KM_CONTRACT_STUBS': '1'}
            try:
                from server.webpush import generate_keys
                vapid_public, vapid_private = generate_keys()
                env.update(KM_VAPID_PUBLIC_KEY=vapid_public, KM_VAPID_PRIVATE_KEY=vapid_private, KM_VAPID_SUBJECT='mailto:contract@example.invalid',
                           KM_PUSH_ALLOWED_HOSTS='127.0.0.1')
                extra['KM_CONTRACT_PUSH_ENDPOINT'] = f'{stub_url}/push'
            except ImportError:
                print('note: `cryptography` is not installed, so push success shapes are skipped')
        log = open(Path(tmp) / 'server.log', 'w', encoding='utf-8')
        server = subprocess.Popen([sys.executable, str(ROOT / 'devserver.py'), str(port)], cwd=ROOT, env=env, stdout=log, stderr=log)
        base = f'http://127.0.0.1:{port}'
        try:
            wait_for(base, server)
            phone, password = make_admin(base, private.url, private.name, sms_file)
            run_env = {**env, **extra, 'KM_CONTRACT_BASE_URL': base, 'KM_CONTRACT_ADMIN_PHONE': phone, 'KM_CONTRACT_ADMIN_PASSWORD': password,
                       'KM_CONTRACT_ADMIN_KEY': admin_key, 'KM_CONTRACT_SMS_FILE': sms_file, 'KM_CONTRACT_MAIL_FILE': env['KM_MAIL_FILE'], 'KM_CONTRACT_DATABASE_URL': private.url, 'KM_CONTRACT_DB_SCHEMA': private.name}
            if record:
                run_env['KM_CONTRACT_RECORD'] = '1'
            print(f'\n== {name} ==', flush=True)
            command = [sys.executable, '-m', 'unittest', 'discover', '-s', str(HERE), '-t', str(HERE)]
            if pattern:
                for part in pattern.split('|'):
                    command += ['-k', part]
            return subprocess.run(command, cwd=ROOT, env=run_env).returncode
        finally:
            server.terminate()
            server.wait(timeout=10)
            log.close()
            if stub:
                stub.shutdown()
            if s3:
                s3.stop()
            private.drop()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--record', action='store_true', help='rewrite snapshots.json')
    parser.add_argument('--add', action='store_true', help='record only cases that have no snapshot yet; every recorded one is still compared')
    parser.add_argument('-k', dest='pattern', help='only tests matching this (not with --record)')
    parser.add_argument('--pass', dest='only', type=int, choices=range(1, 6), help='only this one of the five passes; they share nothing, so several can run at once (not with --record)')
    args = parser.parse_args()
    if args.add:
        args.record = True
    if args.record and (args.pattern or args.only):
        parser.error('--record rewrites the whole file, so it cannot be combined with -k or --pass')
    if args.record and not args.add:
        (HERE / 'snapshots.json').unlink(missing_ok=True)
    # Demo mode on: the built-in sample catalogue is there, which is the contract the app had before P5. Demo mode off: P5's contract.
    passes = [(f'{name}, demo mode {"on" if demo else "off"}', stand_ins, args.pattern, demo, False)
              for demo in (True, False) for name, stand_ins in (('with stand-in services', True), ('with no keys', False))]
    if not args.pattern or 'Payments' in args.pattern or 'Files' in args.pattern:
        passes.append(('with advance payments and picture storage switched on', False, 'Payments|Files', False, True))
    if args.only:
        passes = passes[args.only - 1:args.only]
    failed = 0
    for name, stand_ins, pattern, demo, payments in passes:
        failed |= one_pass(name, stand_ins, args.record, pattern, demo, payments=payments)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
