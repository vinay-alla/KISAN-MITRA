"""PostgreSQL storage: pooled per-thread connections, typed parameters and a transaction helper.

The tables are defined in server/schema.py and created by Alembic (server/migrations). The code in the routes
still writes plain SQL with ? placeholders; this module runs it through SQLAlchemy's connection pool and keeps
what the rest of the program sees the same as before the move from SQLite:

  * a row can be read as row['name'] or row[0], like sqlite3.Row;
  * a TIMESTAMPTZ column comes back as epoch milliseconds, a DATE as 'YYYY-MM-DD', NUMERIC as a number;
  * a number given for a TIMESTAMPTZ placeholder is read as epoch milliseconds. PostgreSQL itself reports the
    type of every placeholder (a PREPARE answers that), so no call site has to say which ones are times.
"""
import datetime
import json
import threading
from contextlib import contextmanager
from decimal import Decimal

import psycopg
from psycopg import pq
from psycopg import errors as pg_errors
from sqlalchemy import create_engine, exc as sa_exc, pool as sa_pool

from .util import ApiError

SCHEMA_VERSION = 2   # 1 = the old SQLite file; 2 = PostgreSQL

_EPOCH = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
_MS = datetime.timedelta(milliseconds=1)

# PostgreSQL type numbers (pg_type.oid) that need a conversion before a value is sent.
_TIMESTAMPTZ, _TIMESTAMP = 1184, 1114
_BOOL = 16
_TEXTS = {25, 1043, 1042}   # text, varchar, bpchar


class Row(tuple):
    """What sqlite3.Row gave the callers: a tuple that can also be indexed by column name."""
    def __new__(cls, index, values):
        row = super().__new__(cls, values)
        row._index = index
        return row

    def __getitem__(self, key):
        if isinstance(key, str):
            try:
                return super().__getitem__(self._index[key])
            except KeyError:
                raise IndexError('No item with that key') from None
        return super().__getitem__(key)

    def keys(self):
        return list(self._index)


def _from_db(value):
    """The value as the API has always shown it."""
    if isinstance(value, Decimal):
        return int(value) if value.as_tuple().exponent >= 0 else float(value)   # SUM(int) is exact; money keeps its decimals
    if isinstance(value, datetime.datetime):
        return (value - _EPOCH) // _MS if value.tzinfo else (value.replace(tzinfo=datetime.timezone.utc) - _EPOCH) // _MS
    if isinstance(value, datetime.date):
        return value.isoformat()
    return value


def _to_db(oid, value):
    if value is None:
        return None
    if oid in (_TIMESTAMPTZ, _TIMESTAMP) and isinstance(value, (int, float)) and not isinstance(value, bool):
        return _EPOCH + datetime.timedelta(milliseconds=value)
    if oid != _BOOL and isinstance(value, bool):
        return int(value)
    if oid in _TEXTS and isinstance(value, (int, float)):
        return str(value)   # SQLite stored a number given to a text column as text; so does this
    return value


_SQL_CACHE: dict = {}
_TYPE_CACHE: dict = {}
_CACHE_LIMIT = 4000
_cache_lock = threading.Lock()


def _translate(sql):
    """(sql for psycopg with %s, sql for PREPARE with $1.., number of placeholders). A ? inside a quoted string
    is text, not a placeholder; a literal % is doubled for psycopg."""
    hit = _SQL_CACHE.get(sql)
    if hit:
        return hit
    pg, numbered, n, i, size = [], [], 0, 0, len(sql)
    while i < size:
        ch = sql[i]
        if ch == "'":
            j = i + 1
            while j < size:
                if sql[j] == "'":
                    if sql[j + 1:j + 2] == "'":
                        j += 2
                        continue
                    break
                j += 1
            quoted = sql[i:j + 1]
            pg.append(quoted.replace('%', '%%'))
            numbered.append(quoted)
            i = j + 1
            continue
        if ch == '?':
            n += 1
            pg.append('%s')
            numbered.append(f'${n}')
        elif ch == '%':
            pg.append('%%')
            numbered.append('%')
        else:
            pg.append(ch)
            numbered.append(ch)
        i += 1
    out = (''.join(pg), ''.join(numbered), n)
    with _cache_lock:
        if len(_SQL_CACHE) > _CACHE_LIMIT:
            _SQL_CACHE.clear()
        _SQL_CACHE[sql] = out
    return out


class Cursor:
    """The rows of one statement (read at once) and how many rows it changed."""
    def __init__(self, rows, rowcount):
        self._rows = rows
        self._at = 0
        self.rowcount = rowcount

    def fetchone(self):
        if self._at >= len(self._rows):
            return None
        self._at += 1
        return self._rows[self._at - 1]

    def fetchall(self):
        rows, self._at = self._rows[self._at:], len(self._rows)
        return rows

    def __iter__(self):
        return iter(self.fetchall())

    def close(self):
        pass


class Connection:
    """One pooled PostgreSQL connection, in autocommit mode: a statement outside Database.transaction() commits
    at once, exactly as with the SQLite connections this replaces."""
    def __init__(self, sa_conn):
        self._sa = sa_conn

    @property
    def _raw(self):
        return self._sa.connection.driver_connection

    @property
    def in_transaction(self):
        return self._raw.pgconn.transaction_status != pq.TransactionStatus.IDLE

    def _types(self, numbered, n):
        """The PostgreSQL type of each ? in the statement, asked of the server once per distinct statement."""
        if not n:
            return ()
        oids = _TYPE_CACHE.get(numbered)
        if oids is None:
            pgconn = self._raw.pgconn
            res = pgconn.prepare(b'', numbered.encode())
            if res.status != pq.ExecStatus.COMMAND_OK:
                raise psycopg.ProgrammingError((res.error_message or b'').decode('utf8', 'replace').strip())
            described = pgconn.describe_prepared(b'')
            oids = tuple(described.param_type(i) for i in range(described.nparams))
            with _cache_lock:
                if len(_TYPE_CACHE) > _CACHE_LIMIT:
                    _TYPE_CACHE.clear()
                _TYPE_CACHE[numbered] = oids
        return oids

    def execute(self, sql, args=()):
        pg_sql, numbered, n = _translate(sql)
        args = tuple(args)
        if len(args) != n:
            raise psycopg.ProgrammingError(f'{n} placeholders but {len(args)} values: {sql[:120]}')
        oids = self._types(numbered, n)
        params = tuple(_to_db(oid, v) for oid, v in zip(oids, args)) if n else None
        result = self._sa.exec_driver_sql(pg_sql, params)   # psycopg reads % in the text even with no values, so it is always doubled
        if not result.returns_rows:
            return Cursor([], result.rowcount)
        index = {name: i for i, name in enumerate(result.keys())}
        rows = [Row(index, tuple(_from_db(v) for v in raw)) for raw in result.fetchall()]
        return Cursor(rows, result.rowcount if result.rowcount > 0 else len(rows))

    def close(self):
        self._sa.close()


class Database:
    def __init__(self, url, schema=None, pool_size=10, max_overflow=30):
        """`url` is a SQLAlchemy URL, e.g. postgresql+psycopg://user:password@host/dbname. `schema` makes the
        connections use one PostgreSQL schema (the tests give each test class its own)."""
        self.url = url
        self.schema = schema
        connect_args = {'options': f'-c search_path={schema} -c timezone=UTC'} if schema else {'options': '-c timezone=UTC'}
        # A database that is gone is noticed in about 25 seconds instead of never (a cut network gives no error by itself), and a connection attempt gives up after 10.
        connect_args.update(connect_timeout=10, keepalives=1, keepalives_idle=15, keepalives_interval=5, keepalives_count=2)
        self.engine = create_engine(url, poolclass=sa_pool.QueuePool, pool_size=pool_size, max_overflow=max_overflow,
                                    pool_timeout=30, pool_pre_ping=True, pool_recycle=1800,
                                    isolation_level='AUTOCOMMIT', connect_args=connect_args)
        self._local = threading.local()
        self.check_ready()

    def check_ready(self):
        row = self.one("SELECT to_regclass('meta') IS NOT NULL AS ready")
        self.release()
        if not row['ready']:
            raise RuntimeError('The database has no tables. Create them with:  alembic upgrade head   '
                               '(set KM_DATABASE_URL to the same database first)')

    def conn(self) -> Connection:
        """The calling thread's connection. The server runs one thread per request, so a connection is taken
        from the pool on first use and handed back with release()."""
        c = getattr(self._local, 'conn', None)
        if c is None:
            c = self._local.conn = Connection(self.engine.connect())
        return c

    def release(self):
        c = getattr(self._local, 'conn', None)
        if c is None:
            return
        self._local.conn = None
        try:
            c.close()   # the pool rolls back anything left open
        except Exception:
            pass

    @contextmanager
    def transaction(self):
        """A real PostgreSQL transaction. Check-then-write sequences must lock the row they depend on
        (SELECT ... FOR UPDATE) or rely on a unique index; the other requests wait for the lock, they do not fail."""
        c = self.conn()
        c.execute('BEGIN')
        try:
            yield c
        except BaseException:
            c.execute('ROLLBACK')
            raise
        else:
            c.execute('COMMIT')

    def write(self, sql, args=()):
        """A single autocommit statement (inside transaction() it joins that transaction). Returns the cursor."""
        return self.conn().execute(sql, args)

    def one(self, sql, args=()):
        return self.conn().execute(sql, args).fetchone()

    def all(self, sql, args=()):
        return self.conn().execute(sql, args).fetchall()

    def get_meta(self, key):
        row = self.one('SELECT value FROM meta WHERE key = ?', (key,))
        return row['value'] if row else None

    def set_meta(self, key, value):
        self.conn().execute('INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value', (key, value))

    def get_or_create_meta(self, key, make_value):
        """The stored value, or else `make_value()` stored and returned. Safe when several processes start at once:
        they all end up with the value that was stored first."""
        value = self.get_meta(key)
        if value is None:
            self.conn().execute('INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO NOTHING', (key, make_value()))
            value = self.get_meta(key)
        return value

    def close(self):
        self.release()
        self.engine.dispose()


def database_error(exc):
    """The API answer for an error PostgreSQL raised because of what the caller sent, or None for anything else
    (which stays a 500). A duplicate that slipped past a check means two requests raced; the loser gets a 409."""
    orig = getattr(exc, 'orig', exc)
    if isinstance(orig, pg_errors.UniqueViolation):
        return ApiError(409, 'conflict', 'That has already been done.')
    if isinstance(orig, pg_errors.ForeignKeyViolation):
        return ApiError(409, 'conflict', 'Something this refers to no longer exists.')
    if isinstance(orig, (pg_errors.DataError, pg_errors.CheckViolation)):
        return ApiError(400, 'invalid_input', 'A value was not acceptable.')
    if isinstance(orig, (pg_errors.DeadlockDetected, pg_errors.SerializationFailure)):
        return ApiError(503, 'busy', 'The server was busy. Try again.', headers={'Retry-After': '1'})
    if isinstance(orig, (psycopg.OperationalError, pg_errors.AdminShutdown, pg_errors.CannotConnectNow)) or isinstance(exc, sa_exc.TimeoutError):
        # the database cannot be reached (down, restarting, frozen) or every connection is in use: say so, and when to try again
        return ApiError(503, 'database_unavailable', 'The service is temporarily unavailable. Try again in a moment.', headers={'Retry-After': '5'})
    return None


def loads(text, default=None):
    try:
        return json.loads(text) if text else default
    except ValueError:
        return default

