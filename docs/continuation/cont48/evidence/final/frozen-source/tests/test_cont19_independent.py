"""Independent bounded screen and development reconstruction probes."""
import copy
import pytest
from apps.api.core import digest


def gate_fixture():
    from apps.api.research_stress import CASES
    # Hand-defined trusted evaluator outputs isolate exact decision arithmetic;
    # these dictionaries are not claimed to be observed investment outcomes.
    evaluation={'status':'EXACT','strict_drawdown_eligible':True,'total_return':'0.10','max_drawdown':'0.20',
                'unit_nav_points':[{'date':'2025-01-02'},{'date':'2025-01-03'}]}
    arm={'status':'COMPLETED','evaluation':evaluation,'report':{'orders':[{'quantity':100,'filled_quantity':100}]}}
    stress={'spec':{'fixture':'independent'},'spec_sha256':digest({'fixture':'independent'}),
            'cases':[{'case':case,'status':'COMPLETED','arms':{name:copy.deepcopy(arm) for name in ('candidate','equal_weight','cash')},
                      'effect_by_arm':{'candidate':'BASELINE' if case=='BASELINE' else 'OBSERVED_CHANGE'}} for case in CASES]}
    spec={'scope':'SOFTWARE_RESEARCH_SCREEN','min_observations':2,'max_drawdown':'0.20','min_after_cost_return':'0.10',
          'min_stress_return':'0.10','minimum_executed_stress_scenarios':6,'minimum_observable_stress_scenarios':6,
          'max_unfilled_order_fraction':'0','max_candidate_fit_budget':4}
    return stress,spec


def gate(stress,spec,**kwargs):
    from apps.api.research_gate import evaluate_research_gate
    return evaluate_research_gate(stress,spec,candidate_fit_budget=kwargs.pop('candidate_fit_budget',4),
        access_state_at_reservation=kwargs.pop('access_state_at_reservation',{'prior_exposure_detected':False,'external_history_verified':False}),**kwargs)


def test_exact_threshold_pass_is_never_overall_strategy_or_live_acceptance():
    stress,spec=gate_fixture();value=gate(stress,spec)
    assert value['threshold_screen']=='PASS'
    assert value['research_decision']=='INCONCLUSIVE'
    assert value['strategy_evidence_decision']=='INCONCLUSIVE'
    assert value['live_permission'] is False and value['promotion_authorized'] is False


@pytest.mark.parametrize('field,number',[('total_return','0.099999999999999999999'),('max_drawdown','0.200000000000000000001')])
def test_one_decimal_unit_beyond_boundary_fails_even_with_missing_other_evidence(field,number):
    stress,spec=gate_fixture()
    stress['cases'][0]['arms']['candidate']['evaluation'][field]=number
    stress['cases'][-1]['status']='FAILED'
    value=gate(stress,spec)
    assert value['threshold_screen']=='FAIL'
    assert value['research_decision']=='FAIL'


@pytest.mark.parametrize('problem',['missing','duplicate','not_applicable','no_effect','approximate','short_sample','nan'])
def test_missing_or_ineffective_required_stress_never_passes(problem):
    stress,spec=gate_fixture();case=stress['cases'][-1]
    if problem=='missing':stress['cases'].pop()
    elif problem=='duplicate':case['case']='BASELINE'
    elif problem=='not_applicable':case['status']='NOT_APPLICABLE'
    elif problem=='no_effect':case['effect_by_arm']['candidate']='NO_OBSERVABLE_EFFECT'
    elif problem=='approximate':case['arms']['equal_weight']['evaluation']['status']='APPROXIMATE'
    elif problem=='short_sample':case['arms']['candidate']['evaluation']['unit_nav_points'].pop()
    else:case['arms']['candidate']['evaluation']['total_return']='NaN'
    assert gate(stress,spec)['threshold_screen']=='INCONCLUSIVE'


def test_cancelled_unfilled_quantity_is_not_erased_and_fit_budget_is_enforced():
    stress,spec=gate_fixture()
    stress['cases'][0]['arms']['candidate']['report']['orders'][0].update(filled_quantity=0,remaining_quantity=0,status='CANCELLED_REBALANCE')
    value=gate(stress,spec)
    assert value['threshold_screen']=='FAIL' and 'UNFILLED_ORDER_FRACTION_EXCEEDED' in value['reason_codes']
    stress,spec=gate_fixture()
    assert gate(stress,spec,candidate_fit_budget=5)['threshold_screen']=='FAIL'


def training_fixture():
    from tests.test_cont15_independent import golden
    from tests.test_reference_data import reference_payload
    from apps.api.research_training_replay import reconstruct_development,freeze_training_bundle
    rows,model,plan,axis=golden()
    from datetime import date,timedelta
    business=[];day=date(2025,1,1)
    while len(business)<len(axis):
        if day.weekday()<5:business.append(day.isoformat())
        day+=timedelta(days=1)
    mapping=dict(zip(axis,business))
    def remap(value):
        if isinstance(value,dict):return {k:remap(v) for k,v in value.items()}
        if isinstance(value,list):return [remap(v) for v in value]
        if isinstance(value,str) and value[:10] in mapping:return mapping[value[:10]]+value[10:]
        return value
    rows,plan,axis=remap(rows),remap(plan),business
    rows=[r for r in rows if r['date']<=plan['folds'][-1]['test']['end']]
    # Actual chronological synthetic rows, fit configuration and complete axis.
    # Build the same explicit reference contract used by dataset import fixtures.
    reference=reference_payload({'rows':rows+[{**rows[-1],'date':axis[-1]}],'source':'independent-synthetic'})
    inputs={'rows':rows,'model_config':model.model_dump(mode='json'),'plan':plan,'session_dates':axis,'reference':reference,
            'adjustment_context':None,'uncertainty':{'method':'PAIRED_CIRCULAR_MOVING_BLOCK','block_length':2,'repetitions':50,'seed':7,'confidence':'0.95','minimum_sessions':20},
            'portfolio':None,'metrics':None,'stress':None,'max_seconds':30}
    expected=reconstruct_development(inputs)
    return freeze_training_bundle(inputs,expected,identity={'fixed':'independent'},environment={'fixed':'independent'},provenance={'synthetic':True})


def replay(packet,anchor=None):
    from apps.api.research_training_replay import replay_training_bundle
    return replay_training_bundle(packet,expected_sha256=anchor or packet['bundle_sha256'],current_identity={'fixed':'independent'},current_environment={'fixed':'independent'})


def test_reconstruction_calls_actual_trainer_and_never_uses_expected_coefficients(monkeypatch):
    from apps.api import research_training_replay as module
    packet=training_fixture();original=module.run_walkforward;calls=[]
    def observed(*args,**kwargs):calls.append(True);return original(*args,**kwargs)
    monkeypatch.setattr(module,'run_walkforward',observed)
    result=replay(packet)
    assert result['status']=='EXACT' and calls==[True]
    assert result['checks']['fitted_folds']==2
    packet['bundle']['expected']['training']['folds'][0]['parameters']['intercept']+=1
    packet['bundle']['expected_sha256']=digest(packet['bundle']['expected']);packet['bundle_sha256']=digest(packet['bundle'])
    changed=replay(packet)
    assert changed['status']=='DIFFERENT' and changed['difference_category']=='SUBSTANTIVE_LOGIC_DIFFERENCE'


def test_training_bundle_external_anchor_and_final_rows_are_not_bypassed():
    packet=training_fixture();anchor=packet['bundle_sha256']
    row=copy.deepcopy(packet['bundle']['inputs']['rows'][-1]);row['date']=packet['bundle']['inputs']['plan']['final_holdout']['start']
    packet['bundle']['inputs']['rows'].append(row)
    packet['bundle']['input_sha256']=digest(packet['bundle']['inputs']);packet['bundle_sha256']=digest(packet['bundle'])
    assert replay(packet,anchor)['difference_category']=='BUNDLE_INTEGRITY_ERROR'
    assert replay(packet)['status']=='REJECTED'


def test_full_final_replay_uses_retrained_last_fold_and_reports_exact_model_difference(monkeypatch):
    from tests.test_research_training_replay import full_inputs
    from apps.api import research_training_replay as module
    inputs=full_inputs();expected=module.reconstruct_experiment(inputs)
    seen=[];original=module.evaluate_final_holdout
    def observed(*args,**kwargs):seen.append(copy.deepcopy(args[4]));return original(*args,**kwargs)
    monkeypatch.setattr(module,'evaluate_final_holdout',observed)
    packet=module.freeze_experiment_bundle(inputs,expected,identity={'fixed':'independent'},environment={'fixed':'independent'},provenance={'explicit_final_access':True})
    result=replay(packet)
    assert result['status']=='EXACT' and result['numerical_experiment_reconstructed'] is True
    assert seen==[expected['development']['training']['final_model']]
    assert result['whole_experiment_reconstructed'] is False and result['research_decision']=='INCONCLUSIVE'
    packet['bundle']['expected']['final']['training']['model_metrics']['mse']+=0.000001
    packet['bundle']['expected_sha256']=digest(packet['bundle']['expected']);packet['bundle_sha256']=digest(packet['bundle'])
    result=replay(packet)
    assert result['status']=='DIFFERENT'
    assert any(d['section']=='final/training' for d in result['differences'])


@pytest.mark.parametrize('field',['adjustment_context','uncertainty','model_config','metrics'])
def test_final_phase_cannot_silently_change_registered_research_protocol(field):
    from tests.test_research_training_replay import full_inputs
    from apps.api.research_training_replay import reconstruct_experiment
    inputs=full_inputs();inputs['final'][field]={'unregistered':'changed'}
    with pytest.raises(ValueError,match='FINAL_REGISTERED_PROTOCOL_MISMATCH'):reconstruct_experiment(inputs)


def test_api_training_export_bounds_development_and_requires_explicit_published_final(client,app):
    from tests.test_walkforward_portfolio_research import prepare_portfolio_plan
    from tests.test_walkforward_research import development,selection,claim,complete
    from apps.api.walkforward_research import execute_final,code_identity,environment
    from apps.api.research_training_replay import replay_training_bundle
    from apps.api.research_access import lineage
    plan,body,*_=prepare_portfolio_plan(client,app)
    path='/api/v1/walk-forward-plans/'+plan['id']+'/training-replay-bundle'
    assert client.get(path+'?scope=FULL').status_code==409
    report,_=development(client,app,plan)
    assert client.get(path+'?scope=FULL').status_code==409
    response=client.get(path+'?scope=DEVELOPMENT');assert response.status_code==200,response.text
    packet=response.json();inputs=packet['bundle']['inputs']
    assert max(r['date'] for r in inputs['rows'])==body['plan']['folds'][-1]['test']['end']
    assert not any(r['date']>=body['plan']['final_holdout']['start'] for r in inputs['rows'])
    assert 'final_model' not in inputs and 'prediction_batches' not in inputs
    assert replay_training_bundle(packet,expected_sha256=packet['bundle_sha256'],current_identity=code_identity(),current_environment=environment())['status']=='EXACT'
    job=claim(client,app,plan,'FINAL',selection(client,plan,report))
    value=execute_final(job['payload'],app.state.var_dir)
    assert complete(client,app,job,value).status_code==200
    before=[e for e in lineage(app.state.var_dir,plan['id'])['events'] if e['kind']=='FINAL_BUNDLE_READ']
    response=client.get(path+'?scope=FULL');assert response.status_code==200,response.text
    packet=response.json()
    after=[e for e in lineage(app.state.var_dir,plan['id'])['events'] if e['kind']=='FINAL_BUNDLE_READ']
    assert len(after)==len(before)+1
    assert set(packet['bundle']['inputs'])=={'development','final'}
    assert max(r['date'] for r in packet['bundle']['inputs']['development']['rows'])==body['plan']['folds'][-1]['test']['end']
    result=replay_training_bundle(packet,expected_sha256=packet['bundle_sha256'],current_identity=code_identity(),current_environment=environment())
    assert result['status']=='EXACT' and result['final_from_retrained_model_reconstructed'] is True
    polled=client.get('/api/v1/jobs/'+job['id']).json()['result']
    assert polled['heldout_metrics']=='EXPLICIT_FINAL_REPORT_REQUIRED' and 'portfolio' not in polled


@pytest.mark.parametrize('untrusted',['metadata','reference','actions','flows','revisions'])
def test_training_export_rechecks_synthetic_authorization_before_raw_rows(client,app,monkeypatch,untrusted):
    from apps.api import walkforward_research as wf
    from tests.test_walkforward_portfolio_research import prepare_portfolio_plan
    from tests.test_walkforward_research import development
    plan,*_=prepare_portfolio_plan(client,app);development(client,app,plan)
    resolved=copy.deepcopy(wf._current(app.state.var_dir,plan['id']))
    if untrusted=='metadata':resolved[2][0]['synthetic']=False
    elif untrusted=='reference':resolved[2][1]['synthetic']=False
    elif untrusted=='revisions':resolved[2][0]['contains_revisions']=True
    else:resolved[0]['content']['portfolio_protocol']['objects'][untrusted]['content']['synthetic']=False
    monkeypatch.setattr(wf,'_current',lambda *args:resolved)
    response=client.get('/api/v1/walk-forward-plans/'+plan['id']+'/training-replay-bundle?scope=DEVELOPMENT')
    assert response.status_code==403,response.text


def test_gate_is_preregistered_and_self_rehashed_gate_report_cannot_publish(client,app):
    from tests.test_walkforward_portfolio_research import prepare_portfolio_plan
    from tests.test_walkforward_research import claim,complete
    from tests.test_portfolio_research import post
    from tests.test_cont18_integration import configure
    from apps.api.walkforward_research import execute_development
    def configured(body):configure(body);body['research_gate']=gate_fixture()[1]
    plan,body,*_=prepare_portfolio_plan(client,app,change=configured)
    assert plan['content']['config']['research_gate']==body['research_gate']
    response=post(client,'/walk-forward-plans/'+plan['id']+'/development-runs',{'research_gate':{**body['research_gate'],'min_after_cost_return':'-1'}})
    assert response.status_code==422
    job=claim(client,app,plan);value=execute_development(job['payload'],app.state.var_dir)
    gate_result=value['portfolio']['research_gate']
    assert gate_result['spec']==body['research_gate'] and gate_result['live_permission'] is False
    excluded={'plan_id','run_id','phase','manifest_hash','data_hash','evaluator_version','generated_at','access_reservation','method_timing','budget','research_decision','blind_test','fresh_unbiased_evidence','warnings','economic_or_model_sha256','mode','trading_authorized'}
    assert digest({k:v for k,v in value.items() if k not in excluded})==value['economic_or_model_sha256']
    gate_result.update(threshold_screen='PASS',research_decision='PASS',strategy_evidence_decision='PASS',live_permission=True)
    value['economic_or_model_sha256']=digest({k:v for k,v in value.items() if k not in excluded})
    response=complete(client,app,job,value)
    assert response.status_code==409 and 'WALKFORWARD_RESULT_MISMATCH' in response.text
    assert client.get('/api/v1/walk-forward-plans/'+plan['id']+'/development-report').status_code==409


def test_unregistered_gate_cannot_exist_without_fixed_stress(client,app):
    from tests.test_walkforward_portfolio_research import prepare_portfolio_plan
    from tests.test_portfolio_research import post
    _,body,*_=prepare_portfolio_plan(client,app,register=False)
    body['research_gate']=gate_fixture()[1]
    assert post(client,'/walk-forward-plans',body).status_code==422


def test_actual_adjusted_training_view_exports_sources_and_reconstructs_both_phases(client,app):
    from tests.test_walkforward_portfolio_research import prepare_portfolio_plan
    from tests.test_adjusted_models import adjusted_fixture
    from tests.test_portfolio_research import ok
    from tests.test_walkforward_research import development,selection,claim,complete
    from apps.api.walkforward_research import execute_final,code_identity,environment
    from apps.api.research_training_replay import replay_training_bundle
    _,body,*_=prepare_portfolio_plan(client,app,register=False)
    dataset,source,view,_,_=adjusted_fixture(client)
    body.pop('portfolio');body.update(dataset_id=dataset['id'],research_view_id=view['id'])
    plan=ok(client,'/walk-forward-plans',body)
    report,_=development(client,app,plan)
    job=claim(client,app,plan,'FINAL',selection(client,plan,report))
    assert complete(client,app,job,execute_final(job['payload'],app.state.var_dir)).status_code==200
    response=client.get('/api/v1/walk-forward-plans/'+plan['id']+'/training-replay-bundle?scope=FULL')
    assert response.status_code==200,response.text
    packet=response.json();phases=packet['bundle']['inputs']
    context=phases['development']['adjustment_context']
    assert context==phases['final']['adjustment_context']
    assert set(context)=={'view','action_versions'}
    assert context['view']['factors'][0]['cash_per_old_share']=='0.5'
    assert context['action_versions'][source['id']]==source['content']
    assert digest(context['action_versions'][source['id']])==context['view']['action_versions'][0]['version_sha256']
    result=replay_training_bundle(packet,expected_sha256=packet['bundle_sha256'],current_identity=code_identity(),current_environment=environment())
    assert result['status']=='EXACT' and result['numerical_experiment_reconstructed'] is True
