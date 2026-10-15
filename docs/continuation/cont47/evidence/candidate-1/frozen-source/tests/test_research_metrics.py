"""Hand-calculated descriptive metrics, not strategy effectiveness tests."""
from copy import deepcopy
from decimal import Decimal
import math

import pytest
from pydantic import ValidationError

from apps.api.research_metrics import MetricsSpec, evaluate_research_metrics


SPEC = {'frequency': 'DAILY_SESSION', 'periods_per_year': 4,
        'annualization_method': 'GEOMETRIC_PERIOD_COUNT',
        'volatility_scaling': 'SQRT_PERIODS', 'minimum_observations': 2}


def evaluation(returns):
    return {'status': 'EXACT', 'strict_drawdown_eligible': True,
            'unit_nav_points': [{'date': f'2026-01-{day:02d}', 'daily_return': value}
                                for day, value in enumerate(returns, 1)]}


def test_four_session_independent_hand_calculation():
    # Candidate wealth 1.1*.9*1.2*1 = 1.188; benchmark wealth = 1.1.
    # Candidate mean .05, squared deviations .05, sample variance 1/60.
    # Active [.1,-.1,.1,0] mean .025; variance .0275/3 = 11/1200.
    actual = evaluate_research_metrics(evaluation(['.1', '-.1', '.2', '0']), SPEC,
                                      evaluation(['0', '0', '.1', '0'])['unit_nav_points'])['metrics']
    assert Decimal(actual['annualized_return']['value']) == Decimal('.188')
    assert Decimal(actual['excess_return_difference']['value']) == Decimal('.088')
    assert Decimal(actual['excess_return_ratio']['value']) == Decimal('.08')
    assert Decimal(actual['active_return_mean']['value']) == Decimal('.025')
    assert float(actual['sample_volatility']['value']) == pytest.approx(math.sqrt(1/60))
    assert float(actual['annualized_volatility']['value']) == pytest.approx(2*math.sqrt(1/60))
    assert float(actual['tracking_error']['value']) == pytest.approx(math.sqrt(11/1200))
    assert float(actual['annualized_tracking_error']['value']) == pytest.approx(2*math.sqrt(11/1200))
    assert float(actual['information_ratio']['value']) == pytest.approx(.05/math.sqrt(11/1200))
    assert all(item['sample_size'] == 4 and item['reason'] is None for item in actual.values())


def test_registered_factor_changes_annualization_not_observed_returns():
    data = evaluation(['.1', '-.1', '.2', '0'])
    metrics = evaluate_research_metrics(data, {**SPEC, 'periods_per_year': 8})['metrics']
    assert Decimal(metrics['annualized_return']['value']) == Decimal('.411344')
    assert float(metrics['sample_volatility']['value']) == pytest.approx(math.sqrt(1/60))
    assert metrics['information_ratio']['reason'] == 'BENCHMARK_MISSING'


@pytest.mark.parametrize('returns', [['0', '0', '0'], ['.1', '.1', '.1']])
def test_constant_active_returns_do_not_invent_infinite_information_ratio(returns):
    metrics = evaluate_research_metrics(evaluation(returns), SPEC,
                                      evaluation(['0']*len(returns))['unit_nav_points'])['metrics']
    assert Decimal(metrics['tracking_error']['value']) == 0
    assert metrics['information_ratio'] == {'value': None, 'status': 'UNAVAILABLE',
                                            'reason': 'ZERO_DENOMINATOR', 'sample_size': 3}


@pytest.mark.parametrize('returns', [[], ['0'], ['0', '0']])
def test_declared_sample_threshold_is_enforced(returns):
    result = evaluate_research_metrics(evaluation(returns), {**SPEC, 'minimum_observations': 3})
    assert all(m['value'] is None and m['reason'] == 'INSUFFICIENT_SAMPLE'
               and m['sample_size'] == len(returns) for m in result['metrics'].values())


def test_no_hidden_frequency_assumption():
    result = evaluate_research_metrics(evaluation(['0']*5))
    assert result['config'] is None
    assert all(m['reason'] == 'NOT_REGISTERED' for m in result['metrics'].values())


@pytest.mark.parametrize('changes', [{'status': 'APPROXIMATE'}, {'status': 'UNAVAILABLE'},
                                    {'strict_drawdown_eligible': False}])
def test_approximate_cashflow_or_stale_valuation_cannot_gain_strict_metrics(changes):
    data = {**evaluation(['0']*4), **changes}
    assert all(m['reason'] == 'NONEXACT_LEDGER_EVALUATION'
               for m in evaluate_research_metrics(data, SPEC)['metrics'].values())


@pytest.mark.parametrize('bad', ['NaN', 'Infinity', '-1', '-2', None, 0.1, True])
def test_invalid_return_rejected_without_nonfinite_json(bad):
    result = evaluate_research_metrics(evaluation(['0', bad]), SPEC)
    assert all(m['value'] is None and m['reason'] == 'INVALID_RETURN_SERIES'
               for m in result['metrics'].values())


def test_no_silent_benchmark_intersection_or_reordering():
    data = evaluation(['0', '.1', '.2'])
    for benchmark in [evaluation(['0', '0'])['unit_nav_points'],
                      list(reversed(evaluation(['0']*3)['unit_nav_points']))]:
        metrics = evaluate_research_metrics(data, SPEC, benchmark)['metrics']
        assert metrics['annualized_return']['value'] is not None
        assert metrics['information_ratio']['value'] is None
        assert metrics['information_ratio']['reason'] in ('SESSION_AXES_DIFFER', 'INVALID_BENCHMARK_SERIES')


def test_duplicate_or_out_of_order_sessions_rejected():
    data = evaluation(['0', '0'])
    data['unit_nav_points'][1]['date'] = data['unit_nav_points'][0]['date']
    assert evaluate_research_metrics(data, SPEC)['metrics']['annualized_return']['reason'] == 'INVALID_RETURN_SERIES'


@pytest.mark.parametrize('field,value', [('periods_per_year', 0), ('periods_per_year', True),
                                       ('periods_per_year', 252.0), ('periods_per_year', 367),
                                       ('minimum_observations', 1), ('frequency', 'WEEKLY'),
                                       ('annualization_method', 'CALENDAR_DAYS'), ('unknown', 1)])
def test_invalid_or_ambiguous_contract_rejected(field, value):
    with pytest.raises(ValidationError):
        MetricsSpec.model_validate({**SPEC, field: value})


def test_input_is_not_mutated_and_uploaded_final_metrics_ignored():
    data = evaluation(['0']*3)
    data['annualized_return'] = '1000000'
    original = deepcopy(data)
    result = evaluate_research_metrics(data, SPEC)
    assert Decimal(result['metrics']['annualized_return']['value']) == 0
    assert data == original
