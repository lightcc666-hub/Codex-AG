import copy
import json
import sqlite3
import uuid
import pytest
from apps.api.quant import ExperimentInput, execute_backtest
from apps.api.research_config import PARAMETERS

def post(client,path,body):
    return client.post(path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())})
def raw():
    model=ExperimentInput(name='fixture',dataset_id='fixture').model_dump()
    return {key:str(model[key]) for key in PARAMETERS}
def draft(client,values=None,**kw):
    response=post(client,'/api/v1/research-configs/drafts',{'name':'研究配置','raw_input':values or raw(),**kw});assert response.status_code==201,response.text;return response.json()
def publish(client,item):
    preview=client.get('/api/v1/research-configs/drafts/'+item['id']+'/preview').json()
    r=post(client,'/api/v1/research-configs/drafts/'+item['id']+'/publish',{'expected_version':preview['draft']['version'],'preview_sha256':preview['preview_sha256']});assert r.status_code==201,r.text;return r.json()

def test_raw_parsed_units_preview_and_immutable_publication(client,app):
    original=raw();original['commission_rate']='0.000300';item=draft(client,original)
    assert item['raw_input']['commission_rate']=='0.000300'
    preview=client.get('/api/v1/research-configs/drafts/'+item['id']+'/preview').json()
    assert len(preview['diff'])==len(PARAMETERS) and all(x['changed'] for x in preview['diff'])
    version=publish(client,item);assert version['published_by']=='owner' and version['scope']=='daily_research_only'
    with sqlite3.connect(app.state.var_dir/'business.sqlite') as db:
        with pytest.raises(sqlite3.IntegrityError):db.execute('UPDATE research_config_versions SET payload=? WHERE id=?',('{}',version['id']))
        with pytest.raises(sqlite3.IntegrityError):db.execute('DELETE FROM research_config_versions WHERE id=?',(version['id'],))
    assert client.get('/api/v1/research-configs/versions/'+version['id']).json()==version

@pytest.mark.parametrize('change',[{'commission_rate':''},{'lookback':'1.2'},{'initial_cash':'0'},{'train_ratio':'NaN'},{'max_participation':'0'},{'minimum_commission':'100000','top_n':'100'},{'unknown':'1'}])
def test_invalid_no_implicit_zero(client,change):
    values=raw();values.update(change)
    assert post(client,'/api/v1/research-configs/drafts',{'name':'无效','raw_input':values}).status_code==422

def test_draft_cas_stale_preview_and_no_publish_without_correct_diff(client):
    item=draft(client);path='/api/v1/research-configs/drafts/'+item['id'];preview=client.get(path+'/preview').json()
    values=raw();values['commission_rate']='0.001'
    payload={'name':'新手续费','raw_input':values,'expected_version':item['version']}
    updated=client.put(path,json=payload,headers={'Idempotency-Key':str(uuid.uuid4())});assert updated.status_code==200
    stale=client.put(path,json=payload,headers={'Idempotency-Key':str(uuid.uuid4())});assert stale.status_code==409 and stale.json()['error']['code']=='VERSION_CONFLICT'
    assert {'field':'commission_rate','latest_value':'0.001'} in stale.json()['error']['conflict']['fields']
    assert post(client,path+'/publish',{'expected_version':updated.json()['version'],'preview_sha256':preview['preview_sha256']}).status_code==409
    assert client.get('/api/v1/research-configs/versions').json()['items']==[]

def test_rollback_is_new_publication_and_old_experiment_rerun_unchanged(client,app):
    first=publish(client,draft(client))
    ds=post(client,'/api/v1/datasets/demo',{}).json()
    exp=post(client,'/api/v1/experiments',{'name':'旧版本','dataset_id':ds['id'],'configuration_version_id':first['id']});assert exp.status_code==201,exp.text
    exp=exp.json();before=execute_backtest({'experiment_id':exp['id']},app.state.var_dir)
    changed=raw();changed['commission_rate']='0.002'
    second=publish(client,draft(client,changed,base_version_id=first['id']))
    assert client.get('/api/v1/experiments/'+exp['id']).json()['manifest']==exp['manifest']
    again=execute_backtest({'experiment_id':exp['id']},app.state.var_dir)
    assert before['metrics']==again['metrics'] and before['trades']==again['trades']
    newer=post(client,'/api/v1/experiments',{'name':'新版本重评','dataset_id':ds['id'],'configuration_version_id':second['id']}).json()
    assert newer['config']['commission_rate']=='0.002' and exp['config']['commission_rate']=='0.0003'
    rollback=post(client,'/api/v1/research-configs/drafts',{'name':'明确回退','base_version_id':first['id']});assert rollback.status_code==201
    third=publish(client,rollback.json());assert third['id'] not in (first['id'],second['id']) and third['parsed']==first['parsed']
    assert client.get('/api/v1/research-configs/versions/'+second['id']).json()==second
    assert newer['manifest']['configuration_snapshot']['effective_parameters']==second['parsed']

def test_explicit_inline_override_rejected_legacy_retains_defaults(client):
    version=publish(client,draft(client));ds=post(client,'/api/v1/datasets/demo',{}).json()
    bad=post(client,'/api/v1/experiments',{'name':'冲突','dataset_id':ds['id'],'configuration_version_id':version['id'],'commission_rate':'0.003'})
    assert bad.status_code==409 and bad.json()['error']['code']=='CONFIG_INLINE_CONFLICT'
    old=post(client,'/api/v1/experiments',{'name':'旧客户端','dataset_id':ds['id']}).json()
    assert old['manifest']['configuration_snapshot']['origin']=='LEGACY_INLINE_DEFAULTS' and old['config']['commission_rate']=='0.0003'

def test_viewer_cannot_publish_configuration(client,app):
    item=draft(client);preview=client.get('/api/v1/research-configs/drafts/'+item['id']+'/preview').json()
    client.headers['Authorization']='Bearer '+app.state.tokens['viewer']
    assert post(client,'/api/v1/research-configs/drafts/'+item['id']+'/publish',{'expected_version':item['version'],'preview_sha256':preview['preview_sha256']}).status_code==403

@pytest.mark.parametrize('field,value',[('schema_version','future-v2'),('scope','live')])
def test_hash_valid_incompatible_version_fails_closed(client,app,field,value):
    from apps.api.core import digest
    version=publish(client,draft(client));identifier=version.pop('id');version['id']=identifier;version.pop('sha256');version[field]=value
    with sqlite3.connect(app.state.var_dir/'business.sqlite') as db:
        db.execute('DROP TRIGGER research_config_no_update')
        db.execute('UPDATE research_config_versions SET payload=?,sha256=? WHERE id=?',(json.dumps(version),digest(version),identifier))
    result=client.get('/api/v1/research-configs/versions/'+identifier)
    assert result.status_code==409 and result.json()['error']['code']=='CONFIG_SCHEMA_UNSUPPORTED'
    assert post(client,'/api/v1/research-configs/drafts',{'name':'不兼容回退','base_version_id':identifier}).status_code==409
