"""scripts/check_refresh.py stops a bad weekly refresh from being committed."""
import importlib.util
import unittest
from datetime import date
from pathlib import Path

SPEC = importlib.util.spec_from_file_location('check_refresh', Path(__file__).resolve().parents[2] / 'scripts' / 'check_refresh.py')
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)

CROPS = {c: {} for c in guard.CROPS}


def results(through='2026-12-01', records=200_000, series=340, synthetic=False, crops=None):
    return {'run': {'dataThrough': through, 'dailyRecords': records, 'series': series, 'synthetic': synthetic}, 'byCrop': CROPS if crops is None else crops}


GOOD_FORECASTS = {'series': [{'crop': 'Onion'}]}
TODAY = date(2026, 12, 2)


class Guard(unittest.TestCase):
    def check(self, new, old=None, forecasts=GOOD_FORECASTS):
        return guard.problems(new, old, forecasts, today=TODAY)

    def test_a_normal_refresh_passes_without_warnings(self):
        self.assertEqual(self.check(results(), results('2026-04-20', 214_797, 343)), ([], []))

    def test_first_ever_run_has_nothing_to_compare_with(self):
        self.assertEqual(self.check(results())[0], [])

    def test_data_going_backwards_is_refused(self):
        errors, _ = self.check(results('2026-03-01'), results('2026-04-20'))
        self.assertTrue(any('backwards' in e for e in errors))

    def test_a_truncated_fetch_is_refused(self):
        errors, _ = self.check(results(records=90_000, series=100), results(records=214_797, series=343))
        self.assertEqual(len(errors), 2)
        self.assertTrue(all('incomplete' in e for e in errors))

    def test_small_fluctuations_are_fine(self):
        self.assertEqual(self.check(results(records=170_000, series=300), results(records=214_797, series=343))[0], [])

    def test_missing_crops_synthetic_data_and_empty_forecasts_are_refused(self):
        self.assertTrue(any('Wheat' in e for e in self.check(results(crops={'Cotton': {}}))[0]))
        self.assertTrue(any('synthetic' in e for e in self.check(results(synthetic=True))[0]))
        self.assertTrue(any('no forecast series' in e for e in self.check(results(), forecasts={'series': []})[0]))

    def test_old_data_is_a_warning_not_an_error(self):
        errors, warnings = self.check(results('2026-04-20'))
        self.assertEqual(errors, [])
        self.assertIn('out of date', warnings[0])


if __name__ == '__main__':
    unittest.main()
