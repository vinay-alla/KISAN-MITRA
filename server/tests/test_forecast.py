import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from server.tests.helpers import ApiTestCase

_dir = tempfile.TemporaryDirectory()
FILE = Path(_dir.name) / 'forecasts.json'


def document(through=None, synthetic=False, series=None):
    through = through or date.today()

    def one(crop, mandi, method='model'):
        return {'crop': crop, 'mandi': mandi, 'market': mandi.split()[0], 'method': method, 'lastDate': through.isoformat(), 'lastPrice': 1500,
                'bandLevel': 0.8, 'backtest': {'mape': 9.5, 'naiveMape': 11.0},
                'points': [{'date': (through + timedelta(days=h)).isoformat(), 'price': 1500 + h, 'low': 1400, 'high': 1650} for h in range(1, 4)]}

    return {'schema': 1, 'generatedAt': 'x', 'dataThrough': through.isoformat(), 'source': 'unit test', 'synthetic': synthetic, 'horizonDays': 3,
            'series': series if series is not None else [one('Onion', 'Lasalgaon Mandi'), one('Onion', 'Pune Market Yard', 'naive'), one('Tomato', 'Nashik APMC')]}


def write(doc):
    FILE.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding='utf-8')


class Forecasts(ApiTestCase):
    cfg_overrides = {'forecast_path': FILE}

    def setUp(self):
        FILE.unlink(missing_ok=True)

    def test_missing_file_is_reported_not_an_error(self):
        d = self.ok('GET', '/api/forecast')
        self.assertEqual((d['available'], d['reason'], d['series']), (False, 'no_forecast', []))
        self.assertFalse(self.ok('GET', '/api/health')['forecast'])

    def test_serves_and_filters(self):
        write(document())
        d = self.ok('GET', '/api/forecast')
        self.assertTrue(d['available'] and not d['stale'])
        self.assertEqual(len(d['series']), 3)
        self.assertEqual(len(self.ok('GET', '/api/forecast?crop=onion')['series']), 2)
        only = self.ok('GET', '/api/forecast?crop=Onion&mandi=Lasalgaon%20Mandi')['series']
        self.assertEqual([s['mandi'] for s in only], ['Lasalgaon Mandi'])
        none = self.ok('GET', '/api/forecast?crop=Wheat')
        self.assertEqual((none['available'], none['reason']), (False, 'no_match'))
        self.err('GET', '/api/forecast?crop=' + 'x' * 100)
        self.assertTrue(self.ok('GET', '/api/health')['forecast'])

    def test_picks_up_a_new_file_without_restart(self):
        write(document())
        self.ok('GET', '/api/forecast')
        write(document(series=[]))
        self.assertFalse(self.ok('GET', '/api/forecast')['available'])

    def test_old_data_is_marked_stale(self):
        write(document(through=date.today() - timedelta(days=30)))
        d = self.ok('GET', '/api/forecast')
        self.assertTrue(d['stale'])
        self.assertEqual(d['ageDays'], 30)
        self.assertFalse(self.ok('GET', '/api/health')['forecast'])

    def test_synthetic_data_is_never_served(self):
        write(document(synthetic=True))
        d = self.ok('GET', '/api/forecast')
        self.assertEqual((d['available'], d['reason'], d['series']), (False, 'synthetic', []))

    def test_corrupt_files_and_bad_series_fail_safe(self):
        for junk in ('', '{', '[]', '{"schema": 2}', '{"schema": 1}', '[' * 200_000 + ']' * 200_000):
            write(junk)
            self.assertFalse(self.ok('GET', '/api/forecast')['available'], junk[:40])
        good = document()['series'][0]
        broken = [dict(good, lastPrice=0), dict(good, points=[]), dict(good, lastDate='soon'),
                  dict(good, points=[{'date': good['lastDate'], 'price': 100, 'low': 200, 'high': 300}]), 'nonsense', {}]
        write(document(series=broken + [good]))
        self.assertEqual(len(self.ok('GET', '/api/forecast')['series']), 1)


if __name__ == '__main__':
    unittest.main()
