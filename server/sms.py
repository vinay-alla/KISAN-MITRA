"""Sending a one-time code to a phone.

Providers (KM_SMS_PROVIDER):
- `msg91`: MSG91's Send-OTP API. Written from third-party SDK documentation, NOT YET RUN AGAINST THE REAL SERVICE (no account yet).
  It sends the code we made (so we can store only its hash); the SMS text comes from the DLT-approved template `MSG91_TEMPLATE_ID`.
- `memory`, `console`, `file`: development and test only. They show the code to the developer instead of sending it, so with demo mode
  off they are refused unless KM_DEV_SMS=1 (a deployment that logs its codes would let anyone with the logs sign in as anyone).

The code itself is never written to a log by the real provider, and never returned by the API.
"""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

DEV_PROVIDERS = ('memory', 'console', 'file')
PROVIDERS = ('msg91', *DEV_PROVIDERS)
OUTBOX = []             # what the `memory` provider "sent": {'phone', 'code'}; tests read it


class SmsError(Exception):
    pass


def configured(cfg) -> bool:
    """Whether a code can be sent right now."""
    if cfg.sms_provider == 'msg91':
        return bool(cfg.msg91_auth_key and cfg.msg91_template_id)
    if cfg.sms_provider in DEV_PROVIDERS:
        return bool(cfg.demo_mode or cfg.dev_sms) and (cfg.sms_provider != 'file' or bool(cfg.sms_file))
    return False


def send_code(cfg, phone: str, code: str) -> None:
    """Sends `code` to the 10-digit Indian mobile number `phone`. Raises SmsError if it could not be sent."""
    if not configured(cfg):
        raise SmsError('no SMS provider is set up')
    provider = cfg.sms_provider
    if provider == 'memory':
        OUTBOX.append({'phone': phone, 'code': code})
    elif provider == 'console':
        print(f'[development SMS] code for {phone}: {code}', file=sys.stderr)
    elif provider == 'file':
        with open(cfg.sms_file, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'phone': phone, 'code': code}) + '\n')
    else:
        _msg91(cfg, phone, code)


def _msg91(cfg, phone, code):
    query = urllib.parse.urlencode({'template_id': cfg.msg91_template_id, 'mobile': '91' + phone, 'otp': code,
                                    'otp_expiry': max(1, cfg.otp_ttl_s // 60)})
    req = urllib.request.Request(f'{cfg.sms_base_url}/api/v5/otp?{query}', data=b'{}', method='POST',
                                 headers={'authkey': cfg.msg91_auth_key, 'Content-Type': 'application/json', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # nosec B310
            body = json.loads(resp.read() or b'{}')
    except urllib.error.HTTPError as e:
        raise SmsError(f'the SMS service answered {e.code}') from None
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
        raise SmsError(f'the SMS service could not be reached ({type(e).__name__})') from None
    if not isinstance(body, dict) or body.get('type') != 'success':
        raise SmsError('the SMS service did not accept the message')
