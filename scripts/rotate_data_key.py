"""Encrypts every encrypted value in the database again with the first key in KM_DATA_KEYS.

    KM_DATA_KEYS=<new key>,<old key> python scripts/rotate_data_key.py

The steps around it (restart first, remove the old key last) are in docs/SECURITY.md, "Changing the data key". Safe to run while the
server is up, and to run again. Prints how many values were changed and which keys are still needed; never a key or a value.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.config import Config            # noqa: E402
from server.db import Database              # noqa: E402
from server.vault import Vault, VaultError, key_use, reseal  # noqa: E402


def rotate(cfg, db) -> dict:
    return reseal(db, Vault.open(cfg, db))


def main() -> int:
    cfg = Config()
    if not cfg.database_url or not cfg.data_keys:
        print('Set KM_DATABASE_URL and KM_DATA_KEYS to the values the server uses.', file=sys.stderr)
        return 1
    db = Database(cfg.database_url, schema=cfg.db_schema, pool_size=1, max_overflow=0)
    try:
        vault = Vault.open(cfg, db)
        for name, n in reseal(db, vault).items():
            print(f'{name}: {n} encrypted again')
        old = {k: n for k, n in key_use(db).items() if k != vault.current}
        print('Every value uses the first key now. The other keys can be removed.' if not old else
              'Still in use: ' + ', '.join(f'key {k} ({n} values)' for k, n in old.items()) + '. Run this again.')
        return 1 if old else 0
    except VaultError as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == '__main__':
    raise SystemExit(main())
