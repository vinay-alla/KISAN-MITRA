"""Looks over the settings when a process starts and refuses combinations that would be unsafe or silently do the wrong thing.

A real deployment (demo mode off) must pass every error check; warnings are printed and the process still starts. The test
servers build their own Config and skip this, so tests can use short keys. Run by hand: `python -m server.settings_check`."""
import sys
from urllib.parse import urlparse

from .config import Config

LOCAL_HOSTS = ('localhost', '127.0.0.1', '[::1]')


def check(cfg: Config) -> tuple[list[str], list[str]]:
    """(errors, warnings): plain sentences saying what is wrong and which setting to change."""
    errors, warnings = [], []
    real = not cfg.demo_mode

    # Things that are wrong whatever the mode
    if cfg.cors_origin == '*':
        errors.append('KM_CORS_ORIGIN=* lets any website call the API. Name the one origin that hosts the app, for example https://you.github.io.')
    if any((cfg.s3_bucket, cfg.s3_access_key, cfg.s3_secret_key)) and not cfg.storage_enabled:
        errors.append('Object storage is half set up: KM_S3_BUCKET, KM_S3_ACCESS_KEY and KM_S3_SECRET_KEY are all needed (without them pictures and KYC documents would quietly stay in the database).')
    if bool(cfg.razorpay_key_id) != bool(cfg.razorpay_key_secret):
        errors.append('Razorpay is half set up: KM_RAZORPAY_KEY_ID and KM_RAZORPAY_KEY_SECRET are both needed.')
    if cfg.razorpay_key_id.startswith('rzp_live_') and not cfg.razorpay_live:
        warnings.append('A live Razorpay key is set but KM_RAZORPAY_LIVE is not 1, so online payment stays off.')
    if cfg.razorpay_live and not cfg.razorpay_webhook_secret:
        errors.append('KM_RAZORPAY_LIVE=1 needs KM_RAZORPAY_WEBHOOK_SECRET, so that payments are confirmed by Razorpay and not only by the browser.')
    if len({bool(cfg.vapid_public), bool(cfg.vapid_private), bool(cfg.vapid_subject)}) > 1:
        errors.append('Web Push is half set up: KM_VAPID_PUBLIC_KEY, KM_VAPID_PRIVATE_KEY and KM_VAPID_SUBJECT are all needed.')
    for name, value in (('KM_AI_BASE_URL', cfg.ai_base_url), ('KM_MANDI_BASE_URL', cfg.mandi_base_url), ('KM_WEATHER_BASE_URL', cfg.weather_base_url),
                        ('KM_SMS_BASE_URL', cfg.sms_base_url), ('KM_RAZORPAY_BASE_URL', cfg.razorpay_base_url), ('KM_S3_ENDPOINT', cfg.s3_endpoint)):
        if value and urlparse(value).scheme not in ('http', 'https'):
            errors.append(f'{name} must start with http:// or https:// (the server calls it with a plain HTTP client; other schemes such as file: are refused).')
        elif real and value and urlparse(value).scheme == 'http' and urlparse(value).hostname not in ('localhost', '127.0.0.1'):
            warnings.append(f'{name} is plain http: keys and personal data would travel unencrypted.')
    if cfg.advance_percent < 0 or cfg.advance_percent > 100:
        errors.append('KM_ADVANCE_PERCENT must be between 0 and 100.')

    if real:
        if cfg.admin_key and len(cfg.admin_key) < 24:
            errors.append('KM_ADMIN_KEY is shorter than 24 characters. It is a password for every admin route: use a long random one (python -c "import secrets; print(secrets.token_urlsafe(32))") or unset it.')
        if cfg.secret and len(cfg.secret) < 32:
            errors.append('KM_SECRET is shorter than 32 characters. Use a long random one, or unset it and the server makes and keeps its own.')
        if not cfg.data_keys:
            errors.append('KM_DATA_KEYS is not set. It encrypts PAN, GSTIN and authenticator keys in the database: python -c "import secrets; print(secrets.token_urlsafe(32))". Keep a copy away from the database backups: without it those values cannot be read again.')
        elif min(map(len, cfg.data_keys)) < 32:
            errors.append('A key in KM_DATA_KEYS is shorter than 32 characters. Use long random ones: python -c "import secrets; print(secrets.token_urlsafe(32))".')
        if cfg.dev_sms:
            warnings.append('KM_DEV_SMS=1 sends phone codes to a file or the console; it is for development and test servers only.')
        if cfg.allow_synthetic_forecast:
            warnings.append('KM_ALLOW_SYNTHETIC_FORECAST=1 shows forecasts made from synthetic data; it is for development only.')
        if cfg.cors_origin and urlparse(cfg.cors_origin).scheme != 'https' and urlparse(cfg.cors_origin).hostname not in ('localhost', '127.0.0.1'):
            warnings.append(f'KM_CORS_ORIGIN ({cfg.cors_origin}) is not https: browsers on that origin send their sessions in the clear.')
        if cfg.require_otp and not cfg.sms_provider:
            warnings.append('Sign-up needs a phone code but KM_SMS_PROVIDER is not set, so nobody can register.')
        if cfg.sms_provider == 'msg91' and not (cfg.msg91_auth_key and cfg.msg91_template_id):
            errors.append('KM_SMS_PROVIDER=msg91 needs MSG91_AUTH_KEY and MSG91_TEMPLATE_ID.')
        if cfg.mail_provider == 'smtp' and not (cfg.smtp_host and cfg.mail_from):
            errors.append('KM_MAIL_PROVIDER=smtp needs KM_SMTP_HOST and KM_MAIL_FROM.')
        if cfg.smtp_user and not cfg.smtp_password:
            errors.append('KM_SMTP_USER is set without KM_SMTP_PASSWORD.')
        if not cfg.require_admin_2fa:
            warnings.append('KM_REQUIRE_ADMIN_2FA=0: an admin account is protected by its password alone.')
        if cfg.metrics_token and len(cfg.metrics_token) < 24:
            errors.append('KM_METRICS_TOKEN is shorter than 24 characters. Use a long random one, or unset it to switch /metrics off.')
        if cfg.payments_enabled and not cfg.razorpay_webhook_secret:
            warnings.append('Online payment is on without KM_RAZORPAY_WEBHOOK_SECRET: payments are confirmed only by the browser or the periodic check, never by Razorpay telling us.')
        if not cfg.trust_proxy:
            warnings.append('KM_TRUST_PROXY is off. Behind a reverse proxy (Render, Caddy, nginx) every visitor then looks like the proxy, which breaks per-address limits; turn it on there and set KM_PROXY_HOPS or KM_CLIENT_IP_HEADER.')
        if not (cfg.cookie_secure or cfg.trust_proxy):
            warnings.append('Session cookies get the Secure flag only when the request arrives over HTTPS. Set KM_COOKIE_SECURE=1 if TLS ends at a proxy that does not send X-Forwarded-Proto.')
        if not cfg.require_consent:
            warnings.append('KM_REQUIRE_CONSENT is off: people can register without accepting the privacy notice and terms, and nobody is asked again when they change.')
        if cfg.log_format != 'json':
            warnings.append('KM_LOG_FORMAT is not json: log lines are plain text (they cannot be searched by request id or route).')
        if not cfg.mandi_api_key:
            warnings.append('DATA_GOV_IN_API_KEY is not set: no prices will be ingested, and the market pages will say there is no recent data.')
    else:
        if cfg.payments_enabled or cfg.storage_enabled:
            warnings.append('Demo mode is on with payments or object storage configured. The demo accounts are shared by every visitor; use demo mode only for the public demo.')
    return errors, warnings


def enforce(cfg: Config, who='server'):
    """Raises SystemExit listing every error; prints the warnings. Call once, at process start."""
    errors, warnings = check(cfg)
    if not cfg.quiet:
        for w in warnings:
            print(f'{who}: warning: {w}', file=sys.stderr)
    if errors:
        raise SystemExit(f'{who}: the settings are not safe to start with:\n' + '\n'.join(f'  - {e}' for e in errors))


def main():
    cfg = Config()
    errors, warnings = check(cfg)
    for w in warnings:
        print('warning:', w)
    for e in errors:
        print('ERROR:', e)
    print(f'{len(errors)} error(s), {len(warnings)} warning(s)')
    return 1 if errors else 0


if __name__ == '__main__':
    raise SystemExit(main())
