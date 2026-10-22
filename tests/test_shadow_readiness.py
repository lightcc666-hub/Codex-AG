"""Synthetic contract fixtures only; no genuine market or license claims."""
import copy
import importlib.util
from pathlib import Path
import unittest

PATH = Path(__file__).resolve().parents[1] / 'apps/api/shadow_readiness.py'
spec = importlib.util.spec_from_file_location('readiness_under_test', PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
NOW = '2026-10-22T16:05:00+08:00'
H = 'a' * 64


def fixture():
    return {
        'schema_version': 'shadow-readiness-v1',
        'source': {'id': 'fixture', 'version': '1', 'provider': 'SYNTHETIC TEST ONLY',
            'synthetic': True, 'state': 'ACTIVE', 'event_id': 'event1',
            'license_evidence_sha256': H, 'review_evidence_sha256': H,
            'reviewed_at': '2026-10-20T12:00:00+08:00',
            'valid_from': '2026-10-01T00:00:00+08:00',
            'expires_at': '2026-11-01T00:00:00+08:00',
            'scopes': sorted(module.SCOPES), 'retention': 'RETAIN_AUDIT'},
        'protocol': {'id': 'fixture-protocol', 'frozen_at': '2026-10-21T16:00:00+08:00',
            'start_date': '2026-10-22', 'versions': dict.fromkeys(module.VERSIONS, H),
            'source_id': 'fixture', 'source_version': '1', 'source_event_id': 'event1',
            'symbols': ['SH600000'], 'max_age_seconds': 7200,
            'missing_policy': 'STOP_NO_FILL_NO_COUNT', 'execution_scope': 'ISOLATED_PAPER_ONLY',
            'recovery_evidence_sha256': H, 'reconciliation_evidence_sha256': H},
        'calendar': {'version_sha256': H, 'evidence_sha256': H, 'synthetic': True,
            'sessions': [{'exchange': 'SH', 'date': '2026-10-22', 'is_open': True,
                'available_at': '2026-10-01T00:00:00+08:00'}]},
        'observation': {'business_date': '2026-10-22', 'decision_at': '2026-10-22T16:00:00+08:00',
            'received_at': '2026-10-22T15:45:00+08:00', 'mode': 'FORWARD_CANDIDATE',
            'synthetic': True, 'source_event_id': 'event1', 'missing_symbols': [],
            'rows': [{'symbol': 'SH600000', 'event_time': '2026-10-22T15:00:00+08:00',
                'available_at': '2026-10-22T15:15:00+08:00', 'ingested_at': '2026-10-22T15:30:00+08:00',
                'availability_evidence_sha256': H, 'raw_sha256': H, 'quality': 'PASS'}]},
    }


class ReadinessTests(unittest.TestCase):
    def assess(self, b):
        return module.assess_readiness(b, checked_at=NOW)

    def test_consistent_fixture_never_authorizes(self):
        b = fixture(); before = copy.deepcopy(b)
        r = self.assess(b)
        self.assertTrue(r['contract_checks_passed'], r)
        self.assertEqual(b, before)
        self.assertEqual(r['real_shadow_start'], 'BLOCKED')
        self.assertEqual(r['effective_day_increment'], 0)
        self.assertFalse(r['live_permission'])
        self.assertEqual(r, self.assess(b))

    def test_real_labels_are_not_authorization(self):
        b = fixture()
        for key in ('source', 'calendar', 'observation'):
            b[key]['synthetic'] = False
        r = self.assess(b)
        self.assertTrue(r['contract_checks_passed'])
        self.assertEqual(r['real_data_authorization'], 'UNVERIFIED_DECLARATION')
        self.assertEqual(r['effective_day_increment'], 0)

    def test_source_gates(self):
        cases = [('state', 'REVOKED', 'SOURCE_REVOKED_OR_UNKNOWN'),
            ('scopes', ['LOCAL_CACHE'], 'LICENSE_SCOPE_MISSING'),
            ('expires_at', NOW, 'LICENSE_TIME_INVALID'),
            ('reviewed_at', '2026-10-23T00:00:00+08:00', 'LICENSE_TIME_INVALID'),
            ('review_evidence_sha256', '', 'LICENSE_EVIDENCE_MISSING'),
            ('event_id', 'restored-event2', 'SOURCE_EVENT_CHANGED'),
            ('synthetic', 'false', 'SOURCE_SYNTHETIC_TYPE')]
        for field, value, error in cases:
            with self.subTest(field=field):
                b = fixture(); b['source'][field] = value
                self.assertIn(error, self.assess(b)['contract_errors'])

    def test_temporal_and_quality_gates(self):
        cases = [('available_at', '2026-10-22T16:01:00+08:00', 'ROW_PIT_VIOLATION'),
            ('ingested_at', '2026-10-22T16:01:00+08:00', 'ROW_PIT_VIOLATION'),
            ('event_time', '2026-10-21T15:00:00+08:00', 'ROW_PIT_VIOLATION'),
            ('available_at', '2026-10-22T15:00:00', 'MALFORMED_CONTRACT'),
            ('quality', 'UNKNOWN', 'DATA_QUALITY_STOP'),
            ('availability_evidence_sha256', '', 'AVAILABLE_AT_EVIDENCE_MISSING')]
        for field, value, error in cases:
            with self.subTest(field=field):
                b = fixture(); b['observation']['rows'][0][field] = value
                self.assertIn(error, self.assess(b)['contract_errors'])

    def test_missing_duplicates_and_calendar(self):
        b = fixture(); b['observation']['rows'] = []
        self.assertIn('ROW_COVERAGE_MISSING', self.assess(b)['contract_errors'])
        b = fixture(); b['observation']['rows'] *= 2
        self.assertIn('ROW_DUPLICATE_OR_UNEXPECTED', self.assess(b)['contract_errors'])
        b = fixture(); b['calendar']['sessions'][0]['is_open'] = False
        self.assertIn('SESSION_CLOSED_OR_MISSING', self.assess(b)['contract_errors'])
        b = fixture(); b['calendar']['sessions'] = []
        self.assertIn('CALENDAR_COVERAGE_MISSING', self.assess(b)['contract_errors'])
        b = fixture(); b['observation']['missing_symbols'] = ['SH600000']
        self.assertIn('MISSING_DATA_STOP', self.assess(b)['contract_errors'])

    def test_protocol_isolation_and_history(self):
        for field, value, error in [('execution_scope', 'LIVE', 'EXECUTION_NOT_ISOLATED'),
            ('missing_policy', 'FILL_ZERO', 'MISSING_POLICY_UNSAFE'),
            ('frozen_at', '2026-10-22T14:00:00+08:00', 'PROTOCOL_NOT_PREREGISTERED'),
            ('max_age_seconds', 60, 'DATA_STALE')]:
            with self.subTest(field=field):
                b = fixture(); b['protocol'][field] = value
                self.assertIn(error, self.assess(b)['contract_errors'])
        b = fixture(); b['observation']['mode'] = 'BACKFILL'
        self.assertIn('BACKFILL_NOT_FORWARD', self.assess(b)['contract_errors'])

    def test_malformed_and_unknown_fields_fail_closed(self):
        for b in ({}, None, [], {'schema_version': 'wrong'}):
            self.assertFalse(self.assess(b)['contract_checks_passed'])
        b = fixture(); b['authorize_live'] = True
        self.assertIn('CONTRACT_FIELDS', self.assess(b)['contract_errors'])

    def test_utc_equivalent_clock(self):
        r = module.assess_readiness(fixture(), checked_at='2026-10-22T08:05:00+00:00')
        self.assertEqual(r, self.assess(fixture()))

    def test_existing_execution_guards_preserved(self):
        root = PATH.parent
        runtime = (root / 'shadow_runtime.py').read_text()
        engine = (root / 'shadow_engine.py').read_text()
        self.assertIn("mode:Literal['SYNTHETIC_SHADOW','BACKFILL']", runtime)
        self.assertIn("fail('SHADOW_SYNTHETIC_ONLY'", runtime)
        self.assertIn("fail('SHADOW_INPUT_SCOPE'", runtime)
        self.assertIn("fail('SHADOW_SYNTHETIC_PUBLISHED_RIDGE_REQUIRED')", engine)
        self.assertNotIn('shadow_readiness', runtime + engine)


if __name__ == '__main__':
    unittest.main()
