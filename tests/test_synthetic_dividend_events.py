"""Real synthetic engine reports -> stable candidates; no cash posting."""
import copy
import json
import os
import subprocess
import sys

import pytest

from apps.api.core import digest
from apps.api.synthetic_dividend_events import compile_dividend_events, freeze_event_scope
from tests.test_synthetic_dividend_lots import OPENING, opening_scenario
from tests.test_synthetic_dividend_tax import DECLARATION, scenario

DATES = {'record_date': '2025-01-03', 'ex_date': '2025-01-06', 'pay_date': '2025-01-08'}
DECL = {**OPENING, 'collection_policy': 'EXPLICIT_PARTIAL_COLLECTIONS'}


def freeze(t, r, **kw):
    return freeze_event_scope(t, r, DECL, scenario_id='self-authored-case', dates=kw.get('dates', DATES))


def tax_events(result):
    return [e for e in result['events'] if e['identity']['kind'] == 'TAX_ASSESSED']


def claim(scope, event, *, key='declared-part-1', amount=2000, day='2025-01-09'):
    return {'scope_id': scope['scope_id'], 'tax_event_id': event['event_id'], 'collection_key': key,
            'date': day, 'amount_cents': amount, 'basis': 'USER_ASSUMED_SYNTHETIC_COLLECTION_NOT_BROKER_RECEIPT'}


def test_actual_engine_hand_calculation_batches_dates_and_no_mutation():
    t, r = opening_scenario()
    original = digest([t, r])
    s = freeze(t, r)
    initial = compile_dividend_events(s, t, r)
    taxes = tax_events(initial)
    assert [(e['facts']['quantity'], e['facts']['tax_cents']) for e in taxes] == [
        (300, 6000), (300, 6000), (300, 12000), (100, 4000), (100, 4000)]
    assert taxes[0]['facts']['acquisition_batch']['source_lot_ids'] == ['older']
    bought = next(e for e in taxes if e['facts']['acquired_date'] == '2025-01-03')
    assert bought['facts']['acquisition_batch']['source_event_ids'] == [r['fills'][0]['ledger_event_id']]
    for event in taxes:
        day = event['facts']['transfer_settlement_date']
        expected = sorted(f['ledger_event_id'] for f in r['fills'] if f['date'] == day and f['side'] == 'SELL')
        assert event['facts']['sale_batch']['source_event_ids'] == expected
    c = [claim(s, taxes[0]), claim(s, taxes[0], key='declared-part-2', amount=4000, day='2025-01-10')]
    result = compile_dividend_events(s, t, r, c)
    assert result['audit']['timeline'][-1]['source_cash_cny'] == '13200.00'
    assert result['audit']['timeline'][-1]['cash_after_assumed_collections_cny'] == '13140.00'
    assert result['audit']['timeline'][-1]['uncollected_assessed_tax_cny'] == '260.00'
    assert result == compile_dividend_events(s, t, r, c[::-1])
    assert digest([t, r]) == original
    assert result['posting_authorized'] is False and result['effective_forward_days'] == 0 and result['live_enabled'] is False
    assert result['continuity'] == 'NOT_CHECKED_NO_PRIOR_ARTIFACTS'


def test_report_extension_keeps_business_ids_and_facts_but_changes_audit_ids():
    t, before = opening_scenario(end='2025-01-09')
    later_t, after = opening_scenario(end='2025-01-13')
    assert t == later_t
    s = freeze(t, before)
    first = compile_dividend_events(s, t, before)
    c = [claim(s, tax_events(first)[0])]
    first = compile_dividend_events(s, t, before, c)
    second = compile_dividend_events(s, t, after, c, prior_report=before, prior_collections=c)
    assert s == freeze(t, after)
    assert first['audit']['assessments'][0]['assessment_id'] != second['audit']['assessments'][0]['assessment_id']
    new = {e['event_id']: e for e in second['events']}
    assert all(new[e['event_id']] == e for e in first['events'])
    assert len(tax_events(first)) == 3 and len(tax_events(second)) == 5
    assert second['continuity'] == 'CALLER_PROVIDED_PREFIX_REVALIDATED_NOT_ANTI_ROLLBACK'
    assert compile_dividend_events(s, t, after, c, prior_report=after, prior_collections=c)['events'] == second['events']


@pytest.mark.parametrize('field,day', [('ex_date', '2025-01-07'), ('record_date', '2025-01-02'),
                                     ('pay_date', '2025-01-09'), ('ex_date', None), ('ex_date', '20250106'),
                                     ('ex_date', '2025-01-06T00:00:00'), ('ex_date', '2025-02-30')])
def test_explicit_dates_cannot_be_missing_coerced_or_disagree_with_frozen_action(field, day):
    t, r = opening_scenario()
    with pytest.raises(ValueError):
        freeze(t, r, dates={**DATES, field: day})


def test_no_ex_date_or_pay_stage_is_still_blocked():
    t, r = opening_scenario()
    with pytest.raises(ValueError): freeze(t, r, dates={'record_date': DATES['record_date'], 'pay_date': DATES['pay_date']})
    t, r = opening_scenario(end='2025-01-07')
    with pytest.raises(ValueError, match='ACTION_STAGE_MISSING_OR_MISMATCH'): freeze(t, r)


@pytest.mark.parametrize('day,code', [('2025-01-07', 'COLLECTION_DATE_UNSUPPORTED'),
                                    ('2025-01-09', 'COLLECTION_DATE_UNSUPPORTED'),
                                    ('2025-01-11', 'COLLECTION_SESSION_UNSUPPORTED'),
                                    ('2025-01-14', 'COLLECTION_SESSION_UNSUPPORTED'),
                                    ('20250110', 'EXPLICIT_ISO_DATE_REQUIRED')])
def test_collection_must_be_explicit_supported_session_after_sale_and_pay(day, code):
    t, r = opening_scenario(); s = freeze(t, r)
    result = compile_dividend_events(s, t, r)
    event = next(e for e in tax_events(result) if e['facts']['date'] == '2025-01-10')
    with pytest.raises(ValueError, match=code): compile_dividend_events(s, t, r, [claim(s, event, day=day)])


@pytest.mark.parametrize('defect', ['same_claim', 'other_tax_same_key', 'other_account', 'legacy_audit_id', 'over_collection'])
def test_duplicate_global_key_cross_account_and_legacy_ids_fail_closed(defect):
    t, r = opening_scenario(); s = freeze(t, r)
    result = compile_dividend_events(s, t, r); events = tax_events(result)
    c = [claim(s, events[0])]
    if defect == 'same_claim': c *= 2
    if defect == 'other_tax_same_key': c.append(claim(s, events[1]))
    if defect == 'other_account':
        other_t, other_r = opening_scenario(account_id='separate-account')
        other_s = freeze(other_t, other_r)
        assert other_s['scope_id'] != s['scope_id']
        t, r, s = other_t, other_r, other_s
    if defect == 'legacy_audit_id': c[0]['tax_event_id'] = result['audit']['assessments'][0]['assessment_id']
    if defect == 'over_collection': c[0]['amount_cents'] = 6001
    with pytest.raises(ValueError): compile_dividend_events(s, t, r, c)


@pytest.mark.parametrize('change', ['amount', 'date', 'assessment', 'remove'])
def test_existing_collection_cannot_change_or_disappear_across_reports(change):
    t, before = opening_scenario(end='2025-01-10'); _, after = opening_scenario()
    s = freeze(t, before); events = tax_events(compile_dividend_events(s, t, before))
    prior = [claim(s, events[0])]; current = copy.deepcopy(prior)
    if change == 'amount': current[0]['amount_cents'] = 1000
    if change == 'date': current[0]['date'] = '2025-01-10'
    if change == 'assessment': current[0]['tax_event_id'] = events[1]['event_id']
    if change == 'remove': current = []
    with pytest.raises(ValueError, match='PRIOR_EVENT_REMOVED_OR_CHANGED'):
        compile_dividend_events(s, t, after, current, prior_report=before, prior_collections=prior)


@pytest.mark.parametrize('field', ['ledger', 'fills', 'valuation_checkpoints'])
def test_historical_prefix_is_compared_in_full_even_ignored_metadata(field):
    t, before = opening_scenario(end='2025-01-10'); _, after = opening_scenario()
    s = freeze(t, before)
    after[field][0]['unverified_annotation'] = 'not-in-prior-source'
    # Ledger metadata changes additionally violate event binding, before prefix comparison.
    with pytest.raises(ValueError, match='EVENT_BINDING|SOURCE_PREFIX_CHANGED'):
        compile_dividend_events(s, t, after, prior_report=before)


def test_report_shortening_same_end_rewrite_and_invalid_prior_are_rejected():
    t, before = opening_scenario(end='2025-01-10'); _, after = opening_scenario(); s = freeze(t, before)
    with pytest.raises(ValueError, match='SOURCE_PREFIX_CHANGED'):
        compile_dividend_events(s, t, before, prior_report=after)
    changed = copy.deepcopy(before); changed['research_conclusion'] = 'changed'
    with pytest.raises(ValueError, match='SAME_END_REPORT_CHANGED'):
        compile_dividend_events(s, t, changed, prior_report=before)
    invalid = copy.deepcopy(before); invalid['ledger'][0]['event_id'] = 'forged'
    with pytest.raises(ValueError): compile_dividend_events(s, t, after, prior_report=invalid)


@pytest.mark.parametrize('change', ['account_id', 'symbol', 'instrument_id', 'action_id', 'version', 'scenario_id', 'declaration', 'exit_policy'])
def test_scope_cannot_be_relabelled_or_report_strategy_changed(change):
    t, r = opening_scenario(); s = freeze(t, r)
    if change == 'declaration': s['declaration']['collection_policy'] = 'ONE_FULL_COLLECTION_PER_ASSESSMENT'
    elif change == 'exit_policy': r['exit_policy']['max_holding_sessions'] = 3
    else: s[change] = 'different'
    with pytest.raises(ValueError, match='SCOPE_BINDING'): compile_dividend_events(s, t, r)


def test_same_day_declared_initial_lots_are_one_auditable_batch():
    t, r = opening_scenario(same_date=True); s = freeze(t, r)
    events = tax_events(compile_dividend_events(s, t, r))
    assert events[0]['facts']['acquisition_batch']['source_lot_ids'] == ['newer', 'older']
    assert sum(e['facts']['tax_cents'] for e in events) == 44000
    assert len({e['event_id'] for e in events}) == len(events)


def test_json_roundtrip_independent_process_reproduces_candidates_without_posting(tmp_path):
    t, r = opening_scenario(); s = freeze(t, r)
    initial = compile_dividend_events(s, t, r)
    c = [claim(s, tax_events(initial)[0])]
    payload = {'scope': s, 'target': t, 'report': r, 'collections': c, 'prior_report': r, 'prior_collections': c}
    source = tmp_path/'self-authored.json'; source.write_text(json.dumps(payload))
    expected = compile_dividend_events(**payload)
    code = 'import json,sys; from apps.api.synthetic_dividend_events import compile_dividend_events; print(json.dumps(compile_dividend_events(**json.load(open(sys.argv[1])))))'
    before = source.read_bytes()
    ran = subprocess.run([sys.executable, '-c', code, str(source)], capture_output=True, text=True, check=True,
                         env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
    assert json.loads(ran.stdout) == expected and source.read_bytes() == before


def test_current_audit_without_opening_lots_is_supported_and_no_prior_is_not_recovery():
    t, r = scenario()
    s = freeze_event_scope(t, r, DECLARATION, scenario_id='single-buy', dates=DATES)
    result = compile_dividend_events(s, t, r)
    assert tax_events(result)[0]['facts']['tax_cents'] == 40000
    with pytest.raises(ValueError, match='PRIOR_REPORT_REQUIRED'):
        compile_dividend_events(s, t, r, prior_collections=[claim(s, tax_events(result)[0])])


def test_collection_on_same_sale_pay_day_is_displayed_after_source_evidence():
    t, r = opening_scenario(); s = freeze(t, r)
    result = compile_dividend_events(s, t, r)
    event = next(e for e in tax_events(result) if e['facts']['date'] == '2025-01-08')
    result = compile_dividend_events(s, t, r, [claim(s, event, day='2025-01-08')])
    kinds = [e['identity']['kind'] for e in result['events'] if e['facts']['date'] == '2025-01-08']
    assert kinds == ['ACTION_PAY', 'TAX_ASSESSED', 'ASSUMED_TAX_COLLECTION']
    assert result['event_order'] == 'DISPLAY_ONLY_NOT_EXECUTION_ORDER'
    assert result['collection_phase'] == 'AFTER_SOURCE_END_OF_DAY_TEST_ONLY'


def test_another_account_action_or_frozen_target_cannot_reuse_scope():
    t, r = opening_scenario(); s = freeze(t, r)
    other_t, other_r = opening_scenario(account_id='other-account')
    with pytest.raises(ValueError, match='SCOPE_BINDING'): compile_dividend_events(s, other_t, other_r)
    other_t, other_r = scenario(cash_per_share='3')
    with pytest.raises(ValueError, match='SCOPE_BINDING'): compile_dividend_events(s, other_t, other_r)
    other_t, other_r = opening_scenario(reverse=True)
    with pytest.raises(ValueError, match='SCOPE_BINDING'): compile_dividend_events(s, other_t, other_r)


def test_later_purchase_gains_no_old_entitlement_and_new_scenario_is_not_deduplication():
    t, r = scenario(partial=True, after_record_buy=True)
    s = freeze(t, r); result = compile_dividend_events(s, t, r)
    assert [e['facts']['quantity'] for e in tax_events(result)] == [300, 300]
    assert sum(e['facts']['tax_cents'] for e in tax_events(result)) == 24000
    other = freeze_event_scope(t, r, DECL, scenario_id='another-experiment', dates=DATES)
    other_result = compile_dividend_events(other, t, r)
    assert {e['event_id'] for e in result['events']}.isdisjoint(e['event_id'] for e in other_result['events'])
    assert other_result['posting_authorized'] is False


def test_multiple_collections_cannot_reassign_same_key_to_other_assessment_in_extension():
    t, r = opening_scenario(); s = freeze(t, r)
    events = tax_events(compile_dividend_events(s, t, r))
    prior = [claim(s, events[0])]
    changed = [claim(s, events[1])]
    with pytest.raises(ValueError, match='PRIOR_EVENT_REMOVED_OR_CHANGED'):
        compile_dividend_events(s, t, r, changed, prior_report=r, prior_collections=prior)
