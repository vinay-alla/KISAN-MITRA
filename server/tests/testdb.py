"""A private, empty copy of every table inside the test PostgreSQL database, for one test class.

Point KM_TEST_DATABASE_URL at a PostgreSQL 16 database the tests may use (CI starts one; on a laptop
`docker compose up -d db` does, see docs/DEVELOPMENT.md). Each class gets its own schema, so the data of one class
cannot leak into another and the classes could run side by side. The schema is dropped afterwards.
"""
import itertools
import os
import re
import time

from sqlalchemy import create_engine

from server.config import database_url
from server.schema import metadata

DEFAULT_URL = 'postgresql+psycopg://km@127.0.0.1:5432/kisan_mitra'
DEFAULT_REDIS_URL = 'redis://127.0.0.1:6379/0'
_numbers = itertools.count(1)
STALE_AFTER_S = 2 * 3600       # a test schema older than this was left behind by a run that was killed
_NAME = re.compile(r'^t(\d+)_\d+_\d+$')


def test_database_url():
    return database_url(os.environ.get('KM_TEST_DATABASE_URL') or DEFAULT_URL)


def test_redis_url():
    return os.environ.get('KM_TEST_REDIS_URL') or DEFAULT_REDIS_URL


def clear_redis(url, prefix):
    """Deletes every key that starts with `prefix` (a test class's own keys)."""
    import redis
    client = redis.Redis.from_url(url, socket_connect_timeout=3)
    try:
        keys = list(client.scan_iter(prefix + '*'))
        if keys:
            client.delete(*keys)
    finally:
        client.close()


class TestSchema:
    __test__ = False   # not a test class

    def __init__(self):
        self.url = test_database_url()
        self.name = f't{int(time.time())}_{os.getpid()}_{next(_numbers)}'
        self.redis_url = test_redis_url()
        self.redis_prefix = f'{self.name}:'          # every Redis key of this class starts with this, so classes do not meet
        engine = create_engine(self.url, isolation_level='AUTOCOMMIT')
        try:
            with engine.connect() as c:
                for (old,) in c.exec_driver_sql('SELECT schema_name FROM information_schema.schemata').fetchall():
                    found = _NAME.match(old)
                    if found and int(found.group(1)) < time.time() - STALE_AFTER_S:
                        c.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{old}" CASCADE')
                c.exec_driver_sql(f'CREATE SCHEMA "{self.name}"')
                c.exec_driver_sql(f'SET search_path TO "{self.name}"')
                metadata.create_all(c)
        except Exception as e:   # no database to talk to: say how to get one, instead of a wall of tracebacks
            raise RuntimeError(f'The tests need PostgreSQL 16 at {engine.url.render_as_string(hide_password=True)} '
                               f'(set KM_TEST_DATABASE_URL, or run: docker compose up -d db). {type(e).__name__}: {e}') from e
        finally:
            engine.dispose()

    def config(self, **overrides):
        """Settings for a server or worker that uses this schema and these Redis keys."""
        return {'database_url': self.url, 'db_schema': self.name, 'redis_url': self.redis_url, 'redis_prefix': self.redis_prefix, **overrides}

    def env(self):
        """The same as environment variables, for a server started as a separate process."""
        return {'KM_DATABASE_URL': self.url, 'KM_DB_SCHEMA': self.name, 'KM_REDIS_URL': self.redis_url, 'KM_REDIS_PREFIX': self.redis_prefix}

    def drop(self):
        clear_redis(self.redis_url, self.redis_prefix)
        engine = create_engine(self.url, isolation_level='AUTOCOMMIT')
        try:
            with engine.connect() as c:
                c.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{self.name}" CASCADE')
        finally:
            engine.dispose()
