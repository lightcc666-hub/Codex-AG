"""Author integration and adversarial evidence; no real market service."""
import copy
import uuid
import pytest
from fastapi import HTTPException
from apps.api.core import digest, database
from apps.api import research_strategy_governance as g
from apps.api import research_simulation_bindings as b
from apps.api.research_simulation_replay import verify_binding_bundle
from test_portfolio_research import prepare, claim_run, ok, post
from test_ledger_lifecycle import command

@pytest.fixture
def bound_input(client,app):
    from apps.api.portfolio_research import execute_portfolio
    target,dataset,dates,_=prepare(client,app)
    job=claim_run(client,app,target,dates)
    result=execute_portfolio(job['payload'],app.state.var_dir)
    ok(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':result},app,'research_worker')
    report=client.get('/api/v1/portfolios/targets/'+target['id']+'/report').json()
    src=g.SourceInput(family='PORTFOLIO',source_id=target['id'])
    v=g.register_version(app.state.var_dir,g.RegisterInput(**src.model_dump(),expected_source_sha256=target['content_sha256']),'binding-version','owner')
    requested=g.append_event(app.state.var_dir,v['id'],g.EventInput(action='REQUESTED',reason='Explicit local source request'),'binding-request','owner')
    g.append_event(app.state.var_dir,v['id'],g.EventInput(action='RESEARCH_USE_APPROVED',expected_head_sha256=requested['head_sha256'],reason='Explicit bounded research approval'),'binding-approved','owner')
    account=ok(client,'/accounts',{'name':'exact source simulator','initial_cash':'100000.00'})
    aid=account['id']
    command(client,aid,'/accounts/'+aid+'/lifecycle-protocol',{'cost_method':'FIFO_CENTS_V1','transport':'LOCAL_ASYNC_SIMULATOR','session_dates':dates,'calendar_label':'synthetic fixed target sessions','synthetic':True})
    day=max(i['earliest_session'] for i in target['content']['target']['orders'])
    source={'family':'PORTFOLIO','source_id':target['id'],'source_sha256':target['content_sha256'],
            'report_id':report['id'],'report_sha256':report['content_sha256'],'run_id':job['id'],'strategy_version_id':v['id']}
    return aid,{'source':source,'execution_session':day},dataset

def register(client,aid,body):
    preview=ok(client,'/accounts/'+aid+'/research-bindings/preview',body)
    request={**body,'business_key':str(uuid.uuid4()),'expected_preview_sha256':preview['preview_sha256'],
             'expected_head_sha256':preview['preview']['account_head_sha256'],'approval_confirmed':True}
    result=ok(client,'/accounts/'+aid+'/research-bindings',request)
    return result,request

def test_binding_consumption_same_transaction_idempotency_stop_and_offline(client,app,bound_input):
    aid,body,_=bound_input;binding,registration=register(client,aid,body);identifier=binding['binding_id']
    item=binding['binding']['items'][0]
    initial=client.get('/api/v1/accounts/'+aid+'/research-bindings/'+identifier+'/bundle')
    assert initial.status_code==200,initial.text
    tampered=copy.deepcopy(initial.json()['snapshot']);wrapped=tampered['binding'];manifest=wrapped['binding']
    report=manifest['source_evidence']['report'];report['content']['report']['metrics']['total_return']='999'
    report['content_sha256']=digest(report['content']);report['id']='pf_report_'+report['content_sha256'][:24]
    manifest['source'].update(report_id=report['id'],report_sha256=report['content_sha256'])
    manifest['source_evidence']['run_relation']['report_id']=report['id']
    wrapped['binding_sha256']=digest(manifest);wrapped['binding_id']='sim_binding_'+wrapped['binding_sha256'][:32]
    with pytest.raises(HTTPException):verify_binding_bundle(tampered,digest(tampered))
    apply={'target_item_id':item['target_item_id'],'business_key':'first-explicit-application',
           'expected_head_sha256':binding['binding']['account_head_sha256'],'approval_confirmed':True}
    path='/accounts/'+aid+'/research-bindings/'+identifier+'/applications'
    result=ok(client,path,apply)
    assert result['order']['quantity']==item['quantity'] and result['order']['status']=='SUBMIT_PENDING'
    assert result['order']['price']==item['reference_price_cny']
    ok(client,'/runtime-controls/stop',{'reason':'verify idempotent replay under STOP'})
    assert ok(client,path,apply)==result
    assert ok(client,'/accounts/'+aid+'/research-bindings',registration)==binding
    changed=post(client,path,{**apply,'business_key':'different-key'})
    assert changed.status_code==409 and 'SIMULATION_TARGET_ALREADY_CONSUMED' in changed.text
    exported=client.get('/api/v1/accounts/'+aid+'/research-bindings/'+identifier+'/bundle')
    assert exported.status_code==200,exported.text
    envelope=exported.json();assert verify_binding_bundle(envelope['snapshot'],envelope['expected_sha256'])['application_count']==1
    removed=copy.deepcopy(envelope['snapshot']);removed['applications']=[]
    with pytest.raises(HTTPException):verify_binding_bundle(removed,digest(removed))
    with database(app.state.var_dir,'ledger_shadow.sqlite') as c:
        assert c.execute('SELECT COUNT(*) FROM orders WHERE account_id=?',(aid,)).fetchone()[0]==1


def test_binding_insert_failure_rolls_back_order_and_retry(client,app,bound_input,monkeypatch):
    aid,body,_=bound_input;binding,_=register(client,aid,body);identifier=binding['binding_id']
    item=binding['binding']['items'][0]
    apply={'target_item_id':item['target_item_id'],'business_key':'atomic-application','expected_head_sha256':binding['binding']['account_head_sha256'],'approval_confirmed':True}
    original=b._remember
    def reject(c,account_id,payload,operation,result):
        if operation.startswith('APPLY:'):raise HTTPException(409,{'code':'AUTHOR_INJECTED_BEFORE_COMMIT'})
        return original(c,account_id,payload,operation,result)
    monkeypatch.setattr(b,'_remember',reject)
    r=post(client,'/accounts/'+aid+'/research-bindings/'+identifier+'/applications',apply)
    assert r.status_code==409
    with database(app.state.var_dir,'ledger_shadow.sqlite') as c:
        assert c.execute('SELECT COUNT(*) FROM orders WHERE account_id=?',(aid,)).fetchone()[0]==0
        assert c.execute('SELECT COUNT(*) FROM research_simulation_applications WHERE binding_id=?',(identifier,)).fetchone()[0]==0
    monkeypatch.setattr(b,'_remember',original)
    assert ok(client,'/accounts/'+aid+'/research-bindings/'+identifier+'/applications',apply)['order']['status']=='SUBMIT_PENDING'


def test_unrelated_account_change_and_withdrawal_block_new_consume(client,app,bound_input):
    aid,body,dataset=bound_input;binding,_=register(client,aid,body);identifier=binding['binding_id']
    command(client,aid,'/accounts/'+aid+'/liabilities',{'liability_key':'changed-cost','amount_cny':'1.00','source_evidence_sha256':'a'*64,'reason':'new obligation changes original target account'})
    head=client.get('/api/v1/accounts/'+aid+'/lifecycle').json()['event_head_sha256']
    apply={'target_item_id':binding['binding']['items'][0]['target_item_id'],'business_key':'blocked-application','expected_head_sha256':head,'approval_confirmed':True}
    r=post(client,'/accounts/'+aid+'/research-bindings/'+identifier+'/applications',apply)
    assert r.status_code==409 and 'SIMULATION_UNRELATED_ACCOUNT_CHANGE' in r.text
    ok(client,'/data/snapshots/'+dataset['id']+'/withdraw',{'expected_sha256':dataset['sha256'],'reason':'source revoked after binding'})
    detail=client.get('/api/v1/accounts/'+aid+'/research-bindings/'+identifier).json()
    assert detail['current_eligibility']['status']=='BLOCKED'
    r=post(client,'/accounts/'+aid+'/research-bindings/'+identifier+'/applications',{**apply,'business_key':'withdrawn-application'})
    assert r.status_code==409


def test_unsupported_family_does_not_silently_map():
    spec=b.SourceSpec(family='WALKFORWARD',source_id='unknown',source_sha256='a'*64,report_id='unknown',report_sha256='b'*64,run_id='unknown',strategy_version_id='unknown')
    with pytest.raises(HTTPException) as exc:b.source_evidence(None,spec)
    assert exc.value.detail['code']=='UNSUPPORTED_SOURCE_FAMILY'
