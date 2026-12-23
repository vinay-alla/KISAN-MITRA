"""scripts/legacy/sqlite_to_postgres.py: copies an old SQLite file into PostgreSQL, checks the counts, and never loses a row quietly."""
import hashlib
import io
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts' / 'legacy'))

import sqlite_to_postgres  # noqa: E402
from legacy_sqlite_schema import SQLITE_SCHEMA  # noqa: E402
from server.tests.testdb import TestSchema  # noqa: E402
from server.vault import Vault  # noqa: E402

MS = 1_780_000_123_456     # an arbitrary time in milliseconds, to check it survives the trip


def make_old_database(path, bad_rows=True):
    db = sqlite3.connect(path)
    db.executescript(SQLITE_SCHEMA)
    db.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '1'), ('signing_secret', 'keep-me')")
    for uid, role in ((1, 'farmer'), (2, 'buyer')):
        db.execute("INSERT INTO users(id, phone, phone_display, role, full_name, name, password_hash, created_at, last_login_at) VALUES (?,?,?,?,?,?,?,?,?)",
                   (uid, f'900000000{uid}', f'900000000{uid}', role, f'Person {uid}', f'P{uid}', 'hash', MS, MS + 1000))
    db.execute("INSERT INTO lots(id, user_id, crop, quantity, grade, created_at, updated_at) VALUES ('LOT-1', 1, 'Onion', 12.5, 'Grade A', ?, ?)", (MS, MS))
    db.execute("INSERT INTO offers(id, lot_id, buyer_id, farmer_id, buyer_name, farmer_name, crop, quantity, unit, price, amount, created_at, updated_at)"
               " VALUES ('OFR-1', 'LOT-1', 2, 1, 'B', 'F', 'Onion', 10, 'Quintals', 1650.567, 16505.67, ?, ?)", (MS, MS))
    db.execute("INSERT INTO orders(id, lot_id, farmer_id, buyer_id, offer_id, crop, quantity, unit, buyer_name, rate, amount, created_at, updated_at)"
               " VALUES ('ORD-1', 'LOT-1', 1, 2, 'OFR-1', 'Onion', 10, 'Quintals', 'B', 1650, 16500, ?, ?)", (MS, MS))
    db.execute("INSERT INTO notifications(user_id, kind, title, created_at) VALUES (1, 'offer', 'Hello', ?)", (MS,))
    db.execute("INSERT INTO user_activity(user_id, day) VALUES (1, '2026-06-01')")
    db.execute("INSERT INTO mandi_prices(crop, mandi_key, mandi, price_date, price, source, fetched_at) VALUES ('Onion', 'pune', 'Pune', '2026-06-01', 2100.5, 'test', ?)", (MS,))
    if bad_rows:
        # a bid whose farmer account is gone (the link is optional: cleared and listed)
        db.execute("INSERT INTO offers(id, lot_id, buyer_id, farmer_id, buyer_name, farmer_name, crop, quantity, unit, price, amount, status, created_at, updated_at)"
                   " VALUES ('OFR-2', 'LOT-1', 2, 99, 'B', 'F', 'Onion', 5, 'Quintals', 1500, 7500, 'Declined', ?, ?)", (MS, MS))
        # an order whose buyer account is gone
        db.execute("INSERT INTO lots(id, user_id, crop, quantity, grade, created_at, updated_at) VALUES ('LOT-2', 1, 'Onion', 5, 'Grade A', ?, ?)", (MS, MS))
        db.execute("INSERT INTO orders(id, lot_id, farmer_id, buyer_id, crop, quantity, unit, buyer_name, rate, amount, created_at, updated_at)"
                   " VALUES ('ORD-2', 'LOT-2', 1, 77, 'Onion', 5, 'Quintals', 'B', 1500, 7500, ?, ?)", (MS, MS))
        # a notification for an account that does not exist (required link: set aside)
        db.execute("INSERT INTO notifications(user_id, kind, title, created_at) VALUES (55, 'offer', 'Nobody home', ?)", (MS,))
        # a total that does not fit NUMERIC(12,2)
        db.execute("INSERT INTO offers(id, lot_id, buyer_id, farmer_id, buyer_name, farmer_name, crop, quantity, unit, price, amount, created_at, updated_at)"
                   " VALUES ('OFR-3', 'LOT-1', 2, 1, 'B', 'F', 'Onion', 5, 'Quintals', 1500, 20000000000, ?, ?)", (MS, MS))
    db.commit()
    db.close()


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class CopyCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = Path(self.tmp.name) / 'old.db'
        self.schema = TestSchema()

    def tearDown(self):
        self.schema.drop()
        self.tmp.cleanup()

    def run_copy(self, **kw):
        before = digest(self.old)
        out = io.StringIO()
        status, report = sqlite_to_postgres.copy(self.old, self.schema.url, schema=self.schema.name, out=lambda s: out.write(s + '\n'), **kw)
        self.assertEqual(digest(self.old), before, 'the SQLite file must never change')
        return status, report, out.getvalue()

    def pg(self, sql, **params):
        engine = create_engine(self.schema.url, connect_args={'options': f'-c search_path={self.schema.name}'})
        try:
            with engine.begin() as c:
                return c.execute(text(sql), params).fetchall()
        finally:
            engine.dispose()


class CleanData(CopyCase):
    def test_everything_is_copied_counted_and_converted(self):
        make_old_database(self.old, bad_rows=False)
        status, report, out = self.run_copy()
        self.assertEqual(status, 0, out)
        self.assertTrue(report['committed'])
        for name, t in report['tables'].items():
            self.assertEqual(t['sqlite'], t['copied'] + t['setAside'], name)
        self.assertEqual(report['tables']['users']['copied'], 2)
        self.assertEqual(report['tables']['offers']['copied'], 1)
        self.assertEqual(report['setAside'], [])
        # the time survives to the millisecond; money has two decimals (and the rounding was counted); a date is a date
        row = self.pg('SELECT (EXTRACT(EPOCH FROM created_at) * 1000)::bigint FROM users WHERE id = 1')[0][0]
        self.assertEqual(row, MS)
        self.assertEqual(str(self.pg("SELECT price FROM offers WHERE id = 'OFR-1'")[0][0]), '1650.57')
        self.assertEqual(report['rounded'], {'offers.price': 1})
        self.assertEqual(str(self.pg("SELECT day FROM user_activity")[0][0]), '2026-06-01')
        self.assertEqual(str(self.pg("SELECT price FROM mandi_prices")[0][0]), '2100.50')
        self.assertEqual(self.pg("SELECT value FROM meta WHERE key = 'signing_secret'")[0][0], 'keep-me')
        self.assertEqual(self.pg("SELECT value FROM meta WHERE key = 'schema_version'")[0][0], '2')

    def test_pan_and_gstin_are_encrypted_on_the_way_and_need_the_key(self):
        make_old_database(self.old, bad_rows=False)
        db = sqlite3.connect(self.old)
        db.execute("INSERT INTO kyc_applications(user_id, kind, pan, gstin, status, submitted_at) VALUES (2, 'buyer', 'ABCDE1234F', '27ABCDE1234F1Z5', 'approved', ?)", (MS,))
        db.commit()
        db.close()
        with mock.patch.dict(os.environ, {'KM_DATA_KEYS': ''}), self.assertRaises(SystemExit) as e:
            self.run_copy()
        self.assertIn('KM_DATA_KEYS', str(e.exception))
        self.assertEqual(self.pg('SELECT COUNT(*) FROM users')[0][0], 0, 'nothing was copied')
        with mock.patch.dict(os.environ, {'KM_DATA_KEYS': 'k' * 40}):
            self.assertEqual(self.run_copy()[0], 0)
        pan, gstin = self.pg('SELECT pan, gstin FROM kyc_applications')[0]
        opened = Vault(['k' * 40])
        self.assertEqual((opened.unseal(pan, 'kyc_applications.pan', 2), opened.unseal(gstin, 'kyc_applications.gstin', 2)), ('ABCDE1234F', '27ABCDE1234F1Z5'))

    def test_the_id_counters_continue_after_the_largest_copied_id(self):
        make_old_database(self.old, bad_rows=False)
        self.run_copy()
        new = self.pg("INSERT INTO users(phone, phone_display, role, full_name, name, password_hash, created_at) VALUES ('9111111111','x','farmer','N','N','h', now()) RETURNING id")
        self.assertEqual(new[0][0], 3)
        note = self.pg("INSERT INTO notifications(user_id, kind, title, created_at) VALUES (1,'k','t', now()) RETURNING id")
        self.assertEqual(note[0][0], 2)

    def test_it_stops_instead_of_copying_into_a_database_that_has_data(self):
        make_old_database(self.old, bad_rows=False)
        self.run_copy()
        with self.assertRaises(SystemExit) as stopped:
            self.run_copy()
        self.assertIn('already has rows', str(stopped.exception))

    def test_a_missing_file_is_reported(self):
        with self.assertRaises(SystemExit):
            sqlite_to_postgres.copy(Path(self.tmp.name) / 'nothing.db', self.schema.url, schema=self.schema.name, out=lambda s: None)


class BadRows(CopyCase):
    def test_bad_rows_are_reported_not_dropped_and_nothing_is_committed_by_default(self):
        make_old_database(self.old)
        status, report, out = self.run_copy()
        self.assertEqual(status, 2, out)
        self.assertFalse(report['committed'])
        self.assertEqual(self.pg('SELECT COUNT(*) FROM users')[0][0], 0, 'nothing may be committed while rows are set aside')
        aside = {(x['table'], str(x['key'])): x for x in report['setAside']}
        self.assertEqual(sorted(k[0] for k in aside), ['notifications', 'offers'])
        too_big = next(x for x in report['setAside'] if x['table'] == 'offers')
        self.assertIn('does not fit', too_big['reason'])
        self.assertEqual(too_big['row']['amount'], 20000000000)     # the original values are kept in the report
        cleared = {(x['table'], x['column']): x for x in report['linksCleared']}
        self.assertEqual(sorted(cleared), [('offers', 'farmer_id'), ('orders', 'buyer_id')])
        self.assertIn('NOT committed', out)

    def test_accepting_the_set_aside_rows_commits_the_rest_and_the_counts_still_add_up(self):
        make_old_database(self.old)
        status, report, out = self.run_copy(accept_set_aside=True)
        self.assertEqual(status, 0, out)
        self.assertTrue(report['committed'])
        for name, t in report['tables'].items():
            self.assertEqual(t['sqlite'], t['copied'] + t['setAside'], name)
        self.assertEqual(self.pg("SELECT farmer_id FROM offers WHERE id = 'OFR-2'")[0][0], None)       # cleared, not dropped
        self.assertEqual(self.pg("SELECT buyer_id FROM orders WHERE id = 'ORD-2'")[0][0], None)
        self.assertEqual(self.pg("SELECT COUNT(*) FROM offers WHERE id = 'OFR-3'")[0][0], 0)           # set aside, and listed
        self.assertEqual(self.pg('SELECT COUNT(*) FROM notifications')[0][0], 1)

    def test_a_row_that_breaks_a_new_unique_rule_is_set_aside_with_the_reason(self):
        make_old_database(self.old, bad_rows=False)
        db = sqlite3.connect(self.old)
        # two live orders for one lot: SQLite allowed it by accident, PostgreSQL's unique index does not
        db.execute("INSERT INTO orders(id, lot_id, farmer_id, buyer_id, crop, quantity, unit, buyer_name, rate, amount, created_at, updated_at)"
                   " VALUES ('ORD-9', 'LOT-1', 1, 2, 'Onion', 1, 'Quintals', 'B', 1, 1, ?, ?)", (MS, MS))
        db.commit()
        db.close()
        status, report, _ = self.run_copy()
        self.assertEqual(status, 2)
        self.assertEqual([(x['table'], x['key']['id']) for x in report['setAside']], [('orders', 'ORD-9')])
        self.assertIn('uq_orders_live_per_lot', report['setAside'][0]['reason'])


if __name__ == '__main__':
    unittest.main()
