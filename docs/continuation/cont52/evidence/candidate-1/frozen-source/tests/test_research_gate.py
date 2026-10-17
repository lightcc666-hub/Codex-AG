"""Independent hand boundaries for bounded screens, not market effectiveness."""
from copy import deepcopy

import pytest
from pydantic import ValidationError

from apps.api.core import digest
from apps.api.research_gate import ResearchGateSpec, evaluate_research_gate
from apps.api.research_stress import CASES

SPEC = {'scope': 'SOFTWARE_RESEARCH_SCREEN', 'min_observations': 2,
        'max_drawdown': '0.10', 'min_after_cost_return': '0.02', 'min_stress_return': '-0.03',
        'minimum_executed_stress_scenarios': 6, 'minimum_observable_stress_scenarios': 6,
        'max_unfilled_order_fraction': '0.5', 'max_candidate_fit_budget': 10}
ACCESS = {'prior_exposure_detected': False, 'external_history_verified': True}


def matrix():
    # These hand-authored trusted-unit fixtures test screening, not ledger replay.
    arm = {'status': 'COMPLETED', 'evaluation': {
        'status': 'EXACT', 'strict_drawdown_eligible': True,
        'total_return': '0.02', 'max_drawdown': '0.10',
        'unit_nav_points': [{'date': '2026-01-02'}, {'date': '2026-01-05'}]},
        'report': {'orders': [
            {'quantity': 100, 'filled_quantity': 100},
            {'quantity': 100, 'filled_quantity': 0, 'remaining_quantity': 0, 'status': 'CANCELLED_REBALANCE'}]}}
    cases = [{'case': name, 'status': 'COMPLETED',
              'arms': {key: deepcopy(arm) for key in ('candidate', 'equal_weight', 'cash')},
              'effect_by_arm': {'candidate': 'BASELINE' if name == 'BASELINE' else 'OBSERVED_CHANGE'}} for name in CASES]
    for case in cases[1:]:
        case['arms']['candidate']['evaluation']['total_return'] = '-0.03'
    return {'spec': {'fixture': 'unit-only'}, 'spec_sha256': digest({'fixture': 'unit-only'}), 'cases': cases}


def evaluate(value=None, spec=SPEC, access=ACCESS, budget=10):
    return evaluate_research_gate(matrix() if value is None else value, spec,
                                  access_state_at_reservation=access, candidate_fit_budget=budget)


def test_all_inclusive_decimal_boundaries_pass_only_software_screen():
    result = evaluate()
    assert result['threshold_screen'] == 'PASS'
    assert result['research_decision'] == 'PASS'
    assert result['strategy_evidence_decision'] == 'INCONCLUSIVE'
    assert result['live_permission'] is False and result['promotion_authorized'] is False
    assert len(result['missing_strategy_evidence']) == 5
    check = next(c for c in result['checks'] if c['name'] == 'unfilled_order_fraction')
    assert check['observed'] == '0.5'  # Cancellation did not erase unexecuted intent.


@pytest.mark.parametrize(('case', 'metric', 'value', 'reason'), [
    (0, 'total_return', '0.019999999999999999999999', 'RETURN_BELOW_REGISTERED_MINIMUM'),
    (1, 'total_return', '-0.030000000000000000000001', 'RETURN_BELOW_REGISTERED_MINIMUM'),
    (0, 'max_drawdown', '0.100000000000000000000001', 'DRAWDOWN_EXCEEDS_REGISTERED_MAXIMUM'),
])
def test_no_float_rounding_across_exact_threshold(case, metric, value, reason):
    data = matrix()
    data['cases'][case]['arms']['candidate']['evaluation'][metric] = value
    result = evaluate(data)
    assert result['threshold_screen'] == result['research_decision'] == 'FAIL'
    assert reason in result['reason_codes']


@pytest.mark.parametrize('access', [None, {}, {'prior_exposure_detected': False},
                                   {'prior_exposure_detected': True, 'external_history_verified': True},
                                   {'prior_exposure_detected': 0, 'external_history_verified': 'true'}])
def test_unknown_external_history_or_exposure_never_research_pass(access):
    result = evaluate(access=access)
    assert result['threshold_screen'] == 'PASS'
    assert result['research_decision'] == 'INCONCLUSIVE'


def test_observed_failure_is_not_hidden_by_missing_unrelated_evidence():
    data = matrix()
    data['cases'][0]['arms']['candidate']['evaluation']['max_drawdown'] = '0.11'
    data['cases'][1]['status'] = 'FAILED'
    result = evaluate(data, access=None)
    assert result['threshold_screen'] == result['research_decision'] == 'FAIL'
    assert 'STRESS_CASE_NOT_COMPLETED' in result['reason_codes']
    assert 'RESERVATION_ACCESS_STATE_MISSING' in result['reason_codes']


@pytest.mark.parametrize('status', ['FAILED', 'NOT_APPLICABLE', 'RUNNING'])
def test_any_required_scenario_unfinished_remains_unknown_despite_low_coverage_minimum(status):
    data = matrix()
    data['cases'][1]['status'] = status
    result = evaluate(data, {**SPEC, 'minimum_executed_stress_scenarios': 1, 'minimum_observable_stress_scenarios': 0})
    assert result['threshold_screen'] == 'INCONCLUSIVE'


def test_missing_duplicate_and_unknown_family_fail_closed():
    for identities in [list(CASES[:-1]), list(CASES[:-1]) + [CASES[0]], list(CASES[:-1]) + ['OTHER']]:
        data = matrix()
        data['cases'] = [{**case, 'case': identity} for case, identity in zip(data['cases'], identities)]
        result = evaluate(data)
        assert result['threshold_screen'] == 'INCONCLUSIVE'
        assert 'STRESS_FAMILY_MISSING_DUPLICATED_OR_CHANGED' in result['reason_codes']


@pytest.mark.parametrize('change', ['spec', 'spec_sha256'])
def test_changed_stress_protocol_identity_not_accepted(change):
    data = matrix()
    data[change] = {} if change == 'spec' else 'wrong'
    assert evaluate(data)['threshold_screen'] == 'INCONCLUSIVE'


@pytest.mark.parametrize('arm', ['candidate', 'cash', 'equal_weight'])
def test_nonexact_control_or_candidate_invalidates_case(arm):
    data = matrix()
    data['cases'][2]['arms'][arm]['evaluation']['status'] = 'APPROXIMATE'
    assert evaluate(data)['threshold_screen'] == 'INCONCLUSIVE'


@pytest.mark.parametrize('effect', ['NO_OBSERVABLE_EFFECT', None, 'NOT_COMPARABLE'])
def test_no_observed_pressure_does_not_pass_with_relaxed_minimum(effect):
    data = matrix()
    data['cases'][3]['effect_by_arm']['candidate'] = effect
    result = evaluate(data, {**SPEC, 'minimum_observable_stress_scenarios': 0})
    assert result['threshold_screen'] == 'INCONCLUSIVE'


@pytest.mark.parametrize('value', ['NaN', 'Infinity', '-Infinity', None, .02, '-1.01', {}])
def test_invalid_return_is_unknown_never_a_pass(value):
    data = matrix()
    data['cases'][0]['arms']['candidate']['evaluation']['total_return'] = value
    assert evaluate(data)['threshold_screen'] == 'INCONCLUSIVE'


@pytest.mark.parametrize('points', [None, [], [{'date': '2026-01-01'}],
                                    [{'date': '2026-01-01'}, {'date': '2026-01-01'}],
                                    [{'date': '2026-01-05'}, {'date': '2026-01-02'}],
                                    [{'date': 'bad'}, {'date': '2026-01-02'}]])
def test_insufficient_or_invalid_observations_unknown(points):
    data = matrix()
    data['cases'][0]['arms']['candidate']['evaluation']['unit_nav_points'] = points
    assert evaluate(data)['threshold_screen'] == 'INCONCLUSIVE'


@pytest.mark.parametrize('report', [None, {}, {'orders': []}, {'orders': [{'quantity': True, 'filled_quantity': 0}]},
                                    {'orders': [{'quantity': 100, 'filled_quantity': 101}]}])
def test_absent_or_invalid_execution_evidence_unknown(report):
    data = matrix()
    data['cases'][0]['arms']['candidate']['report'] = report
    assert evaluate(data)['threshold_screen'] == 'INCONCLUSIVE'


def test_cash_control_does_not_require_orders():
    data = matrix()
    for case in data['cases']:
        case['arms']['cash']['report']['orders'] = []
    assert evaluate(data)['threshold_screen'] == 'PASS'


def test_cancellations_count_as_unfilled_and_fail_user_threshold():
    result = evaluate(spec={**SPEC, 'max_unfilled_order_fraction': '0.499999999999999999999'})
    assert result['threshold_screen'] == 'FAIL'
    assert 'UNFILLED_ORDER_FRACTION_EXCEEDED' in result['reason_codes']


def test_budget_missing_is_not_zero_and_excess_fails():
    assert evaluate(budget=None)['threshold_screen'] == 'INCONCLUSIVE'
    assert evaluate(budget=True)['threshold_screen'] == 'INCONCLUSIVE'
    assert evaluate(budget=11)['threshold_screen'] == 'FAIL'


def test_gate_and_stress_missing_do_not_invent_protocol():
    assert evaluate(spec=None)['threshold_screen'] == 'INCONCLUSIVE'
    assert evaluate({})['threshold_screen'] == 'INCONCLUSIVE'


def test_inputs_untouched_and_repeat_deterministic():
    data = matrix()
    original = deepcopy(data)
    assert evaluate(data) == evaluate(data)
    assert data == original


@pytest.mark.parametrize('change', [
    {'min_observations': True}, {'max_drawdown': 'NaN'}, {'max_drawdown': '-.1'},
    {'max_drawdown': '1.01'}, {'min_stress_return': '-1.1'}, {'min_after_cost_return': float('inf')},
    {'max_unfilled_order_fraction': '1.1'}, {'minimum_executed_stress_scenarios': 0},
    {'minimum_observable_stress_scenarios': 7}, {'scope': 'LIVE'}, {'extra': True},
])
def test_gate_protocol_rejects_invalid_or_unbounded_claims(change):
    with pytest.raises(ValidationError):
        ResearchGateSpec.model_validate({**SPEC, **change})


def test_large_finite_return_threshold_is_user_choice_not_artificial_cap():
    assert ResearchGateSpec.model_validate({**SPEC, 'min_after_cost_return': '1000000000'}).min_after_cost_return == '1000000000'


def test_fraction_comparison_does_not_round_one_third_into_a_pass():
    data = matrix()
    for case in data['cases']:
        case['arms']['candidate']['report']['orders'] = [
            {'quantity': 100, 'filled_quantity': 100},
            {'quantity': 100, 'filled_quantity': 100},
            {'quantity': 100, 'filled_quantity': 0}]
    low = {**SPEC, 'max_unfilled_order_fraction': '0.33333333333333333333333333333333333333'}
    high = {**SPEC, 'max_unfilled_order_fraction': '0.33333333333333333333333333333333333334'}
    assert evaluate(data, low)['threshold_screen'] == 'FAIL'
    assert evaluate(data, high)['threshold_screen'] == 'PASS'
