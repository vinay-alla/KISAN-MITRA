"""Consent, the download of a person's own data, deletion, and retention."""
import json
import unittest

from server import privacy
from server.config import Config
from server.schema import metadata
from server.tests.helpers import ApiTestCase
from server.util import now_ms

DAY = 86_400_000


def user_links():
    """Every (table, column) that points at users.id."""
    out = set()
    for table in metadata.tables.values():
        for column in table.columns:
            if any(fk.column.table.name == 'users' and fk.column.name == 'id' for fk in column.foreign_keys):
                out.add((table.name, column.name))
    return out


class TheListsCoverTheSchema(unittest.TestCase):
    """A new table that points at a person cannot be added without deciding what the download and the deletion do with it."""

    def test_every_link_to_a_user_is_in_the_download_or_explained(self):
        covered = {(table, c) for _name, table, columns, _out in privacy.EXPORT for c in columns} | set(privacy.NOT_EXPORTED)
        self.assertEqual(sorted(user_links() - covered), [], 'add these to EXPORT or NOT_EXPORTED (with a reason) in server/privacy.py')

    def test_every_link_to_a_user_is_erased_or_explained_as_kept(self):
        links = user_links()
        erased, kept = set(privacy.ERASED), set(privacy.KEPT)
        self.assertEqual(sorted(links - erased - kept), [], 'add these to ERASED or KEPT (with a reason) in server/privacy.py')
        self.assertEqual(sorted(erased & kept), [], 'a pair cannot be both erased and kept')
        self.assertEqual(sorted(erased - links), [], 'ERASED names a column that does not point at a user')
        self.assertEqual(sorted(kept - links - {('audit_log', 'user_id')}), [], 'KEPT names a column that does not point at a user')

    def test_the_download_names_real_tables_and_columns(self):
        for name, table, columns, left_out in privacy.EXPORT:
            self.assertIn(table, metadata.tables, name)
            have = set(metadata.tables[table].columns.keys())
            self.assertTrue(set(columns) <= have, (name, columns))
            self.assertTrue(left_out <= have, (name, left_out))

    def test_secrets_never_go_into_the_download(self):
        left_out = {(table, c) for _n, table, _cols, out in privacy.EXPORT for c in out}
        for pair in (('users', 'password_hash'), ('sessions', 'id'), ('push_subscriptions', 'p256dh'), ('push_subscriptions', 'auth'),
                     ('kyc_documents', 'data'), ('files', 'storage_key')):
            self.assertIn(pair, left_out)

    def test_names_in_the_download_are_unique(self):
        names = [n for n, *_ in privacy.EXPORT]
        self.assertEqual(len(names), len(set(names)))


class Consent(ApiTestCase):
    cfg_overrides = {'require_consent': True, 'policy_version': 'v-test'}

    def test_health_says_which_version_is_in_force(self):
        health = self.ok('GET', '/api/health')
        self.assertEqual(health['policy'], {'version': 'v-test', 'required': True})

    def test_an_account_cannot_be_made_without_accepting(self):
        body = {'role': 'farmer', 'fullName': 'No Consent', 'phone': '9111111111', 'password': 'secret1'}
        self.err('POST', '/api/auth/register', body, status=400, code='policy_not_accepted')
        self.err('POST', '/api/auth/register', {**body, 'acceptPolicy': 'an-old-version'}, status=400, code='policy_not_accepted')
        self.err('POST', '/api/auth/register', {**body, 'acceptPolicy': True}, status=400, code='policy_not_accepted')

    def test_accepting_is_recorded_with_the_version_and_the_time(self):
        body = {'role': 'farmer', 'fullName': 'Consent Given', 'phone': '9111111112', 'password': 'secret1', 'acceptPolicy': 'v-test'}
        got = self.ok('POST', '/api/auth/register', body, status=201)
        self.assertEqual(got['user']['policyVersion'], 'v-test')
        row = self.app_db().one('SELECT policy_version, policy_accepted_at FROM users WHERE phone = ?', ('9111111112',))
        self.assertEqual(row['policy_version'], 'v-test')
        self.assertIsNotNone(row['policy_accepted_at'])

    def app_db(self):
        return self.httpd.app.db

    def signed_in_without_consent(self, phone):
        got = self.ok('POST', '/api/auth/register', {'role': 'farmer', 'fullName': 'Older Account', 'phone': phone, 'password': 'secret1', 'acceptPolicy': 'v-test'}, status=201)
        self.app_db().write('UPDATE users SET policy_version = ? WHERE phone = ?', ('v-old', phone))          # the notice changed after they signed up
        return got['token']

    def test_after_a_new_version_a_person_can_read_but_not_write_until_they_accept(self):
        token = self.signed_in_without_consent('9111111113')
        self.ok('GET', '/api/lots', token=token)                                                    # reading is fine
        self.err('POST', '/api/lots', {'crop': 'Onion', 'quantity': 5, 'grade': 'Grade A'}, token, status=403, code='policy_not_accepted')
        self.err('POST', '/api/me/policy', {'version': 'v-old'}, token, status=400, code='policy_changed')
        self.ok('POST', '/api/me/policy', {'version': 'v-test'}, token)
        self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 5, 'grade': 'Grade A'}, token, status=201)

    def test_without_accepting_a_person_can_still_sign_out_and_delete_their_account(self):
        token = self.signed_in_without_consent('9111111114')
        self.ok('DELETE', '/api/me', {'password': 'secret1'}, token)
        token = self.signed_in_without_consent('9111111115')
        self.ok('POST', '/api/auth/logout', {}, token)

    def test_demo_accounts_are_never_asked(self):
        self.assertTrue(self.demo('farmer'))
        token = self.demo('farmer')
        self.ok('PATCH', '/api/me', {'language': 'English'}, token)


class ConsentOffByDefault(ApiTestCase):
    def test_nothing_changes_when_consent_is_not_required(self):
        self.assertFalse(self.ok('GET', '/api/health')['policy']['required'])
        token, user, _ = self.register('farmer')
        self.assertIsNone(user['policyVersion'])
        self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 5, 'grade': 'Grade A'}, token, status=201)


class Download(ApiTestCase):
    cfg_overrides = {'export_per_hour': 3}

    def test_it_needs_a_sign_in(self):
        self.err('GET', '/api/me/export', status=401)

    def test_it_holds_the_persons_own_records_and_no_secrets(self):
        token, user, body = self.register('farmer')
        self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 12, 'grade': 'Grade A', 'location': 'Pune', 'photo': 'data:image/png;base64,AAAA'}, token, status=201)
        data = self.ok('GET', '/api/me/export', token=token)
        text = json.dumps(data)
        self.assertEqual(data['account']['full_name'], body['fullName'])
        self.assertEqual(len(data['lots']), 1)
        self.assertEqual(data['lots'][0]['crop'], 'Onion')
        self.assertNotIn('photo', data['lots'][0], 'picture contents stay out of the download')
        self.assertNotIn('password_hash', data['account'])
        self.assertNotIn(token, text, 'the session token is a secret')
        self.assertTrue(data['signIns'], 'the sign-ins are listed')
        self.assertTrue(all('id' not in s for s in data['signIns']))
        self.assertTrue(any(a['action'] == 'register' for a in data['actionLog']))

    def test_it_holds_nothing_about_anybody_else(self):
        token_a, _, body_a = self.register('farmer')
        token_b, user_b, body_b = self.register('buyer')
        self.ok('POST', '/api/lots', {'crop': 'Wheat', 'quantity': 3, 'grade': 'Grade A'}, token_b if False else token_a, status=201)
        text = json.dumps(self.ok('GET', '/api/me/export', token=token_a))
        self.assertNotIn(body_b['phone'], text)
        self.assertNotIn(body_b['fullName'], text)

    def test_it_can_be_asked_for_only_a_few_times_an_hour(self):
        token, _, _ = self.register('farmer')
        for _ in range(3):
            self.ok('GET', '/api/me/export', token=token)
        s, data, headers = self.call('GET', '/api/me/export', token=token)
        self.assertEqual((s, data['error']['code']), (429, 'rate_limited'))
        self.assertTrue(headers['Retry-After'])

    def test_asking_is_written_to_the_action_log(self):
        token, user, _ = self.register('farmer')
        self.ok('GET', '/api/me/export', token=token)
        self.assertTrue(self.httpd.app.db.one("SELECT 1 FROM audit_log WHERE user_id = ? AND action = 'data_export'", (user['id'],)))


class Deletion(ApiTestCase):
    def leftovers(self, needles):
        """Every text column of every table, searched for each needle. Returns {table.column: count}."""
        found = {}
        db = self.httpd.app.db
        for table in metadata.tables.values():
            for column in table.columns:
                if str(column.type) not in ('TEXT', 'VARCHAR'):
                    continue
                for needle in needles:
                    n = db.one(f'SELECT count(*) AS n FROM {table.name} WHERE {column.name} LIKE ?', (f'%{needle}%',))['n']
                    if n:
                        found[f'{table.name}.{column.name}'] = n
        return found

    def test_no_phone_number_or_name_is_left_behind(self):
        token, user, body = self.register('farmer', location='Pune')
        self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 12, 'grade': 'Grade A', 'location': 'Pune', 'photo': 'data:image/png;base64,AAAA'}, token, status=201)
        self.ok('POST', '/api/alerts', {'crop': 'Onion', 'mandi': 'Pune', 'targetPrice': 3000}, token, status=201)
        self.ok('POST', '/api/feedback', {'rating': 4, 'category': 'Idea', 'message': 'nice app'}, token, status=201)
        self.assertGreater(len(self.leftovers([body['phone']])), 0, 'the test needs the number to be in the database before it checks that it is gone')
        self.ok('DELETE', '/api/me', {'password': 'secret1'}, token)
        gone = self.leftovers([body['phone'], body['fullName']])
        self.assertEqual(gone, {}, 'personal text still in the database')

    def test_pictures_and_other_personal_rows_go_and_the_account_row_stays_anonymous(self):
        token, user, _ = self.register('farmer')
        lot = self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 12, 'grade': 'Grade A', 'photo': 'data:image/png;base64,AAAA'}, token, status=201)['lot']
        self.ok('POST', '/api/feedback', {'rating': 5, 'category': 'Idea', 'message': 'hello there'}, token, status=201)
        db = self.httpd.app.db
        self.assertTrue(db.one('SELECT photo FROM lots WHERE id = ?', (lot['id'],))['photo'])
        self.ok('DELETE', '/api/me', {'password': 'secret1'}, token)
        self.assertIsNone(db.one('SELECT photo FROM lots WHERE id = ?', (lot['id'],))['photo'])
        self.assertIsNone(db.one('SELECT 1 FROM feedback WHERE user_id = ?', (user['id'],)))
        row = db.one('SELECT * FROM users WHERE id = ?', (user['id'],))
        self.assertEqual((row['full_name'], row['password_hash'], row['phone_display']), ('Deleted user', '', ''))
        self.assertTrue(row['phone'].startswith('deleted:'))
        self.assertIsNotNone(row['deleted_at'])

    def test_the_address_in_the_action_log_is_cleared(self):
        token, user, _ = self.register('farmer')
        db = self.httpd.app.db
        self.assertTrue(db.one('SELECT ip FROM audit_log WHERE user_id = ? ORDER BY id LIMIT 1', (user['id'],))['ip'])
        self.ok('DELETE', '/api/me', {'password': 'secret1'}, token)
        self.assertEqual({r['ip'] for r in db.all('SELECT ip FROM audit_log WHERE user_id = ?', (user['id'],))}, {None})

    def test_an_open_order_stops_the_deletion(self):
        token, user, _ = self.register('farmer')
        db = self.httpd.app.db
        lot = self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 12, 'grade': 'Grade A'}, token, status=201)['lot']
        buyer_token, buyer, _ = self.register('buyer')
        now = now_ms()
        db.write("INSERT INTO orders(id, lot_id, farmer_id, buyer_id, crop, quantity, unit, buyer_name, rate, amount, stage, created_at, updated_at)"
                 " VALUES ('ORD-PRIV-1', ?, ?, ?, 'Onion', 12, 'qtl', 'B', 1000, 12000, 1, ?, ?)", (lot['id'], user['id'], buyer['id'], now, now))
        self.err('DELETE', '/api/me', {'password': 'secret1'}, token, status=409, code='open_orders')
        self.err('DELETE', '/api/me', {'password': 'secret1'}, buyer_token, status=409, code='open_orders')
        db.write("UPDATE orders SET stage = 4 WHERE id = 'ORD-PRIV-1'")
        self.ok('DELETE', '/api/me', {'password': 'secret1'}, token)
        kept = db.one("SELECT buyer_name, farmer_id FROM orders WHERE id = 'ORD-PRIV-1'")
        self.assertEqual(kept['farmer_id'], user['id'], 'the buyer keeps the record of the sale')


class Retention(ApiTestCase):
    cfg_overrides = {'audit_keep_days': 30, 'deleted_chat_keep_days': 10}

    def test_old_action_log_lines_go_and_recent_ones_stay(self):
        db = self.httpd.app.db
        db.write("INSERT INTO audit_log(at, action) VALUES (?, 'old-line')", (now_ms() - 40 * DAY,))
        db.write("INSERT INTO audit_log(at, action) VALUES (?, 'recent-line')", (now_ms() - 5 * DAY,))
        counts = privacy.apply_retention(self.httpd.app)
        self.assertGreaterEqual(counts['audit_log'], 1)
        self.assertIsNone(db.one("SELECT 1 FROM audit_log WHERE action = 'old-line'"))
        self.assertTrue(db.one("SELECT 1 FROM audit_log WHERE action = 'recent-line'"))
        self.assertEqual(privacy.apply_retention(self.httpd.app)['audit_log'], 0, 'running it twice is harmless')

    def test_chat_text_of_a_deleted_account_goes_after_the_period_and_not_before(self):
        db = self.httpd.app.db
        farmer_token, farmer, _ = self.register('farmer')
        buyer_token, buyer, _ = self.register('buyer')
        now = now_ms()
        conv = db.one('INSERT INTO conversations(farmer_id, buyer_id, kind, ref, crop, created_at, last_at) VALUES (?,?,?,?,?,?,?) RETURNING id', (farmer['id'], buyer['id'], 'lot', 'LOT-X', 'Onion', now, now))['id']
        for sender, text in ((farmer['id'], 'from the farmer'), (buyer['id'], 'from the buyer')):
            db.write('INSERT INTO chat_messages(conversation_id, sender_id, body, client_id, created_at) VALUES (?,?,?,?,?)', (conv, sender, text, f'c{sender}', now))
        db.write('UPDATE users SET deleted_at = ? WHERE id = ?', (now - 5 * DAY, farmer['id']))
        privacy.apply_retention(self.httpd.app)
        self.assertEqual(db.one('SELECT count(*) AS n FROM chat_messages WHERE conversation_id = ?', (conv,))['n'], 2, 'not yet: five days is under the ten kept')
        db.write('UPDATE users SET deleted_at = ? WHERE id = ?', (now - 11 * DAY, farmer['id']))
        privacy.apply_retention(self.httpd.app)
        left = [r['body'] for r in db.all('SELECT body FROM chat_messages WHERE conversation_id = ?', (conv,))]
        self.assertEqual(left, ['from the buyer'], 'only what the deleted person wrote is erased')

    def test_an_open_report_keeps_the_evidence(self):
        db = self.httpd.app.db
        farmer_token, farmer, _ = self.register('farmer')
        buyer_token, buyer, _ = self.register('buyer')
        now = now_ms()
        conv = db.one('INSERT INTO conversations(farmer_id, buyer_id, kind, ref, crop, created_at, last_at) VALUES (?,?,?,?,?,?,?) RETURNING id', (farmer['id'], buyer['id'], 'lot', 'LOT-X', 'Onion', now, now))['id']
        db.write("INSERT INTO chat_messages(conversation_id, sender_id, body, client_id, created_at) VALUES (?,?,'evidence','e1',?)", (conv, farmer['id'], now))
        db.write("INSERT INTO chat_reports(conversation_id, reporter_id, reason, created_at) VALUES (?,?,'abuse',?)", (conv, buyer['id'], now))
        db.write('UPDATE users SET deleted_at = ? WHERE id = ?', (now - 30 * DAY, farmer['id']))
        privacy.apply_retention(self.httpd.app)
        self.assertTrue(db.one("SELECT 1 FROM chat_messages WHERE body = 'evidence'"))

    def test_the_scheduler_knows_the_job(self):
        from server import jobs
        names = [n for n, _path, every in jobs.schedule(Config(quiet=True)) if every]
        self.assertIn('apply_retention', names)


if __name__ == '__main__':
    unittest.main()
