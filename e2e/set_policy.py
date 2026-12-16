"""Test helper: pretend the privacy notice changed after this person signed up (their accepted version becomes an old one).

    python e2e/set_policy.py <phone> <schema>

KM_E2E_DATABASE_URL is the database the browser tests use."""
import os
import sys
from urllib.parse import quote

from sqlalchemy import create_engine, text

url = os.environ['KM_E2E_DATABASE_URL']
engine = create_engine(f"{url}{'&' if '?' in url else '?'}options={quote('-c search_path=' + sys.argv[2])}")
with engine.begin() as c:
    n = c.execute(text("UPDATE users SET policy_version = 'an-older-version' WHERE phone = :p"), {'p': sys.argv[1]}).rowcount
assert n == 1, f'no account with that number ({n})'
