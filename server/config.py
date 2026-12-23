"""Runtime configuration, read from environment variables (see docs/API.md)."""
import os
from pathlib import Path

from .vault import split_keys

ROOT = Path(__file__).resolve().parent.parent


def database_url(raw: str) -> str:
    """A hosting platform hands out postgres://... or postgresql://...; SQLAlchemy needs to be told to use psycopg 3."""
    raw = (raw or '').strip()
    for plain in ('postgres://', 'postgresql://'):
        if raw.startswith(plain):
            return 'postgresql+psycopg://' + raw[len(plain):]
    return raw


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    return default if raw is None else raw.strip().lower() in ('1', 'true', 'yes', 'on')


class Config:
    def __init__(self, **overrides):
        env = os.environ.get
        # PostgreSQL 16. The password, if there is one, belongs in the URL in the environment, never in the repository.
        self.database_url = database_url(overrides.get('database_url') or env('KM_DATABASE_URL') or '')
        self.db_schema = overrides.get('db_schema') or env('KM_DB_SCHEMA') or None     # tests give each class its own schema
        self.db_pool = int(overrides.get('db_pool') or env('KM_DB_POOL') or 10)         # connections kept open; up to 3x more under load
        # Redis 7: live events, rate limits, caches and the job queue. Required, like the database. The password, if any, goes in the URL.
        self.redis_url = (overrides.get('redis_url') or env('KM_REDIS_URL') or '').strip()
        self.redis_prefix = overrides.get('redis_prefix') or env('KM_REDIS_PREFIX') or 'km:'    # tests give each class its own
        self.jobs_inline = overrides.get('jobs_inline', _flag('KM_JOBS_INLINE', False))         # run queued jobs at once (tests, one-box setups)
        self.notification_keep_days = int(overrides.get('notification_keep_days') or env('KM_NOTIFICATION_KEEP_DAYS') or 90)
        self.audit_keep_days = int(overrides.get('audit_keep_days') or env('KM_AUDIT_KEEP_DAYS') or 365)                  # the action log
        self.deleted_chat_keep_days = int(overrides.get('deleted_chat_keep_days') or env('KM_DELETED_CHAT_KEEP_DAYS') or 365)      # chat text of an account that was deleted
        # The privacy notice and terms in force (js/pages/legal.js). Raise it when their meaning changes: everybody is asked again.
        # With KM_REQUIRE_CONSENT=1 sign-up needs the box ticked and a signed-in person who has not accepted this version can only read, accept, sign out or delete the account.
        self.policy_version = overrides.get('policy_version') or env('KM_POLICY_VERSION') or '2026-12-draft'
        self.require_consent = overrides.get('require_consent', _flag('KM_REQUIRE_CONSENT', False))
        # 'json': one JSON object per line on standard error (see server/obs.py). /metrics needs this token; without one it does not exist.
        self.export_per_hour = int(overrides.get('export_per_hour') or env('KM_EXPORT_PER_HOUR') or 5)
        self.request_timeout_s = int(overrides.get('request_timeout_s') or env('KM_REQUEST_TIMEOUT') or 30)       # seconds before a request is answered with 503 (the AI routes get four times as long)
        self.log_error_detail = overrides.get('log_error_detail', _flag('KM_LOG_ERROR_DETAIL', False))
        self.log_format = (overrides.get('log_format') or env('KM_LOG_FORMAT') or 'text').strip().lower()
        self.metrics_token = (overrides.get('metrics_token', env('KM_METRICS_TOKEN', '')) or '').strip()
        self.secret = overrides.get('secret') or env('KM_SECRET') or None   # else generated + persisted
        self.token_ttl_s = int(overrides.get('token_ttl_s') or env('KM_TOKEN_TTL') or 7 * 24 * 3600)
        self.cors_origin = overrides.get('cors_origin', env('KM_CORS_ORIGIN', '')) or ''
        self.admin_key = overrides.get('admin_key', env('KM_ADMIN_KEY', '')) or ''
        # Demo mode lets a user advance their own grievance status (there is no support desk in the
        # prototype) and seeds the demo accounts. Switch it off in any real deployment.
        self.demo_mode = overrides.get('demo_mode', _flag('KM_DEMO_MODE', True))
        # Admins show a code from an authenticator app after their password (routes_second_factor.py), again after this many hours.
        self.require_admin_2fa = overrides.get('require_admin_2fa', _flag('KM_REQUIRE_ADMIN_2FA', not self.demo_mode))
        self.admin_2fa_hours = max(1, int(overrides.get('admin_2fa_hours') or env('KM_ADMIN_2FA_HOURS') or 12))
        # Encrypts authenticator keys, PAN and GSTIN in the database (vault.py): the first key writes, all of them read.
        self.data_keys = tuple(overrides.get('data_keys') or split_keys(env('KM_DATA_KEYS', '')))
        self.serve_static = overrides.get('serve_static', True)
        self.mandi_api_key = overrides.get('mandi_api_key', env('DATA_GOV_IN_API_KEY', '')).strip()
        self.max_body = int(overrides.get('max_body') or 2 * 1024 * 1024)
        self.login_attempts = int(overrides.get('login_attempts') or 5)       # failures allowed ...
        self.login_window_s = int(overrides.get('login_window_s') or 300)     # ... per this window
        self.register_limit = int(overrides.get('register_limit') or env('KM_REGISTER_LIMIT') or 10)      # sign-ups per hour per address
        # Behind a reverse proxy (Caddy/nginx/Render) the socket peer is the proxy; trust its headers
        # only when explicitly told to, otherwise clients could spoof their IP to dodge rate limits.
        self.trust_proxy = overrides.get('trust_proxy', _flag('KM_TRUST_PROXY', False))
        # Where the proxy puts the caller's address: a header it always overwrites, or else the
        # X-Forwarded-For entry this many places from the end (one for each proxy in front).
        self.client_ip_header = (overrides.get('client_ip_header', env('KM_CLIENT_IP_HEADER', '')) or '').strip()
        self.proxy_hops = max(1, int(overrides.get('proxy_hops') or env('KM_PROXY_HOPS') or 1))
        # AI assistant + vision grading (Anthropic Messages API). Disabled unless a key is provided.
        self.ai_key = (overrides.get('ai_key', env('ANTHROPIC_API_KEY', '')) or '').strip()
        self.ai_model = overrides.get('ai_model') or env('KM_AI_MODEL') or 'claude-haiku-5-5'
        self.ai_base_url = (overrides.get('ai_base_url') or env('KM_AI_BASE_URL') or 'https://api.anthropic.com').rstrip('/')
        self.ai_per_hour = int(overrides.get('ai_per_hour') or env('KM_AI_PER_HOUR') or 30)
        self.ai_timeout_s = int(overrides.get('ai_timeout_s') or env('KM_AI_TIMEOUT') or 25)
        # Precomputed price forecasts (written by ml/train_forecast.py); older data than this is "stale".
        self.forecast_path = Path(overrides.get('forecast_path') or env('KM_FORECAST_PATH') or ROOT / 'server' / 'forecasts.json')
        self.forecast_max_age_days = int(overrides.get('forecast_max_age_days') or env('KM_FORECAST_MAX_AGE_DAYS') or 7)
        self.allow_synthetic_forecast = overrides.get('allow_synthetic_forecast', _flag('KM_ALLOW_SYNTHETIC_FORECAST', False))   # development only
        # Assistant tool loop: outside services and hard limits.
        self.weather_base_url = (overrides.get('weather_base_url') or env('KM_WEATHER_BASE_URL') or 'https://api.open-meteo.com').rstrip('/')
        self.mandi_base_url = (overrides.get('mandi_base_url') or env('KM_MANDI_BASE_URL') or 'https://api.data.gov.in').rstrip('/')
        # Prices older than this many days are "no recent data": never shown as current, never fed to an alert or an estimate.
        self.price_max_age_days = int(overrides.get('price_max_age_days') or env('KM_PRICE_MAX_AGE_DAYS') or 3)
        self.ingest_states = tuple(overrides.get('ingest_states') or [s.strip() for s in (env('KM_INGEST_STATES') or 'Maharashtra').split(',') if s.strip()])
        self.tool_timeout_s = int(overrides.get('tool_timeout_s') or env('KM_TOOL_TIMEOUT') or 6)
        self.ai_max_steps = int(overrides.get('ai_max_steps') or env('KM_AI_MAX_STEPS') or 5)           # model calls per question
        self.ai_deadline_s = int(overrides.get('ai_deadline_s') or env('KM_AI_DEADLINE') or 60)
        # How often the shared demo accounts are reset to their starting state (hours; 0 = never).
        self.demo_reset_hours = float(overrides.get('demo_reset_hours', env('KM_DEMO_RESET_HOURS') or 24))
        # Price alerts: how often to check (minutes, 0 = never in the background).
        self.price_check_minutes = float(overrides['price_check_minutes'] if 'price_check_minutes' in overrides else env('KM_PRICE_CHECK_MINUTES') or 180)
        # Forward contracts: how often to expire offers and open delivery windows in the background
        # (minutes, 0 = only when someone looks).
        self.contract_sweep_minutes = float(overrides['contract_sweep_minutes'] if 'contract_sweep_minutes' in overrides else env('KM_CONTRACT_SWEEP_MINUTES') or 60)
        # Web Push (see server/webpush.py). All three are needed; the private key is a secret.
        self.vapid_public = (overrides.get('vapid_public', env('KM_VAPID_PUBLIC_KEY', '')) or '').strip()
        self.vapid_private = (overrides.get('vapid_private', env('KM_VAPID_PRIVATE_KEY', '')) or '').strip()
        self.vapid_subject = (overrides.get('vapid_subject', env('KM_VAPID_SUBJECT', '')) or '').strip()
        extra_hosts = [h.strip().lower() for h in env('KM_PUSH_ALLOWED_HOSTS', '').split(',') if h.strip()]
        self.push_allowed_hosts = tuple(overrides.get('push_allowed_hosts') or ()) or (
            'fcm.googleapis.com', 'push.services.mozilla.com', 'notify.windows.com', 'push.apple.com', *extra_hosts)
        # Phone one-time codes. A real sender is needed (MSG91). `memory`, `console` and `file` only show the code to a developer, so
        # they are refused with demo mode off unless KM_DEV_SMS=1 says this is a development or test server.
        self.sms_provider = (overrides.get('sms_provider', env('KM_SMS_PROVIDER', '')) or '').strip().lower()
        self.dev_sms = overrides.get('dev_sms', _flag('KM_DEV_SMS', False))
        self.sms_file = overrides.get('sms_file') or env('KM_SMS_FILE') or ''
        self.sms_base_url = (overrides.get('sms_base_url') or env('KM_SMS_BASE_URL') or 'https://control.msg91.com').rstrip('/')
        self.msg91_auth_key = (overrides.get('msg91_auth_key', env('MSG91_AUTH_KEY', '')) or '').strip()
        self.msg91_template_id = (overrides.get('msg91_template_id', env('MSG91_TEMPLATE_ID', '')) or '').strip()
        # Sign-up needs a verified phone unless demo mode is on (a visitor to the demo has no phone to verify).
        # email, only as a fallback for sign-in codes (see mail.py)
        self.mail_provider = (overrides.get('mail_provider', env('KM_MAIL_PROVIDER', '')) or '').strip().lower()
        self.smtp_host = overrides.get('smtp_host') or env('KM_SMTP_HOST') or ''
        self.smtp_port = int(overrides.get('smtp_port') or env('KM_SMTP_PORT') or 587)
        self.smtp_user = overrides.get('smtp_user') or env('KM_SMTP_USER') or ''
        self.smtp_password = overrides.get('smtp_password') or env('KM_SMTP_PASSWORD') or ''
        self.mail_from = overrides.get('mail_from') or env('KM_MAIL_FROM') or ''
        self.mail_file = overrides.get('mail_file') or env('KM_MAIL_FILE') or ''
        self.require_otp = overrides.get('require_otp', _flag('KM_REQUIRE_OTP', not self.demo_mode))
        self.otp_ttl_s = int(overrides.get('otp_ttl_s') or env('KM_OTP_TTL') or 300)
        self.otp_max_attempts = int(overrides.get('otp_max_attempts') or 5)
        self.otp_resend_s = int(overrides.get('otp_resend_s') if overrides.get('otp_resend_s') is not None else env('KM_OTP_RESEND') or 30)
        self.otp_per_phone_hour = int(overrides.get('otp_per_phone_hour') or env('KM_OTP_PER_PHONE_HOUR') or 5)
        self.otp_per_ip_hour = int(overrides.get('otp_per_ip_hour') or env('KM_OTP_PER_IP_HOUR') or 20)
        # Session cookie: `Secure` when the request came over HTTPS (or always when KM_COOKIE_SECURE=1).
        self.cookie_secure = overrides.get('cookie_secure', _flag('KM_COOKIE_SECURE', False))
        # Object storage (S3 or anything speaking its API, see server/files.py). Without a bucket and keys, photos and documents stay in the database.
        self.s3_endpoint = (overrides.get('s3_endpoint', env('KM_S3_ENDPOINT', '')) or '').strip().rstrip('/')       # empty = Amazon S3
        self.s3_bucket = (overrides.get('s3_bucket', env('KM_S3_BUCKET', '')) or '').strip()
        self.s3_region = (overrides.get('s3_region', env('KM_S3_REGION', '')) or 'ap-south-1').strip()
        self.s3_access_key = (overrides.get('s3_access_key', env('KM_S3_ACCESS_KEY', '')) or '').strip()
        self.s3_secret_key = (overrides.get('s3_secret_key', env('KM_S3_SECRET_KEY', '')) or '').strip()
        self.image_max_edge = int(overrides.get('image_max_edge') or env('KM_IMAGE_MAX_EDGE') or 1280)          # longest side, pixels
        self.kyc_image_max_edge = int(overrides.get('kyc_image_max_edge') or env('KM_KYC_IMAGE_MAX_EDGE') or 2000)                              # a scan must stay readable
        self.storage_enabled = bool(self.s3_bucket and self.s3_access_key and self.s3_secret_key)
        self.file_url_ttl_s = int(overrides.get('file_url_ttl_s') or env('KM_FILE_URL_TTL') or 3600)
        self.file_orphan_minutes = int(overrides.get('file_orphan_minutes') or env('KM_FILE_ORPHAN_MINUTES') or 60)
        # Web push goes through the outbox (server/outbox.py): this many tries, then the message is set aside as dead.
        self.outbox_max_attempts = int(overrides.get('outbox_max_attempts') or env('KM_OUTBOX_MAX_ATTEMPTS') or 6)
        # Razorpay (server/payments.py). Test keys (rzp_test_...) only, unless KM_RAZORPAY_LIVE=1. No keys: no online payment.
        self.razorpay_key_id = (overrides.get('razorpay_key_id', env('KM_RAZORPAY_KEY_ID', '')) or '').strip()
        self.razorpay_key_secret = (overrides.get('razorpay_key_secret', env('KM_RAZORPAY_KEY_SECRET', '')) or '').strip()
        self.razorpay_webhook_secret = (overrides.get('razorpay_webhook_secret', env('KM_RAZORPAY_WEBHOOK_SECRET', '')) or '').strip()
        self.razorpay_base_url = (overrides.get('razorpay_base_url') or env('KM_RAZORPAY_BASE_URL') or 'https://api.razorpay.com').rstrip('/')
        self.razorpay_live = overrides.get('razorpay_live', _flag('KM_RAZORPAY_LIVE', False))
        # Online payment needs both keys, and live keys (rzp_live_...) are refused unless KM_RAZORPAY_LIVE=1: P7 is test mode only.
        self.payments_enabled = bool(self.razorpay_key_id and self.razorpay_key_secret) and (self.razorpay_live or not self.razorpay_key_id.startswith('rzp_live_'))
        self.advance_percent = float(overrides.get('advance_percent') if overrides.get('advance_percent') is not None else env('KM_ADVANCE_PERCENT') or 10)
        # KYC documents: at most this many bytes each.
        self.kyc_max_bytes = int(overrides.get('kyc_max_bytes') or env('KM_KYC_MAX_BYTES') or 1_000_000)
        self.kyc_max_documents = int(overrides.get('kyc_max_documents') or 6)
        self.quiet = overrides.get('quiet', False)
