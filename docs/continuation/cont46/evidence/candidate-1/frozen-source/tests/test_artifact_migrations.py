"""Migration failure/retry/CAS and literal pending-reference boundary."""
import json
import uuid
import pytest
from fastapi import HTTPException
from apps.api import artifact_publication as ap, artifact_migrations as migrations
from apps.api.core import database
from apps.api.platform import create_backup


def legacy(client,app):
    headers=lambda:{'Idempotency-Key':str(uuid.uuid4())}
    item=client.post('/api/v1/research-items/imports',json={'title':'migration-own','source_url':'https://example.org/migrate','license':'CC-BY-4.0'},headers=headers()).json()
    response=client.post(f"/api/v1/research-items/{item['id']}/versions",json={'version':'v1','content':'Migration fixed text 1.','license':'CC-BY-4.0'},headers=headers())
    assert response.status_code==201,response.text
    value=response.json();value.pop('publication_ref',None)
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        conn.execute('UPDATE research_version SET data=? WHERE id=?',(json.dumps(value),value['id']))
    return item['id'],value


def test_backup_must_cover_exact_current_row(client,app):
    _,value=legacy(client,app);backup=create_backup(app.state.var_dir)
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        value['actor']='newer-actor'
        conn.execute('UPDATE research_version SET data=? WHERE id=?',(json.dumps(value),value['id']))
    result=migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert result['failed'][0]['code']=='MIGRATION_BACKUP_COVERAGE'
    assert not result['completed']


def test_failed_activation_resumes_without_inline_or_unpublished_ref(client,app,monkeypatch):
    item,value=legacy(client,app);backup=create_backup(app.state.var_dir)
    original=ap._activate
    def crash(*args): raise OSError('synthetic post-publication activation failure')
    monkeypatch.setattr(ap,'_activate',crash)
    result=migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert result['failed']
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        stored=json.loads(conn.execute('SELECT data FROM research_version WHERE id=?',(value['id'],)).fetchone()[0])
    assert stored.get('publication_intent') and 'publication_ref' not in stored and 'content' not in stored
    assert client.get('/api/v1/research-items/'+item).status_code==409
    monkeypatch.setattr(ap,'_activate',original)
    result=migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert len(result['completed'])==1 and not result['failed']
    assert client.get('/api/v1/research-items/'+item).json()['versions'][0]['content']==value['content']


def test_rollback_preserves_original_and_refuses_newer_writes(client,app):
    _,value=legacy(client,app);backup=create_backup(app.state.var_dir)
    result=migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id']);identifier=result['completed'][0]
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        raw=conn.execute('SELECT data FROM research_version WHERE id=?',(value['id'],)).fetchone()[0]
        mutated=json.loads(raw);mutated['newer_write']='retain'
        conn.execute('UPDATE research_version SET data=? WHERE id=?',(json.dumps(mutated),value['id']))
    with pytest.raises(HTTPException) as error:migrations.rollback_artifact_migration(app.state.var_dir,identifier)
    assert error.value.detail['code']=='MIGRATION_ROLLBACK_CONFLICT'
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        conn.execute('UPDATE research_version SET data=? WHERE id=?',(raw,value['id']))
    assert migrations.rollback_artifact_migration(app.state.var_dir,identifier)['status']=='ROLLED_BACK'
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        restored=json.loads(conn.execute('SELECT data FROM research_version WHERE id=?',(value['id'],)).fetchone()[0])
    assert restored==value


def test_staging_failure_leaves_old_readable_row_and_retry_is_safe(client,app,monkeypatch):
    item,value=legacy(client,app);backup=create_backup(app.state.var_dir)
    original=ap.stage_json
    def crash(*args,**kwargs):raise OSError('synthetic stage failure')
    monkeypatch.setattr(ap,'stage_json',crash)
    assert migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])['failed']
    assert client.get('/api/v1/research-items/'+item).json()['versions'][0]['content']==value['content']
    monkeypatch.setattr(ap,'stage_json',original)
    assert len(migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])['completed'])==1


def test_adoption_records_current_provenance_not_original_execution(client,app):
    _,value=legacy(client,app);backup=create_backup(app.state.var_dir)
    identifier=migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])['completed'][0]
    record=next(x for x in migrations.migration_status(app.state.var_dir)['items'] if x['id']==identifier)
    manifest=json.loads(ap._record(app.state.var_dir,record['publication_id'])['manifest'])
    assert manifest['provenance']['kind']=='LEGACY_ADOPTION'
    assert manifest['provenance']['historical_publication_claimed'] is False
    assert manifest['provenance']['verified_at']>=record['created_at']


def test_crash_after_activation_before_status_reconciles_and_allows_rollback(client,app,monkeypatch):
    _,value=legacy(client,app);backup=create_backup(app.state.var_dir)
    update=migrations._update
    def crash(var_dir,identifier,status,**kwargs):
        if status=='APPLIED':raise OSError('synthetic post-activation status loss')
        return update(var_dir,identifier,status,**kwargs)
    monkeypatch.setattr(migrations,'_update',crash)
    result=migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert result['failed']
    monkeypatch.setattr(migrations,'_update',update)
    result=migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert len(result['completed'])==1 and not result['failed']
    assert migrations.rollback_artifact_migration(app.state.var_dir,result['completed'][0])['status']=='ROLLED_BACK'


@pytest.mark.parametrize('legacy_result',[None,'null','[1,"two",null]'])
def test_legacy_job_payload_shapes_preserve_semantics_and_exact_null_rollback(app,legacy_result):
    from apps.api.core import now
    from apps.api.response_payloads import read_payload
    with database(app.state.var_dir) as conn:
        conn.execute('INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,result) VALUES(?,?,?,?,?,?,?)',
                     ('job_legacy_shape','diagnostic','{}','SUCCEEDED',now(),now(),legacy_result))
    backup=create_backup(app.state.var_dir)
    result=migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert not result['failed'],result
    with database(app.state.var_dir) as conn:
        stored=json.loads(conn.execute('SELECT result FROM jobs WHERE id=?',('job_legacy_shape',)).fetchone()[0])
    assert stored['artifact_encoding']=='payload-reference-v1'
    assert read_payload(app.state.var_dir,stored,'job_result','job_legacy_shape')['result']==(json.loads(legacy_result) if legacy_result else None)
    migrations.rollback_artifact_migration(app.state.var_dir,result['completed'][0])
    with database(app.state.var_dir) as conn:
        assert conn.execute('SELECT result FROM jobs WHERE id=?',('job_legacy_shape',)).fetchone()[0]==legacy_result


def test_legacy_error_cache_preserves_status_and_nonobject_body(app):
    from apps.api.core import now
    from apps.api.response_payloads import cached_body
    with database(app.state.var_dir) as conn:
        conn.execute('INSERT INTO api_idempotency VALUES(?,?,?,?,?)',('owner:old-route:key','hash',422,'["legacy error",null]',now()))
        conn.execute('INSERT INTO api_idempotency VALUES(?,?,?,?,?)',('owner:unknown:key','hash',0,'{}',now()))
    backup=create_backup(app.state.var_dir)
    result=migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert not result['failed'] and len(result['completed'])==1,result
    with database(app.state.var_dir) as conn:
        raw=conn.execute('SELECT response FROM api_idempotency WHERE scope=?',('owner:old-route:key',)).fetchone()[0]
        assert conn.execute('SELECT response FROM api_idempotency WHERE scope=?',('owner:unknown:key',)).fetchone()[0]=='{}'
    assert cached_body(app.state.var_dir,raw,'owner:old-route:key',422)==['legacy error',None]


def test_legacy_model_job_without_canonical_model_never_publishes_cached_success(app):
    from apps.api.core import now
    with database(app.state.var_dir) as conn:
        conn.execute('INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,result) VALUES(?,?,?,?,?,?,?)',
                     ('job_missing_model','model_train','{"experiment_id":"missing"}','SUCCEEDED',now(),now(),'{"model_artifact":{"untrusted":true}}'))
    backup=create_backup(app.state.var_dir)
    result=migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert result['failed'] and not result['completed']
    with database(app.state.var_dir) as conn:
        stored=json.loads(conn.execute('SELECT result FROM jobs WHERE id=?',('job_missing_model',)).fetchone()[0])
    assert 'publication_intent' in stored and 'publication_ref' not in stored
    assert ap.recover_publications(app.state.var_dir)['deferred']


def test_rollback_original_sql_null_refuses_deleted_owner_without_marking_rolled_back(app):
    from apps.api.core import now
    with database(app.state.var_dir) as conn:
        conn.execute('INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,result) VALUES(?,?,?,?,?,?,?)',
                     ('job_deleted_null','diagnostic','{}','SUCCEEDED',now(),now(),None))
    backup=create_backup(app.state.var_dir)
    result=migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert not result['failed'] and len(result['completed'])==1,result
    identifier=result['completed'][0]
    with database(app.state.var_dir) as conn:
        conn.execute('DELETE FROM jobs WHERE id=?',('job_deleted_null',))
    with pytest.raises(HTTPException) as error:
        migrations.rollback_artifact_migration(app.state.var_dir,identifier)
    assert error.value.detail['code']=='MIGRATION_ROLLBACK_CONFLICT'
    record=next(x for x in migrations.migration_status(app.state.var_dir)['items'] if x['id']==identifier)
    assert record['status']=='APPLIED' and record['before_is_null']==1
    with database(app.state.var_dir) as conn:
        assert conn.execute('SELECT 1 FROM jobs WHERE id=?',('job_deleted_null',)).fetchone() is None


def test_backup_missing_owner_cannot_cover_new_job_with_sql_null_result(app):
    from apps.api.core import now
    backup=create_backup(app.state.var_dir)
    with database(app.state.var_dir) as conn:
        conn.execute('INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,result) VALUES(?,?,?,?,?,?,?)',
                     ('job_new_null','diagnostic','{}','SUCCEEDED',now(),now(),None))
    result=migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])
    assert not result['completed']
    assert result['failed']==[{'owner_kind':'job_result','owner_id':'job_new_null','code':'MIGRATION_BACKUP_COVERAGE'}]
    with database(app.state.var_dir) as conn:
        row=conn.execute('SELECT result FROM jobs WHERE id=?',('job_new_null',)).fetchone()
    assert row is not None and row[0] is None
    assert not migrations.migration_status(app.state.var_dir)['items']


def test_rollback_sql_null_resumes_after_row_restored_before_status_write(app,monkeypatch):
    from apps.api.core import now
    with database(app.state.var_dir) as conn:
        conn.execute('INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,result) VALUES(?,?,?,?,?,?,?)',
                     ('job_null_resume','diagnostic','{}','SUCCEEDED',now(),now(),None))
    backup=create_backup(app.state.var_dir)
    identifier=migrations.migrate_artifacts(app.state.var_dir,backup_id=backup['id'])['completed'][0]
    original=migrations._update
    def crash(var_dir,identifier,status,**fields):
        if status=='ROLLED_BACK':raise OSError('synthetic rollback status loss')
        return original(var_dir,identifier,status,**fields)
    monkeypatch.setattr(migrations,'_update',crash)
    with pytest.raises(OSError):migrations.rollback_artifact_migration(app.state.var_dir,identifier)
    with database(app.state.var_dir) as conn:
        row=conn.execute('SELECT result FROM jobs WHERE id=?',('job_null_resume',)).fetchone()
        assert row is not None and row[0] is None
    monkeypatch.setattr(migrations,'_update',original)
    assert migrations.rollback_artifact_migration(app.state.var_dir,identifier)['status']=='ROLLED_BACK'
