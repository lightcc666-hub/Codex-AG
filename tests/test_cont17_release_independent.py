"""Independent release ownership/cleanup checks; lifecycle subprocesses are doubles."""
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from cont55_retained_temp import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

VALIDATOR = Path(__file__).resolve().parents[1] / 'scripts/validate-release.py'


class ReleaseOwnershipTests(unittest.TestCase):
    def exercise(self, *, preexisting=False, stale=False, browser_failure=False):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            runtime, evidence = base / 'runtime', base / 'evidence'
            if preexisting:
                runtime.mkdir()
                (runtime / 'processes.json').write_text('{"existing_user_service":true}')
            calls = []
            secret = 'independent-test-owner-token'

            def dispatch(command, **kwargs):
                calls.append(command)
                if 'scripts/manage.py' not in command:
                    return subprocess.CompletedProcess(command, 7 if browser_failure else 0, '', '')
                action = command[-1]
                if action == 'start':
                    if (runtime / 'processes.json').exists():
                        return subprocess.CompletedProcess(command, 1, '', 'already exists')
                    runtime.mkdir(exist_ok=True)
                    (runtime / 'processes.json').write_text('{}')
                    return subprocess.CompletedProcess(command, 0, '登录令牌：' + secret, '')
                if action == 'stop':
                    if not stale:
                        (runtime / 'processes.json').unlink(missing_ok=True)
                    return subprocess.CompletedProcess(command, 0, '', '')
                after_stop = any(c[-1] == 'stop' for c in calls)
                return subprocess.CompletedProcess(command, 1 if after_stop else 0, '', '')

            environment = {'ASHARE_RELEASE_VAR': str(runtime), 'ASHARE_EVIDENCE_DIR': str(evidence)}
            capture = io.StringIO()
            socket_double = MagicMock()
            socket_double.__enter__.return_value.getsockname.return_value = ('127.0.0.1', 54321)
            socket_double.__enter__.return_value.connect_ex.return_value = 111
            with patch.dict(os.environ, environment), patch('socket.socket', return_value=socket_double), \
                    patch('subprocess.run', side_effect=dispatch), \
                    patch('subprocess.call', side_effect=lambda cmd, **kw: dispatch(cmd, **kw).returncode), \
                    contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
                try:
                    runpy.run_path(str(VALIDATOR), run_name='__main__')
                    exit_code = 0
                except SystemExit as exc:
                    exit_code = exc.code
            return {
                'exit': exit_code,
                'actions': [c[-1] for c in calls if 'scripts/manage.py' in c],
                'browser_calls': [c for c in calls if 'scripts/manage.py' not in c],
                'record': (runtime / 'processes.json').read_text() if (runtime / 'processes.json').exists() else None,
                'evidence': '\n'.join(p.read_text() for p in evidence.glob('*.json')),
                'stdout': capture.getvalue(), 'secret': secret,
            }

    def test_existing_user_runtime_is_never_started_or_stopped(self):
        result = self.exercise(preexisting=True)
        self.assertNotEqual(result['exit'], 0)
        self.assertEqual(result['actions'], [], 'validator must reject user runtime before lifecycle commands')
        self.assertEqual(json.loads(result['record']), {'existing_user_service': True})

    def test_stale_process_record_fails_release_even_with_closed_port(self):
        result = self.exercise(stale=True)
        self.assertNotEqual(result['exit'], 0, 'closed port does not prove recorded worker cleanup')
        self.assertIsNotNone(result['record'])

    def test_success_checks_all_browser_scripts_and_redacts_token(self):
        result = self.exercise()
        self.assertEqual(result['exit'], 0)
        self.assertEqual(result['browser_calls'], [
            ['node', 'scripts/' + name] for name in (
                'browser-test.cjs',
                'browser-reference-test.cjs',
                'browser-raw-test.cjs',
                'browser-evidence-test.cjs',
                'browser-errors-test.cjs',
                'browser-versions-test.cjs',
                'browser-config-test.cjs',
                'browser-model-config-test.cjs',
                'browser-prediction-lineage-test.cjs',
                'browser-quarantine-test.cjs',
                'browser-portfolio-test.cjs',
                'browser-actions-test.cjs',
                'browser-adjustments-test.cjs',
                'browser-comparison-test.cjs',
                'browser-walkforward-test.cjs',
                'browser-walkforward-portfolio-test.cjs',
                'browser-cont42-research-reports.cjs',
                'browser-cont43-report-lifecycle.cjs',
                'browser-metrics-test.cjs',
                'browser-stress-test.cjs',
                'browser-research-gate-test.cjs',
                'browser-shadow-daily-test.cjs',
                'browser-shadow-continuity-test.cjs',
                'browser-library-governance.cjs',
                'browser-library-acquisition.cjs', 'browser-cont24-research-journey.cjs',
                'browser-cont25-translation-lineage.cjs',
                'browser-cont26-identity.cjs',
                'browser-cont27-operational-metrics.cjs',
                'browser-cont29-minute-research.cjs',
                'browser-cont32-document-checkpoints.cjs',
                'browser-cont35-failure-review.cjs',
                'browser-cont36-failure-revisions.cjs',
                'browser-cont38-experiment-comparison.cjs',
                'browser-cont39-library-comparability.cjs',
                'browser-cont34-library-index.cjs',
                'browser-cont37-job-details.cjs',
                'browser-cont44-first-trial.cjs',
                'cont45-browser.mjs',
                'cont46-browser.mjs',
                'cont47-browser.mjs',
                'cont48-browser.cjs',
                'cont49-browser.cjs',
                'cont50-browser.mjs',
                'browser-cont51-protocol.cjs',
                'browser-cont52-stress.cjs',
                'browser-cont53-feature-set.cjs',
                'browser-cont54-change-control.cjs',
                'browser-cont33-queue-clock.cjs',
                'browser-cont55-retention.cjs',
            )
        ]+[[sys.executable,'scripts/browser-cont37-storage-diagnostics.py']])
        self.assertEqual(result['actions'], ['start', 'diagnose', 'stop', 'diagnose'])
        self.assertIsNone(result['record'])
        self.assertNotIn(result['secret'], result['stdout'] + result['evidence'])

    def test_browser_failure_still_cleans_owned_runtime(self):
        result = self.exercise(browser_failure=True)
        self.assertNotEqual(result['exit'], 0)
        self.assertEqual(len(result['browser_calls']), 1)
        self.assertEqual(result['actions'][-2:], ['stop', 'diagnose'])
        self.assertIsNone(result['record'])


if __name__ == '__main__':
    unittest.main()
