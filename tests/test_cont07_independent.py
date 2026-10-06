"""Independent E006 reference-only and legacy adoption acceptance probes."""
import json
import uuid
from pathlib import Path
import pytest
from apps.api.core import database


def mutate(client,path,body):
    return client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())})


def manual_pair(client):
    source='Independent migration paragraph 314159.\n\nA second stable original paragraph.'
    item=mutate(client,'/research-items/imports',{'title':'CONT07 independent fixture','source_url':'https://example.org/cont07-manual','license':'CC-BY-4.0'})
    assert item.status_code in (200,201),item.text
    item_id=item.json()['id']
    response=mutate(client,f'/research-items/{item_id}/versions',{'version':'manual-v1','content':source,'license':'CC-BY-4.0'})
    assert response.status_code==201,response.text
    version=response.json()
    translated='独立迁移段落314159。'
    response=mutate(client,f"/research-versions/{version['id']}/translations",{'segments':[{'anchor':'paragraph:1','original':source.split('\n\n')[0],'translation':translated}],'terminology_version':'independent-v1','notes':'synthetic manual fixture'})
    assert response.status_code==201,response.text
    return item_id,version,response.json(),source,translated


def test_new_manual_payload_is_reference_only_but_api_hydrates_original_and_translation(client,app):
    item_id,version,translation,source,translated=manual_pair(client)
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        raw_version=conn.execute('SELECT data FROM research_version WHERE id=?',(version['id'],)).fetchone()[0]
        raw_translation=conn.execute('SELECT data FROM translation_job WHERE id=?',(translation['id'],)).fetchone()[0]
    for raw in (raw_version,raw_translation):
        value=json.loads(raw)
        assert not {'content','segments'} & set(value),value.keys()
        assert source.split('\n\n')[0] not in raw
        assert translated not in raw
    response=client.get('/api/v1/research-items/'+item_id)
    assert response.status_code==200,response.text
    actual=next(x for x in response.json()['versions'] if x['id']==version['id'])
    assert actual['content']==source
    assert actual['segments'][0]['original']==source.split('\n\n')[0]
    actual_translation=next(x for x in actual['translations'] if x['id']==translation['id'])
    assert actual_translation['segments'][0]['translation']==translated
    assert actual['sha256']==version['sha256']


def legacy_manual_pair(client,app):
    """Reconstruct known pre-reference-v1 manual row schema, not historical provenance."""
    item_id,version,translation,source,translated=manual_pair(client)
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        for table,value in [('research_version',version),('translation_job',translation)]:
            legacy={k:v for k,v in value.items() if k not in ('publication_ref','publication_intent','publication_status','translations','duplicate')}
            assert 'segments' in legacy
            conn.execute(f'UPDATE {table} SET data=? WHERE id=?',(json.dumps(legacy,ensure_ascii=False),legacy['id']))
    return item_id,version,translation,source,translated


def test_legacy_manual_adoption_requires_verified_backup_and_preserves_api_identity(client,app):
    from apps.api.artifact_migrations import migrate_artifacts
    from apps.api.platform import create_backup
    item_id,version,translation,source,translated=legacy_manual_pair(client,app)
    with pytest.raises(Exception):migrate_artifacts(app.state.var_dir,backup_id='missing-independent-backup')
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        before=conn.execute('SELECT data FROM research_version WHERE id=?',(version['id'],)).fetchone()[0]
        assert json.loads(before)['content']==source
    backup=create_backup(app.state.var_dir)
    result=migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert not result['failed'],result
    assert result['completed'],result
    response=client.get('/api/v1/research-items/'+item_id)
    assert response.status_code==200,response.text
    actual=next(x for x in response.json()['versions'] if x['id']==version['id'])
    assert actual['content']==source and actual['created_at']==version['created_at']
    assert actual['sha256']==version['sha256'] and actual['path']==version['path']
    assert next(x for x in actual['translations'] if x['id']==translation['id'])['segments'][0]['translation']==translated
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        for table,identifier in [('research_version',version['id']),('translation_job',translation['id'])]:
            saved=json.loads(conn.execute(f'SELECT data FROM {table} WHERE id=?',(identifier,)).fetchone()[0])
            assert not {'content','segments'} & saved.keys()
    repeat=migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert not repeat['failed'] and not repeat['completed'],repeat


def test_reference_only_manual_content_survives_real_backup_restore(client,app,tmp_path):
    from apps.api.platform import create_backup,restore_backup
    from apps.api.main import create_app
    from fastapi.testclient import TestClient
    item_id,version,translation,source,translated=manual_pair(client)
    backup=create_backup(app.state.var_dir); restored=tmp_path/'restored'
    restore_backup(Path(app.state.var_dir)/'backups'/backup['id'],restored)
    restored_app=create_app(restored)
    with TestClient(restored_app) as c:
        c.headers['Authorization']='Bearer '+restored_app.state.tokens['owner']
        response=c.get('/api/v1/research-items/'+item_id)
        assert response.status_code==200,response.text
        actual=next(x for x in response.json()['versions'] if x['id']==version['id'])
        assert actual['content']==source
        assert next(x for x in actual['translations'] if x['id']==translation['id'])['segments'][0]['translation']==translated


def test_stale_backup_cannot_authorize_migration_of_changed_legacy_row(client,app):
    from apps.api.artifact_migrations import migrate_artifacts
    from apps.api.platform import create_backup
    _,version,_,_,_=legacy_manual_pair(client,app)
    backup=create_backup(app.state.var_dir)
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        value=json.loads(conn.execute('SELECT data FROM research_version WHERE id=?',(version['id'],)).fetchone()[0])
        value['rights_evidence']='New evidence after the backup must survive.'
        current=json.dumps(value,ensure_ascii=False)
        conn.execute('UPDATE research_version SET data=? WHERE id=?',(current,version['id']))
    report=migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert any(x['owner_id']==version['id'] and x['code']=='MIGRATION_BACKUP_COVERAGE' for x in report['failed']),report
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        assert conn.execute('SELECT data FROM research_version WHERE id=?',(version['id'],)).fetchone()[0]==current


def test_migration_rollback_is_idempotent_and_cannot_overwrite_later_metadata(client,app):
    from apps.api.artifact_migrations import migrate_artifacts,migration_status,rollback_artifact_migration
    from apps.api.platform import create_backup
    from fastapi import HTTPException
    _,version,translation,_,_=legacy_manual_pair(client,app)
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        original=conn.execute('SELECT data FROM research_version WHERE id=?',(version['id'],)).fetchone()[0]
    backup=create_backup(app.state.var_dir)
    assert not migrate_artifacts(app.state.var_dir,backup_id=backup['id'])['failed']
    records=migration_status(app.state.var_dir)['items']
    parse=next(x for x in records if x['owner_id']==version['id'])
    trans=next(x for x in records if x['owner_id']==translation['id'])
    assert rollback_artifact_migration(app.state.var_dir,parse['id'])['status']=='ROLLED_BACK'
    assert rollback_artifact_migration(app.state.var_dir,parse['id'])['status']=='ROLLED_BACK'
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        assert conn.execute('SELECT data FROM research_version WHERE id=?',(version['id'],)).fetchone()[0]==original
        row=json.loads(conn.execute('SELECT data FROM translation_job WHERE id=?',(translation['id'],)).fetchone()[0]);row['notes']='later owner change'
        changed=json.dumps(row);conn.execute('UPDATE translation_job SET data=? WHERE id=?',(changed,translation['id']))
    with pytest.raises(HTTPException) as error:rollback_artifact_migration(app.state.var_dir,trans['id'])
    assert error.value.detail['code']=='MIGRATION_ROLLBACK_CONFLICT'
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        assert conn.execute('SELECT data FROM translation_job WHERE id=?',(translation['id'],)).fetchone()[0]==changed
    forward=migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert not forward['failed'],forward
    assert forward['completed']


def test_partial_migration_stage_failure_retains_original_and_other_rows_recover(client,app,monkeypatch):
    from apps.api import artifact_migrations as migration
    from apps.api.platform import create_backup
    _,version,translation,_,_=legacy_manual_pair(client,app)
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        original=conn.execute('SELECT data FROM research_version WHERE id=?',(version['id'],)).fetchone()[0]
    backup=create_backup(app.state.var_dir); real=migration._adopt
    def fail_parse(var_dir,kind,value,identifier,payload,owner_id):
        if kind=='manual_parse':raise OSError('synthetic publication storage failure')
        return real(var_dir,kind,value,identifier,payload,owner_id)
    monkeypatch.setattr(migration,'_adopt',fail_parse)
    result=migration.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert any(x['owner_id']==version['id'] for x in result['failed']),result
    assert result['completed'],result
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        assert conn.execute('SELECT data FROM research_version WHERE id=?',(version['id'],)).fetchone()[0]==original
    monkeypatch.setattr(migration,'_adopt',real)
    retried=migration.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert not retried['failed'] and retried['completed'],retried


def test_committed_pending_owner_has_intent_only_until_recovery_publishes(client,app,monkeypatch):
    from apps.api import artifact_publication as ap
    item=mutate(client,'/research-items/imports',{'title':'Pending-only owner','source_url':'https://example.org/cont07-pending','license':'CC-BY-4.0'}).json()
    real=ap._publish_committed
    def failed_callback(*args,**kwargs):raise OSError('synthetic callback unavailable')
    monkeypatch.setattr(ap,'_publish_committed',failed_callback)
    response=mutate(client,'/research-items/'+item['id']+'/versions',{'version':'pending-v1','content':'Pending original payload.','license':'CC-BY-4.0'})
    assert response.status_code>=500,response.text
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        value=json.loads(conn.execute('SELECT data FROM research_version WHERE item_id=?',(item['id'],)).fetchone()[0])
        assert value.get('publication_intent') and not value.get('publication_ref')
        assert not {'content','segments'} & value.keys()
    blocked=client.get('/api/v1/research-items/'+item['id'])
    assert blocked.status_code==409,blocked.text
    monkeypatch.setattr(ap,'_publish_committed',real)
    report=ap.recover_publications(app.state.var_dir)
    assert value['publication_intent'] in report['published'],report
    good=client.get('/api/v1/research-items/'+item['id'])
    assert good.status_code==200,good.text
    assert good.json()['versions'][0]['content']=='Pending original payload.'
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        activated=json.loads(conn.execute('SELECT data FROM research_version WHERE id=?',(value['id'],)).fetchone()[0])
        assert activated.get('publication_ref') and not activated.get('publication_intent')


def test_original_delivered_daily_snapshot_adoption_preserves_missing_amount_and_bytes(tmp_path):
    import hashlib,sys,types,zipfile
    from apps.api.core import init_core
    from apps.api.main import create_app
    from apps.api import data
    from apps.api.platform import create_backup
    from apps.api.artifact_migrations import migrate_artifacts,rollback_artifact_migration
    archive=Path(__file__).resolve().parents[1]/'docs/continuation/cont05/inputs/original-delivered.zip'
    assert hashlib.sha256(archive.read_bytes()).hexdigest()=='e0f5aeb5821051bc9a2ad3e7f2602b86a56b862698ae852b858d949cf53dfa1e'
    with zipfile.ZipFile(archive) as z:original=z.read('ashare-research-system/apps/api/data.py')
    module=types.ModuleType('apps.api._cont07_original_data');module.__package__='apps.api';sys.modules[module.__name__]=module
    exec(compile(original,'original-delivered/data.py','exec'),module.__dict__)
    init_core(tmp_path);module.init_storage(tmp_path)
    request=types.SimpleNamespace(app=types.SimpleNamespace(state=types.SimpleNamespace(var_dir=tmp_path)))
    old=module.publish_dataset(request,module.DatasetImport.model_validate({'name':'Original v1 independent','source':'synthetic-old-module','license':'synthetic fixture','synthetic':True,'rows':[{'symbol':'SH.600000','date':'2025-01-02','open':'10','high':'11','low':'9','close':'10.5','volume':1234,'available_at':'2025-01-02T15:05:00+08:00','ingested_at':'2025-01-03T08:00:00+08:00'}]}))
    old_bytes=(tmp_path/old['path']).read_bytes();create_app(tmp_path)
    backup=create_backup(tmp_path);result=migrate_artifacts(tmp_path,backup_id=backup['id'])
    assert not result['failed'] and result['completed'],result
    actual=data.get_dataset_manifest(tmp_path,old['id']);assert actual['publication_status']=='PUBLISHED'
    assert actual['id']==old['id'] and actual['created_at']==old['created_at'] and actual['sha256']==old['sha256']
    assert (tmp_path/old['path']).read_bytes()==old_bytes
    rows=data.load_rows(tmp_path,old['id']);assert rows[0]['volume']==1234 and 'amount_cny' not in rows[0]
    manifest=json.loads((tmp_path/actual['publication_ref']['manifest_path']).read_text())
    assert manifest['provenance']['kind']=='LEGACY_ADOPTION' and manifest['provenance']['historical_publication_claimed'] is False
    assert rollback_artifact_migration(tmp_path,result['completed'][0])['status']=='ROLLED_BACK'
    from apps.api.artifact_publication import recover_publications
    recover_publications(tmp_path)
    assert data.load_rows(tmp_path,old['id'])==rows and (tmp_path/old['path']).read_bytes()==old_bytes


def test_crash_after_activation_before_migration_journal_completion_is_recoverable(client,app,monkeypatch):
    from apps.api import artifact_migrations as migration
    from apps.api.platform import create_backup
    _,version,_,_,_=legacy_manual_pair(client,app)
    backup=create_backup(app.state.var_dir); real=migration._update
    def fail_applied(var_dir,identifier,status,**fields):
        if status=='APPLIED':raise OSError('synthetic postactivation journal failure')
        return real(var_dir,identifier,status,**fields)
    monkeypatch.setattr(migration,'_update',fail_applied)
    first=migration.migrate_artifacts(app.state.var_dir,backup_id=backup['id']);assert first['failed']
    monkeypatch.setattr(migration,'_update',real)
    retry=migration.migrate_artifacts(app.state.var_dir,backup_id=backup['id']);assert not retry['failed'],retry
    record=next(x for x in migration.migration_status(app.state.var_dir)['items'] if x['owner_id']==version['id'])
    assert record['status']=='APPLIED',record
    assert migration.rollback_artifact_migration(app.state.var_dir,record['id'])['status']=='ROLLED_BACK'


def config_raw():
    return {'strategy':'momentum','initial_cash':'100000.00','lookback':'20','top_n':'3','holding_days':'5','stop_loss':'0.08','commission_rate':'0.000300','minimum_commission':'5.00','stamp_tax':'0.001','slippage_bps':'10','train_ratio':'0.7','max_participation':'0.1','annualization_days':'252'}


def test_concurrent_config_publication_same_review_is_single_version(client):
    from concurrent.futures import ThreadPoolExecutor
    created=mutate(client,'/research-configs/drafts',{'name':'Independent concurrent review','raw_input':config_raw()})
    assert created.status_code==201,created.text
    path='/research-configs/drafts/'+created.json()['id']
    preview=client.get('/api/v1'+path+'/preview').json()
    body={'expected_version':preview['draft']['version'],'preview_sha256':preview['preview_sha256']}
    with ThreadPoolExecutor(max_workers=2) as pool:responses=list(pool.map(lambda _:mutate(client,path+'/publish',body),range(2)))
    assert sorted(x.status_code for x in responses)==[201,409],[x.text for x in responses]
    versions=client.get('/api/v1/research-configs/versions').json()['items']
    assert len(versions)==1 and versions[0]['raw_input']['commission_rate']=='0.000300'
    assert versions[0]['published_by']=='owner'


@pytest.mark.parametrize('field,value',[('lookback','２０'),('initial_cash','NaN'),('slippage_bps','Infinity'),('commission_rate',None),('top_n',True)])
def test_configuration_rejects_ambiguous_nonfinite_or_nontext_input(client,field,value):
    raw=config_raw();raw[field]=value
    bad=mutate(client,'/research-configs/drafts',{'name':'Invalid independent input','raw_input':raw})
    assert bad.status_code==422,bad.text
    assert client.get('/api/v1/research-configs/drafts').json()['items']==[]


def test_configuration_semantically_equal_raw_edit_requires_fresh_preview(client):
    raw=config_raw();created=mutate(client,'/research-configs/drafts',{'name':'Raw precision matters','raw_input':raw});assert created.status_code==201,created.text
    path='/research-configs/drafts/'+created.json()['id'];before=client.get('/api/v1'+path+'/preview').json()
    raw['commission_rate']='0.0003'
    changed=client.put('/api/v1'+path,json={'name':'Raw precision matters','raw_input':raw,'expected_version':created.json()['version']},headers={'Idempotency-Key':str(uuid.uuid4())})
    assert changed.status_code==200,changed.text
    stale=mutate(client,path+'/publish',{'expected_version':changed.json()['version'],'preview_sha256':before['preview_sha256']})
    assert stale.status_code==409 and stale.json()['error']['code']=='CONFIG_PREVIEW_STALE',stale.text
    after=client.get('/api/v1'+path+'/preview').json();assert before['preview_sha256']!=after['preview_sha256']
    from decimal import Decimal
    assert Decimal(before['draft']['parsed']['commission_rate'])==Decimal(after['draft']['parsed']['commission_rate'])
    assert {k:v for k,v in before['draft']['parsed'].items() if k!='commission_rate'}=={k:v for k,v in after['draft']['parsed'].items() if k!='commission_rate'}
    assert client.get('/api/v1/research-configs/versions').json()['items']==[]


def test_exact_cached_manual_response_is_reference_only_and_tamper_blocks_replay(client,app):
    from apps.api.core import digest
    item=mutate(client,'/research-items/imports',{'title':'Replay artifact','source_url':'https://example.org/cont07-replay','license':'CC-BY-4.0'}).json()
    key=str(uuid.uuid4());path='/api/v1/research-items/'+item['id']+'/versions';body={'version':'replay-v1','content':'Unique independent cached content 271828.','license':'CC-BY-4.0'}
    first=client.post(path,json=body,headers={'Idempotency-Key':key});assert first.status_code==201,first.text
    replay=client.post(path,json=body,headers={'Idempotency-Key':key})
    assert replay.status_code==201 and replay.json()==first.json()
    assert replay.headers['x-idempotent-replay']=='true'
    scope=digest({'actor':'owner','key':key})
    with database(app.state.var_dir) as conn:
        row=conn.execute('SELECT response FROM api_idempotency WHERE scope=?',(scope,)).fetchone()[0]
        envelope=json.loads(row);assert envelope['artifact_encoding']=='payload-reference-v1'
        assert body['content'] not in row and 'body' not in envelope
    # The outer cache file is intact; its nested original publication is corrupted.
    (Path(app.state.var_dir)/first.json()['publication_ref']['path']).write_text('{}')
    corrupt=client.post(path,json=body,headers={'Idempotency-Key':key})
    assert corrupt.status_code==409,corrupt.text
    status=client.get('/api/v1/request-status/'+key);assert status.status_code==409,status.text
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        assert conn.execute('SELECT COUNT(*) FROM research_version WHERE item_id=?',(item['id'],)).fetchone()[0]==1


def test_cache_publication_failure_preserves_unknown_key_and_does_not_repeat_mutation(client,app,monkeypatch):
    from apps.api import response_payloads
    from apps.api.core import digest
    real=response_payloads.stage_payload
    def fail_cache(var_dir,kind,identifier,payload):
        if kind=='api_response':raise OSError('synthetic cache disk failure')
        return real(var_dir,kind,identifier,payload)
    monkeypatch.setattr(response_payloads,'stage_payload',fail_cache)
    key=str(uuid.uuid4());body={'project_name':'One committed configuration','timezone':'Asia/Shanghai','mode':'research','onboarding_complete':False,'expected_version':0}
    first=client.put('/api/v1/settings',json=body,headers={'Idempotency-Key':key});assert first.status_code>=500,first.text
    monkeypatch.setattr(response_payloads,'stage_payload',real)
    repeat=client.put('/api/v1/settings',json=body,headers={'Idempotency-Key':key})
    assert repeat.status_code==409 and repeat.json()['error']['code']=='REQUEST_OUTCOME_UNKNOWN',repeat.text
    current=client.get('/api/v1/settings').json();assert current['project_name']==body['project_name'] and current['version']==1
    with database(app.state.var_dir) as conn:
        record=conn.execute('SELECT status,response FROM api_idempotency WHERE scope=?',(digest({'actor':'owner','key':key}),)).fetchone()
        assert record['status']==0 and json.loads(record['response'])['state']=='PENDING'


def test_legacy_cache_adoption_preserves_exact_replay_and_unknown_keys(client,app):
    from apps.api.core import digest
    from apps.api.platform import create_backup
    from apps.api.artifact_migrations import migrate_artifacts
    key=str(uuid.uuid4());body={'title':'Legacy replay immutable response','source_url':'https://example.org/cont07-old-cache','license':'CC-BY-4.0'};path='/api/v1/research-items/imports'
    first=client.post(path,json=body,headers={'Idempotency-Key':key});assert first.status_code==201,first.text
    scope=digest({'actor':'owner','key':key});unknown=digest({'actor':'owner','key':'independent-unknown'})
    with database(app.state.var_dir) as conn:
        conn.execute('UPDATE api_idempotency SET response=? WHERE scope=?',(json.dumps(first.json()),scope))
        conn.execute('INSERT INTO api_idempotency VALUES(?,?,?,?,?)',(unknown,'synthetic-fingerprint',0,'{"state":"PENDING"}','2025-01-01T00:00:00+00:00'))
    backup=create_backup(app.state.var_dir);report=migrate_artifacts(app.state.var_dir,backup_id=backup['id']);assert not report['failed'],report
    with database(app.state.var_dir) as conn:
        stored=json.loads(conn.execute('SELECT response FROM api_idempotency WHERE scope=?',(scope,)).fetchone()[0]);assert stored['artifact_encoding']=='payload-reference-v1'
        pending=conn.execute('SELECT status,response FROM api_idempotency WHERE scope=?',(unknown,)).fetchone();assert pending['status']==0 and pending['response']=='{"state":"PENDING"}'
    replay=client.post(path,json=body,headers={'Idempotency-Key':key});assert replay.status_code==first.status_code and replay.json()==first.json()


def test_job_result_publication_callback_failure_is_unreadable_until_recovered(client,app,monkeypatch):
    import types
    from apps.api import jobs,artifact_publication as ap
    kind='independent-cont07-result';monkeypatch.setitem(jobs.handlers,kind,lambda payload:payload)
    job=jobs.enqueue(types.SimpleNamespace(app=app),kind,{'fixture':'offline'})
    client.headers['Authorization']='Bearer '+app.state.tokens['research_worker']
    claimed=mutate(client,'/internal/jobs/claim',{'worker_id':'independent-worker'}).json()['job'];assert claimed['id']==job['id']
    real=ap._publish_committed
    def fail_result(var_dir,publication_id):
        if ap._record(var_dir,publication_id)['owner_kind']=='job_result':raise OSError('synthetic job-result callback crash')
        return real(var_dir,publication_id)
    monkeypatch.setattr(ap,'_publish_committed',fail_result)
    output={'segments':[{'original':'Independent terminal payload 161803.','translation':'独立终态结果。'}]}
    complete=mutate(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'independent-worker','fence':claimed['fence'],'result':output})
    assert complete.status_code>=500,complete.text
    with database(app.state.var_dir) as conn:
        row=conn.execute('SELECT status,result FROM jobs WHERE id=?',(job['id'],)).fetchone();assert row['status']=='SUCCEEDED'
        stored=json.loads(row['result']);assert stored['publication_intent'] and not stored.get('publication_ref') and 'segments' not in row['result']
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    assert client.get('/api/v1/jobs/'+job['id']).status_code==409
    monkeypatch.setattr(ap,'_publish_committed',real);recovered=ap.recover_publications(app.state.var_dir);assert stored['publication_intent'] in recovered['published']
    actual=client.get('/api/v1/jobs/'+job['id']);assert actual.status_code==200 and actual.json()['result']==output
    assert actual.json()['attempt']==1 and actual.json()['status']=='SUCCEEDED'


def test_failed_partial_search_result_remains_readable_without_claiming_success(client,app,monkeypatch):
    import types
    from apps.api import jobs
    monkeypatch.setitem(jobs.handlers,'literature_search',lambda payload:payload)
    monkeypatch.delitem(jobs.publishers,'literature_search',raising=False)
    job=jobs.enqueue(types.SimpleNamespace(app=app),'literature_search',{'synthetic':True})
    client.headers['Authorization']='Bearer '+app.state.tokens['research_worker']
    claimed=mutate(client,'/internal/jobs/claim',{'worker_id':'partial-search-worker'}).json()['job']
    partial={'status':'PARTIAL','items':[{'title':'Confirmed first page only'}],'coverage':'not complete'}
    response=mutate(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'partial-search-worker','fence':claimed['fence'],'result':partial})
    assert response.status_code==200,response.text
    assert response.json()['status']=='FAILED' and response.json()['result']==partial
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    read=client.get('/api/v1/jobs/'+job['id']);assert read.status_code==200 and read.json()['result']==partial
    assert read.json()['status']=='FAILED'


@pytest.mark.parametrize('marker',[None,'unsupported-reference-v99'])
def test_missing_or_unknown_cache_encoding_cannot_replay_envelope_as_business_response(client,app,marker):
    from apps.api.core import digest
    key=str(uuid.uuid4());body={'title':'Encoding sentinel','source_url':'https://example.org/encoding-sentinel','license':'CC-BY-4.0'};path='/api/v1/research-items/imports'
    first=client.post(path,json=body,headers={'Idempotency-Key':key});assert first.status_code==201,first.text
    scope=digest({'actor':'owner','key':key})
    with database(app.state.var_dir) as conn:
        row=json.loads(conn.execute('SELECT response FROM api_idempotency WHERE scope=?',(scope,)).fetchone()[0])
        if marker is None:row.pop('artifact_encoding')
        else:row['artifact_encoding']=marker
        conn.execute('UPDATE api_idempotency SET response=? WHERE scope=?',(json.dumps(row),scope))
    response=client.post(path,json=body,headers={'Idempotency-Key':key})
    assert response.status_code==409 and response.json()['error']['code']=='ARTIFACT_REFERENCE_INTEGRITY',response.text
    assert client.get('/api/v1/request-status/'+key).status_code==409
