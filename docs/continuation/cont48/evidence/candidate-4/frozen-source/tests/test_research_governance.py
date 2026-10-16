"""Research family retention and finite budget; no strategy significance claims."""
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from apps.api.core import database
from apps.api.research_governance import (GovernanceSpec, init_db, register_protocol,
                                         record_attempt, record_report_scope, summarize)

SPEC = {'candidate_ids': ['alpha:0', 'alpha:1'], 'primary_metric': 'after_cost_excess_return',
        'search_budget': 4, 'prior_screening_attempts': 1,
        'correction_method': 'NO_SIGNIFICANCE_CLAIM', 'rationale': 'Descriptive pilot only'}


@pytest.fixture
def ledger(tmp_path):
    init_db(tmp_path)
    register_protocol(tmp_path, 'plan', SPEC)
    return tmp_path


def add(var, attempt='a', candidate='alpha:0', status='REGISTERED', key=None, details=None):
    return record_attempt(var, 'plan', attempt, candidate, 'DEVELOPMENT', status,
                          details or {}, key or f'{attempt}:{status}')


def test_failed_screened_abandoned_retained_and_prior_counts_consume_budget(ledger):
    for aid, status in [('a', 'FAILED'), ('b', 'SCREENED_OUT'), ('c', 'ABANDONED')]:
        add(ledger, aid)
        add(ledger, aid, status=status, details={'reason': 'negative result'})
    state = summarize(ledger, 'plan')
    assert state['total_trial_count'] == 4
    assert state['budget_remaining'] == 0
    assert {a['status'] for a in state['attempts']} == {'FAILED', 'SCREENED_OUT', 'ABANDONED'}
    assert len(state['events']) == 6
    with pytest.raises(HTTPException, match='GOVERNANCE_BUDGET_EXHAUSTED'):
        add(ledger, 'd')
    assert state['decision'] == 'INCONCLUSIVE'
    assert 'PRIOR_SCREENING_COUNT_DECLARED_WITHOUT_ITEMIZED_EVIDENCE' in state['reason_codes']


def test_same_key_same_request_replay_and_conflict(ledger):
    original = add(ledger)
    assert add(ledger) == original
    with pytest.raises(HTTPException, match='GOVERNANCE_IDEMPOTENCY_CONFLICT'):
        add(ledger, details={'changed': True})
    assert len(summarize(ledger, 'plan')['events']) == 1


def test_frozen_protocol_survives_restart_and_cannot_shrink_family(ledger):
    initial = register_protocol(ledger, 'plan', SPEC)
    init_db(ledger)
    assert register_protocol(ledger, 'plan', SPEC) == initial
    with pytest.raises(HTTPException, match='GOVERNANCE_PROTOCOL_FROZEN'):
        register_protocol(ledger, 'plan', {**SPEC, 'candidate_ids': ['alpha:0']})


@pytest.mark.parametrize('table', ['research_governance_protocols', 'research_governance_events'])
@pytest.mark.parametrize('verb', ['UPDATE', 'DELETE'])
def test_direct_sql_mutation_blocked(ledger, table, verb):
    add(ledger)
    query = f'DELETE FROM {table}' if verb == 'DELETE' else f"UPDATE {table} SET payload='{{}}'"
    with pytest.raises(sqlite3.IntegrityError):
        with database(ledger) as c:
            c.execute(query)
    assert summarize(ledger, 'plan')['registered_attempt_count'] == 1


def test_middle_event_deletion_detected_even_if_trigger_bypassed(ledger):
    add(ledger)
    add(ledger, status='RUNNING')
    add(ledger, status='FAILED')
    with database(ledger) as c:
        c.execute('DROP TRIGGER governance_event_delete')
        c.execute('DELETE FROM research_governance_events WHERE sequence=2')
    with pytest.raises(HTTPException, match='GOVERNANCE_INTEGRITY'):
        summarize(ledger, 'plan')


def test_corrupt_event_detected(ledger):
    add(ledger)
    with database(ledger) as c:
        row = c.execute('SELECT payload FROM research_governance_events').fetchone()
        payload = json.loads(row[0])
        payload['request']['status'] = 'SUCCEEDED'
        c.execute('DROP TRIGGER governance_event_update')
        c.execute('UPDATE research_governance_events SET payload=?', (json.dumps(payload),))
    with pytest.raises(HTTPException, match='GOVERNANCE_INTEGRITY'):
        summarize(ledger, 'plan')


def test_report_shrinkage_persisted_even_after_full_report_restored(ledger):
    record_report_scope(ledger, 'plan', ['alpha:0'], 'small')
    record_report_scope(ledger, 'plan', ['alpha:0', 'alpha:1'], 'full')
    state = summarize(ledger, 'plan')
    assert len(state['historical_scope_changes']) == 1
    assert state['historical_scope_changes'][0]['request']['reported_candidate_ids'] == ['alpha:0']
    smaller = summarize(ledger, 'plan', ['alpha:0', 'unknown'])
    assert smaller['missing_report_candidates'] == ['alpha:1']
    assert smaller['unknown_report_candidates'] == ['unknown']
    assert 'COMPARISON_FAMILY_CHANGED' in smaller['reason_codes']


def test_terminal_and_identity_cannot_be_rewritten(ledger):
    add(ledger)
    add(ledger, status='FAILED')
    with pytest.raises(HTTPException, match='GOVERNANCE_TRANSITION'):
        add(ledger, status='SUCCEEDED')
    with pytest.raises(HTTPException, match='GOVERNANCE_ATTEMPT_IDENTITY'):
        add(ledger, candidate='alpha:1', status='RUNNING')
    add(ledger, status='FAILED', key='transport-retry')
    assert summarize(ledger, 'plan')['registered_attempt_count'] == 1


def test_unknown_candidate_and_unregistered_execution_rejected(ledger):
    with pytest.raises(HTTPException, match='GOVERNANCE_CANDIDATE_UNKNOWN'):
        add(ledger, candidate='unknown')
    with pytest.raises(HTTPException, match='GOVERNANCE_REGISTRATION_REQUIRED'):
        add(ledger, status='SUCCEEDED')


def test_complete_success_family_still_not_significance_or_live_permission(ledger):
    for aid, candidate in [('a', 'alpha:0'), ('b', 'alpha:1')]:
        add(ledger, aid, candidate)
        add(ledger, aid, candidate, 'SUCCEEDED')
    state = summarize(ledger, 'plan')
    assert state['candidates_without_attempts'] == []
    assert state['decision'] == 'INCONCLUSIVE'
    assert state['live_authorized'] is False
    assert 'NO_VALIDATED_FAMILYWISE_SIGNIFICANCE_TEST' in state['reason_codes']


def test_concurrent_reservations_do_not_overspend(ledger):
    def reserve(n):
        try:
            add(ledger, str(n))
            return True
        except HTTPException as error:
            assert error.detail['code'] == 'GOVERNANCE_BUDGET_EXHAUSTED'
            return False
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(reserve, range(5)))
    assert sum(results) == 3
    assert summarize(ledger, 'plan')['total_trial_count'] == 4


@pytest.mark.parametrize('change', [
    {'candidate_ids': ['a', 'a']}, {'candidate_ids': [' ']}, {'search_budget': True},
    {'prior_screening_attempts': -1}, {'prior_screening_attempts': 4},
    {'correction_method': 'BONFERRONI'}, {'primary_metric': ''}, {'extra': 1},
])
def test_protocol_strict_and_no_unsupported_significance_method(change):
    with pytest.raises(ValidationError):
        GovernanceSpec.model_validate({**SPEC, **change})
