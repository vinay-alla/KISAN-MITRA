"""The per-crop comparison with last week's price is computed from scores, so it must say what the scores say."""
import unittest

from ml import evaluate


def scores(naive, seasonal, ma7, model):
    return {k: {'mape': v, 'mae': v * 10} for k, v in {'naive': naive, 'seasonal': seasonal, 'ma7': ma7, 'model': model, 'gated': model}.items()}


RES = {
    'overall': scores(10.0, 11.0, 9.9, 10.3),
    'byCrop': {
        'Wheat': scores(3.5, 3.8, 3.2, 3.1),         # model beats everything
        'Onion': scores(12.5, 14.5, 12.9, 13.2),     # beats last week's price, loses to last price
        'Cotton': scores(1.4, 1.5, 1.45, 1.6),      # loses to last week's price too
        'Rice': scores(5.0, 5.0, 5.0, 5.02),         # a tie: below the 0.05 pp threshold
    },
}


class Versus(unittest.TestCase):
    def setUp(self):
        self.rows = {r['crop']: r for r in evaluate.versus(RES)}

    def test_verdict_follows_the_scores(self):
        self.assertEqual({c: r['verdict'] for c, r in self.rows.items()},
                         {'Wheat': 'model', 'Onion': 'model', 'Cotton': 'baseline', 'Rice': 'tie', 'All crops': 'model'})

    def test_change_is_model_minus_baseline(self):
        self.assertEqual((self.rows['Onion']['changePp'], self.rows['Onion']['changePct']), (-1.3, -9.0))
        self.assertEqual(self.rows['Cotton']['changePp'], 0.1)

    def test_it_reports_whether_the_best_simple_method_was_beaten(self):
        self.assertTrue(self.rows['Wheat']['beatsBestSimple'])
        self.assertFalse(self.rows['Onion']['beatsBestSimple'])
        self.assertEqual((self.rows['Onion']['bestSimple'], self.rows['Onion']['bestSimpleMape']), ('last price', 12.5))
        self.assertFalse(self.rows['All crops']['beatsBestSimple'])

    def test_table_and_markdown_mention_every_crop_and_the_losses(self):
        text = '\n'.join(evaluate.versus_table(list(self.rows.values())))
        for crop in RES['byCrop']:
            self.assertIn(f'| {crop} |', text)
        self.assertIn("last week's price better", text)
        self.assertIn('about equal', text)

    def test_a_zero_baseline_does_not_divide_by_zero(self):
        res = {'overall': scores(0, 0, 0, 0), 'byCrop': {}}
        self.assertEqual(evaluate.versus(res)[0]['changePct'], 0.0)


if __name__ == '__main__':
    unittest.main()
