"""What the server writes to a person (notices, live messages, pushes) is in the language that person chose."""
import ast
import json
import re
import string
import unittest
from pathlib import Path

from server import messages
from server.seed import catalogue
from server.tests.helpers import ApiTestCase

ROOT = Path(__file__).resolve().parents[2]
LATIN_WORD = re.compile(r'[A-Za-z]{2,}')
CODES = ('hi', 'mr', 'bn', 'te', 'ta')


class NoticesInTheReadersLanguage(ApiTestCase):
    def pair(self, language):
        return self.register(language=language)[0], self.register('buyer', company='Whole Mills', language=language)[0]

    def notes(self, token):
        return self.ok('GET', '/api/notifications', token=token)['notifications']

    def deal(self, farmer, buyer):
        lot = self.ok('POST', '/api/lots', {'crop': 'Cotton', 'quantity': 18, 'grade': 'Grade A', 'location': 'Sinnar'}, farmer, status=201)['lot']
        offer = self.ok('POST', '/api/offers', {'lotId': lot['id'], 'price': 6600, 'quantity': 12}, buyer, status=201)['offer']
        order = self.ok('POST', f"/api/lots/{lot['id']}/accept", {'optionId': offer['id'], 'offerId': offer['id']}, farmer, status=201)['order']
        return lot, order

    def test_a_whole_deal_is_told_in_every_language(self):
        for language, code in messages.LANGUAGE_CODES.items():
            if code == 'en':
                continue
            with self.subTest(language=language):
                farmer, buyer = self.pair(language)
                self.ok('POST', '/api/demands', {'crop': 'Cotton', 'quantity': 25, 'price': 7000}, buyer, status=201)
                lot, order = self.deal(farmer, buyer)
                for stage in range(1, 5):
                    self.ok('POST', f"/api/orders/{order['id']}/stage", {'stage': stage}, farmer)
                self.ok('POST', f"/api/orders/{order['id']}/rating", {'stars': 5, 'paidOnTime': True}, farmer, status=201)
                notes = self.notes(farmer) + self.notes(buyer)
                self.assertGreaterEqual(len(notes), 8)
                for note in notes:
                    for text in (note['title'], note['body']):
                        left = text.replace('Whole Mills', '').replace(order['id'], '').replace(lot['id'], '')
                        self.assertIsNone(LATIN_WORD.search(left), f'{language}: {text}')
                self.assertTrue(any(messages.crop_name(language, 'Cotton') in n['title'] for n in notes))

    def test_english_readers_see_what_they_always_saw(self):
        farmer, buyer = self.pair('English')
        _, order = self.deal(farmer, buyer)
        self.ok('POST', f"/api/orders/{order['id']}/stage", {'stage': 1}, farmer)
        self.assertEqual([(n['title'], n['body']) for n in self.notes(farmer)][0], ('New bid on your Cotton lot', 'Whole Mills bid ₹6600/qtl for 12 qtl.'))
        self.assertEqual({(n['title'], n['body']) for n in self.notes(buyer)},
                         {('Your bid on Cotton was accepted!', f"Order {order['id']} is ready for pickup."), (f"Order {order['id']}: Picked Up", 'Cotton · 12 qtl')})


class EveryMessage(unittest.TestCase):
    def test_no_notice_is_written_as_fixed_text(self):
        """A title or body is made by messages.msg (or a variable that was), never by a string in the call."""
        fixed = []
        for path in sorted((ROOT / 'server').glob('*.py')):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if isinstance(node, ast.Call) and getattr(node.func, 'id', '') == 'notify':
                    for argument in node.args[3:5]:
                        if isinstance(argument, ast.Call) and getattr(argument.func, 'attr', '') == 'msg':
                            continue                     # the strings in here are message keys
                        for part in ast.walk(argument):
                            if isinstance(part, ast.JoinedStr) or (isinstance(part, ast.Constant) and isinstance(part.value, str) and ' ' in part.value):
                                fixed.append(f'{path.name}:{node.lineno}')
        self.assertEqual(sorted(set(fixed)), [])

    def test_every_message_has_every_language_and_the_same_blanks(self):
        import server.app  # noqa: F401  (every feature registers its messages)
        blanks = lambda text: sorted({name for _, name, _, _ in string.Formatter().parse(text) if name})      # noqa: E731
        for key, entry in messages.MESSAGES.items():
            self.assertEqual(sorted(entry), sorted(('en', *CODES)), key)
            for code in CODES:
                self.assertEqual(blanks(entry[code]), blanks(entry['en']), f'{key} {code}')

    def test_the_fixed_words_are_the_ones_the_app_uses(self):
        known = catalogue()
        for word in (*known['orderStages'][1:], *messages.GRADES, *messages.GRIEVANCE_WORDS):
            self.assertIn(word, messages.WORDS)
        for code in CODES:
            app = dict(re.findall(r'^  ("(?:[^"\\]|\\.)*"): ("(?:[^"\\]|\\.)*"),?$', (ROOT / 'js' / 'lang' / f'{code}.js').read_text(encoding='utf-8'), re.M))
            for word, translations in messages.WORDS.items():
                self.assertEqual(translations[code], json.loads(app[json.dumps(word)]), f'{word} {code}')


class ErrorsPeopleMeet(unittest.TestCase):
    """What the server refuses with, where ordinary people meet it: signing in, codes, lots, bids, orders, photos, a busy server.
    A message that names a field (`priceType must be ...`) can only be caused by a program, and stays in English."""
    PLACES = ('routes_auth', 'otp', 'routes_otp', 'routes_market', 'files', 'db', 'sessions')
    FOR_PROGRAMS = re.compile(r'^[a-z]|"|\'|[a-z][A-Z]|data URL|^(Could not allocate|Unknown crop|Unsupported language|A value was not|Nothing to update)|registered buyer|before suspending')

    def test_they_have_a_translation_in_every_language(self):
        said = set()
        for name in self.PLACES:
            for node in ast.walk(ast.parse((ROOT / 'server' / f'{name}.py').read_text(encoding='utf-8'))):
                call = getattr(getattr(node, 'func', None), 'id', '')
                if call in ('ApiError', 'bad', 'conflict', 'forbidden'):
                    for argument in node.args[2:3] if call == 'ApiError' else node.args[:1]:
                        if isinstance(argument, ast.Constant) and isinstance(argument.value, str) and not self.FOR_PROGRAMS.search(argument.value):
                            said.add(argument.value)
        self.assertGreater(len(said), 40)
        for code in CODES:
            app = (ROOT / 'js' / 'lang' / f'{code}.js').read_text(encoding='utf-8')
            self.assertEqual(sorted(text for text in said if f'  {json.dumps(text, ensure_ascii=False)}: ' not in app), [], code)
