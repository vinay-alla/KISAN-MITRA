"""A backup can be restored: dump a migrated database, load the dump into a scratch database, and compare.

Needs the PostgreSQL client tools (pg_dump, pg_restore) on the PATH, or a Docker container that has them
(KM_TEST_PG_CONTAINER, default km-postgres). Without either the tests are skipped, and say so.
"""
import importlib.util
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HAVE_PACKAGES = all(importlib.util.find_spec(name) for name in ('sqlalchemy', 'alembic', 'psycopg'))
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))


def tool_container():
    """'' when the tools are on the PATH, a container name when they are inside Docker, None when there are none."""
    if shutil.which('pg_dump') and shutil.which('pg_restore'):
        return ''
    name = os.environ.get('KM_TEST_PG_CONTAINER', 'km-postgres')
    docker = shutil.which('docker') or r'C:\Program Files\Docker\Docker\resources\bin\docker.exe'
    try:
        done = subprocess.run([docker, 'exec', name, 'pg_restore', '--version'], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return name if done.returncode == 0 else None


CONTAINER = tool_container() if HAVE_PACKAGES else None


@unittest.skipUnless(HAVE_PACKAGES, 'needs SQLAlchemy, Alembic and psycopg')
@unittest.skipIf(CONTAINER is None, 'needs pg_dump and pg_restore on the PATH, or a Docker container that has them (KM_TEST_PG_CONTAINER)')
class BackupAndRestore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from alembic import command
        from alembic.config import Config
        from sqlalchemy import create_engine, text
        from sqlalchemy.engine import make_url

        from server.tests.testdb import test_database_url
        cls.text = staticmethod(text)
        base = make_url(test_database_url())
        cls.name = f'km_bk_{os.getpid()}_{secrets.token_hex(3)}'
        cls.url = base.set(database=cls.name)
        cls.admin = create_engine(base.set(database='postgres'), isolation_level='AUTOCOMMIT')
        with cls.admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{cls.name}"'))
        cls.saved_env = os.environ.get('KM_DATABASE_URL')
        os.environ['KM_DATABASE_URL'] = cls.url.render_as_string(hide_password=False)
        command.upgrade(Config(str(ROOT / 'alembic.ini')), 'head')
        cls.engine = create_engine(cls.url)
        with cls.engine.begin() as c:
            for n in (1, 2):
                c.execute(text("INSERT INTO users(phone, phone_display, role, full_name, name, password_hash, created_at) VALUES (:p, :p, 'farmer', :n, :n, 'x', now())"), {'p': f'900000000{n}', 'n': f'Farmer {n}'})
        cls.out = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()
        if cls.saved_env is None:
            os.environ.pop('KM_DATABASE_URL', None)
        else:
            os.environ['KM_DATABASE_URL'] = cls.saved_env
        with cls.admin.connect() as c:
            c.execute(cls.text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n AND pid <> pg_backend_pid()"), {'n': cls.name})
            c.execute(cls.text(f'DROP DATABASE IF EXISTS "{cls.name}"'))
        cls.admin.dispose()
        shutil.rmtree(cls.out, ignore_errors=True)

    def backup(self):
        import backup
        out = Path(tempfile.mkdtemp(dir=self.out))
        args = ['--out', str(out)] + (['--container', CONTAINER] if CONTAINER else [])
        self.assertEqual(backup.main(args), 0)
        files = list(out.glob('kisanmitra-*.dump'))
        self.assertEqual(len(files), 1)
        return files[0]

    def test_a_backup_restores_into_a_scratch_database_and_matches(self):
        import restore_check
        dump = self.backup()
        ok, problems, notes, restored = restore_check.check(dump, self.url.render_as_string(hide_password=False), CONTAINER or None, strict=True)
        self.assertEqual(problems, [])
        self.assertTrue(ok)
        self.assertEqual(restored['counts']['users'], 2)
        self.assertGreaterEqual(len(restored['counts']), 49)          # every table the models describe, and the migration table
        self.assertIsNotNone(restored['version'])

    def test_the_scratch_database_is_removed_afterwards(self):
        import restore_check
        dump = self.backup()
        restore_check.check(dump, self.url.render_as_string(hide_password=False), CONTAINER or None)
        with self.admin.connect() as c:
            left = c.execute(self.text("SELECT datname FROM pg_database WHERE datname LIKE 'km_restore_%'")).fetchall()
        self.assertEqual(left, [])

    def test_a_row_written_after_the_dump_is_noted_and_fails_only_when_strict(self):
        import restore_check
        dump = self.backup()
        with self.engine.begin() as c:
            c.execute(self.text("INSERT INTO users(phone, phone_display, role, full_name, name, password_hash, created_at) VALUES ('9000000099', '9000000099', 'buyer', 'Late', 'Late', 'x', now())"))
        try:
            url = self.url.render_as_string(hide_password=False)
            ok, problems, notes, _ = restore_check.check(dump, url, CONTAINER or None)
            self.assertTrue(ok, problems)
            self.assertTrue(any(n.startswith('users: 2 rows restored, 3 live') for n in notes), notes)
            ok, problems, _notes, _ = restore_check.check(dump, url, CONTAINER or None, strict=True)
            self.assertFalse(ok)
            self.assertTrue(any(p.startswith('users:') for p in problems))
        finally:
            with self.engine.begin() as c:
                c.execute(self.text("DELETE FROM users WHERE phone = '9000000099'"))

    def test_a_damaged_dump_is_refused(self):
        import restore_check
        dump = self.backup()
        data = bytearray(dump.read_bytes())
        for i in range(2000, min(len(data), 4000)):
            data[i] ^= 0xFF
        dump.write_bytes(bytes(data))
        ok, problems, _notes, restored = restore_check.check(dump, self.url.render_as_string(hide_password=False), CONTAINER or None)
        self.assertFalse(ok)
        self.assertIsNone(restored)
        self.assertTrue(problems[0].startswith('pg_restore failed'))

    def test_the_backup_keeps_only_the_newest_ones(self):
        import backup
        out = Path(tempfile.mkdtemp(dir=self.out))
        for stamp in ('20200101-000001', '20200101-000002', '20200101-000003'):
            (out / f'kisanmitra-{stamp}.dump').write_bytes(b'old')
        args = ['--out', str(out), '--keep', '2'] + (['--container', CONTAINER] if CONTAINER else [])
        self.assertEqual(backup.main(args), 0)
        names = sorted(p.name for p in out.glob('kisanmitra-*.dump'))
        self.assertEqual(len(names), 2)
        self.assertNotIn('kisanmitra-20200101-000001.dump', names)


if __name__ == '__main__':
    unittest.main()
