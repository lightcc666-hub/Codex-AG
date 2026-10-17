"""Preregistered inclusive session folds, mature-label purge and model invariants."""
import copy
from datetime import datetime
import pytest
from apps.api.data import demo_payload
from apps.api import models
from apps.api.walkforward_engine import run_walkforward,evaluate_final_holdout,build_samples
from tests.test_reference_data import reference_payload


def fixture(mode='EXPANDING'):
    rows=demo_payload().model_dump(mode='json')['rows'];axis=sorted({r['date'] for r in rows})
    config=models.ModelExperiment(dataset_id='ds_'+'a'*24,lookback=2,horizon=1,factors=['momentum','volatility'],candidate_alphas=[1.,10.])
    span=lambda a,b:{'start':axis[a],'end':axis[b]}
    fold=lambda name,a,b,c,d,e,f:{'fold_id':name,'train':span(a,b),'validation':span(c,d),'test':span(e,f),'refit_cutoff':axis[e-1]+'T23:59:59.999999+08:00'}
    plan={'id':'synthetic-walk-forward','version':1,'mode':mode,'refit_every_sessions':12,
          'folds':[fold('F1',0,23,26,35,38,47),fold('F2',0 if mode=='EXPANDING' else 12,35,38,47,50,59)],
          'final_holdout':span(66,79),'evaluation_cutoff':axis[59]+'T23:59:59.999999+08:00',
          'final_evaluation_cutoff':axis[79]+'T23:59:59.999999+08:00',
          'embargo':{'label_horizon_sessions':1,'publish_delay_sessions':0}}
    return rows,config,plan,axis


def test_true_expanding_folds_have_hand_counted_purge_and_train_only_scalers():
    rows,config,plan,axis=fixture();result=run_walkforward(rows,config,plan,axis)
    assert result['status']=='COMPLETED' and result['final_holdout']['labels_read'] is False
    first,last=result['folds'];assert [first['partitions'][n]['count'] for n in ('train','validation','test')]==[60,24,24]
    assert [last['partitions'][n]['count'] for n in ('train','validation','test')]==[96,24,24]
    assert result['final_model']['fold_id']=='F2' and result['final_model']['selection']=='LAST_PREREGISTERED_FOLD_NOT_BEST_TEST'
    assert first['training_info_cutoff']<first['selection_info_cutoff']
    for fold in result['folds']:
        train=fold['partitions']['train']['samples'];val=fold['partitions']['validation']['samples']
        chosen,_=models.train_select({'train':train,'validation':val},config)
        assert fold['parameters']==chosen['parameters']
        assert fold['diagnostics']['train_mean']['constant_prediction']==sum(s['label'] for s in train)/len(train)
        assert all(s['label_end']<=fold['definition']['train']['end'] for s in train)
        assert {e['reason_code'] for e in fold['embargo_exclusions']}=={'BOUNDARY_EMBARGO'}
    assert any(s['date']==axis[38] for s in last['partitions']['validation']['samples'])


def test_late_training_label_is_purged_at_train_end_then_matures_later():
    rows,config,plan,axis=fixture();symbol=rows[0]['symbol']
    # A feature atD21 has endpointD23 but its daily-open source arrivesD25.
    for row in rows:
        if row['symbol']==symbol and row['date']==axis[23]:row['available_at']=axis[25]+'T15:05:00+08:00'
    result=run_walkforward(rows,config,plan,axis);first,last=result['folds']
    excluded=[e for e in first['partitions']['train']['exclusions'] if e.get('symbol')==symbol and e['date']==axis[21]]
    assert 'LABEL_NOT_MATURE_AT_CUTOFF' in excluded[0]['reason_codes']
    assert any(s['symbol']==symbol and s['date']==axis[21] for s in last['partitions']['train']['samples'])
    assert all(s['date']!=axis[23] or s['symbol']!=symbol for s in last['partitions']['train']['samples'])


def test_first_fold_test_perturbation_cannot_change_its_parameters_or_alpha():
    rows,config,plan,axis=fixture();original=run_walkforward(rows,config,plan,axis)
    changed=copy.deepcopy(rows)
    for row in changed:
        if axis[38]<=row['date']<=axis[47]:
            for key in ('open','high','low','close'):row[key]=str(float(row[key])*100)
    rerun=run_walkforward(changed,config,plan,axis)
    for key in ('parameters','selected_alpha','candidates'):assert rerun['folds'][0][key]==original['folds'][0][key]
    assert rerun['folds'][0]['partitions']['train']['samples_sha256']==original['folds'][0]['partitions']['train']['samples_sha256']


def test_final_holdout_is_ignored_in_development_and_read_only_in_separate_call():
    rows,config,plan,axis=fixture();original=run_walkforward(rows,config,plan,axis)
    changed=copy.deepcopy(rows)
    for row in changed:
        if row['date']>=axis[66]:
            for key in ('open','high','low','close'):row[key]='NOT_A_VALID_PRICE'
    assert run_walkforward(changed,config,plan,axis)==original
    model=copy.deepcopy(original['final_model'])
    final=evaluate_final_holdout(rows,config,plan,axis,model,evaluation_cutoff=plan['final_evaluation_cutoff'])
    assert final['partition']['count']==36 and final['status']=='COMPLETED'
    assert not final['selection_performed'] and not final['refit_performed'] and model==original['final_model']
    assert all(axis[66]<=s['date']<=axis[77] for s in final['partition']['samples'])


def test_rolling_fixed_training_length_moves_forward_without_global_scaler():
    rows,config,plan,axis=fixture('ROLLING');result=run_walkforward(rows,config,plan,axis)
    assert result['status']=='COMPLETED'
    assert result['folds'][1]['partitions']['train']['count']==66
    assert result['folds'][0]['parameters']['mean']!=result['folds'][1]['parameters']['mean']


def test_future_reference_facts_and_current_universe_backfill_are_explicitly_excluded():
    rows,config,plan,axis=fixture();reference=reference_payload({'rows':rows})
    symbol=rows[0]['symbol'];instrument=next(r for r in reference['instruments'] if r['exchange']+'.'+r['local_code']==symbol)
    instrument['listed_at']=axis[20]
    result=run_walkforward(rows,config,plan,axis,reference=reference)
    exclusions=result['folds'][0]['partitions']['train']['exclusions']
    assert any(e.get('reason_code')=='REFERENCE_OUTSIDE_LISTING' for e in exclusions)
    assert all(s['date']>=axis[22] for s in result['folds'][0]['partitions']['train']['samples'] if s['symbol']==symbol)
    instrument['listed_at']='2000-01-01';instrument['status_history'][0]['available_at']=axis[30]+'T00:00:00+08:00'
    late=run_walkforward(rows,config,plan,axis,reference=reference)
    assert any(e.get('reason_code')=='REFERENCE_NOT_AVAILABLE_AT_FEATURE' for e in late['folds'][0]['partitions']['train']['exclusions'])


@pytest.mark.parametrize('problem',['overlap','gap','cadence','horizon','holdout_time','rolling_length','naive'])
def test_invalid_time_plans_reject_before_fit(problem):
    rows,config,plan,axis=fixture('ROLLING' if problem=='rolling_length' else 'EXPANDING')
    if problem=='overlap':plan['folds'][1]['test']['start']=axis[45]
    elif problem=='gap':plan['folds'][0]['validation']['start']=axis[24]
    elif problem=='cadence':plan['refit_every_sessions']=11
    elif problem=='horizon':plan['embargo']['label_horizon_sessions']=2
    elif problem=='holdout_time':plan['evaluation_cutoff']=axis[66]+'T00:00:00+08:00'
    elif problem=='rolling_length':plan['folds'][1]['train']['start']=axis[13]
    else:plan['evaluation_cutoff']=axis[59]+'T23:59:59'
    with pytest.raises(Exception):run_walkforward(rows,config,plan,axis)

def test_late_label_reference_fact_is_not_fitted_before_its_actual_availability():
    rows,config,plan,axis=fixture();symbol=rows[0]['symbol']
    for row in rows:
        if row['symbol']==symbol and row['date']==axis[23]:row['reference_available_at']=axis[25]+'T15:05:00+08:00'
    result=run_walkforward(rows,config,plan,axis)
    excluded=next(e for e in result['folds'][0]['partitions']['train']['exclusions'] if e['symbol']==symbol and e['date']==axis[21])
    assert 'LABEL_NOT_MATURE_AT_CUTOFF' in excluded['reason_codes']
    assert any(s['symbol']==symbol and s['date']==axis[21] for s in result['folds'][1]['partitions']['train']['samples'])


def test_explicit_missing_adjustment_factor_has_visible_sample_coverage_failures(client,app):
    from tests.test_adjusted_models import adjusted_fixture
    from apps.api.research_views import load_view_context
    from apps.api.research_adjustments import build_adjustment_context
    from apps.api.data import load_rows
    dataset,source,view,dates,spec=adjusted_fixture(client)
    rows,config,plan,axis=fixture();config=config.model_copy(update={'dataset_id':dataset['id'],'research_view_id':view['id']})
    loaded=load_view_context(app.state.var_dir,view['id'],dataset['id']);actual=load_rows(app.state.var_dir,dataset['id'])
    complete=run_walkforward(actual,config,plan,axis,loaded['context'],reference=loaded['context'].reference)
    assert complete['status']=='COMPLETED'
    spec['factors']=[];missing=build_adjustment_context(spec,loaded['action_versions'],loaded['context'].reference)
    blocked=run_walkforward(actual,config,plan,axis,missing,reference=loaded['context'].reference)
    exclusions=blocked['folds'][0]['partitions']['train']['exclusions']
    assert any(e.get('reason_code')=='ADJUSTMENT_FACTOR_UNAVAILABLE' or 'ADJUSTMENT_FACTOR_UNAVAILABLE' in e.get('reason_codes',[]) for e in exclusions)
    assert blocked['folds'][0]['partitions']['train']['count']<complete['folds'][0]['partitions']['train']['count']


def test_final_model_cannot_be_changed_or_select_a_better_test_fold():
    rows,config,plan,axis=fixture();result=run_walkforward(rows,config,plan,axis);model=copy.deepcopy(result['final_model'])
    model['parameters']['intercept']+=1
    with pytest.raises(Exception):evaluate_final_holdout(rows,config,plan,axis,model,evaluation_cutoff=plan['final_evaluation_cutoff'])
    model=copy.deepcopy(result['final_model']);model['fold_id']='F1'
    from apps.api.core import digest
    model['model_sha256']=digest({k:v for k,v in model.items() if k!='model_sha256'})
    with pytest.raises(Exception):evaluate_final_holdout(rows,config,plan,axis,model,evaluation_cutoff=plan['final_evaluation_cutoff'])

def test_builder_cannot_launder_a_future_feature_by_shifting_its_decision_time(monkeypatch):
    rows,config,plan,axis=fixture();original=models.feature_rows
    def incorrect_builder(*args,**kwargs):
        result=original(*args,**kwargs)
        for sample in result[0]:
            from datetime import date,timedelta
            tomorrow=(date.fromisoformat(sample['date'])+timedelta(days=1)).isoformat()
            sample['decision_time']=tomorrow+'T23:59:59.999999+08:00'
            sample['feature_available_at']=tomorrow+'T15:05:00+08:00'
        return result
    monkeypatch.setattr(models,'feature_rows',incorrect_builder)
    result=run_walkforward(rows,config,plan,axis)
    assert result['folds'][0]['partitions']['train']['samples']==[]
    assert any(e.get('reason_code')=='WALKFORWARD_FEATURE_DECISION' for e in result['folds'][0]['partitions']['train']['exclusions'])
