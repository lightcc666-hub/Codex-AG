"""Independent CONT34 goldens: synthetic catalog damage; no service processes."""
import json
import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from apps.api import library_index_health as health
from apps.api.main import create_app
from apps.api.core import database,digest
from tests.test_library_index_health import catalog
from tests.test_cont26_identity import post


@pytest.mark.parametrize('value',[None,'','  ',False,1,[],{}])
def test_qa_invalid_receipt_key_never_becomes_repairable(catalog,value):
    catalog.execute('DROP INDEX '+health.INDEX_NAME)
    catalog.execute('DROP TRIGGER library_import_decisions_update')
    row=json.loads(catalog.execute('SELECT data FROM library_import_decisions').fetchone()[0])
    row['receipt_id']=value;row['content_sha256']=digest({k:v for k,v in row.items() if k!='content_sha256'})
    catalog.execute('UPDATE library_import_decisions SET data=?',(json.dumps(row),))
    catalog.execute(health.TRIGGER_SQL['library_import_decisions_update'])
    before=list(catalog.execute('SELECT * FROM library_import_decisions'))
    result=health.diagnose_connection(catalog)
    assert result['status']=='UNTRUSTED' and result['repair_allowed'] is False
    assert list(catalog.execute('SELECT * FROM library_import_decisions'))==before


def test_qa_startup_preserves_missing_index_and_valid_originals(client,app):
    from tests.test_document_jobs import source
    version=source(client)
    with database(app.state.var_dir,'research_catalog.sqlite') as db:
        db.execute('DROP INDEX '+health.INDEX_NAME)
        before=[tuple(r) for r in db.execute('SELECT * FROM research_version')]
    restarted=create_app(app.state.var_dir)
    with TestClient(restarted) as other:
        other.headers['Authorization']='Bearer '+restarted.state.tokens['owner']
        status=other.get('/api/v1/library-index-health')
        assert status.status_code==200 and status.json()['status']=='MISSING'
        result=post(other,'/research-import-conflicts/missing/decisions',{'target_item_id':'missing','reason':'test','expected_version':0})
        assert result.status_code==409 and result.json()['error']['code']=='LIBRARY_INDEX_MISSING'
    with database(app.state.var_dir,'research_catalog.sqlite') as db:
        assert db.execute('SELECT name FROM sqlite_master WHERE name=?',(health.INDEX_NAME,)).fetchone() is None
        assert [tuple(r) for r in db.execute('SELECT * FROM research_version')]==before


def test_qa_successful_decision_cache_replay_cannot_bypass_new_index_fault(client,app,monkeypatch):
    from tests.test_library import item
    from tests.test_cont24_retrieval import published,select
    from tests.test_connectors import atom
    a=item(client,title='QA DOI',external_id='doi:10.1234/fixture',source_url='https://example.com/a',license='SELF-AUTHORED')
    item(client,title='QA arxiv',external_id='arxiv:2401.12345',source_url='https://example.com/b',license='SELF-AUTHORED')
    receipt=select(client,published(client,app,monkeypatch,'arxiv',atom())).json()['items'][0]
    path='/research-import-conflicts/'+receipt['id']+'/decisions'
    body={'target_item_id':a['id'],'reason':'Independent retained fixture decision','expected_version':0};key=str(uuid4())
    assert post(client,path,body,key).status_code==201
    with database(app.state.var_dir,'research_catalog.sqlite') as db:
        db.execute('DROP INDEX '+health.INDEX_NAME)
        before=[tuple(r) for r in db.execute('SELECT * FROM library_import_decisions')]
    blocked=post(client,path,body,key)
    assert blocked.status_code==409 and blocked.json()['error']['code']=='LIBRARY_INDEX_MISSING'
    assert 'X-Idempotent-Replay' not in blocked.headers
    with database(app.state.var_dir,'research_catalog.sqlite') as db:
        assert [tuple(r) for r in db.execute('SELECT * FROM library_import_decisions')]==before


def test_qa_explicit_catalog2_migration_does_not_repair_missing_target(app):
    from scripts import application_releases as releases
    root=app.state.var_dir
    # Explicit synthetic prior-version fixture, never a runtime upgrade shortcut.
    with sqlite3.connect(root/'research_catalog.sqlite') as db:
        db.execute('DROP INDEX '+health.INDEX_NAME)
        db.execute('DROP TABLE '+health.RECEIPT_TABLE)
        db.execute('PRAGMA user_version=1')
    package={'manifest':{'migrations':[{'registered_id':'library-index-recovery-v1','database':'research_catalog.sqlite','from_version':1,'to_version':2,'reversible':True}]}}
    releases._migration(package,root,{})
    with sqlite3.connect(root/'research_catalog.sqlite') as db:
        assert db.execute('PRAGMA user_version').fetchone()==(2,)
        health.validate_schema(db)
        assert db.execute('SELECT name FROM sqlite_master WHERE name=?',(health.INDEX_NAME,)).fetchone() is None
        assert health.diagnose_connection(db)['status']=='MISSING'


@pytest.mark.parametrize('role',['viewer','researcher','library_worker','research_worker','evaluator'])
def test_qa_fault_never_grants_other_roles_decision_permission(client,app,role):
    with database(app.state.var_dir,'research_catalog.sqlite') as db:db.execute('DROP INDEX '+health.INDEX_NAME)
    client.headers['Authorization']='Bearer '+app.state.tokens[role]
    result=post(client,'/research-import-conflicts/missing/decisions',{'target_item_id':'missing','reason':'test','expected_version':0})
    assert result.status_code in (403,409)
    with database(app.state.var_dir,'research_catalog.sqlite') as db:
        assert db.execute('SELECT COUNT(*) FROM library_import_decisions').fetchone()[0]==0
        assert db.execute('SELECT name FROM sqlite_master WHERE name=?',(health.INDEX_NAME,)).fetchone() is None


def test_qa_partial_receipt_schema_not_repaired_on_restart(client,app):
    with database(app.state.var_dir,'research_catalog.sqlite') as db:
        db.execute('DROP TRIGGER '+health.RECEIPT_TABLE+'_delete')
    restarted=create_app(app.state.var_dir)
    with TestClient(restarted) as other:
        other.headers['Authorization']='Bearer '+restarted.state.tokens['owner']
        result=other.get('/api/v1/library-index-health')
        assert result.status_code==200 and result.json()['status']=='UNTRUSTED'
        assert other.get('/api/v1/research-items').status_code==503
    with database(app.state.var_dir,'research_catalog.sqlite') as db:
        assert db.execute('SELECT name FROM sqlite_master WHERE name=?',(health.RECEIPT_TABLE+'_delete',)).fetchone() is None


@pytest.fixture
def recovery_case(app,monkeypatch):
    from scripts import library_index_recovery as recovery
    from apps.api import queue_clock
    root=app.state.var_dir
    with sqlite3.connect(root/'research_catalog.sqlite') as db:
        db.execute('PRAGMA user_version=2')  # Explicit synthetic admitted schema fixture.
        db.execute('DROP INDEX '+health.INDEX_NAME)
    # No claim of real process scan: root separately runs process lifecycle tests.
    monkeypatch.setattr(recovery.clock_recovery,'_offline_evidence',lambda runtime:{'sample':queue_clock.sample(),'proof':'DECLARED_INDEPENDENT_TEST_DOUBLE'})
    return root,recovery


def approve_args(preview):
    from scripts import library_index_recovery as recovery
    return {'preview_id':preview['preview_id'],'preview_sha256':preview['preview_sha256'],
            'operation_id':'independent-index-repair','actor':'synthetic-operator',
            'reason':'Independent bounded index recovery','confirmation':recovery.CONFIRMATION}


def test_qa_recovery_preserves_business_and_is_idempotent(recovery_case):
    root,recovery=recovery_case
    before=(root/'business.sqlite').read_bytes()
    preview=recovery.preview_recovery(root)
    assert health.diagnose(root)['status']=='MISSING'
    result=recovery.approve_recovery(root,**approve_args(preview))
    assert result['status']=='REGISTERED_INDEX_RESTORED'
    assert recovery.approve_recovery(root,**approve_args(preview))==result
    assert (root/'business.sqlite').read_bytes()==before
    with sqlite3.connect(root/'research_catalog.sqlite') as db:
        assert health.diagnose_connection(db)['status']=='HEALTHY'
        assert db.execute('SELECT COUNT(*) FROM '+health.RECEIPT_TABLE).fetchone()==(1,)


@pytest.mark.parametrize('phase',['before_ddl','after_ddl','before_receipt'])
def test_qa_recovery_transaction_rolls_back_each_injected_failure(recovery_case,monkeypatch,phase):
    root,recovery=recovery_case
    preview=recovery.preview_recovery(root)
    original=recovery._create_index
    def fail(conn):
        if phase!='before_ddl':original(conn)
        if phase=='before_receipt':
            conn.set_authorizer(lambda action,table,*rest: sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_INSERT and table==health.RECEIPT_TABLE else sqlite3.SQLITE_OK)
        else:raise sqlite3.OperationalError('synthetic database or disk is full')
    monkeypatch.setattr(recovery,'_create_index',fail)
    with pytest.raises(Exception):recovery.approve_recovery(root,**approve_args(preview))
    with sqlite3.connect(root/'research_catalog.sqlite') as db:
        assert db.execute('SELECT name FROM sqlite_master WHERE name=?',(health.INDEX_NAME,)).fetchone() is None
        assert db.execute('SELECT COUNT(*) FROM '+health.RECEIPT_TABLE).fetchone()==(0,)


@pytest.mark.parametrize('change',['stop','budget','catalog'])
def test_qa_recovery_cas_rejects_changed_facts(recovery_case,change):
    root,recovery=recovery_case;preview=recovery.preview_recovery(root)
    if change=='catalog':
        with sqlite3.connect(root/'research_catalog.sqlite') as db:db.execute("CREATE TABLE qa_new_fact(value TEXT)")
    else:
        with sqlite3.connect(root/'business.sqlite') as db:
            if change=='stop':db.execute("UPDATE runtime_controls SET stopped=1,reason='independent STOP changed' WHERE id=1")
            else:db.execute("INSERT INTO budgets VALUES('independent',100,0,20)")
    with pytest.raises((recovery.releases.ReleaseError,health.LibraryIndexFault)):recovery.approve_recovery(root,**approve_args(preview))
    assert health.diagnose(root)['status']==('UNTRUSTED' if change=='catalog' else 'MISSING')
    with sqlite3.connect(root/'research_catalog.sqlite') as db:
        assert db.execute('SELECT name FROM sqlite_master WHERE name=?',(health.INDEX_NAME,)).fetchone() is None


def test_qa_target_missing_plus_unrelated_required_table_missing_is_not_repairable(recovery_case):
    root,recovery=recovery_case
    with sqlite3.connect(root/'research_catalog.sqlite') as db:db.execute('DROP TABLE document_checkpoints')
    with pytest.raises(Exception):recovery.preview_recovery(root)


@pytest.mark.parametrize('damage',['header','schema_page'])
def test_qa_physical_catalog_corruption_rejected_without_changing_bytes(recovery_case,damage):
    root,recovery=recovery_case;path=root/'research_catalog.sqlite'
    with sqlite3.connect(path) as db:db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    raw=bytearray(path.read_bytes())
    if damage=='header':raw[:16]=b'NOT SQLITE DB!!!\x00'
    else:raw[100]=0xff  # Invalid sqlite_schema root btree page type, real on-disk damage.
    path.write_bytes(raw);before=path.read_bytes()
    result=health.diagnose(root)
    assert result['status']=='UNTRUSTED' and not result['repair_allowed']
    with pytest.raises(Exception):recovery.preview_recovery(root)
    assert path.read_bytes()==before


@pytest.mark.parametrize('fault',['readonly','full'])
def test_qa_real_sqlite_storage_failure_rolls_back_index_and_receipt(recovery_case,monkeypatch,fault):
    root,recovery=recovery_case;preview=recovery.preview_recovery(root)
    original=recovery._create_index
    def bounded_failure(conn):
        if fault=='readonly':
            conn.execute('PRAGMA query_only=ON')
            original(conn)
        else:
            original(conn)
            pages=conn.execute('PRAGMA page_count').fetchone()[0]
            conn.execute('PRAGMA max_page_count='+str(pages))
            # Genuine SQLITE_FULL via the SQLite page limit, not authorizer or host disk exhaustion.
            conn.execute('INSERT INTO '+health.RECEIPT_TABLE+" VALUES('full-probe','probe',zeroblob(8388608),'probe')")
    monkeypatch.setattr(recovery,'_create_index',bounded_failure)
    with pytest.raises(sqlite3.OperationalError) as raised:
        recovery.approve_recovery(root,**approve_args(preview))
    assert raised.value.sqlite_errorcode==(sqlite3.SQLITE_READONLY if fault=='readonly' else sqlite3.SQLITE_FULL)
    with sqlite3.connect(root/'research_catalog.sqlite') as db:
        assert db.execute('SELECT name FROM sqlite_master WHERE name=?',(health.INDEX_NAME,)).fetchone() is None
        assert db.execute('SELECT COUNT(*) FROM '+health.RECEIPT_TABLE).fetchone()==(0,)
        assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)


@pytest.mark.parametrize('changed',['apps/api/library_catalog_schema.json','apps/api/library_identity.py'])
def test_qa_preview_binds_registry_and_backend_bytes_in_isolated_copy(recovery_case,monkeypatch,tmp_path,changed):
    from pathlib import Path
    import shutil
    root,recovery=recovery_case
    actual=Path(recovery.__file__).resolve().parents[1]
    copy=tmp_path.parent/(tmp_path.name+'-controller-copy')
    for folder in ('apps/api','scripts'):
        for path in (actual/folder).glob('*.py'):
            target=copy/path.relative_to(actual);target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
    schema=copy/'apps/api/library_catalog_schema.json';shutil.copyfile(actual/'apps/api/library_catalog_schema.json',schema)
    # Only change module metadata to select independent files for real SHA hashing.
    monkeypatch.setattr(recovery,'__file__',str(copy/'scripts/library_index_recovery.py'))
    preview=recovery.preview_recovery(root)
    target=copy/changed;target.write_bytes(target.read_bytes()+b'\n')
    with pytest.raises(recovery.releases.ReleaseError) as raised:
        recovery.approve_recovery(root,**approve_args(preview))
    assert raised.value.code=='LIBRARY_INDEX_PREVIEW_STALE'
    assert health.diagnose(root)['status']=='MISSING'


@pytest.mark.parametrize('prior_version',[0,1])
def test_qa_catalog2_migration_cannot_recreate_lost_checkpoints_or_stamp_success(app,prior_version):
    from scripts import application_releases as releases
    root=app.state.var_dir;path=root/'research_catalog.sqlite'
    # Explicit damaged prior-version fixture; no recovery by inventing an empty prefix.
    with sqlite3.connect(path) as db:
        db.execute('DROP TABLE '+health.RECEIPT_TABLE)
        db.execute('DROP TABLE document_checkpoints')
        db.execute('PRAGMA user_version='+str(prior_version))
        before=list(db.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name'))
        rows=list(db.execute('SELECT * FROM research_version ORDER BY id'))
    business_before=(root/'business.sqlite').read_bytes()
    package={'manifest':{'migrations':[{'registered_id':'library-index-recovery-v1',
        'database':'research_catalog.sqlite','from_version':prior_version,'to_version':2,'reversible':True}]}}
    with pytest.raises(health.LibraryIndexFault):releases._migration(package,root,{})
    with sqlite3.connect(path) as db:
        assert db.execute('PRAGMA user_version').fetchone()==(prior_version,)
        assert list(db.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name'))==before
        assert list(db.execute('SELECT * FROM research_version ORDER BY id'))==rows
        assert db.execute("SELECT name FROM sqlite_master WHERE name IN ('document_checkpoints',?)",(health.RECEIPT_TABLE,)).fetchall()==[]
    assert (root/'business.sqlite').read_bytes()==business_before


def test_qa_live_catalog_read_cannot_recreate_missing_version_table(client,app):
    from tests.test_document_jobs import source
    original=source(client)
    path=app.state.var_dir/'research_catalog.sqlite'
    with sqlite3.connect(path) as db:
        item_rows=list(db.execute('SELECT * FROM research_item ORDER BY id'))
        assert db.execute('SELECT id FROM research_version WHERE id=?',(original['id'],)).fetchone()
        db.execute('DROP TABLE research_version')
        damaged_schema=list(db.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name'))
    # The already running app must detect this fault; restart-time checks cannot substitute.
    response=client.get('/api/v1/research-items')
    assert response.status_code in (409,503),response.text
    assert response.json()['error']['code'].startswith('LIBRARY_')
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE name='research_version'").fetchone() is None
        assert list(db.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name'))==damaged_schema
        assert list(db.execute('SELECT * FROM research_item ORDER BY id'))==item_rows


def _qa_wal_migration_fixture(root):
    path=root/'research_catalog.sqlite'
    with sqlite3.connect(path) as db:
        assert db.execute('PRAGMA journal_mode=WAL').fetchone()[0]=='wal'
        db.execute('CREATE TABLE qa_original(value TEXT)')
        db.execute("INSERT INTO qa_original VALUES('retained original')")
    db.close()
    package={'manifest':{'migrations':[{'registered_id':'offline-document-checkpoints-v1',
        'database':'research_catalog.sqlite','from_version':0,'to_version':1,'reversible':True}]}}
    return path,package


def test_qa_migration_closes_and_checkpoints_before_gc_or_candidate_digest(tmp_path):
    import gc
    from scripts import application_releases as releases
    path,package=_qa_wal_migration_fixture(tmp_path)
    enabled=gc.isenabled();gc.disable()
    try:
        releases._migration(package,tmp_path,{})
        wal=path.with_name(path.name+'-wal')
        assert not wal.exists() or wal.stat().st_size==0
        before=path.read_bytes()
        gc.collect()
        assert path.read_bytes()==before
        # The already-migrated continue path must also close before returning.
        releases._migration(package,tmp_path,{})
        assert not wal.exists() or wal.stat().st_size==0
        gc.collect()
        assert path.read_bytes()==before
    finally:
        if enabled:gc.enable()
        gc.collect()


def test_qa_migration_busy_snapshot_refuses_success_and_can_retry_after_reader_closes(tmp_path):
    from scripts import application_releases as releases
    path,package=_qa_wal_migration_fixture(tmp_path)
    reader=sqlite3.connect(path)
    try:
        reader.execute('BEGIN')
        assert reader.execute('SELECT * FROM qa_original').fetchall()==[('retained original',)]
        with pytest.raises(releases.ReleaseError):releases._migration(package,tmp_path,{})
        # Commit may precede failed checkpoint; do not falsely demand rollback.
        assert reader.execute('SELECT * FROM qa_original').fetchall()==[('retained original',)]
    finally:reader.close()
    releases._migration(package,tmp_path,{})
    wal=path.with_name(path.name+'-wal')
    assert not wal.exists() or wal.stat().st_size==0
    with sqlite3.connect(path) as check:
        assert check.execute('PRAGMA user_version').fetchone()==(1,)
        assert check.execute('SELECT * FROM qa_original').fetchall()==[('retained original',)]
