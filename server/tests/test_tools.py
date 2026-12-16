import json
import unittest
from pathlib import Path

from server import knowledge, net_returns
from server.config import Config

DEMO, PRODUCTION = Config(demo_mode=True), Config(demo_mode=False)

ROOT = Path(__file__).resolve().parents[2]


class NetReturnsMatchTheFrontEnd(unittest.TestCase):
    def test_python_port_matches_the_javascript_fixture(self):
        cases = json.loads((ROOT / 'tests' / 'fixtures' / 'net_returns.json').read_text(encoding='utf-8'))
        self.assertGreaterEqual(len(cases), 15)
        for case in cases:
            got = net_returns.options(case['crop'], case['grade'], DEMO)
            fields = list(case['options'][0]) if case['options'] else []
            self.assertEqual([{f: o[f] for f in fields} for o in got], case['options'], f"{case['crop']} / {case['grade']}")

    def test_unknown_crop(self):
        self.assertEqual(net_returns.options('Moonrock', 'Grade A', DEMO), [])

    def test_outside_demo_mode_there_is_no_estimate_at_all(self):
        self.assertEqual(net_returns.options('Onion', 'Grade A', PRODUCTION), [])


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

    def test_bengali_telugu_and_tamil_questions_find_the_right_note(self):
        for query, expected in [
            ('ফসল বীমা প্রিমিয়াম', 'PMFBY'), ('పంట బీమా నష్టం', 'PMFBY'), ('பயிர் காப்பீடு பிரீமியம்', 'PMFBY'),
            ('পিএম কিষাণ কিস্তি যোগ্যতা', 'PM-KISAN'), ('పీఎం కిసాన్ విడత అర్హత', 'PM-KISAN'), ('பிஎம் கிசான் தவணை தகுதி', 'PM-KISAN'),
            ('ই-নাম নিবন্ধন', 'e-NAM'), ('ఈ-నామ్ నమోదు', 'e-NAM'), ('இ-நாம் பதிவு', 'e-NAM'),
            ('গমের ন্যূনতম সহায়ক মূল্য', 'Minimum Support Price'), ('పత్తి కనీస మద్దతు ధర', 'Minimum Support Price'), ('பருத்தி குறைந்தபட்ச ஆதரவு விலை', 'Minimum Support Price'),
        ]:
            with self.subTest(query=query):
                self.assertIn(expected, self.top(query) or '')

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
