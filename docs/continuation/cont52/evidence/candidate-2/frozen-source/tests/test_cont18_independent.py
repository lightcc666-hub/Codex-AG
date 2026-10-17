"""Nonauthor financial and immutable trial-history acceptance probes."""
import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from apps.api import research_governance as governance
from apps.api.core import database


def governance_fixture(tmp_path, budget=5):
    governance.init_db(tmp_path)
    spec={'candidate_ids':['A','B'],'primary_metric':'net return difference',
          'search_budget':budget,'prior_screening_attempts':2,
          'correction_method':'NO_SIGNIFICANCE_CLAIM','rationale':'Independent fixed family'}
    governance.register_protocol(tmp_path,'family',spec)
    return spec


def attempt(path, identifier, candidate='A', status='REGISTERED', key=None):
    return governance.record_attempt(path,'family',identifier,candidate,'SCREENING',status,
                                     {'reason':'independent probe'},key or identifier+status)


def test_failed_screening_abandoned_and_negative_trials_stay_counted(tmp_path):
    governance_fixture(tmp_path)
    attempt(tmp_path,'failure');attempt(tmp_path,'failure',status='FAILED')
    attempt(tmp_path,'abandoned','B');attempt(tmp_path,'abandoned','B','ABANDONED')
    attempt(tmp_path,'negative');attempt(tmp_path,'negative',status='SUCCEEDED')
    result=governance.summarize(tmp_path,'family')
    assert result['total_trial_count']==5 and result['budget_remaining']==0
    assert {a['status'] for a in result['attempts']}=={'FAILED','ABANDONED','SUCCEEDED'}
    assert result['decision']=='INCONCLUSIVE' and result['live_authorized'] is False
    with pytest.raises(HTTPException):attempt(tmp_path,'sixth')
    with pytest.raises(HTTPException):attempt(tmp_path,'failure',status='SUCCEEDED')


def test_retries_do_not_consume_budget_and_concurrent_new_trials_cannot_overbook(tmp_path):
    governance_fixture(tmp_path,budget=3)
    def submit(identifier):
        try:return attempt(tmp_path,identifier)
        except HTTPException as error:return error.detail['code']
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(submit,['one','two']))
    accepted=[r for r in results if isinstance(r,dict)]
    assert len(accepted)==1 and results.count('GOVERNANCE_BUDGET_EXHAUSTED')==1
    original=accepted[0]
    assert attempt(tmp_path,original['request']['attempt_id'])==original
    assert governance.summarize(tmp_path,'family')['total_trial_count']==3
    with pytest.raises(HTTPException):
        attempt(tmp_path,'different',key=original['idempotency_key'])


def test_family_cannot_shrink_and_attempt_filtering_remains_visible(tmp_path):
    spec=governance_fixture(tmp_path)
    with pytest.raises(HTTPException):governance.register_protocol(tmp_path,'family',{**spec,'candidate_ids':['A']})
    governance.record_report_scope(tmp_path,'family',['A'],'filtered')
    value=governance.summarize(tmp_path,'family',['A'])
    assert value['missing_report_candidates']==['B'] and len(value['historical_scope_changes'])==1
    for table in ['research_governance_protocols','research_governance_events']:
        with pytest.raises(sqlite3.IntegrityError):
            with database(tmp_path) as c:c.execute('DELETE FROM '+table)


def test_unsupported_multiple_testing_claim_is_rejected(tmp_path):
    spec=governance_fixture(tmp_path)
    with pytest.raises(ValueError):
        governance.GovernanceSpec.model_validate({**spec,'correction_method':'BONFERRONI'})
    assert 'NO_VALIDATED_FAMILYWISE_SIGNIFICANCE_TEST' in governance.summarize(tmp_path,'family')['reason_codes']


def stress_fixture():
    from tests.test_portfolio_exits import golden
    args,actions,flows=golden()
    args[2]['cash_cny']='10050.00';actions['actions']=[];flows['flows']=[]
    for rule in args[5]['rules']:rule.update(commission_rate_buy='0',commission_rate_sell='0')
    for row in args[3]:row.update(open='10',close='10',high='11',low='8',limit_up_price='12',limit_down_price='7',volume=100000)
    batch={**args[0],'date':'2025-01-02','fold_id':'F1','modelhash':'independent',
           'model_information_available_at':'2025-01-01T00:00:00+08:00','refit_cutoff':'2025-01-01T00:00:00+08:00'}
    for row in batch['rows']:row['feature_available_at']='2025-01-02T15:05:00+08:00'
    spec={'fee_multiplier':'2','slippage_add_bps':'10','execution_delay_sessions':1,
          'participation_multiplier':'0.001','missing_session_offset':1,'missing_session_count':1,
          'concentration_top_n':1,'concentration_max_weight':'1',
          'limit_down_session_offset':3,'limit_down_session_count':2,'limit_down_daily_fraction':'0.1'}
    inputs=dict(batches=[batch],policy=args[1],account=args[2],rows=args[3],reference=args[4],rules=args[5],
                end_date='2025-01-08',action_version=actions,flow_version=flows,
                schedule_policy={'id':'fixed','version':1},exit_policy={'id':'hold','version':1,'kind':'MAX_HOLDING_SESSIONS','max_holding_sessions':2},spec=spec)
    return inputs


def test_actual_cents_stress_and_inputs_remain_unchanged():
    from apps.api.research_stress import run_stress_matrix
    inputs=stress_fixture();inputs['exit_policy']={'id':'none','version':1,'kind':'NONE'}
    original=copy.deepcopy(inputs);result=run_stress_matrix(**inputs)
    assert inputs==original
    cases={c['case']:c for c in result['cases']}
    assert len(cases)==7 and result['live_permission'] is False
    base=cases['BASELINE']['arms']['candidate']['report']
    costs=cases['COSTS']['arms']['candidate']['report']
    assert base['metrics']['final_nav_cny']=='10045.00'
    assert costs['fills'][0]['price_cny']=='10.01' and costs['fills'][0]['fee_cny']=='10.00'
    assert costs['metrics']['final_nav_cny']=='10030.00'
    assert cases['CONCENTRATION']['status']=='NOT_APPLICABLE'
    assert cases['WORSE_FILLS']['arms']['candidate']['report']['fills'][0]['quantity']==100
    assert cases['EXECUTION_DELAY']['arms']['candidate']['report']['fills'][0]['date']=='2025-01-06'
    assert cases['MISSING_QUOTES']['arms']['candidate']['report']['fills'][0]['date']=='2025-01-06'
    assert all(c['decision']=='INCONCLUSIVE' for c in result['cases'])


def test_two_limit_down_sessions_preserve_blocked_exit_and_real_loss():
    from apps.api.research_stress import run_stress_matrix
    result=run_stress_matrix(**stress_fixture())
    case=next(c for c in result['cases'] if c['case']=='CONSECUTIVE_LIMIT_DOWN')
    report=case['arms']['candidate']['report']
    assert len(report['fills'])==1 and report['fills'][0]['side']=='BUY'
    assert report['exit_state']['status']=='PENDING'
    assert report['exit_state']['remaining_positions']['SH.600000']==1000
    assert report['metrics']['final_nav_cny']=='8145.00'
    blocks=[b for o in report['orders'] for b in o['blocks'] if b['reason_code']=='LIMIT_DOWN_SELL_BLOCKED']
    assert [b['date'] for b in blocks]==['2025-01-07','2025-01-08']


def test_concentration_changes_actual_two_security_allocation_with_equal_control():
    from apps.api.research_stress import run_stress_matrix
    inputs=stress_fixture();second='SH.600036'
    inputs['policy'].update(allowed_symbols=['SH.600000',second],top_n=2,max_weight='0.5')
    inputs['exit_policy']={'id':'none','version':1,'kind':'NONE'}
    inputs['rules']['rules'][0]['symbols'].append(second)
    instrument=copy.deepcopy(inputs['reference']['instruments'][0])
    instrument.update(instrument_id='ins_600036',local_code='600036')
    inputs['reference']['instruments'].append(instrument)
    inputs['rows'] += [{**row,'symbol':second} for row in inputs['rows']]
    inputs['action_version']['coverage'].append({**inputs['action_version']['coverage'][0],'symbol':second})
    inputs['batches'][0]['rows'].append({**inputs['batches'][0]['rows'][0],'symbol':second,'score':0})
    result=run_stress_matrix(**inputs);cases={c['case']:c for c in result['cases']}
    def fills(case,arm):return [(f['symbol'],f['quantity']) for f in cases[case]['arms'][arm]['report']['fills']]
    assert fills('BASELINE','candidate')==[('SH.600000',500),(second,500)]
    assert fills('CONCENTRATION','candidate')==[('SH.600000',1000)]
    assert fills('CONCENTRATION','equal_weight')==[('SH.600000',500),(second,500)]
    assert cases['CONCENTRATION']['effect_by_arm']['candidate']=='OBSERVED_CHANGE'
    assert cases['COSTS']['effect_by_arm']['cash']=='NO_OBSERVABLE_EFFECT'


def test_delay_beyond_horizon_keeps_pending_and_never_invents_fill():
    from apps.api.research_stress import run_stress_matrix
    inputs=stress_fixture();inputs['spec']['execution_delay_sessions']=5
    result=run_stress_matrix(**inputs)
    report=next(c for c in result['cases'] if c['case']=='EXECUTION_DELAY')['arms']['candidate']['report']
    assert report['fills']==[] and report['metrics']['final_nav_cny']=='10050.00'
    assert report['orders'][0]['remaining_quantity']==1000
    assert report['orders'][0]['execution_eligible_session'] is None
    assert all(b['reason_code']=='PREREGISTERED_EXECUTION_DELAY' for b in report['orders'][0]['blocks'])


def test_identical_pending_keeps_original_delay_clock_and_new_exit_gets_delay():
    from apps.api.walkforward_portfolio_engine import simulate_walkforward_portfolio
    inputs=stress_fixture();inputs.pop('spec')
    second=copy.deepcopy(inputs['batches'][0])
    second.update(batch_id='second-prediction',date='2025-01-03',decision_time='2025-01-03T16:00:00+08:00')
    for row in second['rows']:row['feature_available_at']='2025-01-03T15:05:00+08:00'
    inputs['batches'].append(second)
    value=simulate_walkforward_portfolio(**inputs,execution_delay_sessions=1)
    report=value['report']
    assert [(f['side'],f['date'],f['quantity']) for f in report['fills']]==[('BUY','2025-01-06',1000)]
    assert len(report['orders'])==2
    assert report['orders'][0]['execution_eligible_session']=='2025-01-06'
    assert report['orders'][1]['side']=='SELL' and report['orders'][1]['execution_eligible_session'] is None
    assert report['exit_state']['status']=='PENDING'


def replay_fixture():
    from apps.api.research_replay import freeze_bundle
    from apps.api.walkforward_portfolio_engine import simulate_walkforward_portfolio
    inputs=stress_fixture();inputs.pop('spec')
    expected={'arms':{name:simulate_walkforward_portfolio(**inputs,control_mode=mode)
                     for name,mode in [('candidate','CANDIDATE'),('equal_weight','EQUAL_WEIGHT'),('cash','CASH')]}}
    return freeze_bundle(inputs,expected,identity={'test':'fixed'},environment={'python':'test'},
                         provenance={'kind':'independent synthetic golden'})


def replay(envelope,anchor=None,**kwargs):
    from apps.api.research_replay import replay_bundle
    return replay_bundle(envelope,expected_sha256=anchor or envelope['bundle_sha256'],
                         current_identity=kwargs.pop('current_identity',{'test':'fixed'}),
                         current_environment=kwargs.pop('current_environment',{'python':'test'}),**kwargs)


def test_replay_exact_ledgers_and_rehashed_tampering_need_external_anchor():
    from apps.api.core import digest
    envelope=replay_fixture();original=copy.deepcopy(envelope)
    result=replay(envelope)
    assert result['status']=='EXACT' and envelope==original
    assert result['checks']['candidate']['unique_fills']==2
    envelope['bundle']['expected']['arms']['candidate']['report']['ledger'][0]['cash_delta_cents']+=1
    envelope['bundle']['expected_sha256']=digest(envelope['bundle']['expected'])
    envelope['bundle_sha256']=digest(envelope['bundle'])
    assert replay(envelope,original['bundle_sha256'])['difference_category']=='BUNDLE_INTEGRITY_ERROR'
    assert replay(envelope)['difference_category']=='SUBSTANTIVE_LOGIC_DIFFERENCE'


def test_replay_environment_mismatch_cannot_be_marked_logic_or_exact():
    envelope=replay_fixture()
    assert replay(envelope,current_environment={'python':'changed'})['difference_category']=='RESOURCE_OR_ENVIRONMENT_DIFFERENCE'
    assert replay(envelope,current_identity={'test':'changed'})['status']=='NOT_RUN'


def test_replay_timeout_is_resource_difference_not_logic(monkeypatch):
    from apps.api import research_replay
    envelope=replay_fixture()
    def exhausted(*args,**kwargs):
        raise HTTPException(409,{'code':'WALKFORWARD_PORTFOLIO_TIMEOUT','message':'test budget exhausted'})
    monkeypatch.setattr(research_replay,'simulate_walkforward_portfolio',exhausted)
    assert replay(envelope)['difference_category']=='RESOURCE_OR_ENVIRONMENT_DIFFERENCE'


@pytest.mark.parametrize('untrusted',['metadata','reference','actions','flows','revisions'])
def test_export_second_guard_rejects_non_synthetic_even_after_resolver(client,app,monkeypatch,untrusted):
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
    response=client.get('/api/v1/walk-forward-plans/'+plan['id']+'/ledger-replay-bundle')
    assert response.status_code==403 and 'REPLAY_SYNTHETIC_ONLY' in response.text


def test_final_replay_export_requires_published_final_and_records_explicit_access(client,app):
    from apps.api.walkforward_research import execute_final,code_identity,environment
    from apps.api.research_replay import replay_bundle
    from apps.api.research_access import lineage
    from tests.test_walkforward_portfolio_research import prepare_portfolio_plan
    from tests.test_walkforward_research import development,selection,claim,complete
    plan,body,*_=prepare_portfolio_plan(client,app)
    path='/api/v1/walk-forward-plans/'+plan['id']+'/ledger-replay-bundle?phase=FINAL'
    assert client.get(path).status_code==409
    report,_=development(client,app,plan)
    assert client.get(path).status_code==409
    job=claim(client,app,plan,'FINAL',selection(client,plan,report))
    final=execute_final(job['payload'],app.state.var_dir)
    assert complete(client,app,job,final).status_code==200
    before=lineage(app.state.var_dir,plan['id'])
    response=client.get(path);assert response.status_code==200,response.text
    packet=response.json()
    after=lineage(app.state.var_dir,plan['id'])
    assert after!=before
    assert 'FINAL_BUNDLE_READ' in str(after)
    assert packet['bundle']['provenance']['phase']=='FINAL'
    assert max(r['date'] for r in packet['bundle']['inputs']['rows'])==body['plan']['final_holdout']['end']
    assert replay_bundle(packet,expected_sha256=packet['bundle_sha256'],current_identity=code_identity(),current_environment=environment())['status']=='EXACT'
    polled=client.get('/api/v1/jobs/'+job['id']).json()['result']
    assert polled['heldout_metrics']=='EXPLICIT_FINAL_REPORT_REQUIRED' and 'portfolio' not in polled


@pytest.mark.parametrize('malformed',[None,[],{'bundle':None},{'bundle':{'schema_version':'synthetic-ledger-replay-v1'}}])
def test_malformed_replay_is_structured_rejection(malformed):
    from apps.api.research_replay import replay_bundle
    result=replay_bundle(malformed,expected_sha256='0'*64,current_identity={},current_environment={})
    assert result['status']=='REJECTED' and result['live_authorized'] is False
