"""Back up the PostgreSQL database to a compressed dump file (safe while the server is running).

    python scripts/backup.py                              # KM_DATABASE_URL -> data/backups/
    python scripts/backup.py --keep 14 --out /backups
    python scripts/backup.py --container km-postgres      # pg_dump is inside a Docker container, not on this machine

Needs pg_dump and pg_restore (PostgreSQL 16 client tools) on the PATH, or --container. Each file is checked by listing its
contents with pg_restore before it is kept. Schedule it with cron / a Render cron job / Task Scheduler.

Restore into an EMPTY database (the tables come from the dump, so do not run alembic first):
    pg_restore --no-owner -d "postgresql://user@host/dbname" kisanmitra-YYYYmmdd-HHMMSS.dump
A restore that has been tried end to end, and the schedule, belong to step P9 of docs/PRODUCTION_PLAN.md.
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy.engine import make_url  # noqa: E402

from server.config import database_url  # noqa: E402


def dump_command(url, container=None):
    """(command, environment) that writes a custom-format dump to stdout. The password goes in the environment, not the command line."""
    parts = ['pg_dump', '--format=custom', '--no-owner', '-h', url.host or 'localhost', '-p', str(url.port or 5432), '-U', url.username or 'postgres', '-d', url.database]
    env = {**os.environ}
    if url.password:
        env['PGPASSWORD'] = url.password
    if container:
        # inside the container the database is local, and the password is passed by name so it is not shown in the process list
        inner = ['pg_dump', '--format=custom', '--no-owner', '-U', url.username or 'postgres', '-d', url.database]
        return ['docker', 'exec', '-e', 'PGPASSWORD', container, *inner], env
    return parts, env


def check_archive(data, container=None):
    """True if pg_restore can read the table of contents of this dump."""
    command = ['docker', 'exec', '-i', container, 'pg_restore', '--list'] if container else ['pg_restore', '--list']
    done = subprocess.run(command, input=data, capture_output=True)
    return done.returncode == 0 and b'TABLE DATA' in done.stdout


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out', default=str(ROOT / 'data' / 'backups'))
    ap.add_argument('--keep', type=int, default=14, help='how many backups to retain')
    ap.add_argument('--container', help='name of a running Docker container that has pg_dump (instead of pg_dump on this machine)')
    args = ap.parse_args(argv)
    raw = database_url(os.environ.get('KM_DATABASE_URL', ''))
    if not raw:
        raise SystemExit('KM_DATABASE_URL is not set. Use the same value as the server.')
    url = make_url(raw)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    command, env = dump_command(url, args.container)
    try:
        done = subprocess.run(command, env=env, capture_output=True)
    except FileNotFoundError as e:
        raise SystemExit(f'Cannot run {e.filename}. Install the PostgreSQL 16 client tools, or use --container.')
    if done.returncode != 0 or not done.stdout:
        raise SystemExit(f'pg_dump failed: {done.stderr.decode("utf8", "replace").strip()}')
    if not check_archive(done.stdout, args.container):
        raise SystemExit('The dump could not be read back by pg_restore, so it was not kept.')
    dest = out / f'kisanmitra-{time.strftime("%Y%m%d-%H%M%S")}.dump'
    dest.write_bytes(done.stdout)
    for old in sorted(out.glob('kisanmitra-*.dump'))[:-args.keep]:
        old.unlink()
    print(f'Backed up to {dest} ({max(1, dest.stat().st_size // 1024)} KiB)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
