"""Author tests of bounded research-version decisions, no real services or workers."""
import copy
import sqlite3
import pytest
from fastapi import HTTPException
from apps.api import research_strategy_governance as g
from apps.api.core import digest,database
from tests.test_document_jobs import write


@pytest.fixture
def registered(client,app):
    response=write(client,'/datasets/demo');assert response.status_code==201,response.text
    dataset=response.json()
    response=write(client,'/experiments',{'name':'governed fixed cash','dataset_id':dataset['id'],'strategy':'cash'})
    assert response.status_code==201,response.text
    source=g.SourceInput(family='RULE_BASELINE',source_id=response.json()['id'])
    preview=g.preview_value(app.state.var_dir,source)
    body=g.RegisterInput(**source.model_dump(),expected_source_sha256=preview['source_sha256'])
    version=g.register_version(app.state.var_dir,body,'register-key','owner')
    return app.state.var_dir,version,body,dataset


def append(var,v,action,key,head=None):
    return g.append_event(var,v['id'],g.EventInput(action=action,expected_head_sha256=head,reason='Author explicit research decision'),key,'owner')


def approved(registered):
    var,v,body,data=registered
    one=append(var,v,'REQUESTED','request')
    two=append(var,v,'RESEARCH_USE_APPROVED','approve',one['head_sha256'])
    return two


def test_actual_request_approval_suspension_explicit_rerequest_and_retire(registered):
    var,v,body,data=registered
    approved(registered)
    result=g.require_usage_eligible(var,v['id'])
    assert result['scope']=='NEW_REGISTERED_RESEARCH_VERSION_ONLY'
    assert result['external_qualification']=='UNKNOWN' and not result['existing_workers_governed']
    suspend=append(var,v,'SUSPENDED','suspend',result['head_sha256'])
    assert g.usage_eligibility(var,v['id'])['status']=='BLOCKED'
    with pytest.raises(HTTPException):append(var,v,'RESEARCH_USE_APPROVED','badresume',suspend['head_sha256'])
    req=append(var,v,'REQUESTED','request2',suspend['head_sha256'])
    approve=append(var,v,'RESEARCH_USE_APPROVED','approve2',req['head_sha256'])
    retired=append(var,v,'RETIRED','retire',approve['head_sha256'])
    assert g.usage_eligibility(var,v['id'])['status']=='BLOCKED'
    assert g.history_value(var,v['id'])['event_count']==6
    package=g.export_strategy_history(var,v['id'])
    r=g.verify_strategy_history(package['snapshot'],package['sha256'])
    assert r['status']=='VERIFIED' and r['derived']['head_sha256']==retired['head_sha256']
    assert r['current_eligibility']=='UNKNOWN' and not r['live_authorized'] and not r['promotion_authorized']


def test_idempotency_cas_old_return_and_owner(registered):
    var,v,body,_=registered
    assert g.register_version(var,body,'register-key','owner')['id']==v['id']
    one=append(var,v,'REQUESTED','request');two=append(var,v,'RESEARCH_USE_APPROVED','approve',one['head_sha256'])
    old=append(var,v,'REQUESTED','request')
    assert old['head_sha256']==one['head_sha256'] and old['idempotent_replay']
    with pytest.raises(HTTPException):append(var,v,'REJECTED','request')
    with pytest.raises(HTTPException):append(var,v,'SUSPENDED','stale',one['head_sha256'])
    with pytest.raises(HTTPException):g.append_event(var,v['id'],g.EventInput(action='SUSPENDED',expected_head_sha256=two['head_sha256'],reason='forbidden actor'),'other','researcher')
    assert g.history_value(var,v['id'])['event_count']==2


def test_withdrawal_preserves_historical_approval_but_blocks_usage_and_new_approval(registered,client):
    var,v,body,data=registered;approved(registered)
    response=write(client,'/data/snapshots/'+data['id']+'/withdraw',{'expected_sha256':data['sha256'],'reason':'Actual source revoked for author validation'})
    assert response.status_code in {200,201},response.text
    value=g.usage_eligibility(var,v['id'])
    assert value['historical_state']=='RESEARCH_USE_APPROVED' and value['status']=='BLOCKED'
    assert value['source_eligibility']['reason']=='SOURCE_WITHDRAWN'
    with pytest.raises(HTTPException):g.require_usage_eligible(var,v['id'])
    suspended=append(var,v,'SUSPENDED','suspend',value['head_sha256'])
    req=append(var,v,'REQUESTED','request2',suspended['head_sha256'])
    with pytest.raises(HTTPException):append(var,v,'RESEARCH_USE_APPROVED','approve2',req['head_sha256'])
    assert g.verify_strategy_history(**{'snapshot':g.export_strategy_history(var,v['id'])['snapshot']})['status']=='VERIFIED'


@pytest.mark.parametrize('mutation',[
    lambda s:s['events'].reverse(),lambda s:s['events'].pop(),
    lambda s:s.update(event_count=0),lambda s:s.update(head_sha256=None),
    lambda s:s['version']['content']['manifest'].update(component_scope='LIVE'),
    lambda s:s['version']['content']['manifest'].update(source_id='other'),
    lambda s:s['events'][0]['content'].update(actor='owner2'),
    lambda s:s['events'][0]['content'].update(sequence=2),
    lambda s:s['events'][0]['content'].update(version_id='other'),
    lambda s:s['events'][0]['content'].update(promotion_authorized=True),
    lambda s:s.update(legacy_platform_review='APPROVED'),
])
def test_offline_tampering_deletion_reorder_scope_rejected(registered,mutation):
    var,v,_,_=registered;approved(registered)
    snapshot=g.export_strategy_history(var,v['id'])['snapshot'];mutation(snapshot)
    assert g.verify_strategy_history(snapshot,digest(snapshot))['status']=='REJECTED'


def test_offline_no_sqlite_and_independent_anchor_required(registered,monkeypatch):
    var,v,_,_=registered;approved(registered)
    package=g.export_strategy_history(var,v['id'])
    monkeypatch.setattr(sqlite3,'connect',lambda *a,**k:pytest.fail('offline verifier accessed sqlite'))
    r=g.verify_strategy_history(package['snapshot'],package['sha256'])
    assert r['status']=='VERIFIED' and not r['origin_verified']
    assert g.verify_strategy_history(package['snapshot'],'0'*64)['status']=='REJECTED'


def test_unknown_model_components_not_washed_into_current_approval(client,app,registered):
    _,_,_,data=registered
    response=write(client,'/model-experiments',{'dataset_id':data['id']});assert response.status_code==201,response.text
    source=g.SourceInput(family='MODEL',source_id=response.json()['id']);preview=g.preview_value(app.state.var_dir,source)
    version=g.register_version(app.state.var_dir,g.RegisterInput(**source.model_dump(),expected_source_sha256=preview['source_sha256']),'model-register','owner')
    request=append(app.state.var_dir,version,'REQUESTED','request')
    append(app.state.var_dir,version,'RESEARCH_USE_APPROVED','approve',request['head_sha256'])
    value=g.usage_eligibility(app.state.var_dir,version['id'])
    assert value['status']=='UNKNOWN' and value['source_eligibility']['reason']=='COMPONENTS_UNRESOLVED'
    with pytest.raises(HTTPException):g.require_usage_eligible(app.state.var_dir,version['id'])


def test_parent_bound_and_missing_parent_rejected(registered):
    var,v,body,_=registered
    child_body=body.model_copy(update={'parent_version_id':v['id']})
    child=g.register_version(var,child_body,'child','owner')
    package=g.export_strategy_history(var,child['id']);assert len(package['snapshot']['parents'])==1
    assert g.verify_strategy_history(package['snapshot'],package['sha256'])['status']=='VERIFIED'
    package['snapshot']['parents']=[]
    assert g.verify_strategy_history(package['snapshot'],digest(package['snapshot']))['status']=='REJECTED'


def test_rejected_requires_new_request(registered):
    var,v,_,_=registered
    req=append(var,v,'REQUESTED','request');rejected=append(var,v,'REJECTED','reject',req['head_sha256'])
    with pytest.raises(HTTPException):append(var,v,'RESEARCH_USE_APPROVED','illegal',rejected['head_sha256'])
    assert append(var,v,'REQUESTED','retry',rejected['head_sha256'])['historical_state']=='REQUESTED'


def test_source_cas_no_new_jobs_and_read_history_preserves_tables(registered):
    var,v,body,_=registered
    with database(var) as c:before=[tuple(r) for r in c.execute('SELECT * FROM jobs')]
    with pytest.raises(HTTPException):g.register_version(var,body.model_copy(update={'expected_source_sha256':'0'*64}),'stale','owner')
    approved(registered);g.export_strategy_history(var,v['id']);g.usage_eligibility(var,v['id'])
    with database(var) as c:assert [tuple(r) for r in c.execute('SELECT * FROM jobs')]==before


def test_complete_walkforward_and_period_report_components_are_actually_resolved(client,app):
    from test_cont42_report_governance import prepared
    from test_portfolio_research import ok
    plan,policy,binding,body=prepared(client,app)
    preview=ok(client,'/research-reports/preview',body)
    report=ok(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
    for family,source in [('WALKFORWARD',plan),('PERIOD_REPORT',report)]:
        input=g.SourceInput(family=family,source_id=source['id']);p=g.preview_value(app.state.var_dir,input)
        assert all(v['status']=='RESOLVED' for v in p['manifest']['components'].values()),p['manifest']['components']
        assert p['manifest']['components']['exit']['value']==plan['content']['portfolio_protocol']['spec']['exit_policy']
        version=g.register_version(app.state.var_dir,g.RegisterInput(**input.model_dump(),expected_source_sha256=p['source_sha256']),family,'owner')
        req=append(app.state.var_dir,version,'REQUESTED','request');append(app.state.var_dir,version,'RESEARCH_USE_APPROVED','approve',req['head_sha256'])
        assert g.require_usage_eligible(app.state.var_dir,version['id'])['status']=='APPROVED_CURRENT'
        exported=g.export_strategy_history(app.state.var_dir,version['id'])
        assert g.verify_strategy_history(exported['snapshot'],exported['sha256'])['status']=='VERIFIED'


def test_no_portfolio_walkforward_is_explicit_missing_exit_and_risk(client,app):
    from test_walkforward_research import prepare_plan
    plan,_,_,_=prepare_plan(client,app)
    preview=g.preview_value(app.state.var_dir,g.SourceInput(family='WALKFORWARD',source_id=plan['id']))
    assert preview['manifest']['components']['exit']['status']=='UNKNOWN'
    assert preview['manifest']['components']['portfolio']['status']=='UNKNOWN'


def test_comparison_five_arm_and_v2_fixed_target_none_exit_are_distinct(client,app):
    from test_comparison_research import prepare_comparison
    comparison,body,_=prepare_comparison(client,app)
    for family,identifier in [('COMPARISON',comparison['id']),('PORTFOLIO',body['target_id'])]:
        source=g.SourceInput(family=family,source_id=identifier);p=g.preview_value(app.state.var_dir,source)
        assert all(v['status']=='RESOLVED' for key,v in p['manifest']['components'].items() if key!='exit')
        if family=='COMPARISON':
            assert p['manifest']['components']['exit']['value']['scope']=='FIVE_ARM_COMPARISON_NOT_ONE_STRATEGY'
            assert len(p['manifest']['components']['exit']['value']['arm_ids'])==5
        else:
            assert p['manifest']['component_resolution_version']==2
            assert p['manifest']['components']['exit']=={'status':'RESOLVED','value':{
                'scope':'FIXED_TARGET_SIMULATION_NOT_WHOLE_STRATEGY','candidate_policy':'NONE',
                'basis':'portfolio_research.execute_portfolio passes no exit_policy'}}
            assert p['manifest']['whole_strategy_manifest'] is False
        version=g.register_version(app.state.var_dir,g.RegisterInput(**source.model_dump(),expected_source_sha256=p['source_sha256']),family,'owner')
        req=append(app.state.var_dir,version,'REQUESTED','request');append(app.state.var_dir,version,'RESEARCH_USE_APPROVED','approve',req['head_sha256'])
        value=g.usage_eligibility(app.state.var_dir,version['id'])
        assert value['status']=='APPROVED_CURRENT',value
        assert value['external_qualification']=='UNKNOWN'
        assert value['live_authorized'] is False and value['promotion_authorized'] is False
        package=g.export_strategy_history(app.state.var_dir,version['id'])
        assert g.verify_strategy_history(package['snapshot'],package['sha256'])['status']=='VERIFIED'


def test_legacy_v1_portfolio_unknown_is_not_reinterpreted_by_new_v2_preview(client,app,monkeypatch):
    """Construct the historical v1 shape; never rewrite a persisted old manifest."""
    from test_comparison_research import prepare_comparison
    _,inputs,_=prepare_comparison(client,app)
    var=app.state.var_dir
    source=g.SourceInput(family='PORTFOLIO',source_id=inputs['target_id'])
    current_preview=g.preview_value
    def historical_preview(var,body):
        preview=copy.deepcopy(current_preview(var,body))
        manifest=preview['manifest']
        del manifest['component_resolution_version']
        manifest['components']['exit']={'status':'UNKNOWN','value':None}
        preview['manifest_sha256']=digest(manifest)
        return preview
    with monkeypatch.context() as fixture:
        fixture.setattr(g,'preview_value',historical_preview)
        p=g.preview_value(var,source)
        legacy=g.register_version(var,g.RegisterInput(**source.model_dump(),expected_source_sha256=p['source_sha256']),'legacy-v1-portfolio','owner')
    req=append(var,legacy,'REQUESTED','legacy-request')
    append(var,legacy,'RESEARCH_USE_APPROVED','legacy-approved',req['head_sha256'])
    old=g.export_strategy_history(var,legacy['id'])
    assert 'component_resolution_version' not in old['snapshot']['version']['content']['manifest']
    assert g.usage_eligibility(var,legacy['id'])['status']=='UNKNOWN'
    with pytest.raises(HTTPException):g.require_usage_eligible(var,legacy['id'])
    assert g.verify_strategy_history(old['snapshot'],old['sha256'])['status']=='VERIFIED'
    p=g.preview_value(var,source)
    assert p['manifest']['component_resolution_version']==2
    new=g.register_version(var,g.RegisterInput(**source.model_dump(),expected_source_sha256=p['source_sha256']),'new-v2-portfolio','owner')
    assert new['id']!=legacy['id']
    assert g.usage_eligibility(var,new['id'])['status']=='BLOCKED'
    req=append(var,new,'REQUESTED','v2-request')
    assert g.usage_eligibility(var,new['id'])['status']=='BLOCKED'
    append(var,new,'RESEARCH_USE_APPROVED','v2-approved',req['head_sha256'])
    eligibility=g.require_usage_eligible(var,new['id'])
    assert eligibility['status']=='APPROVED_CURRENT'
    assert eligibility['external_qualification']=='UNKNOWN'
    assert not eligibility['live_authorized'] and not eligibility['promotion_authorized']
    assert g.export_strategy_history(var,legacy['id'])==old
    assert g.usage_eligibility(var,legacy['id'])['status']=='UNKNOWN'
    with pytest.raises(HTTPException):g.require_usage_eligible(var,legacy['id'])
