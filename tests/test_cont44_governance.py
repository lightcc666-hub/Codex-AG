"""Independent small governance facts: no numerical replay and no processes."""
import copy
import sqlite3
import pytest
from apps.api.core import digest
from apps.api.governance_reconstruction import export_governance,verify_governance,_inventory


def hashed(v):return {**v,'sha256':digest(v)}
def obj(kind,content):
    h=digest(content);return {'kind':kind,'content':content,'content_sha256':h,'id':'pf_'+kind+'_'+h[:24]}
def seal(s):s['inventory']=_inventory(s);return s


def golden():
    plan=obj('wf_plan',{'config':{'dataset_id':'data','plan':{'folds':[{'test':{'end':'2024-01-19'}}],'final_holdout':{'start':'2024-01-20','end':'2024-02-01'}}},'input_hashes':{'dataset_content':'datasetsha'}});pid=plan['id']
    access=hashed({'sequence':1,'previous_sha256':None,'kind':'DATA_READ','plan_id':'another-plan','dataset_id':'other-data','start_date':'2024-01-01','end_date':'2024-02-01'})
    registered=hashed({'sequence':2,'previous_sha256':access['sha256'],'kind':'PLAN_REGISTERED','plan_id':pid,'dataset_id':'data','start_date':'2024-01-01','end_date':'2024-02-01','details':{'manifest_sha256':plan['content_sha256']}})
    p=hashed({'owner_id':pid,'spec':{'candidate_ids':['cash','candidate'],'primary_metric':'return','search_budget':5,'prior_screening_attempts':1,'correction_method':'NO_SIGNIFICANCE_CLAIM','rationale':'negative trials must remain'},'registered_at':'2024-01-01'})
    es=[];head=p['sha256']
    for n,(aid,candidate,status) in enumerate([('a','cash','REGISTERED'),('a','cash','FAILED'),('b','candidate','REGISTERED'),('b','candidate','ABANDONED')],1):
        e=hashed({'owner_id':pid,'sequence':n,'previous_sha256':head,'idempotency_key':str(n),'recorded_at':'2024-01-01','request':{'kind':'ATTEMPT','attempt_id':aid,'candidate_id':candidate,'stage':'DEVELOPMENT','status':status,'details':{}}});es.append(e);head=e['sha256']
    summary={'attempts':[es[1]['request'],es[3]['request']],'registered_attempt_count':2,'prior_screening_attempts':1,'total_trial_count':3,'budget_remaining':2,'historical_scope_changes':[],'event_head_sha256':head}
    return seal({'schema_version':'governance-reconstruction-v1','subject':{'family':'WALKFORWARD','identifier':pid,'scope':'DEVELOPMENT','plan_id':pid},'subject_object':plan,'plan_object':plan,
      'access':{'scope':'GLOBAL_UNFILTERED_CHAIN_REGISTRATIONS_AND_LEGACY','registrations':[{'id':pid,'dataset_id':'data','dataset_sha256':'datasetsha','start_date':'2024-01-01','development_end':'2024-01-19','holdout_start':'2024-01-20','holdout_end':'2024-02-01'}],'legacy':[{'id':'legacy','start_date':'2024-01-22','end_date':'2024-01-23'}],'events':[access,registered],'head_sha256':registered['sha256']},
      'trial':{'protocol':p,'events':es,'observed_summary':summary},'facts':{'runs':[],'selection':None,'jobs':[]}})


def test_registered_negative_trials_and_global_cross_dataset_exposure():
    r=verify_governance(golden());assert r['status']=='VERIFIED',r
    assert r['derived']['trial_accounting']['total_trial_count']==3
    assert r['derived']['trial_accounting']['budget_remaining']==2
    assert {a['status'] for a in r['derived']['trial_accounting']['attempts']}=={'FAILED','ABANDONED'}
    assert r['derived']['access']['other_recorded_exposures']==1
    assert r['derived']['access']['legacy_overlapping_reservations']==1
    assert not r['live_authorized'] and not r['promotion_authorized'] and not r['whole_governance_reconstructed']


@pytest.mark.parametrize('change',[lambda s:s['access']['events'].clear(),lambda s:s['trial']['events'].pop(1),lambda s:s['trial']['events'].reverse(),lambda s:s['trial']['observed_summary'].update(total_trial_count=1),lambda s:s['subject'].update(family='MODEL'),lambda s:s['subject'].update(scope='UNDECLARED'),lambda s:s['access'].update(scope='SUBJECT_ONLY'),lambda s:s['access']['registrations'].clear(),lambda s:s['facts']['runs'].append({'plan_id':'other','phase':'DEVELOPMENT','job_id':'missing'}),lambda s:s['facts'].update(selection=obj('wf_selection',{'plan_id':'other'}))])
def test_tampered_deleted_reordered_or_wrong_scope_facts_fail(change):
    s=golden();change(s);seal(s);assert verify_governance(s)['status']=='REJECTED'


def test_forged_terminal_transition_rehashed_chain_is_rejected():
    s=golden();es=s['trial']['events'];es[0]['request']['status']='SUCCEEDED'
    previous=s['trial']['protocol']['sha256']
    for e in es:
        e['previous_sha256']=previous;e['sha256']=digest({k:v for k,v in e.items() if k!='sha256'});previous=e['sha256']
    seal(s);assert verify_governance(s)['status']=='REJECTED'


def test_protocol_missing_is_unknown_not_zero():
    s=golden();s['trial']={'protocol':None,'events':[],'observed_summary':{'status':'UNKNOWN','reason':'NO_REGISTERED_TRIAL_PROTOCOL'}};seal(s)
    r=verify_governance(s);assert r['status']=='VERIFIED';assert r['derived']['trial_accounting']['total_trial_count'] is None
    s['trial']['observed_summary']['total_trial_count']=0;seal(s);assert verify_governance(s)['status']=='REJECTED'


def test_comparison_failed_reproduction_kept_as_facts_not_chain():
    o=obj('comparison',{'name':'comparison'});i=o['id']
    s={'schema_version':'governance-reconstruction-v1','subject':{'family':'COMPARISON','identifier':i,'scope':'DEVELOPMENT','plan_id':None},'subject_object':o,'plan_object':None,'access':None,'trial':None,'facts':{'registration':{'id':i},'runs':[{'comparison_id':i,'attempt_no':1,'job_id':'a','run_kind':'PRIMARY','prior_report_id':None},{'comparison_id':i,'attempt_no':2,'job_id':'b','run_kind':'REPRODUCE','prior_report_id':'old-report'}],'jobs':[{'id':'a','status':'SUCCEEDED','payload':{'comparison_id':i}},{'id':'b','status':'FAILED','payload':{'comparison_id':i}}]}}
    r=verify_governance(seal(s));assert r['status']=='VERIFIED',r
    assert r['derived']['job_facts']['states']=={'FAILED':1,'SUCCEEDED':1}
    s['facts']['runs'].pop(0);assert verify_governance(seal(s))['status']=='REJECTED'


def test_inventory_rejects_unacknowledged_deletion():
    s=golden();s['access']['legacy']=[];assert verify_governance(s)['status']=='REJECTED'


def test_verify_is_offline(monkeypatch):
    s=golden()
    monkeypatch.setattr(sqlite3,'connect',lambda *a,**k:pytest.fail('offline verifier opened database'))
    assert verify_governance(s)['status']=='VERIFIED'


def test_export_real_registered_plan_without_read_or_write_audit(client,app):
    from test_walkforward_research import prepare_plan
    from apps.api.research_access import _read
    plan,_,_,_=prepare_plan(client,app);var=app.state.var_dir
    before=_read(var)
    s=export_governance(var,'WALKFORWARD',plan['id'])
    assert verify_governance(s)['status']=='VERIFIED'
    assert _read(var)==before
    assert s['access']['events']==before[1]
    assert s['trial']['protocol'] is None


def test_period_policy_and_monthly_binding_offline():
    s=golden();pid=s['subject']['identifier'];policy=obj('research_report_policy',{'enabled_periods':['MONTHLY']})
    binding=obj('research_report_binding',{'plan_id':pid,'policy_id':policy['id'],'previous_sha256':None,'sequence':1})
    report=obj('research_period_report',{'report_input':{'plan_id':pid},'source':{'policy_id':policy['id'],'policy_sha256':policy['content_sha256'],'policy_head_sha256':binding['content_sha256']}})
    review=obj('research_monthly_review',{'report_id':report['id'],'report_sha256':report['content_sha256'],'previous_sha256':None,'sequence':1,'promotion_authorized':False})
    s['subject'].update(family='PERIOD_REPORT',identifier=report['id']);s['subject_object']=report;s['facts'].update(bindings=[binding],binding_head_sha256=binding['content_sha256'],policies=[policy],monthly_reviews=[review],monthly_head_sha256=review['content_sha256'])
    assert verify_governance(seal(s))['status']=='VERIFIED'
    s['facts']['policies']=[];assert verify_governance(seal(s))['status']=='REJECTED'


def test_export_report_and_disabled_policy_retains_history_read_only(client,app,monkeypatch):
    from test_cont42_report_governance import prepared
    from test_portfolio_research import ok
    from apps.api import core
    plan,policy,binding,body=prepared(client,app)
    preview=ok(client,'/research-reports/preview',body)
    report=ok(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
    # Read-only exporter must not obtain BEGIN IMMEDIATE through core.database.
    monkeypatch.setattr(core,'database',lambda *a,**k:pytest.fail('write-capable database context'))
    s=export_governance(app.state.var_dir,'PERIOD_REPORT',report['id'])
    r=verify_governance(s);assert r['status']=='VERIFIED',r
    assert len(s['facts']['bindings'])==1
    assert s['facts']['policies'][0]['content_sha256']==policy['content_sha256']
    assert s['facts']['jobs'][0]['status']=='SUCCEEDED'


def test_row_and_byte_limits_reject(monkeypatch):
    from apps.api import governance_reconstruction as g
    s=golden();monkeypatch.setattr(g,'MAX_ROWS',1)
    assert verify_governance(s)['reason']=='ROW_BUDGET'
    monkeypatch.setattr(g,'MAX_ROWS',10000);monkeypatch.setattr(g,'MAX_BYTES',10)
    assert verify_governance(s)['reason']=='BYTE_BUDGET'
