"""Independent E013/E006 probes derived from requirements, offline fixtures only."""
from concurrent.futures import ThreadPoolExecutor
import uuid
import pytest

def mutate(client,path,body,method='post',headers=None):
    return getattr(client,method)('/api/v1'+path,json=body,headers={'Idempotency-Key':str(uuid.uuid4()),**(headers or {})})

def settings_body(name,version=None):
    body={'project_name':name,'timezone':'Asia/Shanghai','mode':'research','onboarding_complete':False}
    if version is not None:body['expected_version']=version
    return body

def assert_conflict(response,current,field=None,latest=None):
    assert response.status_code==409,response.text
    error=response.json()['error'];assert error['code']=='VERSION_CONFLICT'
    conflict=error['conflict'];assert conflict['current_version']==current
    assert isinstance(conflict['resource_type'],str) and conflict['resource_type']
    assert isinstance(conflict['fields'],list)
    if field is not None:
        assert any(x['field']==field and x['latest_value']==latest for x in conflict['fields']),conflict
    assert error['retryable'] is False
    assert error['request_id']==response.json()['request_id']==response.headers['x-request-id']
    return conflict

def test_settings_missing_and_stale_version_cannot_overwrite_latest(client):
    initial=client.get('/api/v1/settings').json();assert initial['version']==0
    first=mutate(client,'/settings',settings_body('first owner',0),'put');assert first.status_code==200,first.text
    assert first.json()['version']==1
    assert_conflict(mutate(client,'/settings',settings_body('missing version'),'put'),1,'project_name','first owner')
    assert_conflict(mutate(client,'/settings',settings_body('stale overwrite',0),'put'),1,'project_name','first owner')
    final=client.get('/api/v1/settings').json();assert final['project_name']=='first owner' and final['version']==1

def test_concurrent_settings_same_version_have_exactly_one_winner(client):
    assert mutate(client,'/settings',settings_body('initial',0),'put').status_code==200
    def attempt(name):return mutate(client,'/settings',settings_body(name,1),'put')
    with ThreadPoolExecutor(max_workers=2) as pool:responses=list(pool.map(attempt,['concurrent-A','concurrent-B']))
    assert sorted(r.status_code for r in responses)==[200,409],[r.text for r in responses]
    winner=next(r.json() for r in responses if r.status_code==200)
    final=client.get('/api/v1/settings').json();assert final['version']==2 and final['project_name']==winner['project_name']
    assert_conflict(next(r for r in responses if r.status_code==409),2,'project_name',winner['project_name'])

def test_if_match_updates_and_disagreement_never_overwrites(client):
    assert mutate(client,'/settings',settings_body('initial'),'put').status_code==200
    updated=mutate(client,'/settings',settings_body('header accepted'),'put',{'If-Match':'"1"'})
    assert updated.status_code==200 and updated.json()['version']==2,updated.text
    bad=mutate(client,'/settings',settings_body('disagreement',2),'put',{'If-Match':'"1"'})
    assert bad.status_code==400 and bad.json()['error']['code']=='INVALID_VERSION',bad.text
    assert client.get('/api/v1/settings').json()['project_name']=='header accepted'

@pytest.mark.parametrize('version',[True,-1,1.5,'1'])
def test_version_is_strict_nonnegative_integer(client,version):
    response=mutate(client,'/settings',settings_body('invalid',version),'put')
    assert response.status_code in (400,409,422),response.text
    assert client.get('/api/v1/settings').json()['version']==0

def test_budget_stale_update_preserves_current_limit_and_reservation(client):
    assert mutate(client,'/budgets',{'category':'experiment','limit':'10.00','expected_version':0},'put').status_code==200
    reservation=mutate(client,'/budget-reservations',{'category':'experiment','estimate':'3.00'});assert reservation.status_code==201
    current=next(v for v in client.get('/api/v1/budgets').json()['items'] if v['category']=='experiment')
    updated=mutate(client,'/budgets',{'category':'experiment','limit':'20.00','expected_version':current['version']},'put');assert updated.status_code==200,updated.text
    assert_conflict(mutate(client,'/budgets',{'category':'experiment','limit':'100.00','expected_version':0},'put'),current['version']+1,'limit','20.00')
    final=next(v for v in client.get('/api/v1/budgets').json()['items'] if v['category']=='experiment')
    assert final['limit']=='20.00' and final['reserved']=='3.00'

def test_emergency_stop_is_unconditional_but_stale_resume_cannot_clear_it(client):
    before=client.get('/api/v1/runtime-controls').json()
    stopped=mutate(client,'/runtime-controls/stop',{'reason':'independent safety stop'});assert stopped.status_code==200
    current=stopped.json();assert current['stopped'] is True and current['version']>before['version']
    assert_conflict(mutate(client,'/runtime-controls/resume',{'reason':'stale view resume','expected_version':before['version']}),current['version'])
    assert_conflict(mutate(client,'/runtime-controls/resume',{'reason':'missing version resume'}),current['version'])
    assert client.get('/api/v1/runtime-controls').json()['stopped'] is True
    good=mutate(client,'/runtime-controls/resume',{'reason':'confirmed current state','expected_version':current['version']})
    assert good.status_code==200 and good.json()['stopped'] is False and good.json()['live_enabled'] is False

def test_live_and_role_permissions_are_not_overridden_by_matching_version(client,app):
    current=client.get('/api/v1/settings').json()['version']
    assert mutate(client,'/settings',dict(settings_body('live attempt',current),mode='live'),'put').status_code in (403,422)
    assert mutate(client,'/promotion-decisions',{'strategy_id':'synthetic','target':'live','reason':'not authorized','evidence':['synthetic'],'expected_version':0}).status_code==403
    client.headers['Authorization']='Bearer '+app.state.tokens['researcher']
    assert mutate(client,'/budgets',{'category':'experiment','limit':'999.00','expected_version':0},'put').status_code==403
    assert mutate(client,'/settings',settings_body('role overwrite',current),'put').status_code==403
    assert client.get('/api/v1/settings').json()['live_enabled'] is False

def test_review_stale_append_cannot_reverse_rejected_item(client):
    imported=mutate(client,'/research-items/imports',{'title':'Synthetic independent item','source_url':'https://example.org/cont06','license':'CC-BY-4.0'});assert imported.status_code==201
    item=imported.json();iid=item['id'];version=client.get('/api/v1/research-items/'+iid).json()['review_version']
    reviewed=mutate(client,'/research-items/'+iid+'/reviews',{'decision':'REJECT','notes':'independent rejection','score_missing_reasons':{k:'This rejection-only review did not assign dimension scores' for k in ('relevance','method','data','reproducibility','complementarity','integration','risk')},'expected_version':version});assert reviewed.status_code==201,reviewed.text
    current=client.get('/api/v1/research-items/'+iid).json();assert current['status']=='REJECTED'
    assert_conflict(mutate(client,'/research-items/'+iid+'/reviews',{'decision':'ACCEPT','score_missing_reasons':{k:'This stale text-only review did not assign dimension scores' for k in ('relevance','method','data','reproducibility','complementarity','integration','risk')},'expected_version':version}),current['review_version'])
    final=client.get('/api/v1/research-items/'+iid).json();assert final['status']=='REJECTED' and len(final['reviews'])==1


def test_after_commit_waits_for_outer_commit_and_discards_rolled_back_nested_hooks(tmp_path):
    from apps.api.core import database,after_commit
    seen=[]
    with database(tmp_path) as outer:
        outer.execute('CREATE TABLE probe (value TEXT)')
        after_commit(tmp_path,lambda:seen.append('outer'))
        with database(tmp_path):after_commit(tmp_path,lambda:seen.append('nested_success'))
        assert seen==[]
        with pytest.raises(RuntimeError):
            with database(tmp_path) as inner:
                inner.execute("INSERT INTO probe VALUES ('rolledback')")
                after_commit(tmp_path,lambda:seen.append('nested_rollback'))
                raise RuntimeError('synthetic rollback')
        assert seen==[]
        outer.execute("INSERT INTO probe VALUES ('committed')")
    assert seen==['outer','nested_success']
    with database(tmp_path) as conn:assert [x[0] for x in conn.execute('SELECT value FROM probe')]==['committed']


def test_failed_outer_commit_does_not_run_publication_hooks(tmp_path,monkeypatch):
    from apps.api import core
    import sqlite3
    original=core.connect;seen=[]
    class CommitFailure:
        def __init__(self,conn):self.conn=conn
        def __getattr__(self,name):return getattr(self.conn,name)
        def commit(self):raise sqlite3.OperationalError('synthetic commit failure')
    monkeypatch.setattr(core,'connect',lambda path:CommitFailure(original(path)))
    with pytest.raises(sqlite3.OperationalError):
        with core.database(tmp_path) as conn:
            conn.execute('CREATE TABLE rolled_back_schema (x TEXT)')
            core.after_commit(tmp_path,lambda:seen.append('not permitted'))
    assert seen==[]
    monkeypatch.setattr(core,'connect',original)
    with core.database(tmp_path) as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='rolled_back_schema'").fetchone() is None


def test_after_commit_callback_failure_preserves_committed_fact_and_runs_other_hooks(tmp_path):
    from apps.api.core import database,after_commit
    seen=[]
    def failure():raise RuntimeError('synthetic filesystem finalization failed')
    with pytest.raises(RuntimeError):
        with database(tmp_path) as conn:
            conn.execute('CREATE TABLE fact (value TEXT)')
            conn.execute("INSERT INTO fact VALUES ('committed')")
            after_commit(tmp_path,failure)
            after_commit(tmp_path,lambda:seen.append('other publication finalized'))
    assert seen==['other publication finalized']
    with database(tmp_path) as conn:assert conn.execute('SELECT value FROM fact').fetchone()[0]=='committed'


def test_after_commit_without_transaction_is_rejected(tmp_path):
    from apps.api.core import after_commit
    seen=[]
    with pytest.raises(RuntimeError):after_commit(tmp_path,lambda:seen.append('invalid'))
    assert seen==[]


def test_batch_reports_all_five_outcomes_without_false_all_success(client):
    common={'title':'Synthetic batch item','source_url':'https://example.org/batch/one','license':'CC-BY-4.0'}
    rows=[common,common,dict(common,title='Conflicting title same external identity'),
          {'title':'Restricted synthetic metadata','source_url':'https://example.org/batch/restricted','license':'UNKNOWN'},
          {'title':'Malformed source','source_url':'file:///private/forbidden','license':'CC-BY-4.0'}]
    response=mutate(client,'/research-items/batch-imports',{'items':rows});assert response.status_code in (200,201,207),response.text
    body=response.json();assert body['status']=='PARTIAL'
    assert [r['index'] for r in body['items']]==list(range(5))
    assert [r['status'] for r in body['items']]==['SUCCESS','DUPLICATE','MANUAL_MERGE_REQUIRED','LICENSE_RESTRICTED','FAILED']
    assert all(body['summary'][k]==1 for k in ['SUCCESS','DUPLICATE','MANUAL_MERGE_REQUIRED','LICENSE_RESTRICTED','FAILED'])
    original=client.get('/api/v1/research-items/'+body['items'][0]['item_id']).json();assert original['title']==common['title']
    assert '/private/forbidden' not in response.text
    restricted=client.get('/api/v1/research-items/'+body['items'][3]['item_id']).json()
    assert restricted['rights']['download']!='ALLOW'


def test_batch_systemic_failure_stops_remaining_items_without_exposing_internal_details(client,monkeypatch):
    from apps.api import library
    original=library.import_item;count=[]
    def fail_second(body,request):
        count.append(body.title)
        if len(count)==2:raise RuntimeError('/private/batch.sqlite Authorization: Bearer SYNTHETIC_SECRET')
        return original(body,request)
    monkeypatch.setattr(library,'import_item',fail_second)
    rows=[{'title':'Synthetic '+str(i),'source_url':'https://example.org/batch-systemic/'+str(i),'license':'CC-BY-4.0'} for i in range(3)]
    response=mutate(client,'/research-items/batch-imports',{'items':rows});assert response.status_code in (200,201,207),response.text
    body=response.json();assert body['status']=='PARTIAL'
    assert [r['status'] for r in body['items']]==['SUCCESS','FAILED','FAILED']
    assert body['items'][1]['error']['code']=='OUTCOME_UNKNOWN' and body['items'][1]['imported'] is None
    assert body['items'][2]['error']['code']=='NOT_ATTEMPTED' and body['items'][2]['imported'] is False
    assert len(count)==2 and '/private/' not in response.text and 'SYNTHETIC_SECRET' not in response.text



def test_legacy_existing_configuration_does_not_become_unversioned_initial_creation(tmp_path):
    import json
    from fastapi.testclient import TestClient
    from apps.api.main import create_app
    from apps.api.core import database
    app=create_app(tmp_path/'legacy-config')
    with database(app.state.var_dir) as conn:
        conn.execute("INSERT OR REPLACE INTO settings VALUES ('draft',?)",(json.dumps(settings_body('legacy persisted owner value')),))
        conn.execute('CREATE TABLE IF NOT EXISTS object_versions(scope TEXT PRIMARY KEY,version INTEGER NOT NULL)')
        conn.execute("DELETE FROM object_versions WHERE scope='settings'")
    restarted=create_app(app.state.var_dir)
    with TestClient(restarted) as client:
        client.headers['Authorization']='Bearer '+restarted.state.tokens['owner']
        before=client.get('/api/v1/settings').json()
        response=mutate(client,'/settings',settings_body('unversioned overwrite'),'put')
        assert_conflict(response,before['version'],'project_name','legacy persisted owner value')
        assert client.get('/api/v1/settings').json()['project_name']=='legacy persisted owner value'


@pytest.fixture
def artifact_context(tmp_path,monkeypatch):
    import sqlite3
    from apps.api import artifact_publication as ap
    from apps.api.core import database
    root=tmp_path/'artifacts';root.mkdir()
    with database(root) as conn:conn.execute('CREATE TABLE qa_owners (id TEXT PRIMARY KEY)')
    ap.init_artifacts(root);owner='independent_synthetic_owner';state={'override':None}
    def resolver(var,record):
        if state['override'] is not None:return state['override']
        with sqlite3.connect(var/'business.sqlite') as conn:
            return 'COMMITTED' if conn.execute('SELECT id FROM qa_owners WHERE id=?',(record['owner_id'],)).fetchone() else 'ORPHAN'
    monkeypatch.setitem(ap.OWNERS,owner,resolver)
    return root,ap,owner,state


def test_artifact_file_exists_but_uncommitted_manifest_cannot_be_read(artifact_context):
    from apps.api.core import database
    from fastapi import HTTPException
    root,ap,owner,_=artifact_context
    info=ap.stage_json(root,owner,'owner-a','task-a',{'fixture':1})
    assert (root/info['path']).is_file()
    with pytest.raises(HTTPException):ap.verify_publication(root,info)
    with database(root) as conn:
        conn.execute("INSERT INTO qa_owners VALUES ('owner-a')")
        ap.bind_after_commit(root,info['publication_id'])
        with pytest.raises(HTTPException):ap.verify_publication(root,info)
    assert ap.verify_publication(root,info)['immutable'] is True
    with database(root,ap.JOURNAL) as conn:
        assert [r[0] for r in conn.execute('SELECT state FROM artifact_events WHERE publication_id=? ORDER BY seq',(info['publication_id'],))]==['STAGING','VERIFIED','PUBLISHED']


def test_artifact_failed_domain_commit_is_orphan_quarantined_on_recovery(artifact_context,monkeypatch):
    import sqlite3
    from apps.api import core
    from fastapi import HTTPException
    root,ap,owner,_=artifact_context;info=ap.stage_json(root,owner,'owner-b','task-b',{'fixture':2})
    original=core.connect
    class CommitFailure:
        def __init__(self,c):self.c=c
        def __getattr__(self,n):return getattr(self.c,n)
        def commit(self):raise sqlite3.OperationalError('synthetic domain commit failed')
    monkeypatch.setattr(core,'connect',lambda path:CommitFailure(original(path)) if path.name=='business.sqlite' else original(path))
    with pytest.raises(sqlite3.OperationalError):
        with core.database(root) as conn:
            conn.execute("INSERT INTO qa_owners VALUES ('owner-b')")
            ap.bind_after_commit(root,info['publication_id'])
    monkeypatch.setattr(core,'connect',original)
    result=ap.recover_publications(root)
    assert info['publication_id'] in result['quarantined']
    with pytest.raises(HTTPException):ap.verify_publication(root,info)
    assert not (root/info['path']).exists()
    assert (root/'artifact_quarantine'/info['publication_id']).is_dir()


def test_artifact_committed_domain_with_failed_publication_recovers_after_restart(artifact_context,monkeypatch):
    from apps.api.core import database
    from fastapi import HTTPException
    root,ap,owner,_=artifact_context;info=ap.stage_json(root,owner,'owner-c','task-c',{'fixture':3})
    original=ap._publish_committed
    def crash(*a,**k):raise OSError('synthetic publication completion failure')
    monkeypatch.setattr(ap,'_publish_committed',crash)
    with pytest.raises(OSError):
        with database(root) as conn:
            conn.execute("INSERT INTO qa_owners VALUES ('owner-c')")
            ap.bind_after_commit(root,info['publication_id'])
    with database(root) as conn:assert conn.execute("SELECT id FROM qa_owners WHERE id='owner-c'").fetchone()
    with pytest.raises(HTTPException):ap.verify_publication(root,info)
    monkeypatch.setattr(ap,'_publish_committed',original)
    ap.init_artifacts(root)
    assert info['publication_id'] in ap.recover_publications(root)['published']
    ap.verify_publication(root,info)


@pytest.mark.parametrize('state',['ACTIVE','UNKNOWN'])
def test_recovery_never_publishes_or_deletes_active_or_unknown_owner(artifact_context,state):
    from fastapi import HTTPException
    root,ap,owner,control=artifact_context;info=ap.stage_json(root,owner,'owner-active','task-active',{'fixture':4})
    before=(root/info['path']).read_bytes();control['override']=state
    result=ap.recover_publications(root)
    assert info['publication_id'] in result['deferred'] and info['publication_id'] not in result['published']
    assert (root/info['path']).read_bytes()==before
    with pytest.raises(HTTPException):ap.verify_publication(root,info)


@pytest.mark.parametrize('fault',['writer','validator'])
def test_partial_staging_or_failed_structure_validation_never_publishes(artifact_context,fault):
    from apps.api.core import database
    root,ap,owner,_=artifact_context
    def writer(path):
        path.write_bytes(b'{"incomplete":')
        if fault=='writer':raise OSError('synthetic partial filesystem write')
    def validate(path):raise ValueError('synthetic structure invalid')
    with pytest.raises((OSError,ValueError)):
        ap.stage_file(root,owner,'owner-bad','task-bad',writer,validate)
    with database(root,ap.JOURNAL) as conn:
        records=conn.execute('SELECT id,state FROM artifact_publications').fetchall()
        assert len(records)==1 and records[0]['state']=='STAGING'
    assert records[0]['id'] in ap.recover_publications(root)['quarantined']


def test_existing_published_bytes_cannot_be_overwritten_at_same_path(artifact_context):
    from apps.api.core import database
    from fastapi import HTTPException
    root,ap,owner,_=artifact_context
    first=ap.stage_file(root,owner,'immutable-one','task-one',lambda p:p.write_bytes(b'original'),lambda p:None,'models/independent-fixed.json')
    with database(root) as conn:
        conn.execute("INSERT INTO qa_owners VALUES ('immutable-one')")
        ap.bind_after_commit(root,first['publication_id'])
    with pytest.raises(HTTPException):
        ap.stage_file(root,owner,'immutable-two','task-two',lambda p:p.write_bytes(b'replacement'),lambda p:None,'models/independent-fixed.json')
    assert (root/first['path']).read_bytes()==b'original'
    ap.verify_publication(root,first)
    ap.recover_publications(root)
    assert (root/first['path']).read_bytes()==b'original'
    ap.verify_publication(root,first)


def test_unsupported_artifact_schema_refuses_start_without_mutating_existing_records(artifact_context):
    from apps.api.core import database
    root,ap,owner,_=artifact_context
    info=ap.stage_json(root,owner,'future-owner','future-task',{'fixture':7})
    with database(root,ap.JOURNAL) as conn:
        conn.execute('UPDATE artifact_schema SET version=999')
        before=[tuple(r) for r in conn.execute('SELECT * FROM artifact_publications')]
    with pytest.raises(ValueError):ap.init_artifacts(root)
    with database(root,ap.JOURNAL) as conn:
        assert conn.execute('SELECT version FROM artifact_schema').fetchone()[0]==999
        assert [tuple(r) for r in conn.execute('SELECT * FROM artifact_publications')]==before


def test_new_published_dataset_survives_backup_restore_with_publication_manifest(client,tmp_path):
    from apps.api.platform import create_backup,restore_backup
    from apps.api.main import create_app
    from apps.api.data import load_rows,get_dataset_manifest
    response=mutate(client,'/datasets/demo',{});assert response.status_code==201,response.text
    dataset=response.json();assert dataset.get('publication_ref')
    before=load_rows(client.app.state.var_dir,dataset['id'])
    backup=create_backup(client.app.state.var_dir);restored=tmp_path/'restored-publication'
    restore_backup(client.app.state.var_dir/'backups'/backup['id'],restored)
    create_app(restored)
    assert get_dataset_manifest(restored,dataset['id'])['publication_status']=='PUBLISHED'
    assert load_rows(restored,dataset['id'])==before


def test_recovery_quarantines_corrupt_orphan_manifest_without_blocking_other_recovery(artifact_context):
    from apps.api.core import database
    root,ap,owner,_=artifact_context
    bad=ap.stage_json(root,owner,'bad-owner','bad-task',{'bad':1})
    good=ap.stage_json(root,owner,'good-owner','good-task',{'good':1})
    with database(root,ap.JOURNAL) as conn:
        conn.execute('UPDATE artifact_publications SET manifest=? WHERE id=?',('invalid synthetic manifest JSON',bad['publication_id']))
    with database(root) as conn:conn.execute("INSERT INTO qa_owners VALUES ('good-owner')")
    result=ap.recover_publications(root)
    assert bad['publication_id'] in result['quarantined'] and good['publication_id'] in result['published']
    ap.verify_publication(root,good)


def test_conflict_latest_values_are_filtered_before_public_error(client):
    secret='/private/synthetic/config.sqlite'
    assert mutate(client,'/settings',settings_body(secret,0),'put').status_code==200
    response=mutate(client,'/settings',settings_body('stale request',0),'put')
    assert_conflict(response,1)
    assert secret not in response.text and '内容已隐藏' in response.text


@pytest.mark.parametrize('target',['manual_parse','manual_translation'])
def test_manual_artifact_database_tamper_cannot_bypass_published_bytes(client,target):
    import json
    from apps.api.core import database
    item=mutate(client,'/research-items/imports',{'title':'Independent manual artifact','source_url':'https://example.org/manual-artifact','license':'CC-BY-4.0'}).json()
    version_response=mutate(client,'/research-items/'+item['id']+'/versions',{'version':'v1','content':'The fixture contains 5 samples.','license':'CC-BY-4.0'})
    assert version_response.status_code==201,version_response.text
    version=version_response.json();assert version.get('publication_ref')
    translation_response=mutate(client,'/research-versions/'+version['id']+'/translations',{'segments':[{'anchor':'paragraph:1','original':'The fixture contains 5 samples.','translation':'该夹具有5个样本。'}]})
    assert translation_response.status_code==201,translation_response.text
    translation=translation_response.json();assert translation.get('publication_ref')
    assert client.get('/api/v1/research-items/'+item['id']).status_code==200
    table,identifier=('research_version',version['id']) if target=='manual_parse' else ('translation_job',translation['id'])
    with database(client.app.state.var_dir,'research_catalog.sqlite') as conn:
        value=json.loads(conn.execute('SELECT data FROM '+table+' WHERE id=?',(identifier,)).fetchone()[0])
        # CONT07 uses reference-only envelopes: inject the forbidden payload instead
        # of indexing removed segments. A hydrated read must still reject it.
        if target=='manual_parse':value['segments']=[{'original':'Tampered database-only paragraph.'}]
        else:value['segments']=[{'translation':'被篡改的数据库译文。'}]
        conn.execute('UPDATE '+table+' SET data=? WHERE id=?',(json.dumps(value),identifier))
    rejected=client.get('/api/v1/research-items/'+item['id'])
    assert rejected.status_code==409,rejected.text
