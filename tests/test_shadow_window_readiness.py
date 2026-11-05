"""Explicit fictional session calendars and receipts: zero real observation days."""
import copy
import importlib.util
from datetime import date, timedelta
from pathlib import Path
import unittest

PATH = Path(__file__).resolve().parents[1] / 'apps/api/shadow_window_readiness.py'
SPEC = importlib.util.spec_from_file_location('window_under_test', PATH)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)
START = date(2026, 1, 1)
FROZEN = '2025-12-31T16:00:00+08:00'


def fixture(n=65):
    p = {'id': 'synthetic-protocol', 'strategy_version': 'a'*64, 'frozen_at': FROZEN,
         'start_date': str(START), 'target_valid_days': 60, 'exchanges': ['SH', 'SZ'],
         'initial_state_sha256': '0'*64}
    sessions, records = [], []
    for i in range(n):
        day = str(START+timedelta(days=i))
        for ex in p['exchanges']:
            sessions.append({'exchange': ex, 'date': day, 'is_open': True, 'available_at': FROZEN})
        records.append({'record_id': f'fixture-{i}', 'protocol_id': p['id'],
            'strategy_version': p['strategy_version'], 'business_date': day,
            'mode': 'FORWARD_CANDIDATE', 'synthetic': True, 'status': 'FINALIZED',
            'data_status': 'PASS', 'reconciliation': 'PASS',
            'received_at': day+'T15:00:00+08:00', 'recorded_at': day+'T15:01:00+08:00',
            'decision_at': day+'T16:00:00+08:00', 'finalized_at': day+'T16:01:00+08:00',
            'receipt_sha256': 'b'*64, 'opening_state_sha256': f'{i:064x}',
            'closing_state_sha256': f'{i+1:064x}', 'recovery_evidence_sha256': None})
    return {'schema_version': 'shadow-window-declarations-v1', 'protocol': p,
        'calendar': {'version_sha256': 'c'*64, 'coverage_start': str(START),
                     'coverage_end': str(START+timedelta(days=n-1)), 'sessions': sessions},
        'records': records}


def recover_after(b, invalid_index):
    b['records'][invalid_index+1]['opening_state_sha256'] = b['records'][invalid_index]['opening_state_sha256']
    b['records'][invalid_index+1]['recovery_evidence_sha256'] = 'd'*64


class WindowTests(unittest.TestCase):
    def assess(self, b, cutoff=None):
        r = module.assess_observation_window(b, as_of=cutoff or b['calendar']['coverage_end']+'T17:00:00+08:00')
        self.assertEqual(r['effective_real_observation_days'], 0)
        self.assertEqual(r['effective_day_increment'], 0)
        self.assertEqual(r['real_shadow_start'], 'BLOCKED')
        self.assertFalse(r['live_permission'])
        self.assertFalse(r['promotion_authorized'])
        return r

    def test_more_than_sixty_sessions_not_truncated(self):
        b = fixture(70); before = copy.deepcopy(b); r = self.assess(b)
        self.assertTrue(r['contract_checks_passed'], r)
        self.assertEqual(r['hypothetical_qualifying_days'], 70)
        self.assertEqual(r['hypothetical_target_reached_on'], str(START+timedelta(days=59)))
        self.assertEqual(r['remaining_hypothetical_days'], 0)
        self.assertEqual(b, before)

    def test_invalid_day_delays_target_without_resetting_prior_count(self):
        b = fixture(61); b['records'][10]['data_status'] = 'MISSING'; recover_after(b, 10)
        r = self.assess(b)
        self.assertEqual(r['hypothetical_qualifying_days'], 60)
        self.assertEqual(r['hypothetical_target_reached_on'], str(START+timedelta(days=60)))
        self.assertEqual(r['daily_assessments'][10]['reasons'], ['DATA_MISSING_OR_INVALID'])

    def test_sixty_attempts_with_invalid_day_requires_extension(self):
        b = fixture(60); b['records'][10]['status'] = 'INVALID'; recover_after(b, 10)
        r = self.assess(b)
        self.assertEqual(r['hypothetical_qualifying_days'], 59)
        self.assertFalse(r['hypothetical_target_reached'])
        self.assertTrue(r['calendar_extension_required'])
        self.assertEqual(r['remaining_hypothetical_days'], 1)

    def test_missing_day_and_recovery_from_last_accepted_state(self):
        b = fixture(61); recover_after(b, 10); b['records'].pop(10)
        r = self.assess(b)
        self.assertEqual(r['hypothetical_qualifying_days'], 60)
        self.assertEqual(r['daily_assessments'][10]['reasons'], ['MISSING_RECORD'])

    def test_gap_needs_recovery_evidence_and_matching_anchor(self):
        for field in ('recovery_evidence_sha256', 'opening_state_sha256'):
            b = fixture(15); recover_after(b, 10); b['records'][10]['data_status'] = 'MISSING'
            b['records'][11][field] = None
            r = self.assess(b)
            self.assertEqual(r['hypothetical_qualifying_days'], 10)
            self.assertIn('RECOVERY_EVIDENCE_MISSING' if field.startswith('recovery') else 'STATE_CHAIN_BREAK',
                          r['daily_assessments'][11]['reasons'])

    def test_identical_replay_deduplicates_but_conflict_invalidates_day(self):
        b = fixture(); b['records'].append(copy.deepcopy(b['records'][0]))
        self.assertEqual(self.assess(b)['hypothetical_qualifying_days'], 65)
        b['records'][-1]['record_id'] = 'conflict'
        r = self.assess(b)
        self.assertIn('CONFLICTING_DAY_RECORDS', r['daily_assessments'][0]['reasons'])
        self.assertEqual(r['hypothetical_qualifying_days'], 0)

    def test_same_record_id_with_different_content_rejected(self):
        b = fixture(); b['records'][1]['record_id'] = b['records'][0]['record_id']
        r = self.assess(b)
        self.assertIn('RECORD_ID_CONFLICT', r['contract_errors'])
        self.assertEqual(r['hypothetical_qualifying_days'], 0)

    def test_calendar_dates_explicit_not_weekday_inference(self):
        b = fixture(3)
        for s in b['calendar']['sessions']:
            if s['date'] == b['records'][1]['business_date']: s['is_open'] = False
        b['records'][2]['opening_state_sha256'] = b['records'][0]['closing_state_sha256']
        r = self.assess(b)
        self.assertEqual(r['hypothetical_qualifying_days'], 2)
        self.assertEqual(r['excluded_records'][0]['reason'], 'CLOSED_CALENDAR_DAY')
        self.assertEqual(len(r['daily_assessments']), 2)

    def test_missing_exchange_or_date_and_duplicate_calendar_fail_closed(self):
        for operation in ('missing', 'duplicate', 'bool'):
            b = fixture()
            if operation == 'missing': b['calendar']['sessions'].pop()
            elif operation == 'duplicate': b['calendar']['sessions'].append(copy.deepcopy(b['calendar']['sessions'][0]))
            else: b['calendar']['sessions'][0]['is_open'] = 1
            r = self.assess(b)
            self.assertFalse(r['contract_checks_passed'])
            self.assertEqual(r['hypothetical_qualifying_days'], 0)

    def test_calendar_cutoff_never_counts_uncovered_or_future_dates(self):
        b = fixture(65)
        r = self.assess(b, b['records'][58]['business_date']+'T17:00:00+08:00')
        self.assertEqual(r['hypothetical_qualifying_days'], 59)
        self.assertFalse(r['hypothetical_target_reached'])
        self.assertFalse(r['calendar_extension_required'])
        b['calendar']['coverage_end'] = b['records'][59]['business_date']
        b['calendar']['sessions'] = b['calendar']['sessions'][:120]
        r = self.assess(b, b['records'][-1]['business_date']+'T17:00:00+08:00')
        self.assertEqual(r['hypothetical_qualifying_days'], 60)
        self.assertTrue(r['calendar_extension_required'])
        self.assertEqual(len(r['excluded_records']), 5)

    def test_backfill_or_next_day_receipt_does_not_become_forward(self):
        for kind in ('BACKFILL', 'recorded_at', 'decision_at', 'received_at', 'receipt_sha256'):
            b = fixture(2)
            if kind == 'BACKFILL': b['records'][0]['mode'] = kind
            elif kind == 'receipt_sha256': b['records'][0][kind] = None
            else: b['records'][0][kind] = '2026-01-02T16:00:00+08:00'
            r = self.assess(b)
            self.assertFalse(r['daily_assessments'][0]['hypothetical_qualifying_day'])
            self.assertEqual(r['hypothetical_qualifying_days'], 0)

    def test_finalization_after_cutoff_is_not_counted_yet(self):
        b = fixture(1)
        r = self.assess(b, '2026-01-01T16:00:30+08:00')
        self.assertEqual(r['hypothetical_qualifying_days'], 0)
        self.assertEqual(self.assess(b)['hypothetical_qualifying_days'], 1)

    def test_future_duplicate_or_identity_conflict_cannot_rewrite_past_count(self):
        for same_id in (True, False):
            b = fixture(2); original = self.assess(b, '2026-01-01T18:00:00+08:00')
            future = copy.deepcopy(b['records'][0])
            if not same_id: future['record_id'] = 'future-conflict'
            future['received_at'] = future['recorded_at'] = '2026-01-02T12:00:00+08:00'
            b['records'].append(future)
            past = self.assess(b, '2026-01-01T18:00:00+08:00')
            self.assertTrue(past['contract_checks_passed'])
            self.assertEqual(past['daily_assessments'], original['daily_assessments'])
            self.assertEqual(past['hypothetical_qualifying_days'], 1)

    def test_future_closed_calendar_cannot_hide_gap_or_authorize_resumption(self):
        b = fixture(3)
        for s in b['calendar']['sessions']:
            if s['date'] == '2026-01-02':
                s['is_open'] = False
                s['available_at'] = '2026-01-04T12:00:00+08:00'
        b['records'].pop(1)
        b['records'][1]['opening_state_sha256'] = b['records'][0]['closing_state_sha256']
        r = self.assess(b)
        self.assertEqual(r['hypothetical_qualifying_days'], 1)
        self.assertEqual(r['daily_assessments'][1]['reasons'], ['CALENDAR_NOT_KNOWN_FOR_BUSINESS_DAY'])
        self.assertIn('RECOVERY_EVIDENCE_MISSING', r['daily_assessments'][2]['reasons'])
        # Even a later review does not pretend the closed-day status was known then.
        late = self.assess(b, '2026-01-05T17:00:00+08:00')
        self.assertEqual(late['hypothetical_qualifying_days'], 1)

    def test_replay_and_order_preserve_resume_anchor_and_results(self):
        b = fixture(); b['records'][10]['status'] = 'INVALID'; recover_after(b, 10)
        r = self.assess(b)
        b['records'].reverse(); b['calendar']['sessions'].reverse()
        again = self.assess(b)
        for key in ('daily_assessments', 'hypothetical_qualifying_days', 'last_hypothetical_state_sha256',
                    'last_hypothetical_valid_day', 'hypothetical_target_reached_on'):
            self.assertEqual(r[key], again[key])

    def test_other_strategy_does_not_fill_gap(self):
        b = fixture(2); b['records'][0]['strategy_version'] = 'e'*64
        r = self.assess(b)
        self.assertEqual(r['hypothetical_qualifying_days'], 0)
        self.assertEqual(r['excluded_records'][0]['reason'], 'OTHER_PROTOCOL_OR_STRATEGY')

    def test_calendar_knowledge_and_protocol_freeze_boundaries(self):
        b = fixture(1); b['calendar']['sessions'][0]['available_at'] = '2026-01-01T16:00:01+08:00'
        self.assertIn('CALENDAR_NOT_AVAILABLE_AT_DECISION', self.assess(b)['daily_assessments'][0]['reasons'])
        b = fixture(); b['protocol']['frozen_at'] = '2026-01-01T00:00:00+08:00'
        self.assertFalse(self.assess(b)['contract_checks_passed'])

    def test_malformed_inputs_and_targets_never_grant_credit(self):
        for value in (None, [], {}, object()):
            r = module.assess_observation_window(value, as_of='2026-01-01T17:00:00+08:00')
            self.assertFalse(r['contract_checks_passed'])
            self.assertEqual(r['effective_day_increment'], 0)
        for value in (True, 59, '60', None, float('nan')):
            b = fixture(); b['protocol']['target_valid_days'] = value
            self.assertFalse(self.assess(b)['contract_checks_passed'])
        b = fixture(); b['records'][0]['record_id'] = []
        self.assertFalse(self.assess(b)['contract_checks_passed'])

    def test_higher_target_and_real_labels_remain_hypothetical(self):
        b = fixture(); b['protocol']['target_valid_days'] = 70
        for record in b['records']: record['synthetic'] = False
        r = self.assess(b)
        self.assertEqual(r['hypothetical_qualifying_days'], 65)
        self.assertEqual(r['remaining_hypothetical_days'], 5)
        self.assertEqual(r['declaration_authority'], 'UNVERIFIED')


if __name__ == '__main__':
    unittest.main()
