"""Web Push: VAPID (RFC 8292) and encrypted payloads (RFC 8291, aes128gcm).

The rest of the server is standard library only. Elliptic-curve and AES-GCM code is not something to write
by hand, so push alone needs the `cryptography` package (requirements-push.txt). Without it, or without
the three KM_VAPID_* settings, push is simply switched off and everything else works.
"""
import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

# The browser chooses the push service, but the address arrives from the client, so only the known services
# are ever contacted. Anything else would let a user make this server call arbitrary URLs.
DEFAULT_HOSTS = ('fcm.googleapis.com', 'push.services.mozilla.com', 'notify.windows.com', 'push.apple.com')
LOOPBACK = ('127.0.0.1', 'localhost')
RECORD_SIZE = 4096
MAX_PAYLOAD = 3000


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def _crypto():
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, utils
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return hashes, serialization, ec, utils, AESGCM


def available() -> bool:
    try:
        _crypto()
        return True
    except ImportError:
        return False


def enabled(cfg) -> bool:
    return bool(cfg.vapid_public and cfg.vapid_private and cfg.vapid_subject) and available()


def generate_keys():
    """(public, private) as base64url, the form the browser and the environment variables use."""
    _, serialization, ec, _, _ = _crypto()
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return b64(public), b64(key.private_numbers().private_value.to_bytes(32, 'big'))


def valid_endpoint(cfg, endpoint) -> bool:
    if not isinstance(endpoint, str) or not 10 <= len(endpoint) <= 600:
        return False
    try:
        url = urllib.parse.urlparse(endpoint)
        port = url.port
    except ValueError:
        return False
    host = (url.hostname or '').lower()
    if url.username or url.password or not any(host == h or host.endswith('.' + h) for h in cfg.push_allowed_hosts):
        return False
    if host in LOOPBACK:              # only reachable when a test or developer lists it explicitly
        return url.scheme in ('http', 'https')
    return url.scheme == 'https' and port in (None, 443)


def valid_keys(p256dh, auth) -> bool:
    try:
        public, secret = unb64(p256dh), unb64(auth)
        if len(public) != 65 or public[0] != 4 or len(secret) != 16:
            return False
        if available():
            _, _, ec, _, _ = _crypto()
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public)
        return True
    except Exception:
        return False


def _hmac(key, data):
    return hmac.new(key, data, hashlib.sha256).digest()


def encrypt(payload: bytes, p256dh: str, auth: str, *, ephemeral=None, salt=None) -> bytes:
    """The request body: only the subscribing browser can read it; the push service cannot."""
    _, serialization, ec, _, AESGCM = _crypto()
    point = (serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    receiver = unb64(p256dh)
    sender = ephemeral or ec.generate_private_key(ec.SECP256R1())
    sender_public = sender.public_key().public_bytes(*point)
    shared = sender.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), receiver))
    ikm = _hmac(_hmac(unb64(auth), shared), b'WebPush: info\x00' + receiver + sender_public + b'\x01')
    salt = salt or os.urandom(16)
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b'Content-Encoding: aes128gcm\x00\x01')[:16]
    nonce = _hmac(prk, b'Content-Encoding: nonce\x00\x01')[:12]
    sealed = AESGCM(cek).encrypt(nonce, payload + b'\x02', None)
    return salt + RECORD_SIZE.to_bytes(4, 'big') + bytes([len(sender_public)]) + sender_public + sealed


def vapid_header(cfg, endpoint, now=None) -> str:
    hashes, _, ec, utils, _ = _crypto()
    url = urllib.parse.urlparse(endpoint)
    claims = {'aud': f'{url.scheme}://{url.netloc}', 'exp': int(now or time.time()) + 12 * 3600, 'sub': cfg.vapid_subject}
    signing = b64(b'{"typ":"JWT","alg":"ES256"}') + '.' + b64(json.dumps(claims, separators=(',', ':')).encode())
    key = ec.derive_private_key(int.from_bytes(unb64(cfg.vapid_private), 'big'), ec.SECP256R1())
    r, s = utils.decode_dss_signature(key.sign(signing.encode(), ec.ECDSA(hashes.SHA256())))
    token = signing + '.' + b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))
    return f'vapid t={token}, k={cfg.vapid_public}'


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):      # a redirect would escape the host allow-list
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def send(cfg, subscription, message: dict, timeout=8) -> int:
    """HTTP status from the push service; 0 when it could not be reached or the subscription is unusable."""
    endpoint = subscription['endpoint']
    if not valid_endpoint(cfg, endpoint):
        return 0
    payload = json.dumps(message, ensure_ascii=False).encode()
    if len(payload) > MAX_PAYLOAD:
        raise ValueError('push payload too large')
    try:
        body = encrypt(payload, subscription['p256dh'], subscription['auth'])
        request = urllib.request.Request(endpoint, data=body, method='POST', headers={
            'Authorization': vapid_header(cfg, endpoint), 'Content-Encoding': 'aes128gcm', 'Content-Type': 'application/octet-stream',
            'TTL': str(24 * 3600), 'Urgency': 'high'})
        with _OPENER.open(request, timeout=timeout) as response:
            return response.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0
