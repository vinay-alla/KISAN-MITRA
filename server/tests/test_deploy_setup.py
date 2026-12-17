"""deploy/setup.sh: the settings it writes for a server of your own must be real-mode, safe and never overwritten.

Runs on Linux (CI). Elsewhere set KM_BASH to a bash that can read this machine's paths (Git Bash on Windows)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from server import envfile, settings_check
from server.config import Config

ROOT = Path(__file__).resolve().parents[2]
BASH = os.environ.get('KM_BASH') or (shutil.which('bash') if sys.platform.startswith('linux') else None)


@unittest.skipUnless(BASH, 'needs bash (set KM_BASH)')
class Setup(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix='km-setup-'))
        self.addCleanup(shutil.rmtree, self.dir, True)
        (self.dir / 'deploy').mkdir()
        shutil.copy(ROOT / 'deploy' / 'setup.sh', self.dir / 'deploy' / 'setup.sh')

    def run_setup(self, *args):
        return subprocess.run([BASH, 'deploy/setup.sh', *args], cwd=self.dir, capture_output=True, text=True, timeout=60)

    def settings(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            envfile.load(self.dir / '.env')
            return dict(os.environ), settings_check.check(Config())

    def test_the_settings_it_writes_are_real_mode_and_pass_the_start_up_check(self):
        done = self.run_setup('env', 'app.example.com')
        self.assertEqual(done.returncode, 0, done.stderr)
        env, (errors, _warnings) = self.settings()
        self.assertEqual(errors, [])
        self.assertEqual((env['KM_DEMO_MODE'], env['KM_REQUIRE_CONSENT'], env['KM_TRUST_PROXY'], env['KM_BIND'], env['DOMAIN']),
                         ('0', '1', '1', '127.0.0.1', 'app.example.com'))
        secrets = [env[k] for k in ('POSTGRES_PASSWORD', 'REDIS_PASSWORD', 'KM_SECRET')]
        self.assertEqual(len(set(secrets)), 3)
        for value in secrets:
            self.assertGreaterEqual(len(value), 32)
            self.assertTrue(value.isalnum(), 'must be safe inside a database or Redis address')
            self.assertNotIn(value, done.stdout + done.stderr)
        self.assertNotIn('KM_DEV_SMS', env)

    def test_an_existing_env_file_is_left_alone(self):
        self.run_setup('env', 'app.example.com')
        before = (self.dir / '.env').read_bytes()
        self.assertEqual(self.run_setup('env', 'other.example.com').returncode, 0)
        self.assertEqual((self.dir / '.env').read_bytes(), before)

    def test_it_will_not_start_with_development_settings(self):
        for text in ('KM_DEMO_MODE=1\n', 'KM_DEMO_MODE=0\nKM_DEV_SMS=1\n'):
            (self.dir / '.env').write_text(text, encoding='utf-8')
            done = self.run_setup('up')
            self.assertNotEqual(done.returncode, 0, text)
            self.assertIn('development', done.stderr)

    def test_a_domain_that_is_not_a_domain_is_refused(self):
        for bad in ('http://app.example.com', 'app.example.com/shop', 'two words', ''):
            self.assertNotEqual(self.run_setup('env', bad).returncode, 0, bad)
            self.assertFalse((self.dir / '.env').exists(), bad)


if __name__ == '__main__':
    unittest.main()
