"""PAN, GSTIN and authenticator keys are encrypted in the database (server/vault.py), old rows by a migration, and keys can be changed."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from server import vault
from server.config import Config
from server.tests.helpers import ApiTestCase
from server.tests.testdb import test_database_url as database_for_tests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import make_admin  # noqa: E402
import rotate_data_key  # noqa: E402

PAN, GSTIN = 'ABCDE1234F', '27ABCDE1234F1Z5'
OLD, NEW = 'o' * 40, 'n' * 40


class Sealing(unittest.TestCase):
    def test_a_value_comes_back_and_looks_different_every_time(self):
        v = vault.Vault([OLD])
        one, two = v.seal(PAN, 'kyc_applications.pan', 7), v.seal(PAN, 'kyc_applications.pan', 7)
        self.assertNotEqual(one, two)
        self.assertNotIn(PAN, one)
        self.assertEqual(v.unseal(one, 'kyc_applications.pan', 7), PAN)
        self.assertIsNone(v.seal(None, 'kyc_applications.pan', 7))
        self.assertIsNone(v.unseal(None, 'kyc_applications.pan', 7))

    def test_it_does_not_open_for_someone_else_in_another_column_or_after_a_change(self):
        v = vault.Vault([OLD])
        value = v.seal(PAN, 'kyc_applications.pan', 7)
        flipped = value[:-6] + ('A' if value[-6] != 'A' else 'B') + value[-5:]
        for args in ((value, 'kyc_applications.pan', 8), (value, 'kyc_applications.gstin', 7), (flipped, 'kyc_applications.pan', 7), (PAN, 'kyc_applications.pan', 7)):
            with self.assertRaises(vault.VaultError):
                v.unseal(*args)
        with self.assertRaises(vault.VaultError) as e:
            vault.Vault([NEW]).unseal(value, 'kyc_applications.pan', 7)
        self.assertIn('KM_DATA_KEYS', str(e.exception))

    def test_a_new_key_in_front_writes_and_the_old_one_still_reads(self):
        old = vault.Vault([OLD]).seal(PAN, 'kyc_applications.pan', 7)
        both = vault.Vault([NEW, OLD])
        self.assertEqual(both.unseal(old, 'kyc_applications.pan', 7), PAN)
        self.assertEqual(vault.Vault([NEW]).unseal(both.seal(PAN, 'kyc_applications.pan', 7), 'kyc_applications.pan', 7), PAN)


class InTheDatabase(ApiTestCase):
    cfg_overrides = {'data_keys': (OLD,)}

    def setUp(self):
        self.db = self.httpd.app.db
        self.token, self.user, self.body = self.register('buyer')
        self.ok('PUT', '/api/kyc', {'pan': PAN, 'gstin': GSTIN, 'fssai': '12345678901234'}, self.token)

    def row(self):
        return dict(self.db.one('SELECT * FROM kyc_applications WHERE user_id = ?', (self.user['id'],)))

    def test_the_numbers_are_not_readable_there_but_are_for_the_person_and_the_admin(self):
        stored = self.row()
        self.assertTrue(vault.sealed(stored['pan']) and vault.sealed(stored['gstin']))
        self.assertNotIn(PAN, str(stored))
        mine = self.ok('GET', '/api/kyc', token=self.token)['application']
        self.assertEqual((mine['pan'], mine['gstin']), (PAN, GSTIN))
        token, _, body = self.register('farmer')
        make_admin.set_admin(self.db, body['phone'])
        queue = self.ok('GET', '/api/admin/kyc', token=token)['applications']
        self.assertEqual([(a['pan'], a['gstin']) for a in queue if a['userId'] == self.user['id']], [(PAN, GSTIN)])
        copy = self.ok('GET', '/api/me/export', token=self.token)['verification']
        self.assertEqual((copy['pan'], copy['gstin']), (PAN, GSTIN))

    def test_the_database_itself_refuses_a_readable_number(self):
        for column, value in (('pan', PAN), ('gstin', GSTIN)):
            with self.assertRaises(IntegrityError):
                self.db.write(f'UPDATE kyc_applications SET {column} = ? WHERE user_id = ?', (value, self.user['id']))
            self.db.release()

    def test_changing_the_key(self):
        before = self.row()
        app = Config(database_url=self.httpd.app.cfg.database_url, db_schema=self.httpd.app.cfg.db_schema, data_keys=(NEW, OLD))
        done = rotate_data_key.rotate(app, self.db)
        self.assertGreaterEqual(done['kyc_applications.pan'], 1)
        after = self.row()
        self.assertNotEqual(before['pan'], after['pan'])
        self.assertEqual(vault.Vault([NEW]).unseal(after['pan'], 'kyc_applications.pan', self.user['id']), PAN)
        self.assertEqual(set(rotate_data_key.rotate(app, self.db).values()), {0}, 'a second run has nothing to do')
        self.assertEqual(vault.missing_keys(self.db, vault.Vault([NEW])), {}, 'the old key can go')
        back = Config(database_url=app.database_url, db_schema=app.db_schema, data_keys=(OLD, NEW))
        rotate_data_key.rotate(back, self.db)          # as the other tests of this class expect it

    def test_a_server_without_the_right_key_does_not_start(self):
        from server.app import App
        with self.assertRaises(SystemExit) as e:
            App(Config(**self._schema.config(jobs_inline=True), quiet=True, secret='test-secret', data_keys=(NEW,)))
        self.assertIn('KM_DATA_KEYS', str(e.exception))


class Migration(unittest.TestCase):
    """Rows written before the numbers were encrypted."""

    def run_it(self, env, check):
        name = f'enc{os.getpid()}_{id(self) % 100000}'
        base = database_for_tests()
        engine = create_engine(base, isolation_level='AUTOCOMMIT')
        with engine.connect() as c:
            c.exec_driver_sql(f'CREATE SCHEMA "{name}"')
        url = f"{base}{'&' if '?' in base else '?'}options=-c%20search_path%3D{name}"
        config = AlembicConfig(str(ROOT / 'alembic.ini'))
        scoped = create_engine(url)
        try:
            with mock.patch.dict(os.environ, {'KM_DATABASE_URL': url, 'KM_DATA_KEYS': '', 'KM_DEMO_MODE': '0', **env}):
                command.upgrade(config, '0007')
                with scoped.begin() as c:
                    for uid, pan in ((1, PAN), (2, None)):
                        c.execute(text("INSERT INTO users(id, role, full_name, name, phone, phone_display, password_hash, created_at) OVERRIDING SYSTEM VALUE VALUES (:i, 'buyer', 'B', 'B', :p, :p, 'x', now())"), {'i': uid, 'p': f'800000000{uid}'})
                        c.execute(text("INSERT INTO kyc_applications(user_id, kind, pan, gstin, status, submitted_at) VALUES (:i, 'buyer', :n, :g, 'approved', now())"), {'i': uid, 'n': pan, 'g': pan and GSTIN})
                check(lambda to: command.upgrade(config, to), lambda to: command.downgrade(config, to), scoped)
        finally:
            scoped.dispose()
            with engine.connect() as c:
                c.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')
            engine.dispose()

    def rows(self, engine):
        with engine.connect() as c:
            return c.execute(text('SELECT pan, gstin FROM kyc_applications ORDER BY user_id')).fetchall()

    def test_existing_rows_are_encrypted_and_can_be_turned_back(self):
        def check(up, down, engine):
            up('0008')
            (pan, gstin), empty = self.rows(engine)
            self.assertEqual(vault.Vault([OLD]).unseal(pan, 'kyc_applications.pan', 1), PAN)
            self.assertEqual(vault.Vault([OLD]).unseal(gstin, 'kyc_applications.gstin', 1), GSTIN)
            self.assertEqual(tuple(empty), (None, None))
            down('0007')
            self.assertEqual([tuple(r) for r in self.rows(engine)], [(PAN, GSTIN), (None, None)])
        self.run_it({'KM_DATA_KEYS': OLD}, check)

    def test_without_a_key_nothing_is_changed_and_the_message_says_what_to_do(self):
        def check(up, down, engine):
            with self.assertRaises(SystemExit) as e:
                up('0008')
            self.assertIn('KM_DATA_KEYS', str(e.exception))
            self.assertEqual(tuple(self.rows(engine)[0]), (PAN, GSTIN))
        self.run_it({}, check)

    def test_a_demo_server_makes_its_own_key(self):
        def check(up, down, engine):
            up('0008')
            with engine.connect() as c:
                key = c.execute(text("SELECT value FROM meta WHERE key = 'data_key'")).scalar()
            self.assertEqual(vault.Vault([key]).unseal(self.rows(engine)[0][0], 'kyc_applications.pan', 1), PAN)
        self.run_it({'KM_DEMO_MODE': '1'}, check)


if __name__ == '__main__':
    unittest.main()
