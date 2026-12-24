"""server/loadtest.py rewrites docs/PERFORMANCE.md: the page-speed figures in it, which another tool measured, must survive."""
import unittest
from pathlib import Path

from server.loadtest import KEEP, with_page_speed

PAGE = Path(__file__).resolve().parents[2] / 'docs' / 'PERFORMANCE.md'


class PerformancePage(unittest.TestCase):
    def test_page_speed_is_kept_and_the_load_figures_are_replaced(self):
        old = f'# Performance\n\nold load figures\n\n{KEEP}\n## Page speed\n\n10.7 s\n'
        new = with_page_speed('# Performance\n\nnew load figures\n', old)
        self.assertIn('new load figures', new)
        self.assertNotIn('old load figures', new)
        self.assertTrue(new.endswith(f'{KEEP}\n## Page speed\n\n10.7 s\n'))
        self.assertEqual(new.count(KEEP), 1)

    def test_a_first_report_has_nothing_to_keep(self):
        self.assertEqual(with_page_speed('new', ''), 'new')

    def test_the_real_page_has_the_marker(self):
        self.assertIn(KEEP, PAGE.read_text(encoding='utf-8'))
