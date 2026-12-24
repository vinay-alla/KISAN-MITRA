"""Encrypts single database values (AES-256-GCM), so that a copy of the database alone does not reveal them.

`KM_DATA_KEYS` holds one or more long random keys, separated by commas. The first one encrypts; every one of them can decrypt.
That is how a key is changed: put the new one in front, run `scripts/rotate_data_key.py`, then remove the old one (docs/SECURITY.md).

A stored value reads `enc:v1:<key id>:<nonce and ciphertext>`. It is tied to its column and its owner, so a value copied into
another person's row does not open.
"""
import base64
import hashlib
import os
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PREFIX = 'enc:v1:'
META = 'data_key'


class VaultError(Exception):
    """A value that cannot be opened: its key is missing, or it was changed or moved."""


def _derive(key: str) -> tuple[str, AESGCM]:
    raw = key.encode()
    return hashlib.sha256(b'km-data-key-id|' + raw).hexdigest()[:8], AESGCM(hashlib.sha256(b'km-data-key|' + raw).digest())


def split_keys(value: str) -> list[str]:
    return [k.strip() for k in (value or '').split(',') if k.strip()]


def sealed(value) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


class Vault:
    def __init__(self, keys):
        if not keys:
            raise VaultError('KM_DATA_KEYS is not set.')
        self._keys = [_derive(k) for k in keys]

    @classmethod
    def open(cls, cfg, db):
        """The configured keys. Without any (a demo or a test; a real server refuses to start), one is made and kept in the database.
        A key kept there stays readable after real ones are configured, so nothing written earlier is lost."""
        stored = db.one('SELECT value FROM meta WHERE key = ?', (META,))
        keys = list(cfg.data_keys) + ([stored['value']] if stored else [])
        return cls(keys or [db.get_or_create_meta(META, lambda: secrets.token_urlsafe(32))])

    @property
    def current(self) -> str:
        return self._keys[0][0]

    def key_ids(self) -> set:
        return {kid for kid, _ in self._keys}

    def seal(self, value, column: str, owner) -> str | None:
        """`column` is 'table.column' and `owner` the id of the row's user."""
        if value is None:
            return None
        kid, cipher = self._keys[0]
        nonce = os.urandom(12)
        return f'{PREFIX}{kid}:' + base64.urlsafe_b64encode(nonce + cipher.encrypt(nonce, value.encode(), f'{column}|{owner}'.encode())).decode()

    def unseal(self, value, column: str, owner) -> str | None:
        if value is None:
            return None
        if not sealed(value):
            raise VaultError(f'{column} holds a value that is not encrypted. Run: alembic upgrade head')
        kid, _, body = value[len(PREFIX):].partition(':')
        cipher = dict(self._keys).get(kid)
        if cipher is None:
            raise VaultError(f'{column} was encrypted with key {kid}, which is not in KM_DATA_KEYS.')
        try:
            data = base64.urlsafe_b64decode(body)
            return cipher.decrypt(data[:12], data[12:], f'{column}|{owner}'.encode()).decode()
        except (InvalidTag, ValueError) as e:
            raise VaultError(f'{column} of user {owner} was changed or moved since it was written.') from e


# Every encrypted column: (table, column, the column that names the owner). The rotation script and the start-up check read this.
SEALED = (('admin_totp', 'secret', 'user_id'), ('admin_totp', 'pending', 'user_id'),
          ('kyc_applications', 'pan', 'user_id'), ('kyc_applications', 'gstin', 'user_id'))


def key_use(db) -> dict:
    """{key id: how many stored values need it}."""
    out = {}
    for table, column, _ in SEALED:
        rows = db.all(f"SELECT split_part({column}, ':', 3) AS kid, COUNT(*) AS n FROM {table} WHERE {column} LIKE 'enc:%' GROUP BY 1")      # names are the constants above
        for r in rows:
            out[r['kid']] = out.get(r['kid'], 0) + r['n']
    return out


def missing_keys(db, vault: Vault) -> dict:
    """The part of `key_use` that is not configured. Checked at start-up, before anyone meets a broken page."""
    return {kid: n for kid, n in key_use(db).items() if kid not in vault.key_ids()}


def reseal(db, vault: Vault) -> dict:
    """Encrypts every value again with the first key. Safe to run while the server is up, and to run again. {table.column: how many}."""
    done = {}
    for table, column, owner in SEALED:
        name, n = f'{table}.{column}', 0
        rows = db.all(f"SELECT {owner} AS owner, {column} AS value FROM {table} WHERE {column} LIKE 'enc:%' AND split_part({column}, ':', 3) <> ?", (vault.current,))
        for r in rows:
            fresh = vault.seal(vault.unseal(r['value'], name, r['owner']), name, r['owner'])
            # only if nobody saved a newer value meanwhile
            n += db.write(f'UPDATE {table} SET {column} = ? WHERE {owner} = ? AND {column} = ?', (fresh, r['owner'], r['value'])).rowcount
        done[name] = n
    return done
