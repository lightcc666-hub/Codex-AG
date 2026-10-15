"""Declared-frequency diagnostics over authoritative, cashflow-neutral ledger returns.

This module is not an HTTP input boundary. Callers must replay the ledger first;
model-supplied returns and final performance numbers are never authoritative.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, DecimalException, localcontext
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

VERSION = 'declared-ledger-metrics-v1'


class MetricsSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')
    frequency: Literal['DAILY_SESSION']
    periods_per_year: int = Field(strict=True, ge=1, le=366)
    annualization_method: Literal['GEOMETRIC_PERIOD_COUNT']
    volatility_scaling: Literal['SQRT_PERIODS']
    minimum_observations: int = Field(strict=True, ge=2, le=10000)


NAMES = ('annualized_return', 'sample_volatility', 'annualized_volatility',
         'active_return_mean', 'tracking_error', 'annualized_tracking_error',
         'information_ratio', 'excess_return_difference', 'excess_return_ratio')


def _result(value=None, *, reason=None, sample_size=0):
    return {'value': str(value) if value is not None else None,
            'status': 'AVAILABLE_DIAGNOSTIC' if reason is None else 'UNAVAILABLE',
            'reason': reason, 'sample_size': sample_size}


def _series(points):
    days, values = [], []
    for point in points:
        day = date.fromisoformat(point['date'])
        if day.isoformat() != point['date'] or (days and day <= days[-1]):
            raise ValueError('session dates must be canonical and strictly increasing')
        raw = point['daily_return']
        if not isinstance(raw, str):
            raise ValueError('returns must use decimal strings')
        value = Decimal(raw)
        if not value.is_finite() or value <= -1:
            raise ValueError('returns must represent strictly positive wealth')
        days.append(day)
        values.append(value)
    return days, values


def _wealth(values):
    value = Decimal(1)
    for item in values:
        value *= 1 + item
    return value


def _sample_sd(values):
    mean = sum(values, Decimal(0)) / len(values)
    return (sum(((v-mean)**2 for v in values), Decimal(0)) / (len(values)-1)).sqrt()


def evaluate_research_metrics(evaluation: dict, spec: MetricsSpec | dict | None = None,
                              benchmark_points: list[dict] | None = None) -> dict:
    """No resampling/imputation: one exact TWR return per observed daily session.

    Annualization uses registered periods/year, not elapsed calendar days or a
    presumed 252 observations. SQRT_PERIODS is a declared descriptive convention,
    not an assertion that returns are independent or a significance test.
    Benchmark points must come from an independently evaluated aligned series.
    """
    config = None if spec is None else (
        spec if isinstance(spec, MetricsSpec) else MetricsSpec.model_validate(spec)
    ).model_dump(mode='json')
    result = {
        'version': VERSION, 'config': config, 'frequency': 'DAILY_SESSION',
        'metrics': {}, 'decision': 'INCONCLUSIVE',
        'definitions': {
            'annualized_return': 'product(1+r) ** (periods_per_year / n) - 1',
            'sample_volatility': 'sample standard deviation of daily TWR returns; ddof=1',
            'annualized_volatility': 'sample_volatility * sqrt(periods_per_year)',
            'active_return_mean': 'mean(r_candidate - r_benchmark) on identical sessions',
            'tracking_error': 'sample standard deviation of active daily returns; ddof=1',
            'annualized_tracking_error': 'tracking_error * sqrt(periods_per_year)',
            'information_ratio': 'active_return_mean / tracking_error * sqrt(periods_per_year)',
            'excess_return_difference': 'product(1+r_candidate) - product(1+r_benchmark)',
            'excess_return_ratio': 'product(1+r_candidate) / product(1+r_benchmark) - 1',
        },
        'limitations': ['REGISTERED_PERIOD_COUNT_NOT_CALENDAR_YEAR_COVERAGE',
                        'SQRT_SCALING_NOT_INDEPENDENCE_OR_SIGNIFICANCE_EVIDENCE',
                        'NO_PROFITABILITY_OR_PROMOTION_DECISION'],
    }

    def unavailable(reason, n=0, names=NAMES):
        result['metrics'].update({name: _result(reason=reason, sample_size=n) for name in names})

    if config is None:
        unavailable('NOT_REGISTERED')
        return result
    if evaluation.get('status') != 'EXACT' or not evaluation.get('strict_drawdown_eligible'):
        unavailable('NONEXACT_LEDGER_EVALUATION')
        return result
    try:
        days, values = _series(evaluation['unit_nav_points'])
    except (KeyError, TypeError, ValueError, DecimalException):
        unavailable('INVALID_RETURN_SERIES')
        return result
    n = len(values)
    if n < config['minimum_observations']:
        unavailable('INSUFFICIENT_SAMPLE', n)
        return result
    with localcontext() as context:
        context.prec = 40
        try:
            factor = Decimal(config['periods_per_year'])
            scale = factor.sqrt()
            wealth = _wealth(values)
            volatility = _sample_sd(values)
            own = {'annualized_return': wealth ** (factor/n)-1,
                   'sample_volatility': volatility, 'annualized_volatility': volatility*scale}
            if not all(v.is_finite() for v in own.values()):
                raise ValueError('nonfinite metric')
            result['metrics'].update({key: _result(value, sample_size=n) for key, value in own.items()})
        except (DecimalException, ValueError, OverflowError):
            unavailable('NUMERIC_RANGE', n)
            return result
        relative = NAMES[3:]
        if benchmark_points is None:
            unavailable('BENCHMARK_MISSING', n, relative)
            return result
        try:
            benchmark_days, benchmark = _series(benchmark_points)
        except (KeyError, TypeError, ValueError, DecimalException):
            unavailable('INVALID_BENCHMARK_SERIES', n, relative)
            return result
        if benchmark_days != days:
            unavailable('SESSION_AXES_DIFFER', n, relative)
            return result
        try:
            active = [a-b for a, b in zip(values, benchmark)]
            mean = sum(active, Decimal(0))/n
            tracking = _sample_sd(active)
            baseline_wealth = _wealth(benchmark)
            calculated = {'active_return_mean': mean, 'tracking_error': tracking,
                          'annualized_tracking_error': tracking*scale,
                          'excess_return_difference': wealth-baseline_wealth,
                          'excess_return_ratio': wealth/baseline_wealth-1}
            if tracking:
                calculated['information_ratio'] = mean/tracking*scale
            if not all(v.is_finite() for v in calculated.values()):
                raise ValueError('nonfinite metric')
            result['metrics'].update({key: _result(value, sample_size=n) for key, value in calculated.items()})
            if not tracking:
                result['metrics']['information_ratio'] = _result(reason='ZERO_DENOMINATOR', sample_size=n)
        except (DecimalException, ValueError, OverflowError):
            unavailable('NUMERIC_RANGE', n, relative)
    return result
