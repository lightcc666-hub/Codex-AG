"""Synthetic offline timeline examples; never a real observation or receipt."""
import copy
import importlib.util
from pathlib import Path
import unittest

PATH = Path(__file__).resolve().parents[1] / 'apps/api/shadow_action_readiness.py'
SPEC = importlib.util.spec_from_file_location('action_selection', PATH)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def fixture():
    return {'schema_version': 'shadow-action-declarations-v1', 'source_id': 'fixture',
        'source_event_id': 'governance-1', 'symbols': ['SH600000'], 'versions': [{
            'action_id': 'dividend-1', 'revision': 1, 'previous_sha256': None,
            'symbol': 'SH600000', 'source_id': 'fixture', 'source_event_id': 'governance-1',
            'effective_date': '2026-11-10', 'available_at': '2026-11-05T14:00:00+08:00',
            'received_at': '2026-11-05T15:00:00+08:00', 'status': 'ANNOUNCED',
            'terms_sha256': 'a'*64, 'raw_sha256': 'b'*64,
            'availability_evidence_sha256': 'c'*64, 'receipt_sha256': 'd'*64}]}


def append_revision(bundle, *, status='ANNOUNCED'):
    previous = bundle['versions'][-1]
    row = {**previous, 'revision': previous['revision'] + 1,
        'previous_sha256': module.version_sha256(previous),
        'available_at': '2026-11-06T13:00:00+08:00',
        'received_at': '2026-11-06T15:00:00+08:00',
        'terms_sha256': 'e'*64, 'raw_sha256': 'f'*64, 'receipt_sha256': '1'*64,
        'status': status}
    bundle['versions'].append(row)
    return row


class ActionTimelineTests(unittest.TestCase):
    def assess(self, bundle, clock='2026-11-05T16:00:00+08:00'):
        result = module.select_action_versions(bundle, decision_at=clock)
        self.assertEqual(result['real_shadow_start'], 'BLOCKED')
        self.assertFalse(result['live_permission'])
        self.assertEqual(result['effective_day_increment'], 0)
        self.assertEqual(result['action_coverage'], 'UNVERIFIED')
        return result

    def test_future_effective_action_can_be_known_after_protocol_freeze(self):
        b = fixture(); before = copy.deepcopy(b)
        result = self.assess(b)
        self.assertTrue(result['contract_checks_passed'])
        self.assertEqual(result['selected_versions'][0]['effective_date'], '2026-11-10')
        self.assertEqual(b, before)

    def test_publication_does_not_replace_actual_receipt(self):
        b = fixture()
        self.assertEqual(self.assess(b, '2026-11-05T14:59:59+08:00')['selected_versions'], [])
        self.assertEqual(len(self.assess(b, '2026-11-05T15:00:00+08:00')['selected_versions']), 1)

    def test_late_arrival_never_backfills_ex_date(self):
        b = fixture(); b['versions'][0]['effective_date'] = '2026-11-04'
        self.assertEqual(self.assess(b, '2026-11-04T16:00:00+08:00')['selected_versions'], [])
        self.assertEqual(len(self.assess(b)['selected_versions']), 1)

    def test_correction_preserves_old_decision_and_changes_new_decision(self):
        b = fixture(); old = self.assess(b)
        row = append_revision(b)
        past = self.assess(b)
        self.assertNotEqual(old['input_sha256'], past['input_sha256'])
        self.assertEqual(old['selection_sha256'], past['selection_sha256'])
        self.assertEqual(old['selected_versions'], past['selected_versions'])
        new = self.assess(b, '2026-11-06T15:00:00+08:00')
        self.assertEqual(new['selected_versions'][0]['version_sha256'], module.version_sha256(row))

    def test_cancellation_is_visible_tombstone_and_not_historical_deletion(self):
        b = fixture(); append_revision(b, status='CANCELLED')
        self.assertEqual(self.assess(b)['selected_versions'][0]['status'], 'ANNOUNCED')
        self.assertEqual(self.assess(b, '2026-11-06T16:00:00+08:00')['selected_versions'][0]['status'], 'CANCELLED')

    def test_reordered_input_and_equivalent_timezone_same_selection(self):
        b = fixture(); append_revision(b)
        expected = self.assess(b, '2026-11-06T16:00:00+08:00')
        b['versions'].reverse()
        actual = self.assess(b, '2026-11-06T08:00:00Z')
        self.assertEqual(expected['selected_versions'], actual['selected_versions'])
        self.assertEqual(expected['selection_sha256'], actual['selection_sha256'])

    def test_duplicate_and_missing_revisions_fail_closed(self):
        for kind in ('duplicate', 'missing', 'tamper', 'identity'):
            b = fixture(); row = append_revision(b)
            if kind == 'duplicate': b['versions'].append(copy.deepcopy(row))
            elif kind == 'missing': b['versions'].pop(0)
            elif kind == 'tamper': b['versions'][0]['terms_sha256'] = '2'*64
            else: row['symbol'] = 'SZ000001'; b['symbols'].append('SZ000001')
            with self.subTest(kind=kind):
                r = self.assess(b)
                self.assertFalse(r['contract_checks_passed'])
                self.assertEqual(r['selected_versions'], [])
                self.assertIsNone(r['selection_sha256'])

    def test_bad_receipt_chronology_and_naive_clocks_fail(self):
        for time in ('2026-11-05T13:00:00+08:00', '2026-11-05T15:00:00'):
            b = fixture(); b['versions'][0]['received_at'] = time
            self.assertFalse(self.assess(b)['contract_checks_passed'])
        b = fixture(); row = append_revision(b)
        row['available_at'] = '2026-11-05T12:00:00+08:00'
        row['received_at'] = b['versions'][0]['received_at']
        self.assertIn('REVISION_RECEIPT_ORDER', self.assess(b)['contract_errors'])
        self.assertFalse(self.assess(fixture(), 'invalid')['contract_checks_passed'])

    def test_foreign_source_and_self_asserted_authority_rejected(self):
        b = fixture(); b['versions'][0]['source_event_id'] = 'restored-event'
        self.assertIn('SOURCE_BINDING_MISMATCH', self.assess(b)['contract_errors'])
        b = fixture(); b['verified'] = True
        self.assertIn('CONTRACT_FIELDS', self.assess(b)['contract_errors'])

    def test_malformed_inputs_fail_closed(self):
        for b in (None, [], {}, object()):
            self.assertFalse(self.assess(b)['contract_checks_passed'])
        for v in (True, '1', 0, float('nan'), float('inf'), None):
            b = fixture(); b['versions'][0]['revision'] = v
            self.assertFalse(self.assess(b)['contract_checks_passed'])

    def test_missing_evidence_and_empty_coverage_never_authorize(self):
        b = fixture(); b['versions'][0]['receipt_sha256'] = ''
        self.assertIn('ACTION_EVIDENCE_MISSING', self.assess(b)['contract_errors'])
        b = fixture(); b['versions'] = []
        r = self.assess(b)
        self.assertTrue(r['contract_checks_passed'])
        self.assertEqual(r['selected_versions'], [])
        self.assertEqual(r['source_authority'], 'UNVERIFIED_DECLARATION')


if __name__ == '__main__':
    unittest.main()
