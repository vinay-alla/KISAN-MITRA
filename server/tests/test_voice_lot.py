"""Reading a spoken lot with Claude, against a stand-in for the API. No network or key is used."""
import json
import unittest
from datetime import date, timedelta

from server import ai
from server.alerts import today_ist
from server.tests.helpers import ApiTestCase
from server.tests.test_ai import AiCase, fake
from server.util import ApiError

TODAY = date(2026, 12, 4)


def fields(**overrides):
    body = {'crop': 'Onion', 'quantity': 50, 'unit': 'quintal', 'grade': 'Grade A', 'ready_date': None, 'location': 'Lasalgaon'}
    body.update(overrides)
    return body


def reply(body, name='report_lot'):
    return {'stop_reason': 'tool_use', 'content': [{'type': 'tool_use', 'id': 'p', 'name': name, 'input': body}]}


class Validation(unittest.TestCase):
    def test_a_good_answer_is_passed_through(self):
        out = ai.validate_lot(fields(ready_date='2026-12-07'), TODAY)
        self.assertEqual(out, {'crop': 'Onion', 'quantity': 50, 'unit': 'quintal', 'grade': 'Grade A', 'readyDate': '2026-12-07', 'location': 'Lasalgaon'})

    def test_values_out_of_range_are_left_empty(self):
        out = ai.validate_lot(fields(crop='Mango', quantity=-3, grade='AAA', ready_date='2031-01-01', location='  \x00 '), TODAY)
        self.assertEqual(set(out.values()), {None})
        self.assertIsNone(ai.validate_lot(fields(quantity=20_000, unit='tonne'), TODAY)['quantity'])
        self.assertIsNone(ai.validate_lot(fields(quantity=True), TODAY)['quantity'])
        self.assertEqual(ai.validate_lot(fields(unit=['kg']), TODAY)['unit'], 'quintal')
        for bad_date in ('next monday', '2026-02-30', '2026-12-01', 7):
            self.assertIsNone(ai.validate_lot(fields(ready_date=bad_date), TODAY)['readyDate'], bad_date)
        self.assertEqual(len(ai.validate_lot(fields(location='x' * 300), TODAY)['location']), 80)

    def test_a_wrong_shape_is_refused(self):
        for bad in (None, 'onion', {}, {**fields(), 'extra': 1}, {k: v for k, v in fields().items() if k != 'crop'}):
            with self.assertRaises(ApiError) as caught:
                ai.validate_lot(bad, TODAY)
            self.assertEqual(caught.exception.code, 'ai_unreadable')


class ParseLot(AiCase):
    def parse(self, sentence, token=None):
        return self.call('POST', '/api/ai/parse-lot', {'text': sentence}, token or self.token)

    def test_the_sentence_is_read_with_a_forced_tool_call_and_nothing_is_saved(self):
        tomorrow = (today_ist() + timedelta(days=1)).isoformat()
        fake.script.append(reply(fields(ready_date=tomorrow)))
        before = self.ok('GET', '/api/lots', token=self.token)['lots']
        status, body, _ = self.parse('पचास क्विंटल प्याज़, कल तैयार, लासलगांव')
        self.assertEqual(status, 200, body)
        self.assertEqual((body['source'], body['fields']['crop'], body['fields']['readyDate']), ('claude', 'Onion', tomorrow))
        self.assertEqual(self.ok('GET', '/api/lots', token=self.token)['lots'], before)
        sent = fake.requests[0]['body']
        self.assertEqual(sent['tool_choice'], {'type': 'tool', 'name': 'report_lot'})
        self.assertEqual([t['name'] for t in sent['tools']], ['report_lot'])
        self.assertIn(today_ist().isoformat(), sent['system'])

    def test_nothing_about_the_account_is_sent_and_phone_numbers_are_removed(self):
        fake.script.append(reply(fields()))
        self.parse('50 quintal onion, call me on 98765 43210')
        sent = json.dumps(fake.requests[0]['body'], ensure_ascii=False)
        for secret in ('43210', self.signup['phone'], 'Secret Person Name', 'Sinnar', 'Hidden Hamlet'):
            self.assertNotIn(secret, sent)

    def test_failures_are_clean_errors(self):
        fake.script.append(reply(fields(), name='something_else'))
        status, body, _ = self.parse('50 quintal onion')
        self.assertEqual((status, body['error']['code']), (502, 'ai_unreadable'))
        fake.status = 529
        status, body, _ = self.parse('50 quintal onion')
        self.assertEqual((status, body['error']['code']), (503, 'ai_busy'))
        self.assertNotIn('leaked', str(body))

    def test_input_and_role_are_checked(self):
        for sentence in ('', 'a', 'x' * 301, 42, None):
            self.assertEqual(self.parse(sentence)[0], 400, repr(sentence))
        buyer, _, _ = self.register('buyer', company='Buyer Co')
        self.assertEqual(self.parse('50 quintal onion', buyer)[0], 403)
        self.assertEqual(self.call('POST', '/api/ai/parse-lot', {'text': '50 quintal onion'})[0], 401)
        self.assertEqual(fake.requests, [])


class NoKey(ApiTestCase):
    def test_without_a_key_the_app_is_told_to_use_its_own_rules(self):
        token, _, _ = self.register('farmer')
        self.err('POST', '/api/ai/parse-lot', {'text': '50 quintal onion'}, token, 503, 'ai_disabled')


if __name__ == '__main__':
    unittest.main()
