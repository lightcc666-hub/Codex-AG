"""Cross-package rejection evidence: genuine account/report objects, no live service."""
import copy
import pytest
from fastapi import HTTPException
from apps.api.core import digest
from apps.api import research_simulation_integration as integration
from test_cont48_bindings import bound_input, register
from test_portfolio_research import ok
from test_ledger_lifecycle import command


def test_reports_and_full_bundle_keep_monthly_unknown_distinct(client,app,bound_input):
    aid,body,_=bound_input;registered,_=register(client,aid,body);bid=registered['binding_id']
    prefix='/api/v1/accounts/'+aid+'/research-bindings/'+bid
    result=client.get(prefix+'/reports');assert result.status_code==200,result.text
    index=result.json();assert index['account_monthly_status']=='ACCOUNT_MONTHLY_UNAVAILABLE'
    assert index['reports'][0]['report_kind']=='RESEARCH'
    original=client.get(index['reports'][0]['href']);assert original.status_code==200,original.text
    assert original.json()['id']==body['source']['report_id']
    day=body['execution_session']
    report=command(client,aid,'/accounts/'+aid+'/monthly-reports',{'month':day[:7],'as_of':day,'valuations':[],
                   'source_evidence_sha256':'a'*64,'synthetic':True})
    package=client.get(prefix+'/integration-bundle');assert package.status_code==200,package.text
    envelope=package.json();value=envelope['snapshot']
    assert integration.verify_integration_bundle(value,envelope['expected_sha256'])['status']=='VERIFIED_HISTORICAL_INTEGRATION'
    assert value['campaign']['applicability']=='NOT_APPLICABLE'
    assert [r['report_kind'] for r in value['reports']]==['RESEARCH','ACCOUNT_MONTHLY']
    assert report['snapshot']['period']['monthly_return'] is None
    for mutate in ('source_run','report_index','omit_month','campaign_claim'):
        changed=copy.deepcopy(value)
        if mutate=='source_run':changed['binding_bundle']['snapshot']['binding']['binding']['source']['run_id']='foreign-run'
        elif mutate=='report_index':changed['reports'][0]['id']='foreign-report'
        elif mutate=='omit_month':
            changed['monthly_history']['snapshot']['reports']=[]
            changed['monthly_history']['expected_sha256']=digest(changed['monthly_history']['snapshot'])
        else:changed['campaign']['applicability']='REQUIRED_BY_SOURCE_MANIFEST'
        with pytest.raises(HTTPException):integration.verify_integration_bundle(changed,digest(changed))


def test_required_campaign_cannot_be_omitted_or_foreign_without_weakening_source():
    binding={'source':{'family':'COMPARISON'},'source_evidence':{'source':{'content':{'config':{'campaign':{
        'campaign_id':'required','campaign_sha256':'a'*64,'member_id':'fixed-member'}}}}}}
    with pytest.raises(ValueError):
        integration._verify_campaign(binding,{'applicability':'NOT_APPLICABLE','reason':'SOURCE_MANIFEST_HAS_NO_CAMPAIGN_BINDING','bundle':None})


def test_actual_comparison_campaign_retains_cancelled_member_and_rejects_rehashed_omission(client,app):
    from test_comparison_research import prepare_comparison,claim,complete
    from apps.api.comparison_research import execute_comparison
    from apps.api.portfolio_research import read_object
    from apps.api.data import load_rows
    from apps.api import research_strategy_governance as governance
    from apps.api import research_campaign
    legacy,body,data=prepare_comparison(client,app)
    spec={'name':'Integration fixed pair','question':'Successful source and cancelled member both retained',
          'dataset_id':data['id'],'horizon':1,'members':[{'member_id':x,'name':x,'family':'COMPARISON'} for x in ('source','cancelled')],
          'budget':{'logical_runs':2,'candidate_fits':0,'comparison_arms':10,'reproductions':0}}
    preview=ok(client,'/research-campaigns/preview',spec)
    group=ok(client,'/research-campaigns',{**spec,'expected_preview_sha256':preview['preview_sha256']})
    plans=[]
    for member in ('source','cancelled'):
        plans.append(ok(client,'/portfolio-comparisons',{**body,'name':member,'campaign':{
            'campaign_id':group['id'],'campaign_sha256':group['protocol']['sha256'],'member_id':member}}))
    job=claim(client,app,plans[0]);result=execute_comparison(job['payload'],app.state.var_dir)
    response=complete(client,app,job,result);assert response.status_code==200,response.text
    cancelled=ok(client,'/portfolio-comparisons/'+plans[1]['id']+'/runs',{})
    ok(client,'/jobs/'+cancelled['id']+'/cancel',{})
    report=client.get('/api/v1/portfolio-comparisons/'+plans[0]['id']+'/report').json()
    var=app.state.var_dir
    version=governance.register_version(var,governance.RegisterInput(family='COMPARISON',source_id=plans[0]['id'],expected_source_sha256=plans[0]['content_sha256']),'integration-version','owner')
    requested=governance.append_event(var,version['id'],governance.EventInput(action='REQUESTED',reason='fixed candidate local request'),'integration-request','owner')
    governance.append_event(var,version['id'],governance.EventInput(action='RESEARCH_USE_APPROVED',expected_head_sha256=requested['head_sha256'],reason='explicit local research approval'),'integration-approval','owner')
    target=read_object(var,body['target_id'],'target');day=max(i['earliest_session'] for i in target['content']['target']['orders'])
    dates=sorted({r['date'] for r in load_rows(var,data['id'])})
    aid=ok(client,'/accounts',{'name':'paired campaign account','initial_cash':target['content']['target']['account']['cash_cny']})['id']
    command(client,aid,'/accounts/'+aid+'/lifecycle-protocol',{'cost_method':'FIFO_CENTS_V1','transport':'LOCAL_ASYNC_SIMULATOR','session_dates':dates,'calendar_label':'synthetic fixed calendar','synthetic':True})
    source={'family':'COMPARISON','source_id':plans[0]['id'],'source_sha256':plans[0]['content_sha256'],'report_id':report['id'],
            'report_sha256':report['content_sha256'],'run_id':job['id'],'strategy_version_id':version['id']}
    bound,_=register(client,aid,{'source':source,'execution_session':day})
    response=client.get('/api/v1/accounts/'+aid+'/research-bindings/'+bound['binding_id']+'/integration-bundle')
    assert response.status_code==200,response.text
    envelope=response.json();assert integration.verify_integration_bundle(envelope['snapshot'],envelope['expected_sha256'])['campaign_applicability']=='REQUIRED_BY_SOURCE_MANIFEST'
    snap=envelope['snapshot']['campaign']['bundle']['snapshot']
    assert len(snap['summary']['members'])==2 and snap['summary']['members'][1]['attempts'][0]['status']=='CANCELLED'
    changed=copy.deepcopy(envelope['snapshot']);package=changed['campaign']['bundle']
    package['snapshot']['summary']['members'].pop();package['expected_sha256']=digest(package['snapshot'])
    with pytest.raises(HTTPException):integration.verify_integration_bundle(changed,digest(changed))
    # Removing the protocol denominator too changes the immutable identity bound by the source.
    changed=copy.deepcopy(envelope['snapshot']);package=changed['campaign']['bundle']
    package['snapshot']['protocol']['spec']['members'].pop();package['expected_sha256']=digest(package['snapshot'])
    with pytest.raises(HTTPException):integration.verify_integration_bundle(changed,digest(changed))


@pytest.mark.parametrize('integrated',[False,True])
def test_canonical_transport_preserves_float_bytes_and_rejects_changed_mirror(integrated,monkeypatch):
    import json
    import hashlib
    from apps.api import research_simulation_replay as native
    module=integration if integrated else native
    model=module.VerifyInput
    raw=json.dumps({'weight':1.0,'nested':[0.0,True]},sort_keys=True,separators=(',',':'))
    anchor=hashlib.sha256(raw.encode()).hexdigest()
    body=model(snapshot={'weight':1,'nested':[0,True]},expected_sha256=anchor,canonical_snapshot_json=raw)
    original=native.canonical_snapshot
    received=[]
    function='verify_integration_bundle' if integrated else 'verify_binding_bundle'
    def capture(snapshot,expected_sha256,*,canonical_snapshot_json=None):
        value=original(snapshot,expected_sha256,canonical_snapshot_json)
        received.append(value)
        return {'status':'TRANSPORT_ONLY_TEST'}
    monkeypatch.setattr(module,function,capture)
    assert module.verify(body)['status']=='TRANSPORT_ONLY_TEST'
    assert type(received[0]['weight']) is float
    assert original({'integer':1},'unused',None)=={'integer':1}
    for mirror in ({'weight':2,'nested':[0,True]},{'weight':True,'nested':[0,True]}):
        with pytest.raises(HTTPException):original(mirror,anchor,raw)
    with pytest.raises(HTTPException):original(body.snapshot,'0'*64,raw)
