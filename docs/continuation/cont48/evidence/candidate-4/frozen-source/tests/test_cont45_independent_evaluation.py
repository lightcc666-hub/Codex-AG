"""Independent preregistered CONT45 goldens, not model-performance evidence."""
from copy import deepcopy
from decimal import Decimal

import pytest

from apps.api.prediction_diagnostics import evaluate_prediction_diagnostics


def protocol():
    return dict(group_count=2, score_direction='HIGHER_IS_BETTER',
                minimum_cross_section=3, minimum_group_size=1,
                windows=[dict(id='fixed', start='2026-01-05', end='2026-01-07')])


def four_security_rows():
    # Day 1: AB high/CD low. Day 2: AC high/BD low. A,D stay; B,C migrate.
    rows = []
    for day, order in [('2026-01-05', 'ABCD'), ('2026-01-06', 'ACBD')]:
        for score, symbol in zip((4, 3, 2, 1), order):
            rows.append(dict(sample_id=f'{day}:{symbol}', date=day, symbol=symbol,
                             score=str(score), label=str(score), label_end=day,
                             label_available_at=day+'T15:00:00+08:00', partition='TEST'))
    return rows


def evaluate(rows, spec=None, **kwargs):
    return evaluate_prediction_diagnostics(rows, protocol() if spec is None else spec,
        evaluation_cutoff='2026-01-07T16:00:00+08:00', sample_scope='TEST',
        expected_sessions=['2026-01-05', '2026-01-06'], **kwargs)


def test_independent_four_security_migration_half_and_perfect_error_zero():
    result = evaluate(four_security_rows())
    for daily in result['daily']:
        assert Decimal(daily['ic']) == Decimal(daily['rank_ic']) == 1
        assert Decimal(daily['mae']) == Decimal(daily['mse']) == 0
    change = result['transitions'][0]
    assert change['common_symbol_count'] == 4 and change['retained_count'] == 2
    assert Decimal(change['retention_rate']) == Decimal(change['migration_rate']) == Decimal('0.5')
    assert sorted(cell['count'] for cell in change['cells']) == [1, 1, 1, 1]
    for group in result['groups']:
        assert [Decimal(item['label_mean']) for item in group['items']] == [Decimal('1.5'), Decimal('3.5')]
        assert Decimal(group['high_minus_low_label_mean']) == 2
    assert result['research_decision'] == 'INCONCLUSIVE' and result['live_authorized'] is False


def test_missing_security_uses_common_three_not_previous_four():
    rows = [r for r in four_security_rows() if not (r['date']=='2026-01-06' and r['symbol']=='D')]
    change = evaluate(rows)['transitions'][0]
    # New lower group is B, upper AC. Only A keeps its group among common ABC.
    assert change['common_symbol_count'] == 3 and change['retained_count'] == 1
    assert abs(Decimal(change['retention_rate']) - Decimal(1)/3) < Decimal('1e-27')


def test_future_label_keeps_registered_denominator_and_score_group():
    rows = four_security_rows()
    rows[0]['label_available_at'] = '2026-01-08T01:00:00+08:00'
    result = evaluate(rows)
    assert result['coverage']['registered_predictions'] == 8
    assert result['coverage']['mature_labels'] == 7
    assert result['daily'][0]['missing_label_count'] == 1
    assert Decimal(result['daily'][0]['missing_label_rate']) == Decimal('.25')
    assert result['groups'][0]['assignments']['A'] == 2
    assert result['rows'][0]['label'] is None


def test_tie_crossing_boundary_is_unknown_without_label_tiebreak():
    rows = four_security_rows()
    rows[1]['score'] = rows[2]['score'] = '2'
    result = evaluate(rows)
    assert result['groups'][0]['status'] == 'UNKNOWN'
    assert result['groups'][0]['assignments'] == {}
    assert result['transitions'][0]['retention_rate'] is None


def test_constant_score_has_no_fabricated_ic_zero():
    rows = four_security_rows()
    for row in rows: row['score'] = '1'
    result = evaluate(rows)
    assert result['status'] == 'UNKNOWN'
    assert all(d['ic'] is None and d['rank_ic'] is None for d in result['daily'])


@pytest.mark.parametrize('mutation', ['train', 'duplicate_sample', 'duplicate_symbol_day', 'nonfinite', 'axis'])
def test_invalid_prediction_inputs_are_rejected(mutation):
    rows = four_security_rows()
    if mutation == 'train': rows[0]['partition'] = 'TRAIN'
    elif mutation == 'duplicate_sample': rows[1]['sample_id'] = rows[0]['sample_id']
    elif mutation == 'duplicate_symbol_day': rows[1]['symbol'] = rows[0]['symbol']
    elif mutation == 'nonfinite': rows[0]['score'] = 'NaN'
    else: rows[0]['date'] = '2026-01-04'
    with pytest.raises(ValueError): evaluate(rows)


def test_absent_protocol_is_unknown_and_does_not_mutate_original_rows():
    rows = four_security_rows(); before = deepcopy(rows)
    result = evaluate_prediction_diagnostics(rows, None, evaluation_cutoff='2026-01-07T16:00:00+08:00', sample_scope='TEST')
    assert result['status'] == 'UNKNOWN' and result['reason'] == 'NOT_REGISTERED'
    assert result['groups'] == [] and result['transitions'] == []
    assert rows == before


@pytest.mark.parametrize('mutation', ['overlap', 'bool_count', 'too_many_groups'])
def test_bad_protocol_or_insufficient_cross_section_never_fabricates_groups(mutation):
    spec = protocol()
    if mutation == 'overlap':
        spec['windows'].append(dict(id='overlap', start='2026-01-06', end='2026-01-08'))
    elif mutation == 'bool_count': spec['group_count'] = True
    else:
        spec['group_count'] = 5
        assert all(g['status']=='UNKNOWN' and g['items']==[] for g in evaluate(four_security_rows(), spec)['groups'])
        return
    with pytest.raises(ValueError): evaluate(four_security_rows(), spec)


def test_adapter_model_predicts_only_test_samples(monkeypatch):
    from apps.api import models, research_evaluation as adapter
    train = dict(date='2026-01-01', symbol='TRAIN', x=[999], label=999)
    test = dict(date='2026-01-05', symbol='TEST', x=[2], label=3)
    class Body:
        max_seconds = 10
    monkeypatch.setattr(models.ModelExperiment, 'model_validate', lambda value: Body())
    monkeypatch.setattr(models, 'feature_rows', lambda *a, **k: ([train, test], [], [], None))
    monkeypatch.setattr(models, 'labelled_splits', lambda *a, **k: ({'train':[train], 'test':[test]}, None))
    observed = []
    def predict(parameters, rows):
        observed.extend(rows)
        return [4 for _ in rows]
    monkeypatch.setattr(models, 'predict_values', predict)
    value, dates = adapter._model_predictions(dict(config={}, adjustment_context=None, rows=[], session_dates=[]), dict(parameters={}))
    assert observed == [[2]]
    assert len(value) == 1 and value[0]['symbol'] == 'TEST' and value[0]['split'] == 'TEST'


@pytest.mark.parametrize('cutoff', ['2026-01-07', '2026-01-07T16:00:00'])
def test_public_proposal_requires_explicit_timezone(cutoff):
    from apps.api.research_evaluation import EvaluationInput
    with pytest.raises(ValueError):
        EvaluationInput.model_validate(dict(family='MODEL', source_id='x', evaluation_cutoff=cutoff))


def test_shared_ledger_keeps_independent_fifo_442_and_source_unchanged():
    from apps.api.research_evaluation import _ledger_view
    from test_cont43_independent_positions import ledger_fixture
    report, flows = ledger_fixture(); before = deepcopy(report)
    view = _ledger_view(report, flows, None)
    assert view['fee_basis'] == 'AFTER_COST'
    assert view['declared_metrics']['config'] is None
    assert all(m['value'] is None and m['reason'] == 'NOT_REGISTERED' for m in view['declared_metrics']['metrics'].values())
    assert Decimal(view['positions']['closed_cycles'][0]['total_pnl_cny']) == 442
    assert view['benchmark']['market_qualification'] == 'UNKNOWN'
    assert report == before


def test_derived_bundle_offline_external_anchor_and_deleted_governance(client,app,monkeypatch):
    import json
    import sqlite3
    from apps.api.core import digest
    from apps.api.research_evaluation import verify_value
    from test_cont44_independent_replay import published_rule
    from test_portfolio_research import ok
    original=published_rule(client,app)
    body={'family':'RULE_BASELINE','source_id':original['bundle']['identifier'],
          'evaluation_cutoff':'2026-01-07T16:00:00+08:00'}
    envelope=ok(client,'/research-evaluations/bundle',body)
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3,'connect',lambda *a,**k: (_ for _ in ()).throw(AssertionError('offline opened SQLite')))
        result=verify_value(envelope,envelope['bundle_sha256'])
    assert result['status']=='EXACT',json.dumps(result,ensure_ascii=False,sort_keys=True)
    assert result['live_authorized'] is False and result['promotion_authorized'] is False
    forged=deepcopy(envelope)
    del forged['bundle']['source_envelope']['bundle']['governance_snapshot']
    # Mirrors alone are not authority; preserve original externally retained anchor.
    assert verify_value(forged,envelope['bundle_sha256'])['status']=='REJECTED'
    value=deepcopy(envelope['bundle']);value['result']['metric_views'][0]['legacy_metrics']['total_return']=42
    forged={'bundle':value,'bundle_sha256':digest(value),'canonical_bundle_json':json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)}
    assert verify_value(forged,envelope['bundle_sha256'])['status']=='REJECTED'
    # Even a caller intentionally anchors a different aggregate, real recomputation differs.
    assert verify_value(forged,forged['bundle_sha256'])['status']=='DIFFERENT'


def test_walkforward_missing_middle_session_retains_axis_and_cutoff():
    from apps.api.research_evaluation import derive
    rows=four_security_rows()
    for row in rows:
        if row['date']=='2026-01-06':
            row['date']='2026-01-07';row['sample_id']=row['sample_id'].replace('01-06','01-07')
            row['label_end']='2026-01-07';row['label_available_at']='2026-01-08T10:00:00+08:00'
        row['split']='OOS';row.pop('partition')
    inner={'inputs':{'portfolio':None,'session_dates':['2026-01-05','2026-01-06','2026-01-07'],
                     'plan':{'evaluation_cutoff':'2026-01-07T16:00:00+08:00','folds':[{'test':{'start':'2026-01-05','end':'2026-01-07'}}]}},
           'expected':{'training':{'folds':[{'fold_id':'one','predictions':rows}]}}}
    source={'family':'WALKFORWARD','identifier':'wf-qa','scope':'DEVELOPMENT','inputs':{'envelope':{'bundle':inner}},
            'expected':{},'inputs_sha256':'1'*64,'expected_sha256':'2'*64,'governance_sha256':'3'*64}
    result=derive(source,{'family':'WALKFORWARD','source_id':'wf-qa','evaluation_cutoff':'2026-01-09T16:00:00+08:00','prediction_spec':protocol()})
    diagnostics=result['prediction_diagnostics']
    assert diagnostics['coverage']['expected_sessions']==3 and len(diagnostics['transitions'])==2
    assert all(t['retention_rate'] is None for t in diagnostics['transitions'])
    assert diagnostics['coverage']['mature_labels']==4
    assert result['metric_views']==[]


def test_export_budget_counts_complete_verify_wrapper_not_envelope_only(monkeypatch):
    import json
    from fastapi import HTTPException
    from apps.api import research_evaluation as adapter
    from apps.api.core import digest
    # Scale the same bounded function to 4 KiB to isolate wrapper overhead without large disk artifacts.
    limit=4096;monkeypatch.setattr(adapter.unified_replay,'LIMIT',limit)
    body=adapter.EvaluationInput(family='RULE_BASELINE',source_id='bounded-fixture',evaluation_cutoff='2026-01-07T16:00:00+08:00')
    def make(n):
        value={'schema_version':adapter.VERSION,'source_envelope':{'bundle':{}},'proposal':body.model_dump(mode='json'),
               'result':{'padding':'x'*n},'strategy_history':None}
        return {'bundle':value,'bundle_sha256':digest(value),'canonical_bundle_json':json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)}
    size=lambda v:len(json.dumps(v,ensure_ascii=False,allow_nan=False).encode())
    n=next(n for n in range(limit) if size(make(n))<=limit<size({'envelope':make(n),'expected_sha256':make(n)['bundle_sha256']}))
    envelope=make(n);adapter.unified_replay.bounded(envelope)
    monkeypatch.setattr(adapter,'_source',lambda *a:({'bundle':{}},None))
    monkeypatch.setattr(adapter,'derive',lambda *a:{'padding':'x'*n})
    with pytest.raises(HTTPException) as exc:adapter.bundle(body,None)
    assert exc.value.status_code==413 and exc.value.detail['code']=='EVALUATION_BUNDLE_LIMIT'


def test_larger_verify_budget_does_not_grant_viewer_post_authority(client,app):
    import uuid
    # Permissions run before size reading; small input suffices to establish identical policy.
    for route in ('/reconstruction/verify','/research-evaluations/verify','/research-strategy-versions/verify'):
        response=client.post('/api/v1'+route,json={},headers={'Authorization':'Bearer '+app.state.tokens['viewer'],'Idempotency-Key':str(uuid.uuid4())})
        assert response.status_code==403 and response.json()['error']['code']=='FORBIDDEN'
