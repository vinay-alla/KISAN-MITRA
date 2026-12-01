"""Tests for the forecasting pipeline. All prices here are SYNTHETIC; they exercise the code and say
nothing about real mandi prices.

    python -m unittest discover -s ml/tests -t .
"""
import contextlib
import csv
import importlib.util
import io
import json
import math
import random
import tempfile
import unittest
import urllib.error
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from ml import backtest, common, evaluate, features, fetch_data

HAS_LIGHTGBM = importlib.util.find_spec('lightgbm') is not None


def synthetic_records(days=600, markets=('Lasalgaon', 'Pune', 'Somewhere Else'), crops=('Onion', 'Tomato'), seed=5, start=date(2023, 1, 1)):
    """A strong weekly pattern plus noise, with some days missing, so a model has something real to learn."""
    rng = random.Random(seed)
    out = []
    for c, crop in enumerate(crops):
        for m, market in enumerate(markets):
            level = 1500 + 300 * c + 50 * m
            for k in range(days):
                if rng.random() < 0.1:
                    continue
                d = start + timedelta(days=k)
                weekly = 1 + 0.12 * math.sin(2 * math.pi * d.weekday() / 7)
                price = level * weekly * math.exp(rng.gauss(0, 0.02))
                out.append({'date': d, 'crop': crop, 'market': market, 'district': 'X', 'modal': round(price, 2), 'varieties': 1})
    return out


def api_row(day, price, market='Lasalgaon', commodity='Onion', **extra):
    return {'State': 'Maharashtra', 'District': 'Nashik', 'Market': market, 'Commodity': commodity, 'Variety': 'Red', 'Grade': 'FAQ',
            'Arrival_Date': day, 'Min_Price': str(price - 100), 'Max_Price': str(price + 100), 'Modal_Price': str(price), **extra}


class Parsing(unittest.TestCase):
    def test_headers_from_both_sources_map_to_the_same_fields(self):
        api = common.map_header(['State', 'District', 'Market', 'Commodity', 'Variety', 'Grade', 'Arrival_Date', 'Min_Price', 'Max_Price', 'Modal_Price', 'Commodity_Code'])
        agm = common.map_header(['Sl no.', 'District Name', 'Market Name', 'Commodity', 'Variety', 'Grade', 'Min Price (Rs./Quintal)', 'Max Price (Rs./Quintal)', 'Modal Price (Rs./Quintal)', 'Price Date'])
        escaped = common.map_header(['arrival_date', 'min_x0020_price', 'max_x0020_price', 'modal_x0020_price'])
        for m in (api, agm):
            self.assertTrue({'date', 'market', 'commodity', 'min_price', 'max_price', 'modal_price'} <= set(m))
        self.assertEqual(api['commodity'], 3)
        self.assertEqual(set(escaped), {'date', 'min_price', 'max_price', 'modal_price'})

    def test_crop_and_mandi_names(self):
        self.assertEqual(common.crop_of('Soyabean'), 'Soybean')
        self.assertEqual(common.crop_of('Onion'), 'Onion')
        for other in ('Onion Green', 'Wheat Atta', 'Cotton Seed', 'Potato', ''):
            self.assertIsNone(common.crop_of(other), other)
        self.assertEqual(common.mandi_of('Lasalgaon APMC'), 'Lasalgaon Mandi')
        self.assertEqual(common.mandi_of('Lasalgaon(Niphad)'), 'Niphad Mandi')
        self.assertEqual(common.mandi_of('Amarawati'), 'Amravati Mandi')
        self.assertIsNone(common.mandi_of('Mumbai'))

    def test_a_renamed_market_stays_one_series(self):
        rows = list(fetch_data.records_to_rows([api_row('01/10/2025', 1000, market='Lasalgaon'), api_row('05/12/2025', 1100, market='Lasalgaon APMC'),
                                                api_row('06/12/2025', 1100, market='Lasalgaon (Niphad) APMC')]))
        records, _ = common.clean_rows(rows)
        self.assertEqual(sorted({r['market'] for r in records}), ['Lasalgaon', 'Lasalgaon (Niphad)'])
        self.assertEqual(common.canonical_market('  Pune  APMC '), 'Pune')

    def test_dates_and_prices(self):
        for text in ('05/03/2024', '05-03-2024', '2024-03-05', '05 Mar 2024', '05-Mar-24'):
            self.assertEqual(common.parse_date(text), date(2024, 3, 5), text)
        for bad in ('', 'yesterday', '31/02/2024', '01/01/1990', (date.today() + timedelta(days=2)).isoformat()):
            self.assertIsNone(common.parse_date(bad), bad)
        self.assertEqual(common.parse_price('1,520.50'), 1520.5)
        for bad in ('', 'NR', '0', '-5'):
            self.assertIsNone(common.parse_price(bad), bad)


class Cleaning(unittest.TestCase):
    def test_median_across_varieties_dedupe_and_drop_reasons(self):
        rows = [common_row for common_row in fetch_data.records_to_rows([
            api_row('01/03/2024', 1000), api_row('01/03/2024', 1000),                      # duplicate download
            api_row('01/03/2024', 1400, **{'Variety': 'White'}),
            api_row('02/03/2024', 1100, State='Gujarat'), api_row('02/03/2024', 1100, commodity='Potato'),
            api_row('bad', 1100), api_row('03/03/2024', 1100, Modal_Price='0'),
            api_row('04/03/2024', 1100, Modal_Price='5000'),                               # outside min..max
        ])]
        records, report = common.clean_rows(rows)
        self.assertEqual([(r['date'], r['modal'], r['varieties']) for r in records], [(date(2024, 3, 1), 1200.0, 2)])
        self.assertEqual((report['duplicates_removed'], report['other_state'], report['other_commodity'], report['bad_date'], report['bad_price'], report['modal_outside_min_max']),
                         (1, 1, 1, 1, 1, 1))

    def test_unit_errors_are_removed_using_only_earlier_prices(self):
        base = [{'date': date(2024, 1, 1) + timedelta(days=i), 'crop': 'Onion', 'market': 'Pune', 'district': '', 'modal': 1000.0, 'varieties': 1} for i in range(10)]
        typo = dict(base[6], modal=10.0)
        series = base[:6] + [typo] + base[7:]
        kept = common.drop_unit_errors(series, report := __import__('collections').defaultdict(int))
        self.assertNotIn(10.0, [r['modal'] for r in kept])
        self.assertEqual(report['unit_error_outliers'], 1)
        later = [dict(r, date=r['date'] + timedelta(days=30), modal=9000.0) for r in base]
        again = common.drop_unit_errors(series + later, __import__('collections').defaultdict(int))
        self.assertEqual(again[:len(kept)], kept, 'later data must not change what was kept earlier')

    def test_csv_with_title_lines_and_missing_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / 'report.csv'
            f.write_text('Agmarknet report,,\nCommodity: Onion,,\nPrice Date,Modal Price (Rs./Quintal),Min Price\n01-Mar-2024,"1,200",1000\n,,\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '--commodity'):
                list(common.read_price_csv(f))
            rows = list(common.read_price_csv(f, commodity='Onion', market='Lasalgaon'))
            self.assertEqual(len(rows), 1)
            records, _ = common.clean_rows(rows)
            self.assertEqual((records[0]['market'], records[0]['modal']), ('Lasalgaon', 1200.0))
            (Path(tmp) / 'junk.csv').write_text('a,b\n1,2\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'header'):
                list(common.read_price_csv(Path(tmp) / 'junk.csv'))

    def test_build_table_writes_prices_and_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / 'raw.csv'
            fetch_data.save_raw(raw, list(fetch_data.records_to_rows([api_row('01/03/2024', 1000), api_row('02/03/2024', 1010, market='Mumbai')])))
            out = Path(tmp) / 'prices.csv'
            cov = fetch_data.build_table([raw], out=out, log=lambda *_: None)
            self.assertEqual([r['mandi'] for r in cov['app_mandis']], ['Lasalgaon Mandi'])
            self.assertEqual([r['market'] for r in cov['other_markets']], ['Mumbai'])
            self.assertEqual(len(common.read_daily(out)), 2)
            self.assertTrue(out.with_name('coverage.json').exists())


class Fetching(unittest.TestCase):
    def test_pages_until_the_total_is_reached(self):
        pages = [{'total': '3', 'records': [api_row('01/03/2024', 1000), api_row('02/03/2024', 1010)]}, {'total': '3', 'records': [api_row('03/03/2024', 1020)]}]
        seen = []

        def fake(url):
            seen.append(url)
            return pages[len(seen) - 1]

        with mock.patch.object(fetch_data.time, 'sleep'):
            rows = fetch_data.fetch_crop('KEY', 'Soybean', fetch=fake, log=lambda *_: None)
        self.assertEqual([r['modal_price'] for r in rows], ['1000', '1010', '1020'])
        self.assertIn('offset=2', seen[1])
        self.assertIn('Soyabean', seen[0])

    def test_errors_never_reveal_the_api_key(self):
        def refuse(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 403, 'no', {}, None)

        def offline(req, timeout):
            raise urllib.error.URLError('cannot reach ' + req.full_url)

        for opener in (refuse, offline):
            with self.assertRaises(fetch_data.FetchError) as caught:
                fetch_data.http_json(fetch_data.api_url('SECRETKEY123', 'Onion', 0), opener=opener, sleep=lambda _: None)
            self.assertNotIn('SECRETKEY123', str(caught.exception))

    def test_without_a_key_it_explains_what_to_download(self):
        err = io.StringIO()
        with mock.patch.object(fetch_data, 'env_value', return_value=''), contextlib.redirect_stderr(err):
            self.assertEqual(fetch_data.main([]), 2)
        self.assertIn('ml/data/raw', err.getvalue())

    def test_env_file_is_read_when_the_variable_is_unset(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / '.env').write_text('# c\nexport DATA_GOV_IN_API_KEY = "abc123"\n', encoding='utf-8')
            with mock.patch.object(common, 'ROOT', Path(tmp)), mock.patch.dict('os.environ', {}, clear=True):
                self.assertEqual(common.env_value('DATA_GOV_IN_API_KEY'), 'abc123')
                self.assertEqual(common.env_value('MISSING'), '')


class NoLeakage(unittest.TestCase):
    def setUp(self):
        self.series = features.build_series(synthetic_records(days=300), min_days=100)

    def test_features_and_baselines_ignore_the_future(self):
        s = self.series[0]
        i = 150
        changed = features.Series(s.crop, s.market, s.days, s.prices[:i + 1] + [p * 10 for p in s.prices[i + 1:]], s.crop_id, s.market_id)
        for h in (1, 7, 8, 14):
            self.assertEqual(features.features(s, i, h), features.features(changed, i, h))
            self.assertEqual(features.baselines(s, i, h), features.baselines(changed, i, h))

    def test_seasonal_naive_uses_the_latest_known_same_weekday(self):
        days = list(range(1000, 1030))
        s = features.Series('Onion', 'Pune', days, [float(d) for d in days])
        i = 20                                       # day 1020
        self.assertEqual(features.baselines(s, i, 1)['seasonal'], 1014.0)
        self.assertEqual(features.baselines(s, i, 7)['seasonal'], 1020.0)
        self.assertEqual(features.baselines(s, i, 8)['seasonal'], 1014.0)

    def test_targets_are_only_observed_days(self):
        observed = {(s.crop, s.market, d) for s in self.series for d in s.days}
        for x in features.samples(self.series):
            self.assertIn((x['crop'], x['market'], x['target']), observed)
            self.assertEqual(x['target'] - x['origin'], x['h'])
            self.assertEqual(len(x['x']), len(features.FEATURE_NAMES))

    def test_walk_forward_folds_never_overlap_in_time(self):
        made = list(backtest.folds(list(features.samples(self.series)), n_folds=3, test_days=30, valid_days=40))
        self.assertEqual(len(made), 3)
        for f in made:
            self.assertLessEqual(max(x['target'] for x in f['train']), f['start'] - 40)
            self.assertGreater(min(x['origin'] for x in f['valid']), f['start'] - 40)
            self.assertLessEqual(max(x['target'] for x in f['valid']), f['start'])
            self.assertGreater(min(x['origin'] for x in f['test']), f['start'])


def oracle_fit(train, valid):
    return lambda rows: [x.get('y', 0.0) for x in rows]           # perfect on samples that carry the answer


def useless_fit(train, valid):
    return lambda rows: [0.5 for _ in rows]                        # always "+65%"


class BacktestLogic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.series = features.build_series(synthetic_records(days=420), min_days=100)
        cls.samples = list(features.samples(cls.series))

    def run_with(self, fit):
        return backtest.run_backtest(self.samples, fit, n_folds=2, test_days=40, valid_days=50, log=lambda *_: None)

    def test_a_model_is_used_only_when_it_beats_the_baselines_on_validation(self):
        _, _, good = self.run_with(oracle_fit)
        self.assertEqual(set(good.values()), {'model'})
        rows, _, bad = self.run_with(useless_fit)
        self.assertTrue(bad and all(m in features.BASELINES for m in bad.values()))
        self.assertTrue(all(r['gated'] == r[r['method']] for r in rows))

    def test_bands_contain_the_forecast(self):
        rows, pool, _ = self.run_with(useless_fit)
        self.assertTrue(all(r['low'] <= r['gated'] <= r['high'] for r in rows))
        lo, hi = backtest.band_for({}, 'Onion', 3)
        self.assertEqual((lo, hi), (0.8, 1.25))

    def test_metrics_and_markdown(self):
        rows, _, _ = self.run_with(oracle_fit)
        as_text = [{k: str(v) for k, v in r.items()} for r in rows]
        run = {'generatedAt': 'now', 'synthetic': True, 'source': 'SYNTHETIC test data', 'dataFrom': 'a', 'dataThrough': 'b',
               'dailyRecords': 1, 'series': 1, 'folds': 2, 'testDays': 40, 'horizonDays': 14}
        res = evaluate.evaluate(as_text, run)
        self.assertEqual(res['overall']['model'], {'mape': 0.0, 'mae': 0.0})
        self.assertGreater(res['overall']['naive']['mape'], 0)
        self.assertEqual(set(res['byCrop']), {'Onion', 'Tomato'})
        self.assertIn('SYNTHETIC', evaluate.markdown(res))
        self.assertAlmostEqual(backtest.mape([(110, 100), (90, 100)]), 10.0)
        self.assertAlmostEqual(backtest.mae([(110, 100), (80, 100)]), 15.0)

    def test_evaluate_prints_rupees_on_a_legacy_windows_console(self):
        rows, _, _ = self.run_with(oracle_fit)
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            run = {'generatedAt': 'now', 'synthetic': True, 'source': 'SYNTHETIC', 'dataFrom': 'a', 'dataThrough': 'b',
                   'dailyRecords': 1, 'series': 1, 'folds': 2, 'testDays': 40, 'horizonDays': 14}
            (t / 'run.json').write_text(json.dumps(run), encoding='utf-8')
            with open(t / 'predictions.csv', 'w', newline='', encoding='utf-8') as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
            console = io.TextIOWrapper(io.BytesIO(), encoding='cp1252')
            with contextlib.redirect_stdout(console):
                self.assertEqual(evaluate.main(['--artifacts', tmp, '--json', str(t / 'r.json'), '--markdown', str(t / 'r.md')]), 0)
                console.flush()
            self.assertIn('₹'.encode('utf-8'), console.buffer.getvalue())

    def test_forecasts_are_published_only_for_app_mandis_with_recent_data(self):
        rows, pool, methods = self.run_with(useless_fit)
        through = max(s.days[-1] for s in self.series)
        stale = self.series[0]
        old = features.Series(stale.crop, stale.market, stale.days[:-60], stale.prices[:-60], stale.crop_id, stale.market_id)
        out = backtest.forecast_series([old] + self.series[1:], useless_fit(None, None), methods, pool, backtest.series_metrics(rows),
                                       common.mandi_of, data_through=through)
        names = {(f['crop'], f['mandi']) for f in out}
        self.assertNotIn((stale.crop, common.mandi_of(stale.market)), names)      # 60 days old
        self.assertTrue(all(f['mandi'] for f in out))                             # "Somewhere Else" is not an app mandi
        for f in out:
            self.assertEqual(len(f['points']), features.HORIZON)
            self.assertTrue(all(p['low'] <= p['price'] <= p['high'] for p in f['points']))
            self.assertGreater(f['points'][0]['date'], f['lastDate'])

    def test_evaluate_refuses_to_publish_synthetic_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            art = Path(tmp)
            (art / 'run.json').write_text(json.dumps({'synthetic': True}), encoding='utf-8')
            (art / 'predictions.csv').write_text('a\n1\n', encoding='utf-8')
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                evaluate.main(['--artifacts', tmp])


@unittest.skipUnless(HAS_LIGHTGBM, 'lightgbm is not installed (pip install -r ml/requirements.txt)')
class EndToEndWithLightGBM(unittest.TestCase):
    def test_train_then_evaluate_on_synthetic_data(self):
        from ml import train_forecast
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            common.write_daily(sorted(synthetic_records(), key=lambda r: (r['crop'], r['market'], r['date'])), t / 'prices.csv')
            with contextlib.redirect_stdout(io.StringIO()):
                train_forecast.main(['--data', str(t / 'prices.csv'), '--artifacts', str(t), '--forecasts', str(t / 'f.json'),
                                     '--synthetic', '--max-rounds', '300', '--test-days', '40', '--valid-days', '60'])
                evaluate.main(['--artifacts', str(t), '--json', str(t / 'r.json'), '--markdown', str(t / 'r.md')])
            res = json.loads((t / 'r.json').read_text(encoding='utf-8'))
            # the synthetic series has a weekly cycle that "last value" cannot follow but the features can
            self.assertLess(res['overall']['model']['mape'], res['overall']['naive']['mape'] * 0.7)
            self.assertTrue(res['run']['synthetic'])
            self.assertGreater(res['overall']['bandCoveragePct'], 60)
            published = json.loads((t / 'f.json').read_text(encoding='utf-8'))
            self.assertTrue(published['synthetic'] and published['series'])
            self.assertTrue((t / 'model.txt').exists())

    def test_synthetic_runs_cannot_overwrite_the_served_forecasts(self):
        from ml import train_forecast
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            train_forecast.main(['--synthetic'])


if __name__ == '__main__':
    unittest.main()
