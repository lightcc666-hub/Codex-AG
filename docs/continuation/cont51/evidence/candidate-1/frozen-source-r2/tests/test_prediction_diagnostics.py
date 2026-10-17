from copy import deepcopy
from decimal import Decimal
import pytest
from apps.api.prediction_diagnostics import evaluate_prediction_diagnostics as evaluate, PredictionDiagnosticSpec

SPEC={'group_count':2,'score_direction':'HIGHER_IS_BETTER','minimum_cross_section':3,'minimum_group_size':2,
      'windows':[{'id':'fixed','start':'2025-01-02','end':'2025-01-03'}]}

def fixture():
    rows=[]
    for d,scores in [('2025-01-02',[1,2,3,4]),('2025-01-03',[1,3,2,4])]:
        for symbol,score in zip('ABCD',scores):
            rows.append({'sample_id':d+symbol,'fold_id':'F1','symbol':symbol,'date':d,'score':score,
                         'label':score*2,'label_end':d,'label_available_at':d+'T16:00:00+08:00','mode':'RESEARCH_DIAGNOSTIC'})
    return rows

def run(rows=None,spec=SPEC,**kw):
    return evaluate(fixture() if rows is None else rows,spec,evaluation_cutoff='2025-01-03T17:00:00+08:00',
                    sample_scope='OOS',expected_sessions=['2025-01-02','2025-01-03'],**kw)

def test_independent_four_security_goldens_and_half_migration():
    result=run()
    first=result['daily'][0]
    assert Decimal(first['ic'])==1 and Decimal(first['rank_ic'])==1
    assert Decimal(first['mse'])==Decimal('7.5') and Decimal(first['mae'])==Decimal('2.5')
    assert [Decimal(i['label_mean']) for i in result['groups'][0]['items']]==[Decimal(3),Decimal(7)]
    assert Decimal(result['groups'][0]['high_minus_low_label_mean'])==4
    transition=result['transitions'][0]
    assert transition['common_symbol_count']==4 and transition['retained_count']==2
    assert Decimal(transition['retention_rate'])==Decimal('.5') and Decimal(transition['migration_rate'])==Decimal('.5')
    assert sum(c['count'] for c in transition['cells'])==4
    assert result['rows'][0]['fold_id']=='F1' and result['rows'][0]['label_available_at'].endswith('+08:00')


def test_future_label_is_masked_without_changing_membership_or_denominator():
    rows=fixture();rows[0]['label_available_at']='2025-01-04T01:00:00+08:00';rows[0]['label']=99999
    result=run(rows)
    assert result['rows'][0]['label'] is None and result['coverage']['registered_predictions']==8
    assert result['coverage']['mature_labels']==7 and result['daily'][0]['missing_label_rate']=='0.25'
    assert result['groups'][0]['assignments']==run()['groups'][0]['assignments']
    assert result['groups'][0]['items'][0]['label_mean'] is None
    assert result['groups'][0]['high_minus_low_label_mean'] is None


def test_boundary_ties_do_not_use_symbol_tiebreak_and_permutation_invariant():
    rows=fixture();rows[1]['score']=3
    result=run(rows)
    assert result['groups'][0]['reason']=='TIE_CROSSES_GROUP_BOUNDARY'
    assert result['transitions'][0]['retention_rate'] is None
    assert run(list(reversed(rows)))['groups'][0]==result['groups'][0]
    assert result['daily'][0]['rank_ic'] is not None


@pytest.mark.parametrize('kind',['duplicate_id','duplicate_observation','train','validation','naive','nan'])
def test_bad_identity_or_scope_rejected(kind):
    rows=fixture()
    if kind=='duplicate_id':rows[1]['sample_id']=rows[0]['sample_id']
    elif kind=='duplicate_observation':rows[1]['symbol']=rows[0]['symbol']
    elif kind in ('train','validation'):rows[0]['partition']=kind.upper()
    elif kind=='naive':rows[0]['label_available_at']='2025-01-02T16:00:00'
    else:rows[0]['score']='NaN'
    with pytest.raises(ValueError):run(rows)


def test_absent_protocol_unknown_and_missing_axis_not_skipped():
    assert run(spec=None)['reason']=='NOT_REGISTERED'
    result=evaluate(fixture(),SPEC,evaluation_cutoff='2025-01-04',sample_scope='OOS',expected_sessions=['2025-01-02','2025-01-03','2025-01-04'])
    assert result['daily'][-1]['registered_predictions']==0 and result['daily'][-1]['status']=='UNKNOWN'
    assert result['transitions'][-1]['retention_rate'] is None
    assert result['evaluation_cutoff'].startswith('2025-01-04T23:59:59.999999+08:00')


def test_constant_scores_and_declared_unknown_stay_unknown():
    rows=fixture()
    for row in rows:row['score']=1;row['label_status']='UNKNOWN'
    result=run(rows)
    assert result['status']=='UNKNOWN' and result['coverage']['mature_labels']==0
    assert all(r['label'] is None for r in result['rows'])


@pytest.mark.parametrize('mutation',['overlap','duplicate','bool','reversed'])
def test_protocol_strict_and_fixed_windows(mutation):
    spec=deepcopy(SPEC)
    if mutation=='overlap':spec['windows'].append({'id':'overlap','start':'2025-01-03','end':'2025-01-05'})
    elif mutation=='duplicate':spec['windows'].append({'id':'fixed','start':'2025-01-04','end':'2025-01-05'})
    elif mutation=='bool':spec['group_count']=True
    else:spec['windows'][0]['start']='2025-01-04'
    with pytest.raises(ValueError):PredictionDiagnosticSpec.model_validate(spec)


def test_rank_only_scores_never_claim_same_unit_prediction_error():
    result=run(score_semantics='RANKING_ONLY')
    assert result['daily'][0]['ic'] is not None
    assert result['daily'][0]['mse'] is None and result['daily'][0]['mae'] is None
    assert result['daily'][0]['error_metrics_reason']=='RANKING_SCORE_NOT_PREDICTED_LABEL'


def test_empty_windows_does_not_invent_stability_or_block_daily_diagnostics():
    result=run(spec={**SPEC,'windows':[]})
    assert result['status']=='AVAILABLE_DIAGNOSTIC' and result['windows']==[]
    assert result['window_stability_status']=='UNKNOWN_NO_REGISTERED_WINDOWS'
