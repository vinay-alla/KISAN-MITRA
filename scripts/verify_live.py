"""Calls each outside service whose key is in .env, once, the way the app calls it, and says whether it works.

    python scripts/verify_live.py                            # sends no message to anybody
    python scripts/verify_live.py --sms-to 98XXXXXXXX        # also sends one real SMS code to this phone (your own)
    python scripts/verify_live.py --email-to you@example.org # also sends one real email

One line per service:
  pass      the service was called and answered as the app needs
  fail      it was called (or is half set up) and does not work; the reason follows
  not sent  the key is there, but only a real message proves it: use --sms-to or --email-to
  no key    nothing to check

What it does: data.gov.in, reads one page of onion prices. Claude, asks for one word (a few tokens, far less than a cent). Razorpay, makes one
1-rupee order in test mode, which charges nobody; a live key is refused. Email, connects and signs in. S3, writes, reads and deletes one small
object of its own. A key's value is never printed, not even inside an error a service sends back. Exit code 1 if anything failed."""
import argparse
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import ai, envfile, files, ingest, mail, payments, sms  # noqa: E402
from server.config import Config  # noqa: E402

SECRET_SETTINGS = ('mandi_api_key', 'ai_key', 'msg91_auth_key', 'razorpay_key_id', 'razorpay_key_secret', 'razorpay_webhook_secret', 'smtp_password', 's3_access_key', 's3_secret_key')


class Failed(Exception):
    pass


def _missing(settings: dict):
    """Raises when only some of a service's settings are filled in; True when none is."""
    empty = [name for name, value in settings.items() if not value]
    if len(empty) == len(settings):
        return True
    if empty:
        raise Failed(f'also needs {", ".join(empty)}')
    return False


def prices(cfg, args):
    if not cfg.mandi_api_key:
        return 'no key', 'DATA_GOV_IN_API_KEY'
    counters = ingest.Counters()
    rows = ingest._normalise('Onion', 'Maharashtra', ingest.fetch_records(cfg, 'Onion', 'Maharashtra', counters=counters))
    usable = [r for r in rows if r['mandi'] and r['price'] and r['date']]
    if counters.last_error and not rows:
        raise Failed(counters.last_error)
    if not rows:
        raise Failed('the service answered, but with no onion prices for Maharashtra (it may have none yet today: try again later)')
    if not usable:
        raise Failed('the records do not have the fields the app reads (market, modal price, arrival date)')
    return 'pass', f'{len(usable)} price{"" if len(usable) == 1 else "s"} of onion in Maharashtra, for example {usable[0]["mandi"]} {usable[0]["price"]} on {usable[0]["date"]}'


def claude(cfg, args):
    if not cfg.ai_key:
        return 'no key', 'ANTHROPIC_API_KEY'
    answer = ai.request_claude(cfg, {'max_tokens': 16, 'messages': [{'role': 'user', 'content': 'Answer with the word: ok'}]})
    used = answer.get('usage') or {}
    return 'pass', f'{cfg.ai_model} answered, {used.get("input_tokens", 0) + used.get("output_tokens", 0)} tokens used'


def msg91(cfg, args):
    if _missing({'MSG91_AUTH_KEY': cfg.msg91_auth_key, 'MSG91_TEMPLATE_ID': cfg.msg91_template_id}):
        return 'no key', 'MSG91_AUTH_KEY, MSG91_TEMPLATE_ID'
    if not args.sms_to:
        return 'not sent', 'the key is set; add --sms-to <your own phone> to send one real code'
    sms._msg91(cfg, args.sms_to, f'{secrets.randbelow(10 ** 6):06d}')
    return 'pass', 'MSG91 took the message; check that it arrived on the phone'


def razorpay(cfg, args):
    if _missing({'KM_RAZORPAY_KEY_ID': cfg.razorpay_key_id, 'KM_RAZORPAY_KEY_SECRET': cfg.razorpay_key_secret}):
        return 'no key', 'KM_RAZORPAY_KEY_ID, KM_RAZORPAY_KEY_SECRET'
    if not cfg.razorpay_key_id.startswith('rzp_test_'):
        raise Failed('this is a live key (or not a Razorpay key): only test keys, rzp_test_..., are checked')
    order = payments.create_order(cfg, 'verify-live', payments.MIN_PAISE)
    payments.payments_of(cfg, order)
    return 'pass', 'made and read back a 1-rupee test order' + ('' if cfg.razorpay_webhook_secret else '; KM_RAZORPAY_WEBHOOK_SECRET is not set, so webhooks will be refused')


def email(cfg, args):
    if _missing({'KM_SMTP_HOST': cfg.smtp_host, 'KM_MAIL_FROM': cfg.mail_from}):
        return 'no key', 'KM_SMTP_HOST, KM_SMTP_USER, KM_SMTP_PASSWORD, KM_MAIL_FROM'
    if args.email_to:
        mail.deliver(cfg, args.email_to, 'Kisan Mitra test', 'This is a test message from scripts/verify_live.py. Nothing needs to be done.')
        return 'pass', 'the mail server took the message; check that it arrived'
    mail.sign_in(cfg)
    return 'not sent', 'connected, encrypted and signed in; add --email-to <your own address> to send one real message'


def storage(cfg, args):
    if _missing({'KM_S3_BUCKET': cfg.s3_bucket, 'KM_S3_ACCESS_KEY': cfg.s3_access_key, 'KM_S3_SECRET_KEY': cfg.s3_secret_key}):
        return 'no key', 'KM_S3_BUCKET, KM_S3_ACCESS_KEY, KM_S3_SECRET_KEY'
    bucket, key, data = files.S3Backend(cfg), f'verify-live/{secrets.token_urlsafe(12)}', secrets.token_bytes(64)
    bucket.ping()
    bucket.put(key, data, 'application/octet-stream')
    try:
        if bucket.get(key) != data:
            raise Failed('what was read back is not what was written')
    finally:
        bucket.delete(key)
    return 'pass', 'wrote, read back and deleted one object'


CHECKS = [('data.gov.in', prices), ('Claude', claude), ('MSG91', msg91), ('Razorpay', razorpay), ('Email', email), ('S3', storage)]


def _clean(cfg, text: str) -> str:
    for name in SECRET_SETTINGS:
        value = getattr(cfg, name, '')
        if value:
            text = text.replace(value, '***')
    return ' '.join(text.split())[:300]


def main(argv=None, cfg=None) -> int:
    parser = argparse.ArgumentParser(description='Checks each outside service whose key is in .env.')
    parser.add_argument('--sms-to', metavar='PHONE', help='send one real SMS to this 10-digit Indian number')
    parser.add_argument('--email-to', metavar='ADDRESS', help='send one real email to this address')
    args = parser.parse_args(argv)
    if args.sms_to and not (args.sms_to.isdigit() and len(args.sms_to) == 10):
        parser.error('--sms-to takes a 10-digit number, without +91')
    if cfg is None:
        envfile.load()
        cfg = Config()
    failed = False
    for name, check in CHECKS:
        try:
            result, detail = check(cfg, args)
        except Exception as e:
            result, detail = 'fail', str(e) or type(e).__name__
        failed = failed or result == 'fail'
        print(f'{name:<12} {result:<9} {_clean(cfg, detail)}')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
