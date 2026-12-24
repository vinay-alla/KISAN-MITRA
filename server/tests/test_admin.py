"""The admin role: who may reach it, the audit trail, KYC, grievances, suspension, flagged chats and metrics."""
import contextlib
import io
import itertools
import os
import re
import subprocess
import sys
import unittest
from datetime import timedelta
from pathlib import Path

from server import alerts, contracts
from server.core import ROUTER
from server.events import discard_events
from server.tests.helpers import ApiTestCase
from server.tests.test_contracts import DAY_MS, ContractCase
from server.tests.test_realtime import Stream
from server.util import now_ms

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import make_admin  # noqa: E402

HOUR_MS = 3_600_000
KEY = {'X-Admin-Key': 'test-admin'}
_unique = itertools.count(1)


def admin_routes():
    """(method, concrete path) for every route declared as an admin route."""
    for method, rx, _fn, auth, _roles in ROUTER.routes:
        if auth == 'admin':
            yield method, re.sub(r'\(\?P<\w+>\[\^/\]\+\)', '1', rx.pattern[1:-1])


class AdminHelpers:
    """Mixed into an ApiTestCase."""

    def db(self):
        return self.httpd.app.db

    def admin(self):
        token, user, body = self.register('farmer', location='Pune')
        make_admin.set_admin(self.db(), body['phone'])
        return token, user, body

    def log(self, **where):
        clause = ' AND '.join(f'{k} = ?' for k in where) or '1'
        return self.db().all(f'SELECT * FROM admin_audit WHERE {clause} ORDER BY id', tuple(where.values()))

    def notes(self, token, kind):
        return [n for n in self.ok('GET', '/api/notifications', token=token)['notifications'] if n['kind'] == kind]

    def grievance(self, token, hours_ago=0):
        made = self.ok('POST', '/api/grievances', {'type': 'Payment delay', 'description': 'The payment has not arrived yet.'}, token, 201)['grievance']
        if hours_ago:
            self.db().write('UPDATE grievances SET created_at = ? WHERE id = ?', (now_ms() - int(hours_ago * HOUR_MS), made['id']))
        return made['id']

    def deal(self):
        """A farmer's lot with one pending bid on it."""
        farmer, fu, fbody = self.register('farmer', location='Nashik')
        buyer, bu, bbody = self.register('buyer', company=f'Admin Test Traders {next(_unique)}')
        lot = self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 40, 'grade': 'Grade A', 'location': 'Nashik'}, farmer, 201)['lot']
        offer = self.ok('POST', '/api/offers', {'lotId': lot['id'], 'farmerLotId': lot['id'], 'price': 1600, 'quantity': 40}, buyer, 201)['offer']
        return {'farmer': farmer, 'buyer': buyer, 'fu': fu, 'bu': bu, 'fbody': fbody, 'bbody': bbody, 'lot': lot, 'offer': offer}

    def accept_bid(self, p, status=201):
        body = {'optionId': p['offer']['id'], 'offerId': p['offer']['id'], 'buyer': 'x', 'rate': 1600}
        return self.call('POST', f"/api/lots/{p['lot']['id']}/accept", body, p['farmer'])[:2]

    def say(self, token, chat_id, text, status=201):
        return self.ok('POST', f'/api/chats/{chat_id}/messages', {'body': text, 'clientId': f'MSG-adm-{next(_unique)}'}, token, status)


# ------------------------------------------------------------------ who gets in

class Access(AdminHelpers, ApiTestCase):
    def test_every_admin_path_is_declared_as_an_admin_route(self):
        paths = [(rx.pattern, auth) for _m, rx, _f, auth, _r in ROUTER.routes if rx.pattern.startswith('^/api/admin')]
        self.assertGreater(len(paths), 15)
        steps = {f'^/api/admin/2fa{p}$' for p in ('', '/setup', '/confirm', '/verify', '/recovery')}      # how an admin passes the second step
        self.assertEqual({p for p, auth in paths if auth != 'admin'}, steps)
        self.assertEqual({p for p, auth in paths if auth == 'admin_session'}, steps)

    def test_non_admins_get_403_on_every_admin_route(self):
        people = {role: self.register(role)[0] for role in ('farmer', 'buyer', 'fpo_operator')}
        people.update({f'demo {role}': self.demo(role) for role in ('farmer', 'buyer', 'fpo_operator')})
        before = {t: self.db().one(f'SELECT COUNT(*) AS n FROM {t}')['n'] for t in ('suspensions', 'kyc_applications', 'mandi_prices', 'admins')}
        routes = list(admin_routes())
        self.assertGreater(len(routes), 15)
        body = {'decision': 'approve', 'action': 'suspend', 'reason': 'let me in', 'note': 'let me in', 'adminId': 1, 'records': [], 'version': 1}
        for who, token in people.items():
            for method, path in routes:
                with self.subTest(who=who, route=f'{method} {path}'):
                    s, data, _ = self.call(method, path, None if method == 'GET' else body, token)
                    self.assertEqual((s, data['error']['code']), (403, 'forbidden'))
                    # a made-up key does not help
                    s, data, _ = self.call(method, path, None if method == 'GET' else body, token, headers={'X-Admin-Key': 'guess'})
                    self.assertIn(s, (403, 429))
        for table, n in before.items():
            self.assertEqual(self.db().one(f'SELECT COUNT(*) AS n FROM {table}')['n'], n, table)
        self.assertTrue(self.log(outcome='denied'))

    def test_signed_out_callers_get_401_on_every_admin_route(self):
        for method, path in admin_routes():
            with self.subTest(route=f'{method} {path}'):
                s, _, _ = self.call(method, path, None if method == 'GET' else {})
                self.assertEqual(s, 401)

    def test_the_role_is_granted_only_from_the_server_console(self):
        token, user, body = self.register('buyer', company='Wants Power', isAdmin=True)
        self.assertNotIn('isAdmin', user)
        self.ok('PATCH', '/api/me', {'isAdmin': True}, token)
        self.err('GET', '/api/admin/metrics', token=token, status=403)

        make_admin.set_admin(self.db(), body['phone'])
        self.assertTrue(self.ok('GET', '/api/auth/me', token=token)['user']['isAdmin'])
        self.assertTrue(self.ok('GET', '/api/sync', token=token)['user']['isAdmin'])
        self.ok('GET', '/api/admin/metrics', token=token)

        make_admin.set_admin(self.db(), body['phone'], revoke=True)
        self.assertFalse(self.ok('GET', '/api/auth/me', token=token)['user']['isAdmin'])
        self.err('GET', '/api/admin/metrics', token=token, status=403)
        self.assertEqual([r['action'] for r in self.log(admin_name='server console')][-2:], ['grant_admin', 'revoke_admin'])

    def test_demo_accounts_and_unknown_numbers_cannot_be_made_admin(self):
        for phone in ('9876543210', '9123456789', '9988766554', '9000000000'):
            with self.assertRaises(ValueError):
                make_admin.set_admin(self.db(), phone)
        with self.assertRaises(ValueError):
            make_admin.set_admin(self.db(), self.register('farmer')[2]['phone'], revoke=True)

    def test_console_script_on_a_console_that_cannot_show_the_name(self):
        _, _, body = self.register('farmer', fullName='आशा पाटिल')
        env = {**os.environ, 'KM_DATABASE_URL': self.httpd.app.cfg.database_url, 'KM_DB_SCHEMA': self.httpd.app.cfg.db_schema, 'PYTHONIOENCODING': 'cp1252'}
        done = subprocess.run([sys.executable, 'scripts/make_admin.py', body['phone']], cwd=Path(__file__).resolve().parents[2], env=env, capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(b'is now an admin', done.stdout)

    def test_console_script(self):
        token, _, body = self.register('farmer')
        saved = {k: os.environ.get(k) for k in ('KM_DATABASE_URL', 'KM_DB_SCHEMA')}
        os.environ['KM_DATABASE_URL'] = self.httpd.app.cfg.database_url
        os.environ['KM_DB_SCHEMA'] = self.httpd.app.cfg.db_schema
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(make_admin.main([body['phone']]), 0)
                self.assertEqual(make_admin.main(['9000000000']), 1)
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.update({k: v})
        self.assertIn('is now', out.getvalue())
        self.assertIn('No account', err.getvalue())
        self.ok('GET', '/api/admin/metrics', token=token)


class KeyGuessing(ApiTestCase):
    def test_wrong_keys_are_rate_limited(self):
        codes = [self.call('GET', '/api/admin/stats', headers={'X-Admin-Key': f'wrong{i}'})[0] for i in range(12)]
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10:], [429, 429])


# ------------------------------------------------------------------ the audit trail

class Audit(AdminHelpers, ApiTestCase):
    def test_every_action_is_written_down_including_the_ones_that_fail(self):
        token, me, _ = self.admin()
        changing = [(m, p) for m, p in admin_routes() if m != 'GET']
        self.assertGreater(len(changing), 8)
        for method, path in changing:
            with self.subTest(route=f'{method} {path}'):
                before = len(self.log(admin_id=me['id']))
                s, _, _ = self.call(method, path, {}, token)
                rows = self.log(admin_id=me['id'])
                self.assertEqual(len(rows), before + 1)
                self.assertEqual((rows[-1]['method'], rows[-1]['path'], rows[-1]['admin_name']), (method, path, me['fullName']))
                self.assertNotEqual(rows[-1]['outcome'], 'started')
                self.assertEqual(rows[-1]['outcome'] == 'ok', s < 400)

    def test_reads_of_private_data_are_logged_and_plain_reads_are_not(self):
        token, me, _ = self.admin()
        for path in ('/api/admin/metrics', '/api/admin/grievances', '/api/admin/audit', '/api/admin/chat-reports'):
            self.ok('GET', path, token=token)
        self.assertEqual(self.log(admin_id=me['id']), [])
        self.ok('GET', '/api/admin/users', token=token)
        self.ok('GET', '/api/admin/kyc', token=token)
        self.assertEqual([r['action'] for r in self.log(admin_id=me['id'])], ['user_list', 'kyc_queue'])
        entries = self.ok('GET', '/api/admin/audit?limit=1', token=token)['entries']
        self.assertEqual((len(entries), entries[0]['action'], entries[0]['admin']), (1, 'kyc_queue', me['fullName']))

    def test_actions_with_the_key_are_logged_too(self):
        s, _, _ = self.call('POST', '/api/admin/mandi-prices', {'records': [{'crop': 'Onion', 'mandi': 'Nashik', 'price': 1500, 'date': alerts.today_ist().isoformat()}]}, headers=KEY)
        self.assertEqual(s, 200)
        row = self.log(path='/api/admin/mandi-prices')[-1]
        self.assertEqual((row['admin_id'], row['admin_name'], row['outcome']), (None, 'admin key', 'ok'))


# ------------------------------------------------------------------ KYC

class Kyc(AdminHelpers, ApiTestCase):
    GOOD = {'pan': 'ABCDE1234F', 'gstin': '27ABCDE1234F1Z5', 'fssai': '12345678901234'}

    def waiting(self, token, user_id):
        return next(a for a in self.ok('GET', '/api/admin/kyc', token=token)['applications'] if a['userId'] == user_id)

    def decide(self, token, user_id, decision, status=200, **body):
        return self.ok('POST', f'/api/admin/kyc/{user_id}/decision', {'decision': decision, **body}, token, status)

    def test_only_the_shape_of_the_numbers_is_checked_before_a_person_decides(self):
        buyer, _, _ = self.register('buyer', company='Shape Traders')
        for change in ({'pan': 'ABC'}, {'pan': None}, {'gstin': ''}, {'gstin': '27ABCDE1234F1X5'}, {'gstin': '27ZZZZZ9999Z1Z5'}, {'fssai': '123'}):
            with self.subTest(change=change):
                self.err('PUT', '/api/kyc', {**self.GOOD, **change}, buyer)
        sent = self.ok('PUT', '/api/kyc', {'pan': 'abcde 1234f', 'gstin': '27abcde1234f1z5'}, buyer)['application']
        self.assertEqual((sent['status'], sent['pan'], sent['gstin']), ('pending', 'ABCDE1234F', '27ABCDE1234F1Z5'))
        self.assertNotIn('fssai', sent)
        self.assertEqual(self.ok('GET', '/api/kyc', token=buyer)['application']['version'], 1)

    def test_who_may_send_details(self):
        self.err('PUT', '/api/kyc', self.GOOD, self.register('farmer')[0], 403)
        self.err('PUT', '/api/kyc', self.GOOD, self.demo('buyer'), 403, 'demo_locked')
        self.err('PUT', '/api/kyc', {'registration': 'MH-12345'}, self.register('fpo_operator')[0], 409, 'no_fpo')

    def test_approve_and_reject_with_notes(self):
        admin, me, _ = self.admin()
        p = self.deal()
        self.ok('PUT', '/api/kyc', self.GOOD, p['buyer'])
        app = self.waiting(admin, p['bu']['id'])
        self.assertEqual((app['company'], app['pan']), (p['bu']['company'], 'ABCDE1234F'))
        self.decide(admin, p['bu']['id'], 'reject', 400, version=app['version'])                      # a rejection must say why
        self.decide(admin, p['bu']['id'], 'reject', version=app['version'], note='The GSTIN belongs to another firm.')
        mine = self.ok('GET', '/api/kyc', token=p['buyer'])['application']
        self.assertEqual((mine['status'], mine['note']), ('rejected', 'The GSTIN belongs to another firm.'))
        self.assertIn('another firm', self.notes(p['buyer'], 'kyc')[0]['body'])
        self.decide(admin, p['bu']['id'], 'approve', 409, version=app['version'])                     # already decided

        self.ok('PUT', '/api/kyc', self.GOOD, p['buyer'])
        stale = self.ok('POST', f"/api/admin/kyc/{p['bu']['id']}/decision", {'decision': 'approve', 'version': app['version']}, admin, 409)
        self.assertEqual(stale['error']['code'], 'stale_application')
        self.decide(admin, p['bu']['id'], 'approve', version=self.waiting(admin, p['bu']['id'])['version'])
        offer = self.ok('GET', '/api/sync', token=p['farmer'])['offers'][0]
        self.assertTrue(offer['buyerReputation']['kycApproved'])                                      # the farmer can see it
        self.assertIn('approve', self.log(entity='kyc')[-1]['note'])

        self.ok('PATCH', '/api/me', {'company': p['bu']['company']}, p['buyer'])
        self.assertEqual(self.ok('GET', '/api/kyc', token=p['buyer'])['application']['status'], 'approved')
        self.ok('PATCH', '/api/me', {'company': 'A Different Name'}, p['buyer'])                      # approval was for the old name
        self.assertEqual(self.ok('GET', '/api/kyc', token=p['buyer'])['application']['status'], 'pending')
        self.assertIsNone(self.ok('GET', '/api/sync', token=p['farmer'])['offers'][0]['buyerReputation'])

    def test_approving_an_fpo_operator_opens_the_member_view(self):
        admin, _, _ = self.admin()
        operator, user, _ = self.register('fpo_operator', fpo='Godavari Growers')
        self.assertFalse(self.ok('GET', '/api/earnings', token=operator)['verified'])
        self.ok('PUT', '/api/kyc', {'registration': 'U01100MH2020PTC000000'}, operator)
        app = self.waiting(admin, user['id'])
        self.assertEqual((app['kind'], app['fpo']), ('fpo', 'Godavari Growers'))
        self.decide(admin, user['id'], 'approve', version=app['version'])
        self.assertTrue(self.ok('GET', '/api/earnings', token=operator)['verified'])
        self.ok('PATCH', '/api/me', {'fpo': 'Some Other FPO'}, operator)
        self.assertFalse(self.ok('GET', '/api/earnings', token=operator)['verified'])
        self.ok('PATCH', '/api/me', {'fpo': 'Godavari Growers'}, operator)
        self.assertFalse(self.ok('GET', '/api/earnings', token=operator)['verified'])                 # needs a fresh check

    def test_an_admin_cannot_approve_their_own_details(self):
        token, user, body = self.register('buyer', company='Self Approvers')
        make_admin.set_admin(self.db(), body['phone'])
        self.ok('PUT', '/api/kyc', self.GOOD, token)
        self.err('POST', f"/api/admin/kyc/{user['id']}/decision", {'decision': 'approve', 'version': 1}, token, 409, 'own_case')


# ------------------------------------------------------------------ grievances

class Grievances(AdminHelpers, ApiTestCase):
    def setUp(self):
        self.db().write('DELETE FROM grievances')

    def queue(self, token, **q):
        return self.ok('GET', '/api/admin/grievances' + ''.join(f'?{k}={v}' for k, v in q.items()), token=token)

    def act(self, token, gid, action, status=200, **body):
        return self.ok('POST', f'/api/admin/grievances/{gid}/{action}', body, token, status)

    def test_assign_escalate_resolve_and_the_times_they_took(self):
        admin, me, _ = self.admin()
        other, them, _ = self.admin()
        farmer, _, _ = self.register('farmer')
        gid = self.grievance(farmer, hours_ago=10)
        first = self.queue(admin)
        self.assertEqual((first['summary']['open'], first['summary']['unassigned'], first['summary']['overdue']), (1, 1, 0))
        self.assertIn(them['id'], [a['id'] for a in first['admins']])

        assigned = self.act(admin, gid, 'assign', adminId=them['id'])['grievance']
        self.assertEqual((assigned['assignee'], assigned['status']), (them['fullName'], 'Under Review'))
        self.assertAlmostEqual(assigned['firstResponseHours'], 10, delta=0.2)
        self.act(other, gid, 'assign')                                                                # "give it to me"
        escalated = self.act(admin, gid, 'escalate', note='Buyer has not replied for a week.')['grievance']
        self.assertTrue(escalated['escalated'])
        self.act(admin, gid, 'escalate', 409, note='again again')
        self.act(admin, gid, 'resolve', 400)                                                          # an answer is required
        done = self.act(admin, gid, 'resolve', note='The buyer paid on Tuesday.')['grievance']
        self.assertEqual(done['status'], 'Resolved')
        self.assertAlmostEqual(done['resolutionHours'], 10, delta=0.2)
        self.act(admin, gid, 'resolve', 409, note='twice over')

        mine = self.ok('GET', f'/api/grievances/{gid}', token=farmer)['grievance']
        self.assertEqual([h['status'] for h in mine['history']], ['Submitted', 'Under Review', 'Resolved'])
        self.assertEqual(mine['history'][-1]['note'], 'The buyer paid on Tuesday.')
        self.assertNotIn('not replied for a week', str(mine))                                         # the escalation note stays inside
        self.assertEqual(len(self.notes(farmer, 'grievance')), 3)
        summary = self.queue(admin)['summary']
        self.assertEqual((summary['open'], summary['answered'], summary['resolved']), (0, 1, 1))
        self.assertAlmostEqual(summary['avgFirstResponseHours'], 10, delta=0.2)

    def test_old_unanswered_ones_are_flagged_and_escalated_ones_come_first(self):
        admin, _, _ = self.admin()
        farmer, _, _ = self.register('farmer')
        old = self.grievance(farmer, hours_ago=72)
        new = self.grievance(farmer, hours_ago=1)
        listed = self.queue(admin, status='open')['grievances']
        self.assertEqual([(g['id'], g['overdue']) for g in listed], [(old, True), (new, False)])
        self.act(admin, new, 'escalate', note='Large amount involved.')
        self.assertEqual(self.queue(admin)['grievances'][0]['id'], new)
        self.assertEqual(self.queue(admin)['summary']['overdue'], 1)

    def test_a_person_moving_their_own_grievance_is_not_a_response(self):
        admin, _, _ = self.admin()
        farmer, _, _ = self.register('farmer')
        gid = self.grievance(farmer, hours_ago=5)
        self.ok('POST', f'/api/grievances/{gid}/advance', {}, farmer)                                 # demo mode only
        g = self.queue(admin)['grievances'][0]
        self.assertEqual((g['status'], g['firstResponseHours']), ('Under Review', None))

    def test_own_cases_and_non_admin_assignees_are_refused(self):
        admin, me, _ = self.admin()
        gid = self.grievance(admin)
        self.act(admin, gid, 'resolve', 409, note='I find in my own favour.')
        farmer, fu, _ = self.register('farmer')
        other = self.grievance(farmer)
        self.act(admin, other, 'assign', 400, adminId=fu['id'])
        self.act(admin, 'GR-00000000', 'assign', 404)


# ------------------------------------------------------------------ suspension

class Suspension(AdminHelpers, ApiTestCase):
    def suspend(self, token, user_id, status=200, reason='Repeated fake bids.'):
        return self.ok('POST', f'/api/admin/users/{user_id}/suspend', {'reason': reason}, token, status)

    def test_a_suspended_account_is_locked_out_and_told_why(self):
        admin, _, _ = self.admin()
        p = self.deal()
        ticket = self.ok('POST', '/api/stream/ticket', {}, p['buyer'])['ticket']
        stream = Stream(self.base, ticket)
        self.addCleanup(stream.close)
        self.assertIsNotNone(stream.wait_for('hello'))
        left = self.suspend(admin, p['bu']['id'])
        self.assertEqual((left['openOrders'], left['openContracts']), (0, 0))
        self.assertIsNone(stream.wait_for('never', limit=5))                                          # the live connection ends
        blocked = self.err('GET', '/api/sync', token=p['buyer'], status=403, code='account_suspended')
        self.assertEqual(blocked['error']['details']['reason'], 'Repeated fake bids.')
        self.err('POST', '/api/stream/ticket', {}, p['buyer'], 403, 'account_suspended')
        s, data, _ = self.call('GET', f'/api/stream?ticket={ticket}')
        self.assertEqual(s, 401)
        login = {'phone': p['bbody']['phone'], 'password': 'secret1'}
        self.err('POST', '/api/auth/login', login, status=403, code='account_suspended')
        self.err('POST', '/api/auth/login', {**login, 'password': 'wrong-password'}, status=401)      # no hints without the password
        listed = self.ok('GET', f"/api/admin/users?q={p['bbody']['phone']}", token=admin)['users']
        self.assertEqual(listed[0]['suspended']['reason'], 'Repeated fake bids.')
        self.suspend(admin, p['bu']['id'], 409)

        self.ok('POST', f"/api/admin/users/{p['bu']['id']}/unsuspend", {}, admin)
        self.err('GET', '/api/sync', token=p['buyer'], status=401, code='invalid_token')              # signed out, not revived
        self.ok('POST', '/api/auth/login', login)
        self.ok('POST', f"/api/admin/users/{p['bu']['id']}/unsuspend", {}, admin, 409)

    def test_nobody_can_do_business_with_a_suspended_account(self):
        admin, _, _ = self.admin()
        p = self.deal()
        chat = self.ok('POST', '/api/chats', {'offerId': p['offer']['id']}, p['farmer'], 201)['chat']
        self.suspend(admin, p['bu']['id'])
        self.assertEqual(self.accept_bid(p)[0], 409)
        self.say(p['farmer'], chat['id'], 'Are you still coming?', status=403)

        other, _, _ = self.register('buyer', company='Honest Traders')
        self.ok('GET', f"/api/lots/{p['lot']['id']}", token=other)
        self.suspend(admin, p['fu']['id'])
        self.err('GET', f"/api/lots/{p['lot']['id']}", token=other, status=404)                       # not by id either
        market = self.ok('GET', '/api/sync', token=other)['marketLots']
        self.assertNotIn(p['lot']['id'], [l['id'] for l in market])
        self.err('POST', '/api/offers', {'lotId': p['lot']['id'], 'farmerLotId': p['lot']['id'], 'price': 1700, 'quantity': 10}, other, 404)
        self.err('POST', '/api/chats', {'lotId': p['lot']['id']}, other, 403)

    def test_price_alerts_stop_while_suspended(self):
        admin, _, _ = self.admin()
        farmer, user, _ = self.register('farmer')
        self.db().write('DELETE FROM mandi_prices')
        self.ok('POST', '/api/alerts', {'crop': 'Onion', 'mandi': 'Nashik Mandi', 'targetPrice': 1000, 'watchRise': False}, farmer, 201)
        self.suspend(admin, user['id'])
        s, d, _ = self.call('POST', '/api/admin/mandi-prices', {'records': [{'crop': 'Onion', 'mandi': 'Nashik', 'price': 2500, 'date': alerts.today_ist().isoformat()}]}, headers=KEY)
        self.assertEqual(s, 200, d)
        self.assertEqual(self.db().one('SELECT COUNT(*) AS n FROM alert_events WHERE user_id = ?', (user['id'],))['n'], 0)

    def test_who_cannot_be_suspended(self):
        admin, me, _ = self.admin()
        _, second, _ = self.admin()
        demo = self.db().one('SELECT id FROM users WHERE is_demo = 1 LIMIT 1')['id']
        self.assertEqual(self.suspend(admin, me['id'], 409)['error']['code'], 'own_case')
        self.assertEqual(self.suspend(admin, second['id'], 409)['error']['code'], 'is_admin')
        self.suspend(admin, demo, 403)
        self.suspend(admin, 999999, 404)
        self.suspend(admin, self.register('farmer')[1]['id'], 400, reason='')


class ClaimsAndSuspension(AdminHelpers, ContractCase):
    def claimed(self):
        """A contract whose window passed without delivery, with the farmer claiming the buyer defaulted."""
        p = self.pair()
        c = self.opened(p)
        self.shift_window(c['id'], -20, -10)
        self.act(p, c['id'], 'farmer', 'claim-default', reason='Nobody came to collect the onions.')
        return p, c['id']

    def decide(self, token, cid, decision, status=200, note='Looked at both accounts of what happened.'):
        return self.ok('POST', f'/api/admin/contract-claims/{cid}/decide', {'decision': decision, 'note': note}, token, status)

    def claim_ids(self, token):
        return [c['id'] for c in self.ok('GET', '/api/admin/contract-claims', token=token)['claims']]

    def test_support_decides_a_disputed_claim(self):
        admin, _, _ = self.admin()
        for decision, status in (('uphold', 'defaulted'), ('reject', 'active')):
            with self.subTest(decision=decision):
                p, cid = self.claimed()
                self.assertNotIn(cid, self.claim_ids(admin))                                          # not disputed: nothing to decide yet
                self.act(p, cid, 'buyer', 'dispute', reason='Our truck came but the gate was locked.')
                gid = self.db().one('SELECT claim_grievance FROM contracts WHERE id = ?', (cid,))['claim_grievance']
                self.assertIn(cid, self.claim_ids(admin))
                for step, body in (('resolve', {'note': 'closing this'}),):
                    self.err('POST', f'/api/admin/grievances/{gid}/{step}', body, admin, 409, 'decision_required')
                self.decide(admin, cid, decision, 400, note='')
                self.decide(admin, cid, decision)
                after = self.get(p, cid)
                self.assertEqual(after['status'], status)
                self.assertIsNone(after['claim'])  if decision == 'reject' else self.assertEqual(after['history'][-1]['by'], None)
                self.assertEqual(self.ok('GET', f'/api/grievances/{gid}', token=p['buyer'])['grievance']['status'], 'Resolved')
                self.decide(admin, cid, decision, 404)

    def test_silence_while_locked_out_is_not_agreement(self):
        admin, _, _ = self.admin()
        p, cid = self.claimed()
        self.ok('POST', f"/api/admin/users/{p['bu']['id']}/suspend", {'reason': 'Checking a complaint.'}, admin)
        self.db().write('UPDATE contracts SET claim_at = ? WHERE id = ?', (now_ms() - 30 * DAY_MS, cid))
        contracts.sweep(self.db())
        discard_events()
        self.assertEqual(self.get(p, cid)['status'], 'active')
        self.assertIn(cid, self.claim_ids(admin))                                                     # a person has to look
        self.ok('POST', f"/api/admin/users/{p['bu']['id']}/unsuspend", {}, admin)
        contracts.sweep(self.db())
        discard_events()
        self.assertEqual(self.get(p, cid)['status'], 'active')                                        # the days to answer start again


# ------------------------------------------------------------------ flagged chats

class FlaggedChats(AdminHelpers, ApiTestCase):
    def reported(self):
        p = self.deal()
        chat = self.ok('POST', '/api/chats', {'offerId': p['offer']['id']}, p['farmer'], 201)['chat']
        self.say(p['buyer'], chat['id'], 'Send the lot or else.')
        self.say(p['farmer'], chat['id'], 'Do not threaten me.')
        gid = self.ok('POST', f"/api/chats/{chat['id']}/report", {'reason': 'This buyer is threatening me.'}, p['farmer'], 201)['grievanceId']
        return p, chat['id'], gid

    def find(self, token, chat_id, status='open'):
        return next(r for r in self.ok('GET', f'/api/admin/chat-reports?status={status}', token=token)['reports'] if r['chatId'] == chat_id)

    def review(self, token, report_id, action, status=200, note='Threats are not allowed here.'):
        return self.ok('POST', f'/api/admin/chat-reports/{report_id}/review', {'action': action, 'note': note}, token, status)

    def test_a_reported_chat_can_be_read_and_the_reading_is_logged(self):
        admin, me, _ = self.admin()
        p, chat_id, _ = self.reported()
        report = self.find(admin, chat_id)
        self.assertEqual((report['reporter'], report['reported']), (p['fu']['fullName'], p['bu']['company']))
        # numbers stored before the report (after an order they are allowed) are still not shown to support
        self.db().write('UPDATE chat_messages SET body = ? WHERE conversation_id = ? AND id = (SELECT MIN(id) FROM chat_messages WHERE conversation_id = ?)',
                        ('Call me on 9876501234', chat_id, chat_id))
        seen = self.ok('GET', f"/api/admin/chat-reports/{report['id']}", token=admin)
        self.assertEqual([m['from'] for m in seen['messages']], ['reported', 'reporter'])
        self.assertNotIn('9876501234', str(seen['messages']))
        entry = self.log(admin_id=me['id'], action='read_report')[-1]
        self.assertEqual((entry['entity'], entry['entity_id']), ('chat', str(chat_id)))

    def test_there_is_no_way_into_a_chat_nobody_reported(self):
        admin, _, _ = self.admin()
        p = self.deal()
        chat = self.ok('POST', '/api/chats', {'offerId': p['offer']['id']}, p['farmer'], 201)['chat']
        self.err('GET', f"/api/chats/{chat['id']}", token=admin, status=404)
        self.err('GET', '/api/admin/chat-reports/999999', token=admin, status=404)

    def test_dismiss_warn_or_suspend(self):
        admin, _, _ = self.admin()
        for action in ('dismiss', 'warn', 'suspend'):
            with self.subTest(action=action):
                p, chat_id, gid = self.reported()
                report = self.find(admin, chat_id)
                self.err('POST', f'/api/admin/grievances/{gid}/resolve', {'note': 'closing this'}, admin, 409, 'decision_required')
                self.review(admin, report['id'], action)
                self.assertEqual(self.find(admin, chat_id, 'reviewed')['action'], action)
                self.assertEqual(self.ok('GET', f'/api/grievances/{gid}', token=p['farmer'])['grievance']['status'], 'Resolved')
                self.review(admin, report['id'], action, 409)
                if action == 'suspend':
                    self.err('GET', '/api/sync', token=p['buyer'], status=403, code='account_suspended')
                else:
                    self.assertEqual(len(self.notes(p['buyer'], 'chat')) > 0, True)
                    warned = [n for n in self.notes(p['buyer'], 'chat') if 'Warning' in n['title']]
                    self.assertEqual(len(warned), 1 if action == 'warn' else 0)

    def test_an_admin_cannot_judge_their_own_chat(self):
        p, chat_id, _ = self.reported()
        make_admin.set_admin(self.db(), p['bbody']['phone'])
        report = self.find(p['buyer'], chat_id)
        self.err('GET', f"/api/admin/chat-reports/{report['id']}", token=p['buyer'], status=409, code='own_case')
        self.review(p['buyer'], report['id'], 'dismiss', 409)


# ------------------------------------------------------------------ metrics

class Metrics(AdminHelpers, ApiTestCase):
    def test_numbers_are_counted_from_the_database_without_the_demo_accounts(self):
        admin, _, _ = self.admin()
        read = lambda: self.ok('GET', '/api/admin/metrics', token=admin)
        empty = read()['metrics']
        self.assertEqual((empty['lots']['total'], empty['bids']['total'], empty['orders']['total']), (0, 0, 0))   # demo data is not usage
        self.assertEqual(empty['firstBid'], {'lotsWithBids': 0, 'lotsWithoutBids': 0, 'averageHours': None, 'medianHours': None})
        self.assertEqual(empty['users']['total'], 1)
        self.demo('farmer')
        self.assertEqual(read()['metrics']['activeUsers']['today'], 1)

        deals = [self.deal() for _ in range(3)]
        farmer = deals[0]['farmer']
        quiet = self.ok('POST', '/api/lots', {'crop': 'Tomato', 'quantity': 5, 'grade': 'Grade B'}, farmer, 201)['lot']
        for p, waited in zip(deals, (2, 4, 12)):
            offered = self.db().one('SELECT created_at FROM offers WHERE id = ?', (p['offer']['id'],))['created_at']
            self.db().write('UPDATE lots SET created_at = ? WHERE id = ?', (offered - waited * HOUR_MS, p['lot']['id']))
        self.db().write('UPDATE lots SET created_at = ? WHERE id = ?', (now_ms() - 20 * DAY_MS, quiet['id']))
        self.assertEqual(self.accept_bid(deals[0])[0], 201)
        self.ok('POST', '/api/alerts', {'crop': 'Onion', 'mandi': 'Nashik Mandi', 'targetPrice': 1000, 'watchRise': False}, farmer, 201)
        self.call('POST', '/api/admin/mandi-prices', {'records': [{'crop': 'Onion', 'mandi': 'Nashik', 'price': 2500, 'date': alerts.today_ist().isoformat()}]}, headers=KEY)

        out = read()
        m = out['metrics']
        self.assertEqual((m['lots']['total'], m['lots']['last7'], m['lots']['last30']), (4, 3, 4))
        self.assertEqual((m['bids']['total'], m['orders']['total'], m['orders']['value']), (3, 1, 64000))
        self.assertEqual(m['firstBid'], {'lotsWithBids': 3, 'lotsWithoutBids': 1, 'averageHours': 6.0, 'medianHours': 4.0})
        self.assertEqual((m['alertTriggers']['total'], m['alertTriggers']['byKind']), (1, {'price_reached': 1}))
        self.assertEqual(m['users']['byRole'], {'farmer': 4, 'buyer': 3})
        # signed-in use only: the admin and the people who made a request with their token
        self.assertEqual(m['activeUsers']['today'], 7)
        self.assertEqual(m['activeUsers']['countedSince'], alerts.today_ist().isoformat())
        self.assertEqual(out['queues']['grievances'], 0)
        # the same counts, day by day and crop by crop
        today = alerts.today_ist().isoformat()
        days = m['daily']
        self.assertEqual(len(days), 14)
        self.assertEqual(days[-1]['day'], today)
        self.assertEqual(sum(d['lots'] for d in days), 4 - 1)       # the quiet lot was made 20 days ago
        self.assertEqual((sum(d['bids'] for d in days), sum(d['orders'] for d in days)), (3, 1))
        self.assertEqual(sum(d['users'] for d in days), 7)
        crops = {c['crop']: c for c in m['crops']}
        self.assertEqual(crops['Onion']['alerts'], 1)
        self.assertEqual(sum(c['lots'] for c in crops.values()), 4)
        self.assertEqual(sum(c['bids'] for c in crops.values()), 3)
        self.assertEqual(m['crops'], sorted(m['crops'], key=lambda c: (-(c['lots'] + c['bids'] + c['alerts']), c['crop'])))
        self.assertEqual(m['assistant'], {'total': 0, 'last7': 0, 'last30': 0, 'byKind': {}})


class AssistantUse(AdminHelpers, ApiTestCase):
    def test_assistant_use_is_counted_but_never_what_was_asked(self):
        admin, _, _ = self.admin()
        farmer, user, _ = self.register('farmer')
        for action in ('ai_chat', 'ai_chat', 'ai_grade'):
            self.db().write('INSERT INTO audit_log(at, user_id, action, entity) VALUES (?,?,?,?)', (now_ms(), user['id'], action, 'ai'))
        got = self.ok('GET', '/api/admin/metrics', token=admin)['metrics']['assistant']
        self.assertEqual(got, {'total': 3, 'last7': 3, 'last30': 3, 'byKind': {'ai_chat': 2, 'ai_grade': 1}})


class ActiveUsers(AdminHelpers, ApiTestCase):
    def test_active_users_are_counted_by_day(self):
        from server import admin
        farmer, user, _ = self.register('farmer')
        today = alerts.today_ist()
        self.db().write('INSERT INTO user_activity(user_id, day) VALUES (?,?) ON CONFLICT DO NOTHING', (user['id'], (today - timedelta(days=10)).isoformat()))
        then = admin.metrics(self.db(), today=today)['activeUsers']
        later = admin.metrics(self.db(), today=today + timedelta(days=25))['activeUsers']
        self.assertGreater(then['last30'], 0)
        self.assertEqual((later['today'], later['last7']), (0, 0))


if __name__ == '__main__':
    unittest.main()
