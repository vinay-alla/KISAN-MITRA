"""The PostgreSQL schema, checked without a PostgreSQL server.

These compare server/schema.py with the old SQLite schema (frozen in scripts/legacy/legacy_sqlite_schema.py, which the
copy script reads) and with the first migration. They do not prove that PostgreSQL accepts the SQL or enforces the
rules: server/tests/test_postgres_rules.py does that against a real database.
"""
import importlib.util
import io
import re
import sqlite3
import sys
import unittest
from pathlib import Path

from server import messages, routes_community, routes_market, seed

HAVE_PACKAGES = all(importlib.util.find_spec(name) for name in ('sqlalchemy', 'alembic', 'psycopg'))
if HAVE_PACKAGES:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import Numeric, UniqueConstraint, create_mock_engine
    from sqlalchemy.dialects import postgresql

    from server import schema

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts' / 'legacy'))
from legacy_sqlite_schema import SQLITE_SCHEMA  # noqa: E402
SOFT_DELETED = {'users', 'lots', 'orders'}
ADDED_LATER = {'ingestion_runs', 'forecast_runs', 'forecast_series', 'otp_codes', 'kyc_documents', 'files', 'outbox', 'payments', 'payment_events',
               'admin_totp', 'admin_recovery_codes'}      # not in the SQLite schema: added by migrations 0002 to 0004, and 0007
ADDED_COLUMNS = {'users': {'phone_verified_at', 'onboarded_at', 'policy_version', 'policy_accepted_at', 'email', 'email_verified_at'},   # 0003, 0005, 0006
                 'lots': {'photo_file_id'}, 'chat_messages': {'image_file_id'}, 'crop_checks': {'thumbnail_file_id'},          # migration 0004
                 'orders': {'advance_paise', 'advance_paid_at'}, 'sessions': {'second_factor_at'}}          # 0007
MONEY = {
    'lots.asking_price', 'offers.price', 'offers.amount', 'orders.rate', 'orders.amount', 'demands.price',
    'pools.base_price', 'shared_trips.rate_per_km', 'shared_trips.solo_rate_per_km', 'trip_bookings.per_qtl',
    'trip_bookings.my_cost', 'price_reports.price', 'mandi_prices.price', 'price_alerts.target_price',
    'alert_events.price', 'alert_events.target_price', 'contracts.price', 'sale_choices.chosen_net',
    'sale_choices.baseline_net',
}


def sqlite_tables():
    """Every table of the current schema, as SQLite itself understands it."""
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.executescript(SQLITE_SCHEMA)
    out = {}
    for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
        name = row['name']
        columns = {c['name']: c for c in conn.execute(f'PRAGMA table_info({name})')}
        indexes = [(i['origin'], [x['name'] for x in conn.execute(f"PRAGMA index_info({i['name']})")])
                   for i in conn.execute(f'PRAGMA index_list({name})')]
        foreign = {(f['from'], f['table']) for f in conn.execute(f'PRAGMA foreign_key_list({name})')}
        out[name] = {'columns': columns, 'indexes': indexes, 'foreign': foreign}
    conn.close()
    return out


def model_keys(table):
    """The column lists PostgreSQL can search by: primary key, unique constraints and indexes."""
    keys = [[c.name for c in table.primary_key.columns]]
    keys += [[c.name for c in u.columns] for u in table.constraints if isinstance(u, UniqueConstraint)]
    keys += [[c.name for c in i.columns] for i in table.indexes]
    return keys


@unittest.skipUnless(HAVE_PACKAGES, 'pip install -r requirements.txt to check the PostgreSQL schema')
class NothingIsLostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = sqlite_tables()
        cls.new = {name: table for name, table in schema.metadata.tables.items() if name not in ADDED_LATER}

    def test_same_tables(self):
        self.assertEqual(sorted(self.new), sorted(self.old))
        self.assertEqual(len(self.new), 41)
        self.assertEqual(set(schema.metadata.tables) - set(self.new), ADDED_LATER)

    def test_same_columns_plus_soft_delete(self):
        for name, table in self.old.items():
            extra = ({'deleted_at'} if name in SOFT_DELETED else set()) | ADDED_COLUMNS.get(name, set())
            self.assertEqual({c.name for c in self.new[name].columns}, set(table['columns']) | extra, name)

    def test_same_primary_keys_nullability_and_defaults(self):
        for name, table in self.old.items():
            old_key = {c for c, info in table['columns'].items() if info['pk']}
            self.assertEqual({c.name for c in self.new[name].primary_key.columns}, old_key, name)
            for column, info in table['columns'].items():
                new = self.new[name].columns[column]
                self.assertEqual(not new.nullable, bool(info['notnull'] or info['pk']), f'{name}.{column} NOT NULL')
                default = None if new.server_default is None or new.identity is not None else str(new.server_default.arg)
                self.assertEqual(default, info['dflt_value'], f'{name}.{column} default')

    def test_every_foreign_key_and_index_is_still_there(self):
        for name, table in self.old.items():
            foreign = {(f.parent.name, f.column.table.name) for f in self.new[name].foreign_keys}
            self.assertLessEqual(table['foreign'], foreign, name)
            keys = model_keys(self.new[name])
            for origin, columns in table['indexes']:
                if origin == 'u':       # a UNIQUE rule must stay a rule, not just a search index
                    unique = [[c.name for c in u.columns] for u in self.new[name].constraints if isinstance(u, UniqueConstraint)]
                    self.assertIn(columns, unique, name)
                else:
                    self.assertTrue(any(k[:len(columns)] == columns for k in keys), f'{name} index on {columns}')


@unittest.skipUnless(HAVE_PACKAGES, 'pip install -r requirements.txt to check the PostgreSQL schema')
class TypeAndRuleTests(unittest.TestCase):
    def columns(self):
        return [(f'{t.name}.{c.name}', c) for t in schema.metadata.sorted_tables for c in t.columns]

    def test_money_is_numeric_12_2(self):
        found = {name for name, c in self.columns() if isinstance(c.type, Numeric) and (c.type.precision, c.type.scale) == (12, 2)}
        self.assertEqual(found, MONEY)

    def test_nothing_uses_floating_point_for_money_or_quantity(self):
        floating = {name for name, c in self.columns() if str(c.type.compile(dialect=postgresql.dialect())) == 'DOUBLE PRECISION'}
        self.assertEqual(floating, {'shared_trips.distance_km', 'price_alerts.radius_km', 'price_alerts.lat',
                                    'price_alerts.lon', 'alert_events.rise_pct'})

    def test_times_carry_a_time_zone(self):
        for name, column in self.columns():
            kind = str(column.type.compile(dialect=postgresql.dialect()))
            if name.endswith('_at') or name.endswith('.at'):
                self.assertEqual(kind, 'TIMESTAMP WITH TIME ZONE', name)
            else:
                self.assertNotEqual(kind, 'TIMESTAMP WITHOUT TIME ZONE', name)

    def test_foreign_keys_have_the_type_they_point_to(self):
        for table in schema.metadata.sorted_tables:
            for key in table.foreign_keys:
                self.assertIs(type(key.parent.type), type(key.column.type), f'{table.name}.{key.parent.name}')

    def test_names_fit_postgresql(self):
        for table in schema.metadata.sorted_tables:
            for item in [*table.constraints, *table.indexes]:
                self.assertLessEqual(len(str(item.name)), 63, item.name)

    def test_trade_records_survive_the_other_party(self):
        """Removing an account must never cascade into records somebody else relies on."""
        for name in ('lots', 'offers', 'orders', 'ratings', 'conversations', 'chat_messages', 'contracts', 'grievances',
                     'sale_choices', 'suspensions'):
            for key in schema.metadata.tables[name].foreign_keys:
                if key.column.table.name == 'users':
                    self.assertEqual(key.ondelete, 'RESTRICT', f'{name}.{key.parent.name}')
        lot = next(k for k in schema.metadata.tables['orders'].foreign_keys if k.column.table.name == 'lots')
        self.assertEqual(lot.ondelete, 'RESTRICT')

    def test_rules_enforced_only_in_code_before_now_have_unique_indexes(self):
        partial = {i.name: str(i.dialect_options['postgresql']['where'])
                   for t in schema.metadata.sorted_tables for i in t.indexes if i.dialect_options['postgresql']['where'] is not None}
        self.assertEqual(partial, {
            'uq_offers_pending_per_buyer_listing': "status = 'Pending'",
            'uq_orders_live_per_lot': 'deleted_at IS NULL',
            'uq_suspensions_open_per_user': 'lifted_at IS NULL',
            'uq_chat_reports_open_per_reporter': 'reviewed_at IS NULL',
            'uq_outbox_dedupe': 'dedupe_key IS NOT NULL',
            'uq_payments_one_paid_per_order': "status = 'paid'",
            'uq_payments_provider_payment': 'provider_payment_id IS NOT NULL',
        })

    def test_allowed_values_match_the_application(self):
        self.assertEqual(schema.LANGUAGES, tuple(messages.LANGUAGE_CODES))
        self.assertEqual(schema.LOT_STATUSES, routes_market.LOT_STATUSES)
        self.assertEqual(schema.GRADES, routes_market.GRADES)
        self.assertEqual(schema.GRIEVANCE_STATUSES, routes_community.GRIEVANCE_STATUSES)
        self.assertEqual(schema.GRIEVANCE_TYPES, (*routes_community.GRIEVANCE_TYPES, 'Chat report', 'Contract dispute'))
        self.assertEqual(schema.FEEDBACK_CATEGORIES, routes_community.FEEDBACK_CATEGORIES)
        self.assertEqual(schema.LAST_ORDER_STAGE, len(seed.catalogue()['orderStages']) - 1)
        for values in (schema.USER_ROLES, schema.OFFER_STATUSES, schema.CONTRACT_STATUSES):
            quoted = ','.join(f"'{v}'" for v in values)
            self.assertIn(quoted, SQLITE_SCHEMA)


def statements(sql):
    """SQL statements with comments, Alembic's bookkeeping and the order inside CREATE TABLE taken out."""
    sql = re.sub(r'^--.*$', '', sql, flags=re.M)
    out = []
    for statement in sql.split(';\n'):
        statement = statement.strip().rstrip(';')
        if not statement or statement in ('BEGIN', 'COMMIT') or 'alembic_version' in statement:
            continue
        if statement.startswith('CREATE TABLE'):
            head, body = statement.split('(', 1)
            lines = sorted(line.strip().rstrip(',') for line in body.rsplit(')', 1)[0].strip().split('\n'))
            statement = head.strip() + ' (' + ', '.join(lines) + ')'
        out.append(' '.join(statement.split()))
    return sorted(out)


def migration_sql(direction, revision):
    buffer = io.StringIO()
    config = Config(str(ROOT / 'alembic.ini'), output_buffer=buffer)
    getattr(command, direction)(config, revision, sql=True)
    return buffer.getvalue()


@unittest.skipUnless(HAVE_PACKAGES, 'pip install -r requirements.txt to check the PostgreSQL schema')
class MigrationTests(unittest.TestCase):
    """That the migrations together create exactly what the models describe is checked against a real PostgreSQL in
    test_postgres_rules.py (Alembic's compare_metadata), since a migration that adds a column cannot be compared as text."""

    def test_downgrade_removes_every_table(self):
        sql = migration_sql('downgrade', 'head:base')
        dropped = set(re.findall(r'^DROP TABLE (\w+);', sql, flags=re.M)) - {'alembic_version'}
        self.assertEqual(dropped, set(schema.metadata.tables))


if __name__ == '__main__':
    unittest.main()
