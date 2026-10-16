"""Actual DEVELOPMENT publication through frozen period reports and offline training replay."""
from copy import deepcopy
from apps.api.core import digest
from apps.api.research_report_governance import identity
from apps.api.research_report_replay import replay_report_bundle
from test_walkforward_portfolio_research import prepare_portfolio_plan
from test_walkforward_research import development
from test_portfolio_research import ok,post

POLICY={'enabled_periods':['DAILY','WEEKLY','MONTHLY'],'timezone':'Asia/Shanghai','week_boundary':'MONDAY',
        'month_boundary':'CALENDAR_MONTH','valuation_cutoff':'16:00:00','benchmark_id':None,
        'fee_basis':'AFTER_COST','cashflow_method':'SEGMENTED_TWR','delivery_scope':'IN_APP'}


def prepared(client,app):
    plan,_,_,dates=prepare_portfolio_plan(client,app)
    development(client,app,plan)
    policy=ok(client,'/research-report-policies',POLICY)
    binding=ok(client,'/walk-forward-plans/'+plan['id']+'/report-policy',{'policy_id':policy['id'],'expected_head_sha256':None,'reason':'Register fixed internal reports'})
    body={'plan_id':plan['id'],'arm':'candidate','period':'WEEKLY','period_date':dates[58]}
    return plan,policy,binding,body


def test_preview_generate_same_source_disable_history_and_cas(client,app):
    plan,policy,binding,body=prepared(client,app)
    for arm in ('candidate','equal_weight','cash'):
        for period in ('DAILY','WEEKLY','MONTHLY'):
            checked=ok(client,'/research-reports/preview',{**body,'arm':arm,'period':period})
            content=checked['report']['content']
            assert content['report_input']['arm']==arm and content['period']==period
            assert content['complete_for_elapsed_sessions']
            assert content['attribution']['totals']['reconciliation_residual_cny'] in ('0','0.00')
    preview=ok(client,'/research-reports/preview',body)
    report=ok(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
    repeated=ok(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
    assert repeated['id']==report['id']
    assert report['content']['source']==preview['source']
    assert report['content']['phase']=='DEVELOPMENT'
    assert all(report['content']['interval_start']<=row['date']<=report['content']['interval_end'] for row in report['content']['attribution']['daily'])
    disabled=ok(client,'/research-report-policies',{**POLICY,'enabled_periods':['DAILY']})
    changed=ok(client,'/walk-forward-plans/'+plan['id']+'/report-policy',{'policy_id':disabled['id'],'expected_head_sha256':binding['head_sha256'],'reason':'Disable weekly, preserve history'})
    assert len(changed['items'])==2
    assert post(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']}).status_code==409
    new=ok(client,'/research-reports/preview',body)
    assert new['status']=='DISABLED'
    assert ok(client,'/research-reports',{**body,'expected_preview_sha256':new['preview_sha256']})['status']=='DISABLED'
    assert client.get('/api/v1/research-reports/'+report['id']).json()['content']==report['content']


def test_bundle_performs_actual_training_then_regenerates_report(client,app,monkeypatch):
    import apps.api.research_training_replay as training
    _,_,_,body=prepared(client,app)
    preview=ok(client,'/research-reports/preview',body)
    report=ok(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
    response=client.get('/api/v1/research-reports/'+report['id']+'/bundle')
    assert response.status_code==200,response.text
    envelope=response.json();frozen=envelope['bundle']['training_envelope']['bundle']
    calls=[];original=training.run_walkforward
    def counted(*args,**kwargs):calls.append(True);return original(*args,**kwargs)
    monkeypatch.setattr(training,'run_walkforward',counted)
    kwargs={'expected_sha256':envelope['bundle_sha256'],'current_identity':{'report':identity(),'training':frozen['code_identity']},'current_environment':frozen['environment']}
    replay=replay_report_bundle(envelope,**kwargs)
    assert replay['status']=='EXACT',replay
    assert len(calls)==1 and replay['whole_experiment_reconstructed'] is False
    assert all(check['status']=='MATCH' for check in replay['checks'].values())
    changed=deepcopy(envelope);changed['bundle']['report']['content']['total_return']='42'
    assert replay_report_bundle(changed,**kwargs)['difference_category']=='BUNDLE_INTEGRITY_ERROR'
    mismatch={**kwargs,'current_identity':{'report':{},'training':frozen['code_identity']}}
    assert replay_report_bundle(envelope,**mismatch)['status']=='NOT_RUN'
    assert len(calls)==1
