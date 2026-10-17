"""Independent immutable research history tests; approval never becomes live authority."""
from copy import deepcopy
import sqlite3
import uuid
import pytest
from apps.api.core import digest, database
from apps.api import research_strategy_governance as gov
from test_portfolio_research import ok


def post(client, path, body, app=None, role=None, key=None):
    headers={'Idempotency-Key':key or str(uuid.uuid4())}
    if role:headers['Authorization']='Bearer '+app.state.tokens[role]
    return client.post('/api/v1'+path,json=body,headers=headers)


def registered(client):
    data=ok(client,'/datasets/demo',{})
    exp=ok(client,'/experiments',{'name':'QA immutable governance','dataset_id':data['id']})
    body={'family':'RULE_BASELINE','source_id':exp['id']}
    preview=ok(client,'/research-strategy-versions/preview',body)
    version=ok(client,'/research-strategy-versions',{**body,'expected_source_sha256':preview['source_sha256']})
    return data, version


def event(client, version, action, head=None):
    return ok(client,'/research-strategy-versions/'+version['id']+'/events',
              {'action':action,'expected_head_sha256':head,'reason':'independent synthetic research review'})


def test_cas_suspend_and_offline_old_approval_cannot_restore_authority(client,app,monkeypatch):
    _,version=registered(client)
    first=event(client,version,'REQUESTED')
    approved=event(client,version,'RESEARCH_USE_APPROVED',first['head_sha256'])
    old=client.get('/api/v1/research-strategy-versions/'+version['id']+'/history/export').json()
    paused=event(client,version,'SUSPENDED',approved['head_sha256'])
    stale=post(client,'/research-strategy-versions/'+version['id']+'/events',{'action':'RETIRED','expected_head_sha256':approved['head_sha256'],'reason':'stale concurrent writer'})
    assert stale.status_code==409 and stale.json()['error']['code']=='STRATEGY_HEAD_CHANGED'
    detail=client.get('/api/v1/research-strategy-versions/'+version['id']).json()
    assert detail['history']['event_count']==3 and detail['history']['head_sha256']==paused['head_sha256']
    assert detail['usage_eligibility']['status']=='BLOCKED'
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3,'connect',lambda *a,**k: (_ for _ in ()).throw(AssertionError('offline opened SQLite')))
        verified=gov.verify_strategy_history(old['snapshot'],old['sha256'])
    assert verified['status']=='VERIFIED' and verified['derived']['historical_state']=='RESEARCH_USE_APPROVED'
    assert verified['current_eligibility']=='UNKNOWN' and not verified['live_authorized'] and not verified['promotion_authorized']
    assert client.get('/api/v1/research-strategy-versions/'+version['id']).json()['history']['event_count']==3


@pytest.mark.parametrize('role',['viewer','researcher'])
def test_roles_cannot_register_or_append_even_known_source(client,app,role):
    _,version=registered(client)
    request=version['content']['request']
    assert post(client,'/research-strategy-versions',request,app,role).status_code==403
    assert post(client,'/research-strategy-versions/'+version['id']+'/events',{'action':'REQUESTED','reason':'not owner request'},app,role).status_code==403
    assert client.get('/api/v1/research-strategy-versions/'+version['id']).json()['history']['event_count']==0


def test_withdrawal_preserves_approval_fact_but_blocks_usage(client):
    data,version=registered(client)
    first=event(client,version,'REQUESTED');event(client,version,'RESEARCH_USE_APPROVED',first['head_sha256'])
    ok(client,'/data/snapshots/'+data['id']+'/withdraw',{'expected_sha256':data['sha256'],'reason':'independent revoked synthetic source'})
    detail=client.get('/api/v1/research-strategy-versions/'+version['id']).json()
    assert detail['history']['historical_state']=='RESEARCH_USE_APPROVED'
    assert detail['usage_eligibility']['status']=='BLOCKED'
    assert detail['usage_eligibility']['source_eligibility']['reason']=='SOURCE_WITHDRAWN'


@pytest.mark.parametrize('mutation',['tail','subject','parent'])
def test_external_anchor_rejects_hidden_or_rebound_history(client,mutation):
    _,version=registered(client);first=event(client,version,'REQUESTED');event(client,version,'RESEARCH_USE_APPROVED',first['head_sha256'])
    exported=client.get('/api/v1/research-strategy-versions/'+version['id']+'/history/export').json()
    value=deepcopy(exported['snapshot'])
    if mutation=='tail':
        value['events']=value['events'][:1];value['event_count']=1;value['historical_state']='REQUESTED';value['head_sha256']=first['head_sha256']
    elif mutation=='subject':value['events'][0]['content']['version_id']='hidden-subject'
    else:value['version']['content']['manifest']['parent_version_id']='pf_research_strategy_version_'+'0'*24
    assert gov.verify_strategy_history(value,exported['sha256'])['status']=='REJECTED'
    if mutation!='tail':assert gov.verify_strategy_history(value,digest(value))['status']=='REJECTED'


def test_idempotent_request_replays_once_and_conflict_does_not_append(client):
    _,version=registered(client);key=str(uuid.uuid4());path='/research-strategy-versions/'+version['id']+'/events'
    body={'action':'REQUESTED','reason':'original independent request'}
    a=post(client,path,body,key=key);b=post(client,path,body,key=key)
    assert a.status_code==b.status_code==201
    assert a.json()['event']['id']==b.json()['event']['id']
    assert post(client,path,{**body,'reason':'different independent reason'},key=key).status_code==409
    assert client.get('/api/v1/research-strategy-versions/'+version['id']).json()['history']['event_count']==1


def test_backup_restore_keeps_retired_history_and_does_not_reapprove(client,app,tmp_path):
    from apps.api.platform import create_backup,restore_backup
    _,version=registered(client)
    requested=event(client,version,'REQUESTED')
    approved=event(client,version,'RESEARCH_USE_APPROVED',requested['head_sha256'])
    event(client,version,'RETIRED',approved['head_sha256'])
    before=gov.export_strategy_history(app.state.var_dir,version['id'])
    backup=create_backup(app.state.var_dir);target=tmp_path/'restored'
    restore_backup(app.state.var_dir/'backups'/backup['id'],target)
    after=gov.export_strategy_history(target,version['id'])
    assert after==before
    assert gov.usage_eligibility(target,version['id'])['status']=='BLOCKED'
    assert gov.verify_strategy_history(after['snapshot'],after['sha256'])['current_eligibility']=='UNKNOWN'


def test_orphan_other_subject_is_not_hidden_by_selected_history_filter(client,app):
    from apps.api.portfolio_research import store_object
    _,version=registered(client);event(client,version,'REQUESTED')
    # Legitimately content-addressed but semantically orphan event; no digest corruption shortcut.
    store_object(app.state.var_dir,gov.EVENT_KIND,{'version_id':'pf_research_strategy_version_'+'0'*24})
    response=client.get('/api/v1/research-strategy-versions/'+version['id'])
    assert response.status_code==409 and response.json()['error']['code']=='STRATEGY_HISTORY_ORPHAN'


def test_governed_evaluation_suspension_blocks_new_use_but_old_package_stays_history(client,app,monkeypatch):
    import json
    from apps.api.research_evaluation import verify_value
    from test_cont44_independent_replay import published_rule
    source=published_rule(client,app)
    identity={'family':'RULE_BASELINE','source_id':source['bundle']['identifier']}
    preview=ok(client,'/research-strategy-versions/preview',identity)
    version=ok(client,'/research-strategy-versions',{**identity,'expected_source_sha256':preview['source_sha256']})
    requested=event(client,version,'REQUESTED');approved=event(client,version,'RESEARCH_USE_APPROVED',requested['head_sha256'])
    body={**identity,'strategy_version_id':version['id'],'evaluation_cutoff':'2026-01-07T16:00:00+08:00'}
    envelope=ok(client,'/research-evaluations/bundle',body)
    event(client,version,'SUSPENDED',approved['head_sha256'])
    denied=post(client,'/research-evaluations/preview',body)
    assert denied.status_code==409 and denied.json()['error']['code']=='STRATEGY_RESEARCH_USE_NOT_ELIGIBLE'
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3,'connect',lambda *a,**k: (_ for _ in ()).throw(AssertionError('old package read current SQLite')))
        old=verify_value(envelope,envelope['bundle_sha256'])
    assert old['status']=='EXACT' and not old['promotion_authorized'] and not old['live_authorized']
    value=deepcopy(envelope['bundle']);del value['strategy_history']
    forged={'bundle':value,'bundle_sha256':digest(value),'canonical_bundle_json':json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)}
    assert verify_value(forged,forged['bundle_sha256'])['status']=='REJECTED'
    assert gov.history_value(app.state.var_dir,version['id'])['historical_state']=='SUSPENDED'


@pytest.mark.parametrize('family',['COMPARISON','PORTFOLIO'])
def test_fixed_component_bindings_and_missing_exit_are_not_relabelled_complete(client,app,family):
    from test_comparison_research import prepare_comparison
    comparison,body,_=prepare_comparison(client,app)
    identifier=comparison['id'] if family=='COMPARISON' else body['target_id']
    identity={'family':family,'source_id':identifier}
    before_jobs=None
    with database(app.state.var_dir) as c:before_jobs=c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]
    preview=ok(client,'/research-strategy-versions/preview',identity);m=preview['manifest'];source=m['source']['content']
    bindings=source['target_bindings'] if family=='COMPARISON' else source['inputs']
    assert m['resolved_rules']['id']==bindings['rules_id']
    assert m['resolved_rules']['content_sha256']==source['input_hashes']['rules']
    assert m['resolved_model']['content']['config']['dataset_id']==bindings['training_dataset_id']
    with database(app.state.var_dir) as c:
        model_id=c.execute('SELECT model_id FROM prediction_batches WHERE id=?',(bindings['prediction_batch_id'],)).fetchone()[0]
    assert m['resolved_model']['source_id']==model_id
    if family=='COMPARISON':
        exit_value=m['components']['exit']['value']
        assert exit_value['scope']=='FIVE_ARM_COMPARISON_NOT_ONE_STRATEGY'
        assert exit_value['declared_exit_policies']==source['config']['exit_policies']
        assert exit_value['candidate_policy']=='NONE'
    else:
        assert m['component_resolution_version']==2
        assert m['components']['exit']=={'status':'RESOLVED','value':{
            'scope':'FIXED_TARGET_SIMULATION_NOT_WHOLE_STRATEGY','candidate_policy':'NONE',
            'basis':'portfolio_research.execute_portfolio passes no exit_policy'}}
        assert m['whole_strategy_manifest'] is False
        assert m['live_authorized'] is False and m['promotion_authorized'] is False
    version=ok(client,'/research-strategy-versions',{**identity,'expected_source_sha256':preview['source_sha256']})
    requested=event(client,version,'REQUESTED');event(client,version,'RESEARCH_USE_APPROVED',requested['head_sha256'])
    usage=gov.usage_eligibility(app.state.var_dir,version['id'])
    assert usage['status']=='APPROVED_CURRENT'
    assert usage['external_qualification']=='UNKNOWN'
    assert usage['live_authorized'] is False and usage['promotion_authorized'] is False
    exported=gov.export_strategy_history(app.state.var_dir,version['id'])
    assert gov.verify_strategy_history(exported['snapshot'],exported['sha256'])['status']=='VERIFIED'
    damaged=deepcopy(exported['snapshot'])
    damaged['version']['content']['manifest']['resolved_rules']['content']['independent_fake_rule']=True
    assert gov.verify_strategy_history(damaged,exported['sha256'])['status']=='REJECTED'
    with database(app.state.var_dir) as c:assert c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==before_jobs


def test_real_walkforward_snapshot_node_transport_requires_canonical_and_strict_external_anchor(client,app):
    import json
    import subprocess
    from test_walkforward_portfolio_research import prepare_portfolio_plan
    plan,_,_,_=prepare_portfolio_plan(client,app)
    body={'family':'WALKFORWARD','source_id':plan['id']}
    preview=ok(client,'/research-strategy-versions/preview',body)
    version=ok(client,'/research-strategy-versions',{**body,'expected_source_sha256':preview['source_sha256']})
    first=event(client,version,'REQUESTED');event(client,version,'RESEARCH_USE_APPROVED',first['head_sha256'])
    exported=client.get('/api/v1/research-strategy-versions/'+version['id']+'/history/export').json()
    # Actual JSON transport by Node, not a Python numeric approximation.
    transported=json.loads(subprocess.run(['node','-e',"let s='';process.stdin.on('data',x=>s+=x);process.stdin.on('end',()=>process.stdout.write(JSON.stringify(JSON.parse(s))));"],
        input=json.dumps(exported),text=True,capture_output=True,check=True).stdout)
    anchor=exported['sha256'];raw=transported['canonical_snapshot_json'];snapshot=transported['snapshot']
    assert digest(exported['snapshot'])==anchor
    assert digest(snapshot)!=anchor,'fixture must exercise real integral-float JSON spelling change'
    assert gov.verify_strategy_history(exported['snapshot'],anchor)['status']=='VERIFIED'
    assert gov.verify_strategy_history(snapshot,anchor)['status']=='REJECTED','legacy format must not soften SHA matching'
    checked=gov.verify_strategy_history(snapshot,anchor,canonical_snapshot_json=raw)
    assert checked['status']=='VERIFIED' and checked['current_eligibility']=='UNKNOWN'
    assert not checked['live_authorized'] and not checked['promotion_authorized']
    api=post(client,'/research-strategy-versions/verify',{'snapshot':snapshot,'expected_sha256':anchor,'canonical_snapshot_json':raw})
    assert api.status_code==200 and api.json()['status']=='VERIFIED'
    # Semantically equal JSON whitespace still changes the independently retained raw SHA.
    assert gov.verify_strategy_history(snapshot,anchor,canonical_snapshot_json=raw+' ')['status']=='REJECTED'
    assert gov.verify_strategy_history(snapshot,'0'*64,canonical_snapshot_json=raw)['status']=='REJECTED'
    changed=deepcopy(snapshot);changed['event_count']=True
    assert gov.verify_strategy_history(changed,anchor,canonical_snapshot_json=raw)['status']=='REJECTED'
    changed=deepcopy(snapshot);changed['events'][0]['content']['sequence']=True
    assert gov.verify_strategy_history(changed,anchor,canonical_snapshot_json=raw)['status']=='REJECTED','bool is not numeric one'
    changed=deepcopy(snapshot);changed['events']=[]
    assert gov.verify_strategy_history(changed,anchor,canonical_snapshot_json=raw)['status']=='REJECTED'
