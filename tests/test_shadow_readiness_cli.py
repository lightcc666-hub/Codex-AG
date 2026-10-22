"""CLI subprocess checks with synthetic input only."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from test_shadow_readiness import fixture

ROOT = Path(__file__).resolve().parents[1]


class ReadinessCLITests(unittest.TestCase):
    def check_input(self, body, expected):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'input.json'
            path.write_text(body)
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/check-shadow-readiness.py'), str(path)],
                                    capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stderr)
        content = json.loads(result.stdout)
        self.assertEqual(content['real_shadow_start'], 'BLOCKED')
        self.assertEqual(content['effective_day_increment'], 0)
        self.assertIs(content['live_permission'], False)

    def test_missing(self):
        self.check_input('{}', 2)

    def test_duplicate_key(self):
        self.check_input('{"key":1,"key":2}', 2)

    def test_nonfinite(self):
        self.check_input('{"key":NaN}', 2)

    def test_oversize(self):
        self.check_input(' ' * (1024 * 1024 + 1), 2)

    def test_expired_fixture(self):
        # Permanently expired for real system-clock CLI runs; no fake clock flag.
        bundle = fixture()
        bundle['source']['expires_at'] = '2000-01-01T00:00:00+08:00'
        self.check_input(json.dumps(bundle), 2)
