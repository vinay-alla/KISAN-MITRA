"""PAN and GSTIN are stored encrypted (server/vault.py): existing rows are encrypted, and the database refuses readable ones from now on

Needs KM_DATA_KEYS when there are rows to encrypt. Afterwards the old, readable values are still in the table's dead rows until
PostgreSQL reuses the space, and in every backup taken before: see "Encrypted values" in docs/SECURITY.md.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-23
"""
import os
import secrets

from alembic import context, op
import sqlalchemy as sa

from server.vault import META, PREFIX, Vault, split_keys

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None

COLUMNS = ('pan', 'gstin')


def _vault(conn) -> Vault:
    """The same keys the server will use: KM_DATA_KEYS, then one already kept in the database. Only a demo may have one made for it."""
    keys = split_keys(os.environ.get('KM_DATA_KEYS', ''))
    stored = conn.execute(sa.text('SELECT value FROM meta WHERE key = :k'), {'k': META}).scalar()
    keys += [stored] if stored else []
    if not keys and os.environ.get('KM_DEMO_MODE', '').strip().lower() in ('1', 'true', 'yes', 'on'):
        keys = [secrets.token_urlsafe(32)]
        conn.execute(sa.text('INSERT INTO meta(key, value) VALUES (:k, :v)'), {'k': META, 'v': keys[0]})
    if not keys:
        raise SystemExit('KM_DATA_KEYS is not set, and this database holds PAN or GSTIN numbers to encrypt. Nothing was changed. Make a key with\n'
                         '    python -c "import secrets; print(secrets.token_urlsafe(32))"\n'
                         'put it in the environment of the server as KM_DATA_KEYS, keep a copy away from the database backups, and run this again.')
    return Vault(keys)


def _each(conn, change):
    rows = conn.execute(sa.text('SELECT user_id, pan, gstin FROM kyc_applications WHERE pan IS NOT NULL OR gstin IS NOT NULL')).mappings().all()
    vault = _vault(conn) if rows else None
    for row in rows:
        conn.execute(sa.text('UPDATE kyc_applications SET pan = :pan, gstin = :gstin WHERE user_id = :uid'),
                     {'uid': row['user_id'], **{c: change(vault, row[c], f'kyc_applications.{c}', row['user_id']) for c in COLUMNS}})


def upgrade() -> None:
    if not context.is_offline_mode():          # as an SQL script (--sql) nothing can be encrypted: the rules below then stop it if there are rows
        _each(op.get_bind(), lambda vault, value, column, uid: vault.seal(value, column, uid))
    for column in COLUMNS:
        op.create_check_constraint(op.f(f'ck_kyc_applications_{column}_encrypted'), 'kyc_applications', f"{column} LIKE '{PREFIX}%'")


def downgrade() -> None:
    for column in COLUMNS:
        op.drop_constraint(op.f(f'ck_kyc_applications_{column}_encrypted'), 'kyc_applications', type_='check')
    if not context.is_offline_mode():
        _each(op.get_bind(), lambda vault, value, column, uid: vault.unseal(value, column, uid))
