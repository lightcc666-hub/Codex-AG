"""Deterministic in-app reports from API-owned, independently evaluated daily runs.

This is a pure internal module, not a boundary accepting client return numbers.
The runtime owns source authentication, immutable versions and report persistence.
"""
from __future__ import annotations

import calendar
import copy
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .core import digest

ZONE = ZoneInfo('Asia/Shanghai')
PERIODS = {'DAILY', 'WEEKLY', 'MONTHLY'}


class ReportPolicy(BaseModel):
    model_config = ConfigDict(extra='forbid')
    enabled_periods: list[Literal['DAILY', 'WEEKLY', 'MONTHLY']] = Field(max_length=3)
    timezone: Literal['Asia/Shanghai']
    week_boundary: Literal['MONDAY']
    month_boundary: Literal['CALENDAR_MONTH']
    valuation_cutoff: str
    benchmark_id: str | None = Field(default=None, min_length=1, max_length=200)
    fee_basis: Literal['AFTER_COST']
    cashflow_method: Literal['SEGMENTED_TWR']
    delivery_scope: Literal['IN_APP']

    @field_validator('enabled_periods')
    @classmethod
    def unique(cls, value):
        if len(set(value)) != len(value):
            raise ValueError('periods must be unique')
        return sorted(value)

    @field_validator('valuation_cutoff')
    @classmethod
    def cutoff(cls, value):
        parsed = time.fromisoformat(value)
        if parsed.tzinfo is not None or parsed.isoformat() != value or len(value) != 8:
            raise ValueError('cutoff must be local HH:MM:SS')
        return value


def _date(value):
    result = date.fromisoformat(value)
    if result.isoformat() != value:
        raise ValueError('date must be YYYY-MM-DD')
    return result


def _asof(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError('as_of must have an explicit timezone')
    return parsed.astimezone(ZONE)


def _number(value):
    if not isinstance(value, str) or len(value) > 100:
        raise ValueError('decimal string required')
    number = Decimal(value)
    if not number.is_finite():
        raise ValueError('finite decimal required')
    return number


def _calendar(values):
    days = [_date(v) for v in values]
    if days != sorted(set(days)):
        raise ValueError('session calendar must be unique and chronological')
    return days


def _period(period, anchor):
    if period == 'DAILY':
        return anchor, anchor
    if period == 'WEEKLY':
        start = anchor - timedelta(days=anchor.weekday())
        return start, start + timedelta(days=6)
    if period == 'MONTHLY':
        return anchor.replace(day=1), anchor.replace(day=calendar.monthrange(anchor.year, anchor.month)[1])
    raise ValueError('unknown report period')


def _snapshot(record):
    day = record['business_date']
    result = record.get('result') or {}
    evaluation = result.get('evaluation') or {}
    report = result.get('report') or {}
    points = [p for p in evaluation.get('unit_nav_points', []) if p.get('date') == day]
    navs = [p for p in report.get('nav', []) if p.get('date') == day]
    fills = [f for f in report.get('fills', []) if f.get('date') == day]
    reasons = []
    point = points[0] if len(points) == 1 else None
    if record.get('status') not in {'COMPLETED', 'SUCCEEDED'} or result.get('status') != 'COMPLETED':
        reasons.append('RUN_NOT_COMPLETED')
    if point is None:
        reasons.append('DAILY_EVALUATION_MISSING_OR_DUPLICATED')
    exact = evaluation.get('status') == 'EXACT' and evaluation.get('strict_drawdown_eligible') is True
    if not exact:
        reasons.append('NONEXACT_LEDGER_EVALUATION')
    stale = any(n.get('valuation_status') != 'CURRENT' or n.get('stale_symbols') for n in navs)
    if point and point.get('valuation_status', 'CURRENT') != 'CURRENT':
        stale = True
    if stale:
        reasons.append('STALE_VALUATION')
    observed_return = None
    try:
        if point is not None:
            value = _number(point.get('daily_return'))
            if value <= -1:
                raise ValueError('positive TWR wealth required')
            observed_return = str(value)
    except (ValueError, InvalidOperation):
        reasons.append('DAILY_RETURN_INVALID')
    fee = None
    try:
        with localcontext() as context:
            context.prec = 60
            values = [_number(fill['fee_cny']) for fill in fills]
            if any(value < 0 for value in values):
                raise ValueError('negative fee')
            fee = str(sum(values, Decimal(0)))
    except (KeyError, ValueError, InvalidOperation):
        reasons.append('FEE_EVIDENCE_INVALID')
    return {'run_id': record['run_id'], 'business_date': day,
            'source_sha256': digest(record), 'status': record.get('status'),
            'daily_return': observed_return, 'evaluation_status': evaluation.get('status', 'MISSING'),
            'strict_return_eligible': observed_return is not None and not reasons,
            'stale_valuation': bool(stale), 'exclusion_reasons': sorted(set(reasons)),
            'source_exclusion_reasons': copy.deepcopy(record.get('exclusion_reasons', [])),
            'fees_cny': fee, 'nav': copy.deepcopy(navs[0]) if len(navs) == 1 else None,
            'fills': copy.deepcopy(fills), 'orders': copy.deepcopy(report.get('orders', [])),
            'ledger': [copy.deepcopy(e) for e in report.get('ledger', []) if e.get('date') == day],
            'exit_signals': [copy.deepcopy(e) for e in report.get('exit_signals', []) if e.get('date') == day],
            'risk_events': copy.deepcopy(record.get('risk_events', [])),
            'downtime_events': copy.deepcopy(record.get('downtime_events', [])),
            'recovery_events': copy.deepcopy(record.get('recovery_events', [])),
            'manual_interventions': copy.deepcopy(record.get('manual_interventions', [])),
            'mode': record.get('mode', result.get('mode')),
            'synthetic': record.get('synthetic', result.get('synthetic', True)),
            'actual_decision_at': record.get('actual_decision_at', result.get('actual_decision_at'))}


def _eligible_records(records, strategy_version, start, end):
    selected = [r for r in records if r['strategy_version'] == strategy_version and start <= _date(r['business_date']) <= end]
    selected.sort(key=lambda r: (r['business_date'], r['run_id']))
    duplicate_days = {r['business_date'] for r in selected if sum(x['business_date'] == r['business_date'] for x in selected) > 1}
    snapshots = [_snapshot(r) for r in selected]
    for snapshot in snapshots:
        if snapshot['business_date'] in duplicate_days:
            snapshot['strict_return_eligible'] = False
            snapshot['exclusion_reasons'] = sorted(set(snapshot['exclusion_reasons'] + ['DUPLICATE_BUSINESS_DAY']))
    return selected, snapshots


def _apply_cutoff(records, snapshots, stamp):
    """Retain excluded run identities, but never expose later economic results.

    Backfills may be formed after their business date. Their actual decision and
    publication must nevertheless exist by this report's as-of timestamp.
    """
    for record, snapshot in zip(records, snapshots):
        result = record.get('result') or {}
        times = [value for source in (record, result)
                 for key in ('actual_decision_at', 'completed_at', 'decision_completed_at')
                 if (value := source.get(key)) is not None]
        reasons = []
        for value in times:
            try:
                if _asof(value) > stamp:
                    reasons.append('RESULT_AFTER_REPORT_CUTOFF')
            except (ValueError, TypeError):
                reasons.append('SOURCE_TIME_INVALID')
        if not times and snapshot['strict_return_eligible']:
            reasons.append('SOURCE_TIME_UNAVAILABLE')
        if reasons:
            snapshot['strict_return_eligible'] = False
            snapshot['exclusion_reasons'] = sorted(set(snapshot['exclusion_reasons'] + reasons))
            snapshot.update(daily_return=None, fees_cny=None, nav=None, fills=[], orders=[],
                            ledger=[], exit_signals=[], risk_events=[], downtime_events=[],
                            recovery_events=[], manual_interventions=[])


def report_window(policy, period, as_of, period_date=None):
    """Pure request-window validation, also usable before a live anchor lock."""
    stamp = _asof(as_of)
    anchor = _date(period_date) if period_date else stamp.date()
    start, period_end = _period(period, anchor)
    # A current session is not complete before the registered valuation cutoff.
    available_end = stamp.date() if stamp.timetz().replace(tzinfo=None) >= time.fromisoformat(policy['valuation_cutoff']) else stamp.date() - timedelta(days=1)
    end = min(period_end, available_end)
    if end < start:
        raise ValueError('report interval has no elapsed valuation cutoff')
    return stamp, start, period_end, end


def build_period_report(daily_records, policy, *, period, as_of, strategy_version,
                        version_start, expected_sessions, period_date=None):
    policy = ReportPolicy.model_validate(policy).model_dump(mode='json')
    if period not in PERIODS:
        raise ValueError('unknown period')
    if period not in policy['enabled_periods']:
        return {'status': 'DISABLED', 'period': period, 'new_report_generated': False}
    stamp, start, period_end, end = report_window(policy, period, as_of, period_date)
    effective_start = max(start, _date(version_start))
    calendar_days = _calendar(expected_sessions)
    expected = [d.isoformat() for d in calendar_days if effective_start <= d <= end]
    selected, snapshots = _eligible_records(daily_records, strategy_version, effective_start, end)
    _apply_cutoff(selected, snapshots, stamp)
    observed_days = {s['business_date'] for s in snapshots}
    missing = sorted(set(expected) - observed_days)
    unexpected = sorted(observed_days - set(expected))
    valid = [s for s in snapshots if s['strict_return_eligible'] and s['business_date'] in expected]
    complete = bool(expected) and not missing and not unexpected and len(valid) == len(expected)
    total_return = drawdown = None
    if complete:
        with localcontext() as context:
            context.prec = 60
            wealth = peak = Decimal(1)
            maximum = Decimal(0)
            for item in valid:
                wealth *= 1 + _number(item['daily_return'])
                peak = max(peak, wealth)
                maximum = max(maximum, 1 - wealth / peak)
            total_return, drawdown = str(wealth - 1), str(maximum)
    fees = None
    if snapshots and all(s['fees_cny'] is not None for s in snapshots) and len(observed_days) == len(snapshots):
        with localcontext() as context:
            context.prec = 60
            fees = str(sum((_number(s['fees_cny']) for s in snapshots), Decimal(0)))
    partial = end < period_end
    content = {'schema_version': 'shadow-report-v1', 'strategy_version': strategy_version,
               'version_start': version_start, 'policy': policy, 'period': period,
               'period_start': start.isoformat(), 'period_end': period_end.isoformat(),
               'interval_start': effective_start.isoformat(), 'interval_end': end.isoformat(),
               'coverage_label': ('MONTH_TO_DATE' if period == 'MONTHLY' else 'PERIOD_TO_DATE') if partial else 'PERIOD_ENDED',
               'complete_for_elapsed_sessions': complete, 'full_period_complete': complete and not partial and effective_start == start,
               'sample_days': len(valid), 'expected_sample_days': len(expected),
               'missing_session_dates': missing, 'unexpected_run_dates': unexpected,
               'stale_valuation': any(s['stale_valuation'] for s in snapshots),
               'total_return': total_return, 'max_drawdown': drawdown,
               'return_display_percent': str(Decimal(total_return) * 100) if total_return is not None else None,
               'fees_cny': fees, 'fee_coverage': 'OBSERVED_RUNS_ONLY', 'daily_records': snapshots,
               'benchmark': {'id': policy['benchmark_id'], 'status': 'UNAVAILABLE', 'relative_return': None,
                             'reason': 'NO_AUTHORITATIVE_ALIGNED_BENCHMARK_SERIES'},
               'turnover': None, 'attribution_status': 'DAILY_LEDGER_LINKS_ONLY_NO_COMPLETE_FACTOR_ATTRIBUTION',
               'text_interpretation': {'status': 'OMITTED', 'reason': 'NUMERICAL_REPORT_HAS_NO_EXTERNAL_MODEL_DEPENDENCY'},
               'research_decision': 'INCONCLUSIVE', 'live_permission': False,
               'units': {'returns': 'DIMENSIONLESS_FRACTION', 'display_percent': 'PERCENT', 'money': 'CNY'}}
    return {'status': 'GENERATED', 'content': content, 'content_sha256': digest(content), 'generated_at': stamp.isoformat()}


def build_shadow_review(daily_records, *, strategy_version, version_start, expected_sessions, as_of):
    stamp = _asof(as_of)
    start, end = _date(version_start), stamp.date()
    expected = {d.isoformat() for d in _calendar(expected_sessions) if start <= d <= end}
    selected, snapshots = _eligible_records(daily_records, strategy_version, start, end)
    _apply_cutoff(selected, snapshots, stamp)
    effective = []
    for record, snapshot in zip(selected, snapshots):
        reasons = list(snapshot['exclusion_reasons']) + list(snapshot['source_exclusion_reasons'])
        if snapshot['business_date'] not in expected:
            reasons.append('OUTSIDE_DECLARED_SESSION_CALENDAR')
        result=record.get('result') or {}
        if result.get('synthetic') is True or result.get('mode') in ('BACKFILL','SYNTHETIC_SHADOW','HISTORICAL_RESEARCH'):
            reasons.append('COMMITTED_RESULT_NOT_REAL_FORWARD')
        if snapshot['synthetic'] is not False:
            reasons.append('SYNTHETIC_NOT_REAL_OBSERVATION')
        if snapshot['mode'] != 'SHADOW':
            reasons.append('BACKFILL_OR_HISTORICAL_NOT_FORWARD_OBSERVATION')
        if record.get('real_forward_verified') is not True:
            reasons.append('REAL_FORWARD_PROVENANCE_UNVERIFIED')
        snapshot['decision_formed_on_business_day'] = False
        try:
            decision_at = _asof(snapshot['actual_decision_at'])
            snapshot['decision_formed_on_business_day'] = decision_at <= stamp and decision_at.date().isoformat() == snapshot['business_date']
            if decision_at > stamp:
                reasons.append('DECISION_AFTER_REVIEW_CUTOFF')
            if decision_at.date().isoformat() != snapshot['business_date']:
                reasons.append('DECISION_NOT_FORMED_ON_BUSINESS_DAY')
        except (ValueError, TypeError):
            reasons.append('ACTUAL_DECISION_TIME_MISSING')
        snapshot['observation_exclusion_reasons'] = sorted(set(reasons))
        snapshot['effective_real_observation_day'] = not reasons
        if not reasons:
            effective.append(snapshot['business_date'])
    content = {'schema_version': 'shadow-review-v1', 'strategy_version': strategy_version,
               'version_start': version_start, 'as_of_date': end.isoformat(),
               'daily_records': snapshots, 'effective_real_observation_days': len(set(effective)),
               'minimum_initial_observation_days': 60, 'minimum_days_reached': len(set(effective)) >= 60,
               'missing_session_dates': sorted(expected - {s['business_date'] for s in snapshots}),
               'actual_decision_days': len({s['business_date'] for s in snapshots if s['decision_formed_on_business_day']}),
               'order_intent_snapshots': sum(len(s['orders']) for s in snapshots),
               'order_count_scope': 'CUMULATIVE_DAILY_SNAPSHOTS_NOT_UNIQUE_ORDER_INTENTS',
               'simulated_fill_count': sum(len(s['fills']) for s in snapshots),
               'excluded_other_versions_run_ids': sorted(r['run_id'] for r in daily_records if r['strategy_version'] != strategy_version),
               'before_version_start_run_ids': sorted(r['run_id'] for r in daily_records if r['strategy_version'] == strategy_version and _date(r['business_date']) < start),
               'engineering_decision': 'INCONCLUSIVE', 'strategy_decision': 'INCONCLUSIVE',
               'missing_evidence': ['RULE_GOLDEN_CASES_AND_RECOVERY_REVIEW_REQUIRED', 'FROZEN_STRATEGY_RISK_RETURN_AND_SAMPLE_REVIEW_REQUIRED',
                                    'REAL_RISK_SCENARIO_COVERAGE_REQUIRED', 'NO_AUTOMATIC_ADMISSION_FROM_SIXTY_DAYS'],
               'live_permission': False, 'promotion_authorized': False}
    return {'content': content, 'content_sha256': digest(content), 'generated_at': stamp.isoformat()}
