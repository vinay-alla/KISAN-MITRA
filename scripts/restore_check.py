"""Prove that a backup can be restored: load a dump into a scratch database, compare it with the live one, then drop the scratch copy.

    python scripts/restore_check.py data/backups/kisanmitra-20261212-101500.dump
    python scripts/restore_check.py DUMP --container km-postgres      # the PostgreSQL tools are inside a Docker container
    python scripts/restore_check.py DUMP --strict                     # also fail if a row count differs (use when nothing is writing)

KM_DATABASE_URL must be set, as for the server. The scratch database is made on the same PostgreSQL server (the user needs CREATEDB), is named
km_restore_<random>, and is removed afterwards, also when a check fails. Nothing in the live database is changed.

What is compared: the set of tables, the migration version, the number of constraints and of indexes, and the row count of every table.
With a live system the row counts of busy tables may differ by what happened after the dump; they are listed, and only `--strict` fails on them.
Exit status 0 means the dump restored and agrees with the live schema.
"""
import argparse
import os
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from server.config import database_url  # noqa: E402


def _facts(url):
    """Tables with their row counts, the migration version, how many constraints and indexes there are."""
    engine = create_engine(url)
    try:
        with engine.connect() as c:
            tables = [r[0] for r in c.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() AND table_type = 'BASE TABLE' ORDER BY 1"))]
            counts = {t: c.execute(text(f'SELECT count(*) FROM "{t}"')).scalar() for t in tables}        # table names come from the catalog above
            version = c.execute(text('SELECT version_num FROM alembic_version')).scalar() if 'alembic_version' in tables else None
            constraints = c.execute(text('SELECT count(*) FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace WHERE n.nspname = current_schema()')).scalar()
            indexes = c.execute(text('SELECT count(*) FROM pg_indexes WHERE schemaname = current_schema()')).scalar()
        return {'counts': counts, 'version': version, 'constraints': constraints, 'indexes': indexes}
    finally:
        engine.dispose()


def _restore(dump: Path, url, container=None):
    """pg_restore into the (empty) database named by `url`. Returns (ok, message)."""
    data = dump.read_bytes()
    env = {**os.environ}
    if url.password:
        env['PGPASSWORD'] = url.password
    if container:
        command = ['docker', 'exec', '-i', '-e', 'PGPASSWORD', container, 'pg_restore', '--no-owner', '--exit-on-error', '-U', url.username or 'postgres', '-d', url.database]
    else:
        command = ['pg_restore', '--no-owner', '--exit-on-error', '-h', url.host or 'localhost', '-p', str(url.port or 5432), '-U', url.username or 'postgres', '-d', url.database]
    try:
        done = subprocess.run(command, input=data, env=env, capture_output=True)
    except FileNotFoundError as e:
        return False, f'Cannot run {e.filename}. Install the PostgreSQL 16 client tools, or use --container.'
    message = done.stderr.decode('utf8', 'replace').strip()
    if done.returncode and 'unrecognized configuration parameter' in message:
        message += '\n(The dump was made by newer PostgreSQL tools than the server restoring it. Use pg_dump and pg_restore of the same major version as the server.)'
    return done.returncode == 0, message


def check(dump: Path, source_url: str, container=None, strict=False):
    """Restores `dump` into a scratch database and compares it with `source_url`. Returns (ok, problems, notes, facts)."""
    source = make_url(source_url)
    scratch_name = f'km_restore_{secrets.token_hex(4)}'
    scratch = source.set(database=scratch_name)
    admin = create_engine(source.set(database='postgres'), isolation_level='AUTOCOMMIT')
    problems, notes = [], []
    restored = None
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{scratch_name}"'))
        ok, message = _restore(dump, scratch, container)
        if not ok:
            return False, [f'pg_restore failed: {message[:500]}'], notes, None
        restored = _facts(scratch)
        live = _facts(source)
        missing = sorted(set(live['counts']) - set(restored['counts']))
        extra = sorted(set(restored['counts']) - set(live['counts']))
        if missing:
            problems.append(f'tables missing from the restore: {", ".join(missing)}')
        if extra:
            problems.append(f'tables in the restore that the live database does not have (a newer migration?): {", ".join(extra)}')
        if restored['version'] != live['version']:
            problems.append(f'migration version: dump has {restored["version"]}, live database has {live["version"]}')
        if restored['constraints'] != live['constraints']:
            problems.append(f'constraints: {restored["constraints"]} restored, {live["constraints"]} live')
        if restored['indexes'] != live['indexes']:
            problems.append(f'indexes: {restored["indexes"]} restored, {live["indexes"]} live')
        for table in sorted(set(live['counts']) & set(restored['counts'])):
            a, b = restored['counts'][table], live['counts'][table]
            if a != b:
                (problems if strict else notes).append(f'{table}: {a} rows restored, {b} live')
        return not problems, problems, notes, restored
    finally:
        with admin.connect() as c:
            c.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n AND pid <> pg_backend_pid()"), {'n': scratch_name})
            c.execute(text(f'DROP DATABASE IF EXISTS "{scratch_name}"'))
        admin.dispose()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('dump', help='a file written by scripts/backup.py')
    ap.add_argument('--container', help='name of a running Docker container that has pg_restore')
    ap.add_argument('--strict', action='store_true', help='fail when a row count differs from the live database')
    args = ap.parse_args(argv)
    raw = database_url(os.environ.get('KM_DATABASE_URL', ''))
    if not raw:
        raise SystemExit('KM_DATABASE_URL is not set. Use the same value as the server.')
    dump = Path(args.dump)
    if not dump.is_file():
        raise SystemExit(f'{dump} does not exist.')
    ok, problems, notes, restored = check(dump, raw, args.container, args.strict)
    for line in notes:
        print('note:', line)
    for line in problems:
        print('PROBLEM:', line)
    if restored:
        rows = sum(restored['counts'].values())
        print(f'restored {len(restored["counts"])} tables, {rows} rows, migration {restored["version"]}')
    print('RESULT:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
