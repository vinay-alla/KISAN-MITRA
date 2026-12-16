"""What the real PostgreSQL enforces and how the database layer converts values.

Needs PostgreSQL 16 (KM_TEST_DATABASE_URL, or `docker compose up -d db`); see server/tests/testdb.py.
"""
import os
import unittest
from urllib.parse import quote

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config as AlembicConfig
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, exc, inspect

from server import schema
from server.db import Database, Row
from server.routes_auth import remove_account
from server.tests.testdb import TestSchema
from server.util import now_ms

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class DatabaseCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = TestSchema()
        cls.db = Database(cls.schema.url, schema=cls.schema.name, pool_size=2, max_overflow=0)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.schema.drop()

    _n = 0

    def user(self, role='farmer', **extra):
        DatabaseCase._n += 1
        n = DatabaseCase._n
        return self.db.write(
            'INSERT INTO users(phone, phone_display, role, full_name, name, password_hash, created_at) VALUES (?,?,?,?,?,?,?) RETURNING id',
            (f'8{n:09d}', f'8{n:09d}', role, f'Person {n}', f'P{n}', 'x', now_ms())).fetchone()['id']

    def lot(self, owner, lot_id=None):
        DatabaseCase._n += 1
        lot_id = lot_id or f'LOT-{DatabaseCase._n}'
        self.db.write('INSERT INTO lots(id, user_id, crop, quantity, unit, grade, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)',
                      (lot_id, owner, 'Onion', 10, 'Quintals', 'Grade A', now_ms(), now_ms()))
        return lot_id

    def offer(self, lot_id, buyer, farmer, listing=None, status='Pending', price=1500, quantity=10):
        DatabaseCase._n += 1
        offer_id = f'OFR-{DatabaseCase._n}'
        self.db.write('INSERT INTO offers(id, lot_id, listing_id, buyer_id, farmer_id, buyer_name, farmer_name, crop, quantity, unit, price, amount, status, created_at, updated_at)'
                      " VALUES (?,?,?,?,?,'B','F','Onion',?,'Quintals',?,?,?,?,?)",
                      (offer_id, lot_id, listing or lot_id, buyer, farmer, quantity, price, price * quantity, status, now_ms(), now_ms()))
        return offer_id

    def order(self, lot_id, farmer, buyer=None, amount=15000):
        DatabaseCase._n += 1
        order_id = f'ORD-{DatabaseCase._n}'
        self.db.write("INSERT INTO orders(id, lot_id, farmer_id, buyer_id, crop, quantity, unit, buyer_name, rate, amount, created_at, updated_at)"
                      " VALUES (?,?,?,?,'Onion',10,'Quintals','B',1500,?,?,?)", (order_id, lot_id, farmer, buyer, amount, now_ms(), now_ms()))
        return order_id


class Conversion(DatabaseCase):
    def test_a_time_goes_in_and_comes_out_as_the_same_milliseconds(self):
        stamp = 1_780_000_123_456
        uid = self.user()
        self.db.write('UPDATE users SET last_login_at = ? WHERE id = ?', (stamp, uid))
        self.assertEqual(self.db.one('SELECT last_login_at FROM users WHERE id = ?', (uid,))['last_login_at'], stamp)
        self.assertEqual(self.db.one("SELECT data_type FROM information_schema.columns WHERE table_schema = ? AND table_name = 'users' AND column_name = 'last_login_at'",
                                     (self.schema.name,))['data_type'], 'timestamp with time zone')

    def test_a_time_can_be_compared_with_milliseconds(self):
        uid = self.user()
        self.db.write('UPDATE users SET last_login_at = ? WHERE id = ?', (5_000_000_000_000, uid))
        self.assertTrue(self.db.one('SELECT 1 FROM users WHERE id = ? AND last_login_at > ? AND last_login_at < ?', (uid, 4_999_999_999_999, 5_000_000_000_001)))

    def test_a_date_goes_in_and_comes_out_as_text(self):
        self.db.write('INSERT INTO user_activity(user_id, day) VALUES (?,?) ON CONFLICT DO NOTHING', (self.user(), '2026-12-09'))
        self.assertEqual(self.db.one('SELECT MAX(day) AS d FROM user_activity')['d'], '2026-12-09')

    def test_money_and_quantities_come_back_as_numbers_and_counts_as_integers(self):
        farmer = self.user()
        lot = self.lot(farmer)
        self.db.write('UPDATE lots SET quantity = ?, asking_price = ? WHERE id = ?', (12.345, 1650.5, lot))
        row = self.db.one('SELECT quantity, asking_price FROM lots WHERE id = ?', (lot,))
        self.assertEqual((row['quantity'], row['asking_price']), (12.345, 1650.5))
        self.assertIsInstance(row['quantity'], float)
        self.assertIsInstance(self.db.one('SELECT COUNT(*) AS n FROM lots')['n'], int)
        self.assertIsInstance(self.db.one('SELECT COALESCE(SUM(quantity), 0) AS q FROM lots WHERE id = ?', ('nothing',))['q'], int)

    def test_a_row_reads_like_the_sqlite_rows_it_replaces(self):
        row = self.db.one('SELECT 1 AS a, 2 AS b')
        self.assertIsInstance(row, Row)
        self.assertEqual((row['a'], row[1], row.keys(), dict(row), tuple(row)), (1, 2, ['a', 'b'], {'a': 1, 'b': 2}, (1, 2)))
        with self.assertRaises(IndexError):
            row['missing']
        self.assertIsNone(self.db.one('SELECT 1 WHERE FALSE'))

    def test_a_question_mark_or_percent_inside_text_is_not_a_placeholder(self):
        self.assertEqual(self.db.one("SELECT 'a?b%c' AS t, ? AS x", ('100%',))['t'], 'a?b%c')
        with self.assertRaises(Exception):
            self.db.one('SELECT ?', (1, 2))

    def test_a_number_given_to_a_text_column_is_kept_as_text(self):
        uid = self.user()
        self.db.write('UPDATE users SET location = ? WHERE id = ?', (12345, uid))
        self.assertEqual(self.db.one('SELECT location FROM users WHERE id = ?', (uid,))['location'], '12345')


class Rules(DatabaseCase):
    def test_a_money_total_that_does_not_fit_is_refused_by_the_database(self):
        farmer, buyer = self.user(), self.user('buyer')
        lot = self.lot(farmer)
        self.offer(lot, buyer, farmer, price=1, quantity=1)      # fine
        self.db.write('UPDATE offers SET amount = ? WHERE buyer_id = ?', (9_999_999_999.99, buyer))
        with self.assertRaises(exc.DBAPIError):
            self.db.write('UPDATE offers SET amount = ? WHERE buyer_id = ?', (10 ** 10, buyer))

    def test_a_negative_or_zero_price_is_refused(self):
        farmer, buyer = self.user(), self.user('buyer')
        with self.assertRaises(exc.IntegrityError):
            self.offer(self.lot(farmer), buyer, farmer, price=0)

    def test_one_pending_bid_per_buyer_and_listing_but_not_once_it_is_closed(self):
        farmer, buyer = self.user(), self.user('buyer')
        lot = self.lot(farmer)
        first = self.offer(lot, buyer, farmer)
        with self.assertRaises(exc.IntegrityError):
            self.offer(lot, buyer, farmer)
        self.db.write("UPDATE offers SET status = 'Withdrawn' WHERE id = ?", (first,))
        self.offer(lot, buyer, farmer)                      # allowed again

    def test_one_live_order_per_lot_but_a_new_one_after_the_old_is_deleted(self):
        farmer = self.user()
        lot = self.lot(farmer)
        first = self.order(lot, farmer)
        with self.assertRaises(exc.IntegrityError):
            self.order(lot, farmer)
        self.db.write('UPDATE orders SET deleted_at = ? WHERE id = ?', (now_ms(), first))
        self.order(lot, farmer)                             # allowed: the first is deleted

    def test_an_account_with_records_cannot_be_deleted_outright(self):
        farmer = self.user()
        self.lot(farmer)
        with self.assertRaises(exc.IntegrityError):
            self.db.write('DELETE FROM users WHERE id = ?', (farmer,))

    def test_a_lot_with_an_order_cannot_be_deleted_outright(self):
        farmer = self.user()
        lot = self.lot(farmer)
        self.order(lot, farmer)
        with self.assertRaises(exc.IntegrityError):
            self.db.write('DELETE FROM lots WHERE id = ?', (lot,))

    def test_only_one_open_suspension_per_account(self):
        uid = self.user()
        self.db.write("INSERT INTO suspensions(user_id, reason, created_at) VALUES (?, 'x', ?)", (uid, now_ms()))
        with self.assertRaises(exc.IntegrityError):
            self.db.write("INSERT INTO suspensions(user_id, reason, created_at) VALUES (?, 'y', ?)", (uid, now_ms()))
        self.db.write('UPDATE suspensions SET lifted_at = ? WHERE user_id = ?', (now_ms(), uid))
        self.db.write("INSERT INTO suspensions(user_id, reason, created_at) VALUES (?, 'z', ?)", (uid, now_ms()))

    def test_a_failed_transaction_leaves_nothing_behind(self):
        uid = self.user()
        with self.assertRaises(ZeroDivisionError):
            with self.db.transaction() as c:
                c.execute('UPDATE users SET location = ? WHERE id = ?', ('half done', uid))
                1 / 0
        self.assertEqual(self.db.one('SELECT location FROM users WHERE id = ?', (uid,))['location'], '')


class DeletingAnAccount(DatabaseCase):
    def test_the_other_party_keeps_the_order_and_the_person_is_gone(self):
        farmer, buyer = self.user('farmer'), self.user('buyer')
        lot = self.lot(farmer)
        offer = self.offer(lot, buyer, farmer)
        order = self.order(lot, farmer, buyer)
        self.db.write("UPDATE users SET company = 'Acme', fpo = 'Some FPO' WHERE id = ?", (farmer,))
        self.db.write("INSERT INTO sessions(id, user_id, created_at, expires_at) VALUES ('s1', ?, ?, ?)", (farmer, now_ms(), now_ms()))
        phone = self.db.one('SELECT phone FROM users WHERE id = ?', (farmer,))['phone']

        with self.db.transaction() as c:
            remove_account(c, farmer, now_ms())

        self.assertTrue(self.db.one('SELECT 1 FROM orders WHERE id = ? AND buyer_id = ? AND deleted_at IS NULL', (order, buyer)), 'the buyer keeps the order')
        self.assertTrue(self.db.one('SELECT 1 FROM offers WHERE id = ?', (offer,)), 'the bid stays in the records')
        gone = self.db.one('SELECT * FROM users WHERE id = ?', (farmer,))
        self.assertIsNotNone(gone['deleted_at'])
        self.assertEqual((gone['full_name'], gone['phone_display'], gone['password_hash'], gone['company'], gone['fpo']), ('Deleted user', '', '', None, None))
        self.assertNotEqual(gone['phone'], phone)
        self.assertIsNone(self.db.one("SELECT 1 FROM sessions WHERE id = 's1'"))
        self.assertIsNotNone(self.db.one('SELECT deleted_at FROM lots WHERE id = ?', (lot,))['deleted_at'])
        self.assertEqual(self.db.one('SELECT status FROM offers WHERE id = ?', (offer,))['status'], 'Declined')
        # the number can be registered again
        self.db.write("INSERT INTO users(phone, phone_display, role, full_name, name, password_hash, created_at) VALUES (?, ?, 'farmer', 'New', 'New', 'x', ?)", (phone, phone, now_ms()))


class MigrationOnPostgres(unittest.TestCase):
    """The migration, run for real, produces exactly what the models describe and can be undone."""

    def test_upgrade_matches_the_models_and_downgrade_removes_everything(self):
        name = f'mig{os.getpid()}'
        base = os.environ.get('KM_TEST_DATABASE_URL') or 'postgresql+psycopg://km@127.0.0.1:5432/kisan_mitra'
        engine = create_engine(base, isolation_level='AUTOCOMMIT')
        with engine.connect() as c:
            c.exec_driver_sql(f'CREATE SCHEMA "{name}"')
        url = f"{base}{'&' if '?' in base else '?'}options={quote(f'-c search_path={name}')}"
        saved = os.environ.get('KM_DATABASE_URL')
        os.environ['KM_DATABASE_URL'] = url
        config = AlembicConfig(os.path.join(ROOT, 'alembic.ini'))
        scoped = create_engine(url)
        try:
            command.upgrade(config, 'head')
            with scoped.connect() as c:
                tables = set(inspect(c).get_table_names(schema=name))
                self.assertEqual(tables - {'alembic_version'}, set(schema.metadata.tables))
                diff = compare_metadata(MigrationContext.configure(c, opts={'compare_type': True, 'compare_server_default': True}), schema.metadata)
                self.assertEqual(diff, [], 'the database differs from the models')
            command.downgrade(config, 'base')
            with scoped.connect() as c:
                self.assertEqual(set(inspect(c).get_table_names(schema=name)), {'alembic_version'})
        finally:
            scoped.dispose()
            if saved is None:
                os.environ.pop('KM_DATABASE_URL', None)
            else:
                os.environ['KM_DATABASE_URL'] = saved
            with engine.connect() as c:
                c.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')
            engine.dispose()


if __name__ == '__main__':
    unittest.main()
