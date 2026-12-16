import os
import tempfile
import unittest
from pathlib import Path

from server import envfile


class EnvFile(unittest.TestCase):
    def test_parsing(self):
        got = envfile.parse('# a comment\n\nKM_A=plain\nexport KM_B="quoted value"\nKM_C=\'single\'\nKM_D=with comment # note\nKM_E=has=equals\nnot a setting\n1BAD=x\n  KM_F = spaced  \n')
        self.assertEqual(got, {'KM_A': 'plain', 'KM_B': 'quoted value', 'KM_C': 'single', 'KM_D': 'with comment', 'KM_E': 'has=equals', 'KM_F': 'spaced'})

    def test_the_environment_wins_empty_values_are_skipped_and_values_are_not_returned(self):
        names = ['KM_T_NEW', 'KM_T_SET', 'KM_T_EMPTY']
        for n in names:
            os.environ.pop(n, None)
        os.environ['KM_T_SET'] = 'from-the-environment'
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / '.env'
            path.write_text('KM_T_NEW=from-the-file\nKM_T_SET=from-the-file\nKM_T_EMPTY=\n', encoding='utf-8')
            try:
                self.assertEqual(envfile.load(path), ['KM_T_NEW'])
                self.assertEqual((os.environ['KM_T_NEW'], os.environ['KM_T_SET']), ('from-the-file', 'from-the-environment'))
                self.assertNotIn('KM_T_EMPTY', os.environ)
            finally:
                for n in names:
                    os.environ.pop(n, None)

    def test_a_missing_file_is_fine(self):
        self.assertEqual(envfile.load(Path(tempfile.gettempdir()) / 'km-no-such-env-file'), [])


if __name__ == '__main__':
    unittest.main()
