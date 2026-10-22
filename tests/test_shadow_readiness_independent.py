"""Independent adversarial checks; synthetic fixture, no market validation."""
import ast
import copy
import runpy
import json
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPERS = runpy.run_path(str(ROOT / 'tests/test_shadow_readiness.py'))
assess = HELPERS['module'].assess_readiness
fixture = HELPERS['fixture']
NOW = HELPERS['NOW']


class IndependentReadinessTests(unittest.TestCase):
    def result(self, value):
        result = assess(value, checked_at=NOW)
        self.assertFalse(result['live_permission'])
        self.assertEqual(result['effective_day_increment'], 0)
        self.assertEqual(result['real_shadow_start'], 'BLOCKED')
        self.assertEqual(result['real_data_authorization'], 'UNVERIFIED_DECLARATION')
        return result

    def test_non_json_and_nonfinite_fail_with_diagnostic(self):
        for value in (float('nan'), float('inf'), float('-inf'), object()):
            with self.subTest(value=str(value)):
                b = fixture(); b['protocol']['max_age_seconds'] = value
                self.assertFalse(self.result(b)['contract_checks_passed'])

    def test_python_boolean_numeric_aliases_do_not_pass(self):
        for key in ('source', 'calendar', 'observation'):
            for value in (0, 1, 'true', None):
                with self.subTest(key=key, value=value):
                    b = fixture(); b[key]['synthetic'] = value
                    self.assertFalse(self.result(b)['contract_checks_passed'])
        b = fixture(); b['calendar']['sessions'][0]['is_open'] = 1
        self.assertFalse(self.result(b)['contract_checks_passed'])
        b = fixture(); b['protocol']['max_age_seconds'] = True
        self.assertFalse(self.result(b)['contract_checks_passed'])

    def test_license_boundary_and_restoration_do_not_resume(self):
        b = fixture(); b['source']['expires_at'] = NOW
        self.assertFalse(self.result(b)['contract_checks_passed'])
        b = fixture(); b['source']['state'] = 'REVOKED'
        self.assertFalse(self.result(b)['contract_checks_passed'])
        b['source']['state'] = 'ACTIVE'; b['source']['event_id'] = 'replacement'
        self.assertIn('SOURCE_EVENT_CHANGED', self.result(b)['contract_errors'])

    def test_missing_exchange_and_duplicate_day_scope(self):
        b = fixture(); b['protocol']['symbols'].append('SZ000001')
        r = copy.deepcopy(b['observation']['rows'][0]); r['symbol'] = 'SZ000001'
        b['observation']['rows'].append(r)
        self.assertIn('CALENDAR_COVERAGE_MISSING', self.result(b)['contract_errors'])
        b = fixture(); b['calendar']['sessions'] *= 2
        self.assertIn('CALENDAR_DUPLICATE_OR_UNEXPECTED', self.result(b)['contract_errors'])

    def test_receipt_and_business_day_use_shanghai(self):
        b = fixture(); b['observation']['received_at'] = '2026-10-22T16:00:01+08:00'
        self.assertIn('NOT_FORWARD_TIME_ORDER', self.result(b)['contract_errors'])
        b = fixture(); b['observation']['decision_at'] = '2026-10-22T16:00:00+00:00'
        self.assertIn('NOT_FORWARD_TIME_ORDER', self.result(b)['contract_errors'])

    def test_module_has_no_execution_dependencies(self):
        tree = ast.parse((ROOT / 'apps/api/shadow_readiness.py').read_text())
        allowed = {'__future__', 'hashlib', 'json', 're', 'datetime', 'zoneinfo'}
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split('.')[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module.split('.')[0])
        self.assertLessEqual(imported, allowed)

    def test_cli_rejects_ambiguous_and_oversized_json(self):
        for raw in (b'{"source":1,"source":2}', b'{"value":NaN}', b' ' * (1024 * 1024 + 1)):
            with self.subTest(size=len(raw)), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'input.json'; path.write_bytes(raw)
                result = subprocess.run([sys.executable, str(ROOT / 'scripts/check-shadow-readiness.py'), str(path)],
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                diagnostic = json.loads(result.stdout)
                self.assertEqual(diagnostic['real_shadow_start'], 'BLOCKED')
                self.assertFalse(diagnostic['live_permission'])
                self.assertEqual(diagnostic['effective_day_increment'], 0)


if __name__ == '__main__':
    unittest.main()
