"""Preregistered software research screens, never strategy or live acceptance.

Inputs are trusted, independently replayed stress reports. The API must freeze
this spec before execution and bind the reservation-time access state; this pure
module cannot authenticate client-supplied dictionaries or outside research.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .core import digest
from .research_stress import CASES

VERSION = 'research-screen-v1'
MISSING_STRATEGY_EVIDENCE = [
    'YEAR_AND_REGIME_STABILITY_NOT_EVALUATED',
    'MODEL_COMPLEXITY_AND_ABLATION_NOT_ESTABLISHED',
    'REAL_LIQUIDITY_CAPACITY_NOT_ESTABLISHED',
    'FORWARD_AND_REAL_DATA_EFFECTIVENESS_NOT_ESTABLISHED',
    'MULTIPLE_COMPARISON_SIGNIFICANCE_NOT_IMPLEMENTED',
]


class ResearchGateSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')
    scope: Literal['SOFTWARE_RESEARCH_SCREEN']
    min_observations: int = Field(strict=True, ge=2, le=10000)
    max_drawdown: str
    min_after_cost_return: str
    min_stress_return: str
    minimum_executed_stress_scenarios: int = Field(strict=True, ge=1, le=6)
    minimum_observable_stress_scenarios: int = Field(strict=True, ge=0, le=6)
    max_unfilled_order_fraction: str
    max_candidate_fit_budget: int = Field(strict=True, ge=1, le=10000)

    @field_validator('max_drawdown', 'min_after_cost_return', 'min_stress_return', 'max_unfilled_order_fraction')
    @classmethod
    def thresholds(cls, value, info):
        try:
            if len(value) > 40:
                raise ValueError('decimal string too long')
            number = Decimal(value)
            unit_fraction = info.field_name in {'max_drawdown', 'max_unfilled_order_fraction'}
            if not number.is_finite() or (not Decimal('0') <= number <= Decimal('1') if unit_fraction else number < -1):
                raise ValueError('threshold out of bounds')
        except InvalidOperation as exc:
            raise ValueError('invalid decimal threshold') from exc
        return value


def _decimal(value):
    if not isinstance(value, str) or len(value) > 200:
        raise ValueError('metric must be a bounded decimal string')
    result = Decimal(value)
    if not result.is_finite():
        raise ValueError('metric must be finite')
    return result


def _decision(checks):
    # An observed failure is never erased by unrelated missing evidence.
    if any(check['status'] == 'FAIL' for check in checks):
        return 'FAIL'
    if not checks or any(check['status'] != 'PASS' for check in checks):
        return 'INCONCLUSIVE'
    return 'PASS'


def evaluate_research_gate(stress, spec, *, access_state_at_reservation=None, candidate_fit_budget=None):
    """Evaluate frozen thresholds and retain every missing-evidence reason.

    ``threshold_screen`` describes numerical software checks only. ``research_decision``
    additionally requires unexposed selection and verified external history.
    Existing owner-held historical research lacks that verification. Neither
    outcome grants strategy validity, significance, promotion or live permission.
    """
    checks = []

    def add(name, status, reason=None, observed=None, threshold=None, case=None):
        checks.append({'name': name, 'case': case, 'status': status,
                       'reason': reason, 'observed': observed, 'threshold': threshold})

    def finish(protocol):
        threshold = _decision(checks)
        selection_checks = []
        state = access_state_at_reservation
        if not isinstance(state, dict):
            selection_checks.append({'name': 'selection_exposure', 'status': 'INCONCLUSIVE', 'reason': 'RESERVATION_ACCESS_STATE_MISSING'})
        else:
            prior = state.get('prior_exposure_detected')
            if prior is not False:
                selection_checks.append({'name': 'selection_exposure', 'status': 'INCONCLUSIVE', 'reason': 'SELECTION_PREVIOUSLY_EXPOSED' if prior is True else 'SELECTION_EXPOSURE_UNKNOWN'})
            else:
                selection_checks.append({'name': 'selection_exposure', 'status': 'PASS', 'reason': None})
            if state.get('external_history_verified') is not True:
                selection_checks.append({'name': 'external_history', 'status': 'INCONCLUSIVE', 'reason': 'EXTERNAL_RESEARCH_HISTORY_UNVERIFIED'})
            else:
                selection_checks.append({'name': 'external_history', 'status': 'PASS', 'reason': None})
        return {'schema_version': VERSION, 'scope': 'SOFTWARE_RESEARCH_SCREEN',
                'spec': protocol, 'spec_sha256': digest(protocol) if protocol is not None else None,
                'threshold_screen': threshold, 'research_decision': _decision(checks + selection_checks),
                'checks': checks, 'selection_checks': selection_checks,
                'access_state_at_reservation_sha256': digest(state) if isinstance(state, dict) else None,
                'strategy_evidence_decision': 'INCONCLUSIVE',
                'missing_strategy_evidence': list(MISSING_STRATEGY_EVIDENCE),
                'reason_codes': sorted({c['reason'] for c in checks + selection_checks if c['reason']}),
                'live_permission': False, 'promotion_authorized': False,
                'warnings': ['THRESHOLDS_ARE_PREREGISTERED_PROJECT_CHOICES_NOT_UNIVERSAL_STRATEGY_RULES',
                             'PASS_ONLY_MEANS_BOUNDED_SOFTWARE_SCREEN',
                             'SYNTHETIC_COUNTERFACTUALS_NOT_OBSERVED_MARKET_STRESS',
                             'ORDER_COUNT_UNFILLED_FRACTION_NOT_MARKET_CAPACITY']}

    if spec is None:
        add('registration', 'INCONCLUSIVE', 'GATE_NOT_REGISTERED')
        return finish(None)
    protocol = ResearchGateSpec.model_validate(spec).model_dump(mode='json')
    if type(candidate_fit_budget) is not int or candidate_fit_budget < 1:
        add('candidate_fit_budget', 'INCONCLUSIVE', 'CANDIDATE_FIT_BUDGET_MISSING')
    else:
        add('candidate_fit_budget', 'PASS' if candidate_fit_budget <= protocol['max_candidate_fit_budget'] else 'FAIL',
            None if candidate_fit_budget <= protocol['max_candidate_fit_budget'] else 'CANDIDATE_FIT_BUDGET_EXCEEDED',
            candidate_fit_budget, protocol['max_candidate_fit_budget'])
    if not isinstance(stress, dict) or not isinstance(stress.get('cases'), list):
        add('stress_matrix', 'INCONCLUSIVE', 'STRESS_MATRIX_MISSING')
        return finish(protocol)
    cases = stress['cases']
    identities = [case.get('case') if isinstance(case, dict) else None for case in cases]
    if len(identities) != len(CASES) or set(v for v in identities if isinstance(v, str)) != set(CASES):
        add('stress_family', 'INCONCLUSIVE', 'STRESS_FAMILY_MISSING_DUPLICATED_OR_CHANGED')
        return finish(protocol)
    if not isinstance(stress.get('spec'), dict) or stress.get('spec_sha256') != digest(stress['spec']):
        add('stress_protocol', 'INCONCLUSIVE', 'STRESS_PROTOCOL_IDENTITY_INVALID')
        return finish(protocol)
    executed = observable = 0
    for case in cases:
        name = case['case']
        arms = case.get('arms')
        if case.get('status') != 'COMPLETED' or not isinstance(arms, dict):
            add('case_execution', 'INCONCLUSIVE', 'STRESS_CASE_NOT_COMPLETED', case=name)
            continue
        exact = all(isinstance(arms.get(key), dict) and arms[key].get('status') == 'COMPLETED'
                    and isinstance(arms[key].get('evaluation'), dict)
                    and arms[key]['evaluation'].get('status') == 'EXACT'
                    and arms[key]['evaluation'].get('strict_drawdown_eligible') is True
                    for key in ('candidate', 'equal_weight', 'cash'))
        if not exact:
            add('ledger_evaluation', 'INCONCLUSIVE', 'NONEXACT_OR_MISSING_ARM_EVALUATION', case=name)
            continue
        evaluation = arms['candidate']['evaluation']
        points = evaluation.get('unit_nav_points')
        try:
            if not isinstance(points, list):
                raise ValueError('missing observations')
            days = [date.fromisoformat(point['date']) for point in points]
            if any(point['date'] != day.isoformat() for point, day in zip(points, days)) or any(a >= b for a, b in zip(days, days[1:])):
                raise ValueError('observations must be unique and chronological')
        except (ValueError, TypeError, KeyError):
            add('sample', 'INCONCLUSIVE', 'SAMPLE_DATES_INVALID', case=name)
            continue
        enough = len(points) >= protocol['min_observations']
        add('sample', 'PASS' if enough else 'INCONCLUSIVE', None if enough else 'INSUFFICIENT_SAMPLE', len(points), protocol['min_observations'], name)
        if not enough:
            continue
        try:
            total_return = _decimal(evaluation.get('total_return'))
            drawdown = _decimal(evaluation.get('max_drawdown'))
            if total_return < -1 or not 0 <= drawdown <= 1:
                raise ValueError('metric outside mathematical range')
        except (ValueError, InvalidOperation):
            add('metrics', 'INCONCLUSIVE', 'METRIC_UNAVAILABLE_OR_INVALID', case=name)
            continue
        minimum_return = protocol['min_after_cost_return'] if name == 'BASELINE' else protocol['min_stress_return']
        return_pass = total_return >= Decimal(minimum_return)
        drawdown_pass = drawdown <= Decimal(protocol['max_drawdown'])
        add('after_cost_return', 'PASS' if return_pass else 'FAIL', None if return_pass else 'RETURN_BELOW_REGISTERED_MINIMUM', str(total_return), minimum_return, name)
        add('max_drawdown', 'PASS' if drawdown_pass else 'FAIL', None if drawdown_pass else 'DRAWDOWN_EXCEEDS_REGISTERED_MAXIMUM', str(drawdown), protocol['max_drawdown'], name)
        report = arms['candidate'].get('report')
        orders = report.get('orders') if isinstance(report, dict) else None
        valid_orders = isinstance(orders, list) and bool(orders) and all(
            isinstance(order, dict) and type(order.get('quantity')) is int and order['quantity'] > 0
            and type(order.get('filled_quantity')) is int and 0 <= order['filled_quantity'] <= order['quantity']
            for order in orders)
        if not valid_orders:
            add('unfilled_order_fraction', 'INCONCLUSIVE', 'ORDER_EXECUTION_EVIDENCE_MISSING', case=name)
        else:
            # Cancellations with zero remaining quantity still count if unfilled.
            unfilled = sum(o['filled_quantity'] < o['quantity'] for o in orders)
            with localcontext() as context:
                context.prec = 80
                fraction = Decimal(unfilled) / Decimal(len(orders))
                # Compare the rational exactly; rounded display is not the gate.
                passed = Decimal(unfilled) <= Decimal(protocol['max_unfilled_order_fraction']) * len(orders)
            add('unfilled_order_fraction', 'PASS' if passed else 'FAIL', None if passed else 'UNFILLED_ORDER_FRACTION_EXCEEDED', str(fraction), protocol['max_unfilled_order_fraction'], name)
        if name != 'BASELINE':
            executed += 1
            effects = case.get('effect_by_arm')
            effect = effects.get('candidate') if isinstance(effects, dict) else None
            if effect == 'OBSERVED_CHANGE':
                observable += 1
            else:
                add('stress_effect', 'INCONCLUSIVE', 'STRESS_HAS_NO_OBSERVABLE_EFFECT' if effect == 'NO_OBSERVABLE_EFFECT' else 'STRESS_EFFECT_EVIDENCE_MISSING', case=name)
    for name, count, minimum in (
        ('executed_stress_scenarios', executed, protocol['minimum_executed_stress_scenarios']),
        ('observable_stress_scenarios', observable, protocol['minimum_observable_stress_scenarios']),
    ):
        add(name, 'PASS' if count >= minimum else 'INCONCLUSIVE', None if count >= minimum else 'INSUFFICIENT_STRESS_COVERAGE', count, minimum)
    return finish(protocol)
