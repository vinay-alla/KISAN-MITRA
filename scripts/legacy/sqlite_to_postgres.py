"""Copy a Kisan Mitra SQLite database (the one used before P2) into an empty PostgreSQL database.

    KM_DATABASE_URL=postgresql+psycopg://user:password@host/dbname  alembic upgrade head      # once: create the tables
    python scripts/legacy/sqlite_to_postgres.py --from data/kisanmitra.db --to "$KM_DATABASE_URL" --report copy-report.json

What it promises:
  * The SQLite file is only read (opened read-only) and is never changed. Keep it until you are happy.
  * Nothing is copied twice or into a database that already has data (it stops instead).
  * Every table is checked afterwards: rows in SQLite == rows copied + rows set aside. Any difference rolls the
    whole copy back. The count for each table is printed and written to the report.
  * A row that cannot be copied is NEVER dropped quietly. It is set aside and listed in the report with the
    table, its key, the reason and its original values. A link to a record that no longer exists, where the link
    is optional (an order whose buyer account is gone), is cleared and listed too. By default nothing is
    committed while rows are set aside, so you can look first; --accept-set-aside commits the rest.
  * PAN and GSTIN are encrypted on the way, as the server stores them. That needs KM_DATA_KEYS, the same value the server uses.
  * Times (milliseconds since 1970) become TIMESTAMPTZ, dates become DATE, money becomes NUMERIC(12,2) (a value with
    more than two decimals is rounded and counted in the report), and the id counters continue after the largest id.

Exit code: 0 copied and verified, 2 rows were set aside (nothing committed unless --accept-set-aside), 1 anything else.
"""
import argparse
import datetime
import json
import os
import sqlite3
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import BigInteger, Date, DateTime, Float, Integer, Numeric, SmallInteger, create_engine, func, select, text  # noqa: E402

from server.schema import metadata  # noqa: E402
from server.vault import SEALED, Vault, split_keys  # noqa: E402

BATCH = 500
EPOCH = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)


class SetAside(Exception):
    """This row cannot be copied; the message says why."""


def convert(column, value, counters):
    """The SQLite value as the PostgreSQL column wants it."""
    if value is None:
        return None
    kind = column.type
    if isinstance(kind, DateTime):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SetAside(f'{column.name}: {value!r} is not a time in milliseconds')
        try:
            return EPOCH + datetime.timedelta(milliseconds=value)
        except OverflowError:
            raise SetAside(f'{column.name}: {value!r} is not a possible time')
    if isinstance(kind, Date):
        try:
            return datetime.date.fromisoformat(str(value)[:10])
        except ValueError:
            raise SetAside(f'{column.name}: {value!r} is not a date')
    if isinstance(kind, Numeric):
        try:
            exact = Decimal(repr(value) if isinstance(value, float) else str(value))
        except InvalidOperation:
            raise SetAside(f'{column.name}: {value!r} is not a number')
        scaled = exact.quantize(Decimal(1).scaleb(-kind.scale))
        if abs(scaled) >= Decimal(10) ** (kind.precision - kind.scale):
            raise SetAside(f'{column.name}: {value!r} does not fit NUMERIC({kind.precision},{kind.scale})')
        if scaled != exact:
            counters['rounded'][f'{column.table.name}.{column.name}'] = counters['rounded'].get(f'{column.table.name}.{column.name}', 0) + 1
        return scaled
    if isinstance(kind, (Integer, SmallInteger, BigInteger)):
        try:
            return int(value)
        except (TypeError, ValueError):
            raise SetAside(f'{column.name}: {value!r} is not a whole number')
    if isinstance(kind, Float):
        return float(value)
    if isinstance(value, str) and '\x00' in value:
        raise SetAside(f'{column.name}: contains a NUL character, which PostgreSQL cannot store')
    return value if isinstance(value, str) else str(value)


def seal(table, row):
    """Encrypts the columns that the server keeps encrypted."""
    for name, column, owner in SEALED:
        if name == table and row.get(column) is not None:
            keys = split_keys(os.environ.get('KM_DATA_KEYS', ''))
            if not keys:
                raise SystemExit(f'The SQLite file has values in "{table}.{column}", which are stored encrypted. Set KM_DATA_KEYS to the value the server uses. Nothing was copied.')
            row[column] = Vault(keys).seal(row[column], f'{table}.{column}', row[owner])


def single_links(table):
    """[(column, parent table name, parent column name)] for the one-column foreign keys of a table."""
    out = []
    for key in table.foreign_key_constraints:
        if len(key.columns) == 1:
            element = next(iter(key.elements))
            out.append((key.columns[0], element.column.table.name, element.column.name))
    return out


def copy(source_path, target_url, accept_set_aside=False, report_path=None, schema=None, out=print):
    if not Path(source_path).is_file():
        raise SystemExit(f'No SQLite file at {source_path}')
    src = sqlite3.connect(f'{Path(source_path).resolve().as_uri()}?mode=ro', uri=True)
    src.row_factory = sqlite3.Row
    connect_args = {'options': f'-c search_path={schema}'} if schema else {}
    engine = create_engine(target_url, connect_args=connect_args)
    report = {'source': str(source_path), 'tables': {}, 'setAside': [], 'linksCleared': [], 'rounded': {}, 'committed': False}
    counters = {'rounded': report['rounded']}
    present = {r['name'] for r in src.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    problems = []
    try:
        with engine.connect() as conn:
            tx = conn.begin()
            try:
                if not conn.execute(text("SELECT to_regclass('meta') IS NOT NULL")).scalar():
                    raise SystemExit('The PostgreSQL database has no tables. Run:  alembic upgrade head')
                for table in metadata.sorted_tables:
                    if conn.execute(select(func.count()).select_from(table)).scalar():
                        raise SystemExit(f'The PostgreSQL database already has rows in "{table.name}". Copy into an empty database.')
                kept = {}                                   # table name -> set of key values copied, for the links to check
                for table in metadata.sorted_tables:
                    name = table.name
                    if name not in present:
                        report['tables'][name] = {'sqlite': 0, 'copied': 0, 'setAside': 0, 'note': 'not in the SQLite file'}
                        continue
                    source_columns = [r['name'] for r in src.execute(f'PRAGMA table_info("{name}")')]
                    columns = [c for c in table.columns if c.name in source_columns]
                    missing = [c.name for c in table.columns if c.name not in source_columns and not c.nullable
                               and c.server_default is None and c.identity is None]
                    if missing:
                        raise SystemExit(f'"{name}" in the SQLite file lacks {missing}, which PostgreSQL requires.')
                    links = [(c, parent, pcol) for c, parent, pcol in single_links(table) if c.name in source_columns]
                    key_names = [c.name for c in table.primary_key.columns]
                    total = src.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                    good, aside = [], 0
                    for raw in src.execute(f'SELECT * FROM "{name}"'):
                        original = dict(raw)
                        key = {k: original.get(k) for k in key_names}
                        try:
                            row = {c.name: convert(c, original[c.name], counters) for c in columns}
                            seal(name, row)
                            for column, parent, pcol in links:
                                value = row[column.name]
                                if value is not None and value not in kept.get(parent, ()):
                                    if column.nullable:
                                        report['linksCleared'].append({'table': name, 'key': key, 'column': column.name, 'was': value,
                                                                       'reason': f'{parent}.{pcol} {value!r} does not exist'})
                                        row[column.name] = None
                                    else:
                                        raise SetAside(f'{column.name} points at {parent}.{pcol} {value!r}, which does not exist (or was itself set aside)')
                            good.append((row, original, key))
                        except SetAside as why:
                            aside += 1
                            report['setAside'].append({'table': name, 'key': key, 'reason': str(why), 'row': original})
                    copied = _insert(conn, table, good, report)
                    aside += len(good) - copied
                    after = conn.execute(select(func.count()).select_from(table)).scalar()
                    report['tables'][name] = {'sqlite': total, 'copied': after, 'setAside': sum(1 for x in report['setAside'] if x['table'] == name)}
                    if total != after + report['tables'][name]['setAside']:
                        problems.append(f'{name}: SQLite has {total} rows, PostgreSQL has {after} and {report["tables"][name]["setAside"]} were set aside')
                    if len(key_names) == 1:
                        kept[name] = {r[0] for r in conn.execute(select(table.c[key_names[0]]))}
                    if any(c.identity is not None for c in table.columns):
                        pk = table.primary_key.columns.keys()[0]
                        conn.execute(text(f'SELECT setval(pg_get_serial_sequence(\'"{name}"\', \'{pk}\'), COALESCE(MAX("{pk}"), 1), MAX("{pk}") IS NOT NULL) FROM "{name}"'))
                conn.execute(text("UPDATE meta SET value = '2' WHERE key = 'schema_version'"))
                if problems:
                    raise SystemExit('Row counts do not match, nothing was copied:\n  ' + '\n  '.join(problems))
                set_aside = len(report['setAside'])
                if set_aside and not accept_set_aside:
                    tx.rollback()
                    status = 2
                else:
                    tx.commit()
                    report['committed'] = True
                    status = 0
            except BaseException:
                tx.rollback()
                raise
    finally:
        engine.dispose()
        src.close()          # also when it stops early: an open handle would lock the file on Windows
    if report_path:
        Path(report_path).write_text(json.dumps(report, indent=2, default=str), encoding='utf-8')
    out(_summary(report))
    return status, report


def _insert(conn, table, good, report):
    """Insert the rows; one that PostgreSQL itself refuses (a duplicate, a failed CHECK) is set aside, not lost."""
    copied = 0
    for start in range(0, len(good), BATCH):
        chunk = good[start:start + BATCH]
        try:
            with conn.begin_nested():
                conn.execute(table.insert(), [row for row, _, _ in chunk])
            copied += len(chunk)
        except Exception:
            for row, original, key in chunk:
                try:
                    with conn.begin_nested():
                        conn.execute(table.insert(), [row])
                    copied += 1
                except Exception as e:
                    reason = str(getattr(e, 'orig', e)).strip().split('\n')[0]
                    report['setAside'].append({'table': table.name, 'key': key, 'reason': reason, 'row': original})
    return copied


def _summary(report):
    lines = [f'{"table":24} {"SQLite":>8} {"copied":>8} {"set aside":>9}']
    for name, t in report['tables'].items():
        lines.append(f'{name:24} {t["sqlite"]:>8} {t["copied"]:>8} {t["setAside"]:>9}' + (f'   ({t["note"]})' if t.get('note') else ''))
    lines.append(f'{"TOTAL":24} {sum(t["sqlite"] for t in report["tables"].values()):>8} {sum(t["copied"] for t in report["tables"].values()):>8} {len(report["setAside"]):>9}')
    if report['linksCleared']:
        lines.append(f'{len(report["linksCleared"])} optional link(s) to a record that no longer exists were cleared (see the report).')
    if report['rounded']:
        lines.append(f'Values rounded to the column\'s decimals: {report["rounded"]}')
    if report['setAside']:
        lines.append(f'{len(report["setAside"])} row(s) were set aside; the report lists each one.')
    lines.append('Committed.' if report['committed'] else 'NOT committed.')
    return '\n'.join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--from', dest='source', required=True, help='the SQLite file (read only)')
    ap.add_argument('--to', dest='target', required=True, help='SQLAlchemy URL of the empty, migrated PostgreSQL database')
    ap.add_argument('--report', help='write the full report (JSON) here')
    ap.add_argument('--accept-set-aside', action='store_true', help='commit the rows that could be copied even if some were set aside')
    args = ap.parse_args(argv)
    status, _ = copy(args.source, args.target, args.accept_set_aside, args.report)
    return status


if __name__ == '__main__':
    sys.exit(main())
