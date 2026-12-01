import json
import unittest
from pathlib import Path

from server import knowledge, net_returns

ROOT = Path(__file__).resolve().parents[2]


class NetReturnsMatchTheFrontEnd(unittest.TestCase):
    def test_python_port_matches_the_javascript_fixture(self):
        cases = json.loads((ROOT / 'tests' / 'fixtures' / 'net_returns.json').read_text(encoding='utf-8'))
        self.assertGreaterEqual(len(cases), 15)
        for case in cases:
            got = net_returns.options(case['crop'], case['grade'])
            fields = list(case['options'][0]) if case['options'] else []
            self.assertEqual([{f: o[f] for f in fields} for o in got], case['options'], f"{case['crop']} / {case['grade']}")

    def test_unknown_crop(self):
        self.assertEqual(net_returns.options('Moonrock', 'Grade A'), [])


class SchemeRetrieval(unittest.TestCase):
    def top(self, query):
        found = knowledge.search(query)
        return found[0]['title'] if found else None

    def test_english_hindi_and_marathi_questions_find_the_right_note(self):
        for query, expected in [
            ('crop insurance premium and how to report a loss', 'PMFBY'), ('फसल बीमा योजना प्रीमियम', 'PMFBY'), ('पीक विमा योजना नुकसान भरपाई', 'PMFBY'),
            ('PM-KISAN eligibility instalment', 'PM-KISAN'), ('पीएम किसान सम्मान निधि पात्रता', 'PM-KISAN'), ('शेतकरी सन्मान निधी हप्ता', 'PM-KISAN'),
            ('how do I register on eNAM online mandi', 'e-NAM'), ('ई-नाम नोंदणी', 'e-NAM'),
            ('minimum support price of wheat', 'Minimum Support Price'), ('गेहूं का न्यूनतम समर्थन मूल्य', 'Minimum Support Price'), ('कापूस हमीभाव', 'Minimum Support Price'),
        ]:
            self.assertIn(expected, self.top(query) or '', query)

    def test_every_note_cites_an_official_https_source_and_a_date(self):
        chunks, _, _ = knowledge.load()
        self.assertEqual({c['note'] for c in chunks}, {'pm-kisan', 'pmfby', 'enam', 'msp'})
        for c in chunks:
            self.assertRegex(c['url'], r'^https://(www\.)?(pmkisan|pib|enam)\.gov\.in/')
            self.assertRegex(c['retrieved'], r'^\d{4}-\d{2}-\d{2}$')
            self.assertFalse(c['text'].startswith('Keywords:'))

    def test_nothing_relevant_means_nothing_returned(self):
        self.assertEqual(knowledge.search('quantum chromodynamics'), [])
        self.assertEqual(knowledge.search(''), [])


if __name__ == '__main__':
    unittest.main()
