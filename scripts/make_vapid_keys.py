"""Prints a new VAPID key pair for Web Push. Run once, keep the private key secret.

    pip install -r requirements-push.txt
    python scripts/make_vapid_keys.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server.webpush import generate_keys   # noqa: E402

public, private = generate_keys()
print('KM_VAPID_PUBLIC_KEY=' + public)
print('KM_VAPID_PRIVATE_KEY=' + private)
print('KM_VAPID_SUBJECT=mailto:you@example.org   # change to a contact address the push service may use')
