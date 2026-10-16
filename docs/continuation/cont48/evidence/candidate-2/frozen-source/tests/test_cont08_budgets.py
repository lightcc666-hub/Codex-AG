import json,uuid,sqlite3
import pytest
from fastapi import HTTPException
from apps.api.core import database
from apps.api import budgets

def call(client,method,path,body):return getattr(client,method)('/api/v1'+path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())})
def draft(client,**kwargs):
    response=call(client,'post','/budgets/drafts',{'name':'test',**kwargs});assert response.status_code==201,response.text
    return response.json()
def publish(client,value):
    review=client.get('/api/v1/budgets/drafts/'+value['id']+'/preview').json()
    return call(client,'post','/budgets/drafts/'+value['id']+'/publish',{'expected_version':value['version'],'expected_effective_version':review['effective_version'],'preview_sha256':review['preview_sha256']})

def test_budget_draft_publish_and_rollback_preserve_spent_reserved(client):
    one=draft(client,category='translation',raw_input={'limit':'10.00','soft_threshold_percent':'80'})
    v1=publish(client,one);assert v1.status_code==201,v1.text
    reservation=call(client,'post','/budget-reservations',{'category':'translation','estimate':'4.00'}).json()
    assert call(client,'post',f"/budget-reservations/{reservation['id']}/settle",{'actual':'2.00'}).status_code==200
    second=draft(client,category='translation',raw_input={'limit':'20.00','soft_threshold_percent':'80'});assert publish(client,second).status_code==201
    rollback=draft(client,base_version_id=v1.json()['id'])
    assert publish(client,rollback).status_code==201
    row=client.get('/api/v1/budgets').json()['items'][0]
    assert row['limit']=='10.00' and row['spent']=='2.00' and row['reserved']=='0.00'
    snapshot=client.get('/api/v1/budget-reservations').json()['items'][0]
    assert snapshot['snapshot']['budget_version_id']==v1.json()['id'] and snapshot['snapshot']['actual'] is None and snapshot['actual']=='2.00'

def test_stale_preview_usage_and_permission_fail_closed(client,app):
    assert call(client,'put','/budgets',{'category':'translation','limit':'10.00'}).status_code==200
    value=draft(client,category='translation',raw_input={'limit':'2.00','soft_threshold_percent':'80'})
    review=client.get('/api/v1/budgets/drafts/'+value['id']+'/preview').json()
    assert call(client,'post','/budget-reservations',{'category':'translation','estimate':'3.00'}).status_code==201
    response=call(client,'post','/budgets/drafts/'+value['id']+'/publish',{'expected_version':value['version'],'expected_effective_version':review['effective_version'],'preview_sha256':review['preview_sha256']})
    assert response.status_code==409
    assert publish(client,value).status_code==409
    client.headers['Authorization']='Bearer '+app.state.tokens['researcher']
    assert call(client,'post','/budgets/drafts',{'name':'no','kind':'training_resources','raw_input':{}}).status_code==403

def test_training_unknown_attempt_retains_slot_and_never_refunds_attempt(app):
    limits={'max_rows':100,'max_seconds':5,'max_candidates':2,'configuration_version_id':None,'configuration_sha256':None}
    with database(app.state.var_dir) as c:
        snapshot=budgets.reserve_training(c,'job_one','model_one',limits)
        assert budgets.reserve_training(c,'job_one','model_one',limits)==snapshot
        budgets.claim_training(c,'job_one',1)
        budgets.finish_training(c,'job_one','OUTCOME_UNKNOWN',1)
        with pytest.raises(HTTPException):budgets.claim_training(c,'job_one',2)
        row=c.execute('SELECT * FROM training_reservations WHERE job_id=?',('job_one',)).fetchone()
        assert row['status']=='OUTCOME_UNKNOWN' and row['actual_wall_seconds'] is None
        assert c.execute('SELECT COUNT(*) FROM training_attempts').fetchone()[0]==1
    assert budgets.verify_training_snapshot(app.state.var_dir,snapshot)==snapshot
    changed={**snapshot,'limits':{**snapshot['limits'],'max_seconds':30}}
    with pytest.raises(HTTPException):budgets.verify_training_snapshot(app.state.var_dir,changed)

def test_queued_cancel_releases_only_unstarted_and_settlement_is_once(app):
    limits={'max_rows':100,'max_seconds':5,'max_candidates':2}
    with database(app.state.var_dir) as c:
        budgets.reserve_training(c,'job_one','model_one',limits);budgets.finish_training(c,'job_one','CANCELLED',0)
        budgets.reserve_training(c,'job_two','model_two',limits);budgets.claim_training(c,'job_two',1)
        with pytest.raises(HTTPException):budgets.finish_training(c,'job_two','CANCELLED',0)
        budgets.finish_training(c,'job_two','SUCCEEDED',1,1.25)
        budgets.finish_training(c,'job_two','SUCCEEDED',1,1.25)
        with pytest.raises(HTTPException):budgets.finish_training(c,'job_two','SUCCEEDED',1,2.0)
        assert c.execute('SELECT COUNT(*) FROM training_attempts').fetchone()[0]==1

def test_published_budget_and_reservation_snapshot_are_sql_immutable(client,app):
    assert call(client,'put','/budgets',{'category':'translation','limit':'10.00'}).status_code==200
    assert call(client,'post','/budget-reservations',{'category':'translation','estimate':'2.00'}).status_code==201
    for table in ('budget_policy_versions','budget_reservation_snapshots'):
        with pytest.raises(sqlite3.IntegrityError):
            with database(app.state.var_dir) as c:c.execute(f"UPDATE {table} SET payload='{{}}'")


def test_legacy_translation_selection_migration_exact_backup_and_guarded_rollback(client,app,monkeypatch):
    from apps.api import document_jobs as docs,artifact_migrations as migration
    from apps.api.platform import create_backup
    from tests.test_document_jobs import parsed_source
    content='Local selection migration fixture 271828.'
    _,parsed=parsed_source(client,content=content)
    config=docs.TranslatorConfig(enabled=True,model='offline-fixture',input_cost_per_million='1',output_cost_per_million='2')
    monkeypatch.setattr(docs,'translator_config',lambda:config)
    monkeypatch.setattr(docs,'validate_translator',lambda config:None)
    assert call(client,'put','/budgets',{'category':'translation','limit':'1.00'}).status_code==200
    queued=call(client,'post','/document-jobs/translate',{'parse_id':parsed['id'],'max_cost':'0.20'})
    assert queued.status_code==202,queued.text
    identifier=queued.json()['document_task_id']
    with database(app.state.var_dir,'research_catalog.sqlite') as c:
        current=json.loads(c.execute('SELECT data FROM document_task WHERE id=?',(identifier,)).fetchone()[0])
        old={k:v for k,v in current.items() if k!='segment_selection'};old['segments']=docs.translation_selection(app.state.var_dir,current)
        raw=json.dumps(old,ensure_ascii=False)
        c.execute('UPDATE document_task SET data=? WHERE id=?',(raw,identifier))
    backup=create_backup(app.state.var_dir)
    result=migration.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert not result['failed'],result
    record=next(r for r in migration.migration_status(app.state.var_dir)['items'] if r['owner_kind']=='document_selection')
    with database(app.state.var_dir,'research_catalog.sqlite') as c:
        converted=c.execute('SELECT data FROM document_task WHERE id=?',(identifier,)).fetchone()[0]
    assert content not in converted and 'segments' not in json.loads(converted)
    assert docs.translation_selection(app.state.var_dir,json.loads(converted))==old['segments']
    assert migration.rollback_artifact_migration(app.state.var_dir,record['id'])['status']=='ROLLED_BACK'
    with database(app.state.var_dir,'research_catalog.sqlite') as c:
        assert c.execute('SELECT data FROM document_task WHERE id=?',(identifier,)).fetchone()[0]==raw


def test_missing_training_reservation_cannot_claim_or_settle(app):
    with database(app.state.var_dir) as c:
        with pytest.raises(HTTPException):budgets.claim_training(c,'job_missing',1)
        with pytest.raises(HTTPException):budgets.finish_training(c,'job_missing','SUCCEEDED',1)
