"""Authoritative source graph and normalized-v3 contract, without arbitrary key walking."""
import copy
import uuid
import pytest
from fastapi import HTTPException
from apps.api.core import digest
from apps.api import change_control_resolver as resolver
from apps.api import research_strategy_governance as governance


def post(client,path,body):
    return client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())})


def register(var,family,source_id,version=2):
    preview=governance.preview_value(var,governance.SourceInput(family=family,source_id=source_id),resolution_version=version)
    return governance.register_version(var,governance.RegisterInput(family=family,source_id=source_id,
        expected_source_sha256=preview['source_sha256']),str(uuid.uuid4()),'owner',resolution_version=version)


def baseline(client,lookback=5):
    data=post(client,'/datasets/demo',{});assert data.status_code==201,data.text
    value=post(client,'/experiments',{'name':'change-source-fixture','dataset_id':data.json()['id'],'lookback':lookback})
    assert value.status_code==201,value.text
    return value.json()


def test_registered_v2_baseline_projects_v3_without_rewriting_history(client,app):
    before=baseline(client);version=register(app.state.var_dir,'RULE_BASELINE',before['id'])
    original=copy.deepcopy(governance.history_value(app.state.var_dir,version['id']))
    value=resolver.resolve_change_inputs(app.state.var_dir,version['id'])
    assert value['before']==value['after']
    assert value['before']['subject_id']==version['id']
    assert value['before']['component_resolution_version']==3
    from apps.api.change_impact_core import canonical_digest
    assert value['before']['sha256']==canonical_digest({k:v for k,v in value['before'].items() if k!='sha256'})
    assert value['graph']['coverage']['complete'],value['scan_details']
    assert value['graph']['roots']==[{k:value['before'][k] for k in ('type','id','sha256')}]
    assert governance.history_value(app.state.var_dir,version['id'])==original


def test_candidate_typed_source_difference_and_unknown_id_rejected(client,app):
    before=baseline(client);version=register(app.state.var_dir,'RULE_BASELINE',before['id'])
    after=baseline(client,lookback=7)
    value=resolver.resolve_change_inputs(app.state.var_dir,version['id'],{'family':'RULE_BASELINE','source_id':after['id']})
    assert value['before']['components']['features']!=value['after']['components']['features']
    with pytest.raises(HTTPException):resolver.resolve_change_inputs(app.state.var_dir,version['id'],{'family':'RULE_BASELINE','source_id':'missing'})


def test_unrelated_nodes_do_not_consume_reachable_graph_quota(tmp_path):
    inventory=resolver._Inventory(tmp_path)
    for i in range(300):inventory.node('MODEL','m'+str(i),{'i':i})
    root=inventory.nodes[('MODEL','m0')]
    inventory.node('PREDICTION','p',{'model_id':'m0'})
    inventory.link(('MODEL','m0'),('PREDICTION','p'),'prediction_batches.model_id')
    graph,details=inventory.graph({k:root[k] for k in ('type','id','sha256')})
    assert len(graph['nodes'])==2 and len(graph['edges'])==1
    assert graph['coverage']['complete'] and not graph['coverage']['truncated']
    assert details['unrelated_nodes']==299


def test_missing_typed_reference_and_reachable_overflow_block(tmp_path):
    inventory=resolver._Inventory(tmp_path)
    root_key=inventory.node('MODEL','root',{'f':1});root=inventory.nodes[root_key]
    for i in range(140):
        key=inventory.node('PREDICTION','p'+str(i),{'i':i})
        inventory.link(root_key,key,'prediction_batches.model_id')
    inventory.link(('MODEL','missing'),('PREDICTION','p0'),'prediction_batches.model_id')
    graph,details=inventory.graph({k:root[k] for k in ('type','id','sha256')})
    assert len(graph['nodes'])==resolver.MAX_NODES
    assert graph['coverage']['truncated'] and not graph['coverage']['complete']
    assert any(e['reason'].startswith('MISSING_DEPENDENCY') for e in details['errors'])


def test_model_not_applicable_is_explicit_but_missing_feature_is_unknown():
    content={'config':{'dataset_id':'ds_x'},'data':{'id':'ds_x'},'environment':{'dependency_lock_sha256':'f'*64}}
    source={'family':'MODEL','content':content}
    result=resolver.normalized_components(source)
    assert result['features']['status']=='UNKNOWN'
    for key in ('risk','cost','exit','portfolio'):
        assert result[key]=={'status':'RESOLVED','value':{'applicability':'NOT_APPLICABLE','reason':'MODEL_DIAGNOSTICS'}}


def test_feature_set_definition_order_units_bound_and_tampering_rejected():
    from test_model_feature_sets import snapshot
    features=snapshot()
    source={'family':'MODEL','content':{'config':{'feature_set_version_id':features['version_id']},
        'feature_set_snapshot':features,'data':{},'environment':{}}}
    result=resolver.normalized_components(source)
    assert result['features']['value']['ordered_schema']==features['schema']
    bad=copy.deepcopy(source);bad['content']['feature_set_snapshot']['columns'].reverse()
    with pytest.raises(HTTPException):resolver.normalized_components(bad)


def test_real_model_prediction_target_comparison_edges_and_inventory_cas(client,app):
    from test_comparison_research import prepare_comparison
    from apps.api.portfolio_research import read_object
    comparison,body,_=prepare_comparison(client,app)
    model_id=comparison['content']['model_diagnostics']['model_id']
    version=register(app.state.var_dir,'MODEL',model_id)
    resolved=resolver.resolve_change_inputs(app.state.var_dir,version['id'])
    graph=resolved['graph'];assert graph['coverage']['complete'],resolved['scan_details']
    verified=resolver.verify_resolved_graph(graph,resolved['scan_facts'])
    assert verified['status']=='VERIFIED_REACHABLE_FACTS'
    assert verified['whole_database_reconstructed'] is False
    assert verified['root_source_bindings'][0]['source_sha256']==resolved['before_source']['source_sha256']
    forged=copy.deepcopy(graph);forged['edges'][0]['provenance']['resolver']='forged.field'
    with pytest.raises(ValueError,match='FACT_EDGE_DERIVATION'):resolver.verify_resolved_graph(forged,resolved['scan_facts'])
    changed_facts=copy.deepcopy(resolved['scan_facts'])
    prediction_fact=next(f for f in changed_facts['nodes'] if f['type']=='PREDICTION')
    prediction_fact['content']['batch']['model_id']='unrelated-model'
    with pytest.raises(ValueError,match='FACT_CONTENT_HASH'):resolver.verify_resolved_graph(graph,changed_facts)
    keys={(n['type'],n['id']) for n in graph['nodes']}
    assert ('COMPARISON',comparison['id']) in keys
    target=read_object(app.state.var_dir,body['target_id'],'target')['content']
    assert ('PORTFOLIO',body['target_id']) in keys
    assert ('PREDICTION',target['inputs']['prediction_batch_id']) in keys
    register(app.state.var_dir,'MODEL',model_id)
    again=resolver.resolve_change_inputs(app.state.var_dir,version['id'])
    assert again['graph']['coverage']==graph['coverage']
    extra=post(client,'/model-experiments/'+model_id+'/predict',{'dataset_id':target['inputs']['dataset_id']})
    assert extra.status_code==200,extra.text
    changed=resolver.resolve_change_inputs(app.state.var_dir,version['id'])
    assert changed['graph']['coverage']['version']!=graph['coverage']['version']


def test_walkforward_period_report_uses_actual_plan_and_report_hashes(client,app):
    from test_cont42_report_governance import prepared
    from test_portfolio_research import ok
    plan,_,_,body=prepared(client,app)
    preview=ok(client,'/research-reports/preview',body)
    report=ok(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
    version=register(app.state.var_dir,'WALKFORWARD',plan['id'])
    value=resolver.resolve_change_inputs(app.state.var_dir,version['id'])
    assert value['graph']['coverage']['complete'],value['scan_details']
    edges=value['graph']['edges']
    assert any(e['source']['id']==plan['id'] and e['target']['id']==report['id'] for e in edges)
    report_version=register(app.state.var_dir,'PERIOD_REPORT',report['id'])
    projection=resolver.resolve_change_inputs(app.state.var_dir,report_version['id'])
    assert projection['before']['components']['dependencies']['value']['report_policy']==report['content']['policy']


def test_shadow_model_daily_and_report_typed_chain(client,app,monkeypatch):
    from test_shadow_runtime import prepare_shadow,daily
    from test_portfolio_research import ok
    fixture=prepare_shadow(client,app,monkeypatch)
    first=daily(client,fixture,62);assert first.status_code==200,first.text
    second=daily(client,fixture,63);assert second.status_code==200,second.text
    report=ok(client,'/reports',{'strategy_version':fixture['strategy']['id'],'period':'DAILY','period_date':fixture['dates'][63]})
    version=register(app.state.var_dir,'MODEL',fixture['config']['model_experiment_id'])
    value=resolver.resolve_change_inputs(app.state.var_dir,version['id'])
    assert value['graph']['coverage']['complete'],value['scan_details']
    keys={(n['type'],n['id']) for n in value['graph']['nodes']}
    assert ('SHADOW_STRATEGY',fixture['strategy']['id']) in keys
    assert ('DAILY_RUN',second.json()['id']) in keys
    assert ('SHADOW_REPORT',report['id']) in keys


def test_global_scan_limit_is_blocked_not_a_complete_partial_inventory(client,app,monkeypatch):
    before=baseline(client);version=register(app.state.var_dir,'RULE_BASELINE',before['id'])
    monkeypatch.setattr(resolver,'MAX_SCAN_ROWS',0)
    result=resolver.resolve_change_inputs(app.state.var_dir,version['id'])
    assert result['graph']['coverage']['truncated']
    assert not result['graph']['coverage']['complete']


def test_period_report_does_not_hide_unknown_plan_dependencies():
    plan={'family':'WALKFORWARD','content':{'portfolio_protocol':None,'model_config':{'factors':['momentum']},'frequency':'1d'}}
    report={'family':'PERIOD_REPORT','content':{'source':{},'policy':{},'report_input':{}}}
    result=resolver.normalized_components(report,resolved_plan=plan)
    assert result['dependencies']['status']=='UNKNOWN'
    assert result['dependencies']['value']['plan_dependencies']['status']=='UNKNOWN'
