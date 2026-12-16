"""Create a private schema full of empty tables in a PostgreSQL database, for a throw-away server (browser tests).

    python scripts/prepare_schema.py create <name>     # prints nothing, exit 0 on success
    python scripts/prepare_schema.py drop <name>

The database is KM_E2E_DATABASE_URL, else KM_TEST_DATABASE_URL, else the local default (see server/tests/testdb.py).
The tables come from the models, exactly as the first migration creates them (a test compares the two).
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine  # noqa: E402

from server.config import database_url  # noqa: E402
from server.schema import metadata  # noqa: E402
from server.tests.testdb import test_database_url  # noqa: E402


def main(argv):
    if len(argv) != 2 or argv[0] not in ('create', 'drop') or not argv[1].replace('_', '').isalnum():
        raise SystemExit(__doc__)
    action, name = argv
    url = database_url(os.environ.get('KM_E2E_DATABASE_URL', '')) or test_database_url()
    engine = create_engine(url, isolation_level='AUTOCOMMIT')
    with engine.connect() as c:
        if action == 'drop':
            c.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')
        else:
            c.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')
            c.exec_driver_sql(f'CREATE SCHEMA "{name}"')
            c.exec_driver_sql(f'SET search_path TO "{name}"')
            metadata.create_all(c)
    engine.dispose()
    if action == 'drop':                       # the run's Redis keys, too
        from server.tests.testdb import clear_redis, test_redis_url
        clear_redis(os.environ.get('KM_E2E_REDIS_URL') or test_redis_url(), f'{name}:')


if __name__ == '__main__':
    main(sys.argv[1:])
