"""Crop health checks against a stand-in for the Claude API. No network or key is used."""
import json
import unittest

from server import crop_health
from server.knowledge import search
from server.messages import LANGUAGE_CODES
from server.seed import reset_demo_data
from server.tests.helpers import ApiTestCase
from server.tests.test_ai import TINY_JPEG, AiCase, fake
from server.util import ApiError


def answer(**overrides):
    body = {'is_plant': True, 'issue_id': 'early-blight', 'issue': 'Early blight', 'confidence': 'medium',
            'symptoms': ['Brown ringed spots on lower leaves'], 'first_steps': ['Remove the spotted leaves', 'Water at the base'],
            'kvk_advice': 'See your KVK if it reaches the upper leaves.'}
    body.update(overrides)
    return body


def reply(body):
    return {'stop_reason': 'tool_use', 'content': [{'type': 'tool_use', 'id': 'h', 'name': 'report_crop_health', 'input': body}]}


class Reference(unittest.TestCase):
    def test_five_complete_problems_for_every_crop(self):
        self.assertEqual(set(crop_health.CROPS), {'Tomato', 'Onion', 'Wheat', 'Cotton', 'Soybean'})
        for crop in crop_health.CROPS:
            problems = crop_health.reference(crop)
            self.assertEqual(len(problems), 5, crop)
            self.assertEqual(len({p['id'] for p in problems}), 5, crop)
            for p in problems:
                self.assertTrue(all(p['name'][lang].strip() for lang in ('en', 'hi', 'mr')), p['id'])
                self.assertTrue(p['symptoms'] and p['firstSteps'], p['id'])
                for step in p['firstSteps']:
                    self.assertTrue(crop_health._safe(step), f'{crop}: {step}')

    def test_the_file_says_it_has_not_been_reviewed(self):
        self.assertIsNone(crop_health.REFERENCE['reviewedBy'])
        self.assertIn('NOT reviewed', crop_health.REFERENCE['note'])

    def test_it_is_not_mixed_into_the_scheme_search(self):
        self.assertFalse(any('pheromone' in json.dumps(r) for r in search('pheromone traps for bollworm')))


class Validation(unittest.TestCase):
    def test_doses_and_chemical_names_are_removed(self):
        risky = ['Spray mancozeb on the leaves', 'Mix 2 ml per litre and spray', 'Apply 25 g of powder per pump', 'Use 5 % SC formulation',
                 'इमिडाक्लोप्रिड का छिड़काव करें', '१० मिली दवा मिलाएँ', 'Spray Chlorpyrifos at dusk']
        out = crop_health.validate(answer(first_steps=[risky[0], 'Remove the spotted leaves']), 'Tomato', 'English')
        self.assertEqual(out['firstSteps'], ['Remove the spotted leaves'])
        for line in risky:
            self.assertFalse(crop_health._safe(line), line)
        for line in ('Check 10 plants in each row', 'If more than 20% of leaves are affected', 'Irrigate every 7 days'):
            self.assertTrue(crop_health._safe(line), line)

    def test_doses_and_names_are_caught_in_every_language(self):
        risky = {
            'hi': ['मैंकोज़ेब का छिड़काव करें', 'कार्बेन्डाजिम डालें', 'हेक्साकोनाज़ोल का प्रयोग करें', 'क्लोरपायरीफॉस छिड़कें', '२ ग्राम प्रति पंप', 'ऐसफेट', 'क्लोरोथालोनिल'],
            'bn': ['ম্যানকোজেব স্প্রে করুন', 'কার্বেন্ডাজিম দিন', 'ইমিডাক্লোপ্রিড ছিটান', 'ক্লোরপাইরিফস ব্যবহার করুন', 'সাইপারমেথ্রিন স্প্রে',
                   'প্রতি লিটার জলে ২ মিলি মেশান', '২৫ গ্রাম পাউডার দিন', '১ কেজি ছড়ান', '২ মি.লি. ওষুধ'],
            'te': ['మాంకోజెబ్ పిచికారీ చేయండి', 'మ్యాంకోజెబ్ వాడండి', 'కార్బెండజిమ్ చల్లండి', 'ఇమిడాక్లోప్రిడ్ వాడండి', 'క్లోరిపైరిఫాస్ పిచికారీ',
                   'సైపర్\u200cమెత్రిన్ చల్లండి', 'లీటరు నీటికి 2 మి.లీ కలపండి', '25 గ్రాముల పొడి వేయండి', '౩ గ్రా. చొప్పున', '5 మిల్లీలీటర్లు కలపండి'],
            'ta': ['மான்கோசெப் தெளிக்கவும்', 'கார்பென்டாசிம் இடவும்', 'இமிடாகுளோபிரிட் தெளிக்கவும்', 'குளோர்பைரிபாஸ் பயன்படுத்தவும்', 'சைபர்மெத்ரின் தெளிப்பு',
                   'ஒரு லிட்டர் தண்ணீருக்கு 2 மி.லி கலக்கவும்', '25 கிராம் பொடி இடவும்', '5 மில்லி ஊற்றவும்', '2 கிலோ தூவவும்', 'எமாமெக்டின்', 'மோனோகுரோடோபாஸ்'],
        }
        for language, lines in risky.items():
            for line in lines:
                with self.subTest(language=language, line=line):
                    self.assertFalse(crop_health._safe(line))

    def test_ordinary_advice_in_every_language_is_kept(self):
        fine = [
            'हर कतार में 10 पौधे देखें', 'खेत से 2 किलोमीटर दूर',
            'প্রতি সারিতে ১০টি গাছ দেখুন', '৭ দিন অন্তর সেচ দিন', '২০% পাতা আক্রান্ত হলে কৃষি বিজ্ঞান কেন্দ্রে যান', 'ফসলের অবশিষ্টাংশ নষ্ট করুন',
            'ప్రతి వరుసలో 10 మొక్కలు చూడండి', '7 రోజులకు ఒకసారి నీరు పెట్టండి', '2 గ్రామాల్లో వ్యాపించింది', '3 గ్రామాలలో కనిపించింది', 'పసుపు జిగురు అట్టలు పెట్టండి',
            'ஒவ்வொரு வரிசையிலும் 10 செடிகளைப் பாருங்கள்', '7 நாட்களுக்கு ஒருமுறை நீர் பாய்ச்சவும்', '20% இலைகள் பாதிக்கப்பட்டால்', '2 கிராமங்களில் பரவியுள்ளது',
            'மஞ்சள் ஒட்டுப் பொறிகளை வைக்கவும்', '5 மில்லிமீட்டர் அளவுள்ள புள்ளிகள்',
        ]
        for line in fine:
            with self.subTest(line=line):
                self.assertTrue(crop_health._safe(line))

    def test_the_apps_own_safe_text_passes_the_filter_in_every_language(self):
        self.assertEqual(set(crop_health.SAFE_STEP), set(LANGUAGE_CODES.values()))
        self.assertEqual(set(crop_health.SAFE_KVK), set(LANGUAGE_CODES.values()))
        self.assertEqual(set(crop_health.DEMO), set(LANGUAGE_CODES.values()))
        for language, code in LANGUAGE_CODES.items():
            example = crop_health.demo_result(language)
            self.assertEqual((example['issue'], example['kvk']), (crop_health.DEMO[code]['issue'], crop_health.SAFE_KVK[code]))
            for line in (example['issue'], example['kvk'], *example['symptoms'], *example['firstSteps']):
                self.assertTrue(crop_health._safe(line), line)

    def test_advice_hidden_among_the_symptoms_is_removed_too(self):
        out = crop_health.validate(answer(symptoms=['ఆకులపై మచ్చలు', 'మాంకోజెబ్ పిచికారీ చేయండి']), 'Tomato', 'తెలుగు')
        self.assertEqual(out['symptoms'], ['ఆకులపై మచ్చలు'])

    def test_if_nothing_safe_is_left_a_safe_step_is_given(self):
        out = crop_health.validate(answer(first_steps=['Spray carbendazim'], kvk_advice='Spray 2 ml per litre and wait.'), 'Tomato', 'हिंदी')
        self.assertEqual(out['firstSteps'], [crop_health.SAFE_STEP['hi']])
        self.assertEqual(out['kvk'], crop_health.SAFE_KVK['hi'])

    def test_a_wrong_shape_is_refused(self):
        bad = [None, {}, answer(extra=1), answer(confidence='certain'), answer(symptoms=[]), answer(symptoms='spots'),
               answer(first_steps=['x'] * 6), answer(issue=''), answer(kvk_advice=7), answer(is_plant='yes')]
        for raw in bad:
            with self.assertRaises(ApiError) as caught:
                crop_health.validate(raw, 'Tomato', 'English')
            self.assertEqual(caught.exception.code, 'ai_unreadable', raw)

    def test_an_issue_from_another_crop_becomes_other(self):
        self.assertEqual(crop_health.validate(answer(issue_id='pink-bollworm'), 'Tomato', 'English')['issueId'], 'other')


class CropHealth(AiCase):
    def check(self, token=None, **body):
        payload = {'crop': 'Tomato', 'image': TINY_JPEG, **body}
        return self.call('POST', '/api/crop-health', payload, token or self.token)

    def test_a_check_in_the_farmers_language_is_kept_in_their_history(self):
        self.ok('PATCH', '/api/me', {'language': 'मराठी'}, self.token)
        fake.script.append(reply(answer(issue='लवकर येणारा करपा')))
        status, body, _ = self.check(thumbnail=TINY_JPEG)
        self.assertEqual(status, 201, body)
        check = body['check']
        self.assertEqual((check['source'], check['result']['issue'], check['result']['confidence']), ('claude', 'लवकर येणारा करपा', 'medium'))
        sent = fake.requests[0]['body']
        self.assertEqual(sent['tool_choice'], {'type': 'tool', 'name': 'report_crop_health'})
        self.assertIn('Marathi', sent['system'])
        self.assertIn('early-blight', sent['system'])
        self.assertEqual(sent['messages'][0]['content'][0]['type'], 'image')
        for secret in (self.signup['phone'], 'Secret Person Name', 'Sinnar', 'Hidden Hamlet'):
            self.assertNotIn(secret, json.dumps(sent, ensure_ascii=False))
        history = self.ok('GET', '/api/crop-health', token=self.token)['checks']
        self.assertEqual([(c['id'], c['thumbnail']) for c in history], [(check['id'], TINY_JPEG)])

    def test_history_is_private_and_deletable(self):
        fake.script.append(reply(answer()))
        cid = self.check()[1]['check']['id']
        other, _, _ = self.register('farmer')
        self.assertEqual(self.ok('GET', '/api/crop-health', token=other)['checks'], [])
        self.err('DELETE', f'/api/crop-health/{cid}', token=other, status=404)
        self.err('DELETE', '/api/crop-health/nonsense', token=self.token, status=404)
        self.ok('DELETE', f'/api/crop-health/{cid}', token=self.token)
        self.assertEqual(self.ok('GET', '/api/crop-health', token=self.token)['checks'], [])

    def test_not_a_plant_and_upstream_failures_save_nothing(self):
        fake.script.append(reply(answer(is_plant=False)))
        status, body, _ = self.check()
        self.assertEqual((status, body['error']['code']), (422, 'not_plant'))
        fake.status = 500
        status, body, _ = self.check()
        self.assertEqual((status, body['error']['code']), (502, 'ai_unavailable'))
        self.assertEqual(self.ok('GET', '/api/crop-health', token=self.token)['checks'], [])

    def test_input_and_role_are_checked(self):
        for body in ({'crop': 'Mango'}, {'crop': None}, {'image': 'x'}, {'image': 'data:image/svg+xml;base64,AAAA'}, {'thumbnail': 'https://x/y.jpg'},
                     {'thumbnail': 'data:image/jpeg;base64,' + 'A' * 50_000}):
            self.assertEqual(self.check(**body)[0], 400, str(body)[:60])
        buyer, _, _ = self.register('buyer', company='Buyer Co')
        self.assertEqual(self.check(token=buyer)[0], 403)
        self.err('GET', '/api/crop-health', status=401)
        self.assertEqual(fake.requests, [])


class WithoutAKey(ApiTestCase):
    def test_a_labelled_example_is_returned_in_the_farmers_language(self):
        token, _, _ = self.register('farmer')
        self.ok('PATCH', '/api/me', {'language': 'हिंदी'}, token)
        check = self.ok('POST', '/api/crop-health', {'crop': 'Onion', 'image': TINY_JPEG}, token, 201)['check']
        self.assertEqual((check['source'], check['result']['confidence']), ('demo', 'low'))
        self.assertIn('जाँच नहीं हुई', check['result']['issue'])

    def test_demo_accounts_keep_no_picture_and_are_reset(self):
        token = self.demo('farmer')
        check = self.ok('POST', '/api/crop-health', {'crop': 'Tomato', 'image': TINY_JPEG, 'thumbnail': TINY_JPEG}, token, 201)['check']
        self.assertIsNone(check['thumbnail'])
        reset_demo_data(self.httpd.app.db)
        self.assertEqual(self.ok('GET', '/api/crop-health', token=self.demo('farmer'))['checks'], [])


if __name__ == '__main__':
    unittest.main()
