"""Derived, explicitly post-hoc views of already published research.

Original reports are never rewritten. Offline verification first reconstructs the
source, then recomputes this view; uploaded aggregate performance is not authority.
"""
from __future__ import annotations
import copy
import hashlib
import json
from datetime import datetime
from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from .core import database, digest
from .admission import coordinated_mutation
from .change_impact_core import canonical_digest as normalized_digest
from . import unified_replay
from .replay_exports import Family, export as export_source
from .research_metrics import MetricsSpec, evaluate_research_metrics
from .prediction_diagnostics import PredictionDiagnosticSpec, evaluate_prediction_diagnostics

router = APIRouter()
VERSION = 'shared-research-evaluation-v1'
LIMITATIONS = ['POST_HOC_DIAGNOSTIC_NOT_PREREGISTRATION', 'SYNTHETIC_SOFTWARE_ONLY',
              'LABEL_GROUPS_NOT_TRADABLE_RETURNS', 'ACCOUNTING_NOT_CAUSAL_EFFECT',
              'MARKET_BENCHMARK_QUALIFICATION_UNKNOWN', 'NO_AUTOMATIC_PROMOTION']


class EvaluationInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    family: Family
    source_id: str = Field(min_length=1, max_length=200)
    scope: Literal['DEVELOPMENT'] = 'DEVELOPMENT'
    strategy_version_id: str | None = Field(default=None, pattern=r'^pf_research_strategy_version_[a-f0-9]{24}$')
    metrics_spec: MetricsSpec | None = None
    prediction_spec: PredictionDiagnosticSpec | None = None
    evaluation_cutoff: datetime

    @field_validator('evaluation_cutoff')
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('evaluation_cutoff requires explicit timezone')
        return value


def unknown(reason):
    return {'status': 'UNKNOWN', 'reason': reason, 'value': None}


@router.get('/research-evaluations/capabilities')
def capabilities():
    return {'schema_version': VERSION, 'families': [
        {'family': key, 'label': value[0], 'source_list_path': '/research-evaluations/sources?family='+key,
         'scope': 'DEVELOPMENT', 'numerical_scope': value[1]} for key, value in unified_replay.FAMILIES.items()],
        'protocol_semantics': 'POST_HOC_DIAGNOSTIC', 'max_bundle_bytes': unified_replay.LIMIT,
        'limitations': LIMITATIONS, 'promotion_authorized': False, 'live_authorized': False}


@router.get('/research-evaluations/sources')
def sources(family: Family, request: Request):
    var = request.app.state.var_dir
    with database(var) as c:
        if family == 'RULE_BASELINE':
            rows = c.execute('SELECT id,name,status FROM experiments ORDER BY created_at DESC LIMIT 200').fetchall()
            items = [dict(id=r['id'], label=r['name'], status=r['status']) for r in rows]
        elif family == 'MODEL':
            rows = c.execute('SELECT id,metadata FROM model_experiments ORDER BY created_at DESC LIMIT 200').fetchall()
            items = [dict(id=r['id'], label=json.loads(r['metadata']).get('config', {}).get('name', r['id']),
                          status=json.loads(r['metadata']).get('status', 'UNKNOWN')) for r in rows]
        else:
            kind = {'PORTFOLIO': 'target', 'COMPARISON': 'comparison', 'WALKFORWARD': 'wf_plan',
                    'PERIOD_REPORT': 'research_period_report'}[family]
            rows = c.execute('SELECT id FROM portfolio_objects WHERE kind=? ORDER BY created_at DESC,id LIMIT 200', (kind,)).fetchall()
            items = [dict(id=r['id'], label=r['id'], status='REGISTERED_SOURCE_CHECK_REQUIRED') for r in rows]
    return {'items': items, 'family': family, 'selection_does_not_assert_published_or_eligible': True}


def _model_predictions(inputs, expected):
    from . import models as m
    from .research_training_replay import _adjustment_context
    import time
    body = m.ModelExperiment.model_validate(inputs['config'])
    context = _adjustment_context(inputs['adjustment_context'], inputs['reference']) if inputs['adjustment_context'] else None
    records, dates, observed, _ = m.feature_rows(inputs['rows'], body, time.monotonic()+body.max_seconds,
                                               session_dates=inputs['session_dates'], adjustment_context=context)
    splits, _ = m.labelled_splits(records, dates, observed, body, context)
    samples = splits['test']
    scores = m.predict_values(expected['parameters'], [p['x'] for p in samples]) if samples else []
    rows = [{**p, 'sample_id': p.get('sample_id', digest({'date': p['date'], 'symbol': p['symbol'], 'scope': 'TEST'})),
             'score': str(float(score)), 'label': str(p['label']), 'split': 'TEST'} for p, score in zip(samples, scores)]
    return rows, dates


def _wf_predictions(training):
    return [{**p, 'fold_id': fold['fold_id'], 'split': 'OOS'}
            for fold in training.get('folds', []) for p in fold.get('predictions', [])]


def _ledger_view(report, flows, spec, *, start=None, end=None, benchmark=None, cost_policy=None):
    from .portfolio_evaluation import evaluate_portfolio
    from .report_analysis import aggregate, trading_summary
    from .position_cycles import position_cycles
    evaluation = evaluate_portfolio(report, flow_version=flows)
    points = evaluation['unit_nav_points']
    dates = [p['date'] for p in points if (start is None or p['date'] >= start) and (end is None or p['date'] <= end)]
    selected = [p for p in points if p['date'] in dates]
    exact = evaluation['status'] == 'EXACT' and evaluation['strict_drawdown_eligible']
    subset = {**evaluation, 'unit_nav_points': selected}
    reference = None
    if benchmark is not None:
        other = evaluate_portfolio(benchmark, flow_version=flows)
        if other['status'] == 'EXACT' and other['strict_drawdown_eligible']:
            reference = [p for p in other['unit_nav_points'] if p['date'] in dates]
    result = {'layer': 'EXACT_CENT_LEDGER', 'status': evaluation['status'],
              'evaluator_version': evaluation['evaluator_version'], 'fee_basis': 'AFTER_COST',
              'return_units': 'DECIMAL_RATIO', 'money_units': 'CNY_DECIMAL_STRING',
              'frequency': 'DAILY_SESSION', 'sample_days': len(dates),
              'interval_start': dates[0] if dates else start, 'interval_end': dates[-1] if dates else end,
              'return': aggregate(points, dates, exact=exact, definition='OFFICIAL_AFTER_COST_SEGMENTED_TWR'),
              'declared_metrics': evaluate_research_metrics(subset, spec, reference),
              'benchmark': {'status': 'SAME_SOURCE_CONTROL' if reference is not None else 'UNKNOWN',
                            'market_qualification': 'UNKNOWN', 'kind': 'EQUAL_WEIGHT_CONTROL' if reference is not None else None},
              'warnings': evaluation.get('warnings', [])}
    if dates and report.get('valuation_checkpoints'):
        result['trading'] = trading_summary(report, dates[0], dates[-1], exact)
        result['positions'] = position_cycles(report, flows, start_date=dates[0], end_date=dates[-1], cost_policy=cost_policy)
    else:
        result['trading'] = unknown('NO_EXACT_LEDGER_SESSION_AXIS')
        result['positions'] = unknown('NO_EXACT_LEDGER_SESSION_AXIS')
    return result


def derive(source, proposal, strategy_history=None):
    """Pure projection of a verified/published source, never its database records."""
    body = proposal if isinstance(proposal, EvaluationInput) else EvaluationInput.model_validate(proposal)
    if (source['family'], source['identifier'], source['scope']) != (body.family, body.source_id, body.scope):
        raise ValueError('EVALUATION_SOURCE_SUBJECT_MISMATCH')
    strategy_facts = None
    if body.strategy_version_id is not None:
        from .research_strategy_governance import verify_strategy_history
        if strategy_history is None: raise ValueError('STRATEGY_HISTORY_REQUIRED')
        snapshot = strategy_history['snapshot']
        version = snapshot['version']; manifest = version['content']['manifest']
        if version['id'] != body.strategy_version_id or (manifest['family'], manifest['source_id'], manifest['component_scope']) != (body.family, body.source_id, body.scope):
            raise ValueError('STRATEGY_SOURCE_BINDING')
        strategy_facts = verify_strategy_history(snapshot, strategy_history['sha256'])
        if strategy_facts['status'] != 'VERIFIED' or snapshot['historical_state'] != 'RESEARCH_USE_APPROVED':
            raise ValueError('STRATEGY_HISTORICAL_APPROVAL_REQUIRED')
        binding = version['content'].get('change_control_binding')
        if binding is not None:
            projection = {'subject_id': manifest['parent_version_id'], 'type': body.family, 'id': body.source_id,
                          'component_resolution_version': 3, 'components': manifest['components']}
            allowed = {'object': {'type': body.family, 'id': body.source_id, 'sha256': normalized_digest(projection)},
                       'action': 'DEVELOPMENT_RESEARCH_USE'}
            if body.scope != 'DEVELOPMENT' or binding['objects_actions'] != [allowed]:
                raise ValueError('STRATEGY_CHANGE_SCOPE_ACTION_DENIED')
    elif strategy_history is not None:
        raise ValueError('UNBOUND_STRATEGY_HISTORY')
    family = body.family; inputs = source['inputs']; expected = source['expected']
    views = []; predictions = []; sample_scope = 'UNKNOWN'; sessions = None
    cutoff = body.evaluation_cutoff.isoformat(); prediction_reason = None
    spec = body.metrics_spec.model_dump(mode='json') if body.metrics_spec else None
    if family == 'RULE_BASELINE':
        for name, report in sorted(expected.items()):
            views.append({'arm': name, 'layer': 'LEGACY_RULE_SIMULATION', 'status': 'LEGACY_DIAGNOSTIC',
                          'legacy_metrics': report['metrics'], 'declared_metrics': unknown('NO_AUTHORITATIVE_CENT_LEDGER'),
                          'definitions': {'win_rate': 'POSITIVE_RETURN_DAYS_NOT_CLOSED_POSITIONS',
                                          'turnover': 'LEGACY_HALF_FACTOR_NOT_LEDGER_GROSS_TURNOVER'},
                          'benchmark': {'market_qualification': 'UNKNOWN'}})
        prediction_reason = 'RULE_RANKING_HAS_NO_REGISTERED_MATURE_LABEL_CONTRACT'
    elif family == 'MODEL':
        views.append({'arm': 'test', 'layer': 'HELD_OUT_PREDICTION', 'status': 'DIAGNOSTIC_ONLY',
                      'prediction_metrics': expected['test'], 'declared_metrics': unknown('PREDICTION_NOT_PORTFOLIO'),
                      'return_units': 'LOG_RETURN_LABEL_BEFORE_TRADING_COSTS',
                      'benchmark': {'kind': 'TRAINING_MEAN_PREDICTION', 'metrics': expected['baseline']['test'], 'market_qualification': 'UNKNOWN'}})
        predictions, model_dates = _model_predictions(inputs, expected); sample_scope = 'TEST'
        partition = expected['split_protocol']['partitions']['test']
        sessions = [d for d in model_dates if partition['start_date'] <= d <= partition['end_date']]
    elif family == 'PORTFOLIO':
        views.append({'arm': 'candidate', **_ledger_view(expected, inputs['flows'], spec)})
        prediction_reason = 'FROZEN_TARGET_EXPORT_HAS_NO_LABEL_MATURITY_CONTRACT'
    elif family == 'COMPARISON':
        arms = {a['arm_id']: a for a in expected['arms']}
        control = next((a['report'] for a in expected['arms'] if a.get('role') == 'TRADABLE_CONTROL' and a.get('status') == 'COMPLETED'), None)
        for name, arm in sorted(arms.items()):
            if arm.get('status') != 'COMPLETED':
                views.append({'arm': name, 'layer': 'EXACT_CENT_LEDGER', **unknown('SOURCE_ARM_NOT_COMPLETED')}); continue
            views.append({'arm': name, **_ledger_view(arm['report'], inputs['flows'], spec, benchmark=control)})
        prediction_reason = 'FROZEN_PREDICTION_BATCH_HAS_NO_MATURE_LABELS_OR_TIME_STABILITY_PROTOCOL'
    else:
        inner = inputs['envelope']['bundle']
        if family == 'PERIOD_REPORT':
            training_bundle = inner['training_envelope']['bundle']; content = inner['report']['content']
            start, end = content['interval_start'], content['interval_end']
            # Respect the original report's observation cutoff, not user later knowledge.
            from zoneinfo import ZoneInfo
            policy = inner['policy']['content'] if 'content' in inner['policy'] else inner['policy']
            fixed = datetime.fromisoformat(end+'T'+policy['valuation_cutoff']).replace(tzinfo=ZoneInfo('Asia/Shanghai'))
            cutoff = min(body.evaluation_cutoff, fixed).isoformat()
            names = [content['report_input']['arm']]; cost_policy = policy.get('cost_policy')
        else:
            training_bundle = inner; start = end = None; names = sorted(inner['expected'].get('arms', {})); cost_policy = None
            fixed = datetime.fromisoformat(training_bundle['inputs']['plan']['evaluation_cutoff'])
            cutoff = min(body.evaluation_cutoff, fixed).isoformat()
        sections = training_bundle['expected']; arms = sections.get('arms', {}); portfolio = training_bundle['inputs']['portfolio']
        flows = portfolio['flow_version'] if portfolio else None
        control = arms.get('equal_weight', {}).get('report')
        for name in names:
            if arms[name].get('report') is None:
                views.append({'arm': name, 'layer': 'PREDICTION_ONLY', **unknown('NO_REGISTERED_PORTFOLIO')})
            else:
                views.append({'arm': name, **_ledger_view(arms[name]['report'], flows, spec, start=start, end=end,
                                                       benchmark=control, cost_policy=cost_policy)})
        predictions = _wf_predictions(sections['training'])
        if start is not None: predictions = [p for p in predictions if start <= p['date'] <= end]
        sample_scope = 'OOS'
        folds = training_bundle['inputs']['plan']['folds']
        sessions = [d for d in training_bundle['inputs']['session_dates']
                    if any(f['test']['start'] <= d <= f['test']['end'] for f in folds)
                    and (start is None or start <= d <= end)]
    diagnostics = unknown(prediction_reason) if prediction_reason else evaluate_prediction_diagnostics(
        predictions, body.prediction_spec, evaluation_cutoff=cutoff, expected_sessions=sessions,
        source={'family': family, 'source_id': body.source_id, 'inputs_sha256': source['inputs_sha256']},
        sample_scope=sample_scope, label_definition='MODEL_LOG_RETURN_BEFORE_TRADING_COSTS')
    return {'schema_version': VERSION, 'identity': {'family': family, 'source_id': body.source_id,
                'scope': body.scope, 'source_result_sha256': source['expected_sha256'], 'inputs_sha256': source['inputs_sha256'],
                'evaluator_version': VERSION, 'protocol_sha256': digest(body.model_dump(mode='json'))},
            'protocol_semantics': 'POST_HOC_DIAGNOSTIC', 'effective_prediction_cutoff': cutoff,
            'metric_views': views, 'prediction_diagnostics': diagnostics,
            'governance': {'source_snapshot_sha256': source['governance_sha256'], 'promotion_authorized': False,
                           'live_authorized': False, 'real_benchmark_qualification': 'UNKNOWN',
                           'research_strategy_history': strategy_facts},
            'prediction_population': {'definition': 'PUBLISHED_LABELLED_TEST_OR_OOS_DIAGNOSTIC_ROWS_NOT_ALL_TRADABLE_PREDICTIONS',
                                      'exclusion_coverage': expected.get('excluded_samples') if family == 'MODEL' else
                                          [{k: fold.get(k) for k in ('fold_id', 'partitions', 'embargo_exclusions', 'insufficient_partitions')} for fold in sections['training'].get('folds', [])] if family in ('WALKFORWARD', 'PERIOD_REPORT') else None},
            'limitations': LIMITATIONS}


@coordinated_mutation
def _source(body, request):
    from .core import require_running
    from .research_strategy_governance import require_usage_eligible, export_strategy_history
    # One coordinator/transaction prevents a local revocation between check and capture.
    with database(request.app.state.var_dir):
        history = None
        if body.strategy_version_id:
            require_running(request.app.state.var_dir)
            history = export_strategy_history(request.app.state.var_dir, body.strategy_version_id)
            version = history['snapshot']['version']['content']
            if version.get('change_control_binding') is not None:
                manifest = version['manifest']
                if (manifest['family'], manifest['source_id'], manifest['component_scope']) != (body.family, body.source_id, body.scope):
                    raise ValueError('STRATEGY_SOURCE_BINDING')
                projection = {'subject_id': manifest['parent_version_id'], 'type': body.family, 'id': body.source_id,
                              'component_resolution_version': 3, 'components': manifest['components']}
                reference = {'type': body.family, 'id': body.source_id, 'sha256': normalized_digest(projection)}
                require_usage_eligible(request.app.state.var_dir, body.strategy_version_id,
                                       object_ref=reference, action='DEVELOPMENT_RESEARCH_USE')
            else:
                require_usage_eligible(request.app.state.var_dir, body.strategy_version_id)
        source = export_source(body.family, body.source_id, request, scope=body.scope)
    return source, history


@router.post('/research-evaluations/preview')
def preview(body: EvaluationInput, request: Request):
    try:
        source, history = _source(body, request)
        return derive(source['bundle'], body, history)
    except ValueError as exc:
        raise HTTPException(422, {'code': 'EVALUATION_INPUT_INVALID', 'message': str(exc)})


@router.post('/research-evaluations/bundle')
def bundle(body: EvaluationInput, request: Request):
    source, history = _source(body, request)
    try:
        derived = derive(source['bundle'], body, history)
    except ValueError as exc:
        raise HTTPException(422, {'code': 'EVALUATION_INPUT_INVALID', 'message': str(exc)})
    value = {'schema_version': VERSION, 'source_envelope': source, 'proposal': body.model_dump(mode='json'),
             'result': derived, 'strategy_history': history}
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    result = {'bundle': value, 'bundle_sha256': digest(value), 'canonical_bundle_json': canonical}
    try:
        unified_replay.bounded({'envelope': result, 'expected_sha256': result['bundle_sha256']})
    except ValueError:
        raise HTTPException(413, {'code': 'EVALUATION_BUNDLE_LIMIT', 'message': '完整核验请求超过16 MiB或结构预算'})
    return result


class VerifyInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    envelope: dict
    expected_sha256: str = Field(pattern='^[a-f0-9]{64}$')


def verify_value(envelope, expected_sha256):
    base = {'schema_version': VERSION, 'live_authorized': False, 'promotion_authorized': False,
            'whole_experiment_reconstructed': False, 'research_decision': 'INCONCLUSIVE', 'limitations': LIMITATIONS,
            'numerical': {'status': 'NOT_RUN'}, 'governance': {'status': 'NOT_RUN'}}
    def result(status, category, **extra): return {**base, 'status': status, 'difference_category': category, **extra}
    try:
        unified_replay.bounded(envelope)
        raw = envelope['canonical_bundle_json']; value = json.loads(raw)
        if hashlib.sha256(raw.encode()).hexdigest() != expected_sha256 or digest(value) != expected_sha256 or envelope['bundle_sha256'] != expected_sha256 or not unified_replay.transport_equivalent(value, envelope['bundle']):
            return result('REJECTED', 'BUNDLE_INTEGRITY_ERROR')
        if set(value) != {'schema_version', 'source_envelope', 'proposal', 'result', 'strategy_history'} or value['schema_version'] != VERSION:
            return result('REJECTED', 'UNSUPPORTED_SCHEMA')
        source = value['source_envelope']
        checked = unified_replay.verify(source, source['bundle_sha256'])
        base.update(numerical=checked['numerical'], governance=checked['governance'])
        if checked['status'] != 'EXACT': return result(checked['status'], checked['difference_category'])
        restored = json.loads(source['canonical_bundle_json']) if 'canonical_bundle_json' in source else source['bundle']
        actual = derive(restored, value['proposal'], value['strategy_history'])
        from .research_training_replay import _differences
        differences = _differences(value['result'], actual)
        return result('DIFFERENT' if differences else 'EXACT', 'DERIVED_METRIC_DIFFERENCE' if differences else 'NO_DIFFERENCE',
                      differences=differences, actual_sha256=digest(actual))
    except (ValueError, KeyError, TypeError, ArithmeticError, AttributeError, HTTPException):
        return result('REJECTED', 'MALFORMED_OR_UNSUPPORTED_BUNDLE')


@router.post('/research-evaluations/verify')
def verify(body: VerifyInput):
    return verify_value(body.envelope, body.expected_sha256)
