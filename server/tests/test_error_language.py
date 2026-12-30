"""Every sentence the server can refuse with is translated in all five languages, or is listed below as one the app itself never causes.

The server answers in English; the client looks the sentence up in js/lang/ and js/lang/errors/, or matches it against the forms in js/server-errors.js. This
reads the server's source, so a new error without a translation fails here and not on a farmer's phone. No database is needed.
"""
import ast
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAISES = {'ApiError', 'bad', 'conflict', 'not_found', 'forbidden', 'unauthorized'}

# Only a program that calls the API wrongly sees these: the app's own forms and buttons cannot produce them.
INTERNAL = {
    'Stream ticket is missing or expired.', 'priceType must be "fixed" or "formula".', 'Request body must be a JSON object.', 'A JSON body is required.',
    'Request body is not valid JSON.', 'That is not a picture this server can read (a JPEG, PNG or WebP data URL).',
    'status must be pending, approved or rejected.', "decision must be 'approve' or 'reject'.", 'status must be all, open or resolved.',
    'adminId must be the id of an admin.', "decision must be 'uphold' or 'reject'.", 'status must be open or reviewed.',
    "action must be 'dismiss', 'warn' or 'suspend'.", 'image must be a JPEG, PNG or WebP data URL (resize photos to about 1000px first).',
    'watchRise must be true or false.', "status must be 'active' or 'paused'.", 'The push subscription keys are not valid.', 'endpoint is required.',
    'records must be a list of 1 to {} objects.', 'Unsupported language.', 'Say what the chat is about: orderId, offerId or lotId.',
    'clientId (6-40 letters, digits, - or _) is required so a retry cannot send twice.', 'Unknown quick reply.', 'block must be true or false.',
    'image must be a JPEG, PNG or WebP data URL under about 330 KB.', 'ref must be an order id like ORD-1234.', "type must be 'transport' or 'storage'.",
    'DATA_GOV_IN_API_KEY is not set; live prices are disabled.', 'commodity/state too long.', '{} already exists.',
    'Free cancellation has ended. Cancelling now is recorded on your profile as a default; send acceptDefault: true to go ahead.',
    'thumbnail must be a small image data URL.', 'share must be true or false.', 'crop or mandi is too long.', 'data (the file, base64) is required.',
    'data must be base64.', 'state is not valid.', 'Could not allocate an id.', 'Unknown crop.', 'paidOnTime must be true or false.',
    'photo must be an image data URL under ~450 KB.', 'neededBy must be a date like 2026-12-31.',
    "Accept a buyer's bid (offerId). An order cannot be created from estimates.", 'razorpayOrderId, razorpayPaymentId and razorpaySignature are required.',
    'Payment notifications are not set up on this server.', 'Too large.', 'The signature does not match.', 'The event id header is missing.',
    'The event is not in the expected shape.', '{} must be text.', '{} must be a finite number.', 'id must look like {}-1234.', 'No such endpoint.',
    'Not found.', 'A metrics token is required.', 'Method not allowed.', 'Send the request body with a Content-Length.',
    'Content-Length must be a whole number of bytes.', 'Content-Type must be application/json.',
}
# Where the word inside changes the grammar, each whole sentence is translated instead.
WHOLE = {
    'This is a shared demo account, so you cannot {}. Create your own account to try it.': 'refuse_for_demo',
    'Decide the {} behind this grievance instead.': ('chat report', 'contract claim'),
}


def called(node):
    return node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, 'attr', '')


def shape(node):
    """The sentence with {} for each value inside, or None if the argument is not text written in the code."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return ''.join(part.value if isinstance(part, ast.Constant) else '{}' for part in node.values)
    return None


def server_errors():
    """{sentence: file} for every error raised in server/, and the actions given to refuse_for_demo()."""
    found, actions = {}, set()
    for path in sorted((ROOT / 'server').glob('*.py')):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if not isinstance(node, ast.Call):
                continue
            name = called(node)
            if name == 'refuse_for_demo':
                actions.add(shape(node.args[1]))
            if name == 'not_found':
                what = shape(node.args[0]) if node.args else 'Resource'
                if what:
                    found[f'{what} not found.'] = path.name
            elif name in RAISES:
                for text in map(shape, node.args):
                    if text and ' ' in text:
                        found[text] = path.name
    return found, actions


def dictionary(code):
    files = (ROOT / 'js' / 'lang' / f'{code}.js', ROOT / 'js' / 'lang' / 'errors' / f'{code}.js')
    return {json.loads(k): json.loads(v) for f in files for k, v in re.findall(r'^  (".*"): (".*"),$', f.read_text(encoding='utf-8'), re.M)}


def forms():
    source = (ROOT / 'js' / 'server-errors.js').read_text(encoding='utf-8')
    block = source[source.index('export const FORMS = ['):source.index('];')]
    return {re.sub(r'\{\w+\}', '{}', a or b) for a, b in re.findall(r"""^  (?:'(.*)'|"(.*)"),$""", block, re.M)}


class ErrorLanguage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.errors, cls.actions = server_errors()
        cls.forms = forms()

    def test_the_source_was_really_read(self):
        self.assertGreater(len(self.errors), 200)
        self.assertGreater(len(self.actions), 5)
        self.assertGreater(len(self.forms), 25)

    def test_every_error_is_translated_or_listed_as_internal(self):
        needed = set()
        for text in self.errors:
            if text in INTERNAL or text in self.forms:
                continue
            if text in WHOLE:
                words = self.actions if WHOLE[text] == 'refuse_for_demo' else WHOLE[text]
                needed |= {text.format(w) for w in words}
            elif text.endswith(' not found.'):
                needed.add(text[:-len(' not found.')])      # the word goes into the form '{field} not found.'
            else:
                needed.add(text)
        for code in ('hi', 'mr', 'bn', 'te', 'ta'):
            have = dictionary(code)
            missing = sorted(f'{self.errors.get(t, "?")}: {t}' for t in needed if not have.get(t))
            self.assertEqual(missing, [], f'{code}: translate these (js/lang/errors/), or list them as INTERNAL if the app cannot cause them')

    def test_the_lists_hold_nothing_that_is_gone(self):
        self.assertEqual(sorted((INTERNAL | set(WHOLE)) - set(self.errors)), [])
        self.assertEqual(sorted(f for f in self.forms if f not in self.errors and f != '{} not found.'), [])


if __name__ == '__main__':
    unittest.main()
