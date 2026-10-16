"""Offline constraint recovery. Unit OS proof is stubbed; CLI cases use real OS."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import pytest
from apps.api import library_index_health as health, queue_clock
from scripts import library_index_recovery as recovery
from scripts import queue_clock_recovery as clock_recovery
from scripts.application_releases import ReleaseError
from tests.test_cont30_facts import runtime
from tests.test_library_index_health import catalog


def prepare(tmp_path,catalog):
    from apps.api.main import create_app
    root=tmp_path/'runtime'
    create_app(root)  # No ASGI lifespan: no scheduler or service processes.
    with closing(sqlite3.connect(root/'research_catalog.sqlite')) as conn, conn:
        for table in ('research_item','library_search_imports','source_record','library_import_decisions'):
            for row in catalog.execute('SELECT * FROM '+table):
                conn.execute('INSERT INTO '+table+' VALUES('+','.join('?' for _ in row)+')',tuple(row))
        health.apply_schema(conn)
        conn.execute('PRAGMA user_version=2')
        conn.execute('DROP INDEX library_import_decision_once')
    return root


@pytest.fixture
def missing(tmp_path,catalog,monkeypatch):
    root=prepare(tmp_path,catalog)
    monkeypatch.setattr(clock_recovery.releases,'_offline',lambda _:None)
    monkeypatch.setattr(clock_recovery,'_verify_process_paths',lambda _:None)
    return root


def request(plan):
    return dict(preview_id=plan['preview_id'],preview_sha256=plan['preview_sha256'],
                operation_id='golden_recovery',actor='local-review',reason='Review missing unique constraint',
                confirmation=recovery.CONFIRMATION)


def status(root):
    with closing(sqlite3.connect(root/'research_catalog.sqlite')) as conn:
        return health.diagnose_connection(conn)['status'],conn.execute('SELECT COUNT(*) FROM library_index_recovery_receipts').fetchone()[0]


def test_backup_restore_atomic_receipt_and_business_preserved(missing):
    before=recovery.evidence.facts(missing)
    plan=recovery.preview_recovery(missing)
    assert plan['backup']['isolated_restore']=='PASS'
    assert plan['backup']['constraint_status']=='MISSING'
    assert status(missing)==('MISSING',0)
    result=recovery.approve_recovery(missing,**request(plan))
    assert result==recovery.approve_recovery(missing,**request(plan))
    assert status(missing)==('HEALTHY',1)
    after=recovery.evidence.facts(missing)
    assert before['databases']['business.sqlite']==after['databases']['business.sqlite']
    assert before['assets']==after['assets']
    old=before['databases']['research_catalog.sqlite']['tables']
    new=after['databases']['research_catalog.sqlite']['tables']
    assert {k:v for k,v in old.items() if k!='library_index_recovery_receipts'}=={k:v for k,v in new.items() if k!='library_index_recovery_receipts'}
    with closing(sqlite3.connect(missing/'research_catalog.sqlite')) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO library_import_decisions SELECT 'duplicate',item_id,data FROM library_import_decisions")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute('DELETE FROM library_index_recovery_receipts')


@pytest.mark.parametrize('change',['asset','stop','heartbeat','schema','backup'])
def test_review_changes_reject_without_repair(missing,change):
    plan=recovery.preview_recovery(missing)
    if change=='asset':
        (missing/'research_library').mkdir();(missing/'research_library/new.txt').write_text('new retained evidence')
    elif change=='backup':
        path=missing/'backups'/plan['backup']['backup_id']/'research_catalog.sqlite'
        path.write_bytes(b'invalid backup')
    else:
        with closing(sqlite3.connect(missing/'business.sqlite')) as conn,conn:
            conn.execute({'stop':"UPDATE runtime_controls SET reason='changed'",'heartbeat':"INSERT INTO worker_presence VALUES('w',999999999999)",'schema':'CREATE TABLE unexpected_fact(id TEXT)'}[change])
    with pytest.raises((ReleaseError,ValueError,sqlite3.Error)):
        recovery.approve_recovery(missing,**request(plan))
    assert status(missing)==('MISSING',0)


def test_ddl_failure_rolls_back(missing,monkeypatch):
    plan=recovery.preview_recovery(missing)
    def fail(conn):
        conn.execute(health.INDEX_SQL)
        raise sqlite3.OperationalError('synthetic disk failure after DDL')
    monkeypatch.setattr(recovery,'_create_index',fail)
    with pytest.raises(sqlite3.OperationalError):recovery.approve_recovery(missing,**request(plan))
    assert status(missing)==('MISSING',0)


def test_clock_fault_and_missing_migration_block(missing):
    with closing(sqlite3.connect(missing/'research_catalog.sqlite')) as conn,conn:
        conn.execute('PRAGMA user_version=1')
    with pytest.raises(ReleaseError,match='migration'):recovery.preview_recovery(missing)
    with closing(sqlite3.connect(missing/'research_catalog.sqlite')) as conn,conn:conn.execute('PRAGMA user_version=2')
    with closing(sqlite3.connect(missing/'business.sqlite')) as conn,conn:
        conn.row_factory=sqlite3.Row
        state=queue_clock.read_state(conn)
        state['status']='RECOVERY_REQUIRED';state['fault']={'reason':'fixture'}
        from apps.api.core import digest
        conn.execute('UPDATE queue_clock_state SET payload=?,sha256=?',(json.dumps(state),digest(state)))
    with pytest.raises(queue_clock.ClockFault):recovery.preview_recovery(missing)


@pytest.mark.parametrize('window',['before_ddl','after_ddl','after_commit'])
def test_real_cli_exit_and_idempotent_replay(tmp_path,catalog,window):
    root=prepare(tmp_path,catalog)
    script=Path(recovery.__file__)
    env={**os.environ,'PYTHONPATH':str(script.parents[1])}
    preview=subprocess.run([sys.executable,str(script),'--runtime',str(root),'preview'],capture_output=True,text=True,env=env)
    assert preview.returncode==0,preview.stdout+preview.stderr
    plan=json.loads(preview.stdout);args=request(plan)
    code='''import os,sys,json
from scripts import library_index_recovery as r
from apps.api import library_index_health as h
root,window,raw=sys.argv[1:]
if window=='before_ddl': r._create_index=lambda conn:os._exit(83)
elif window=='after_ddl':
 def crash(conn):
  conn.execute(h.INDEX_SQL)
  os._exit(83)
 r._create_index=crash
else:r._after_commit=lambda result:os._exit(83)
r.approve_recovery(root,**json.loads(raw))
'''
    crash=subprocess.run([sys.executable,'-c',code,str(root),window,json.dumps(args)],capture_output=True,text=True,env=env)
    assert crash.returncode==83,crash.stdout+crash.stderr
    assert status(root)==(('HEALTHY',1) if window=='after_commit' else ('MISSING',0))
    command=[sys.executable,str(script),'--runtime',str(root),'approve']
    for k,v in args.items():command.extend(['--'+k.replace('_','-'),v])
    for _ in range(2):
        reply=subprocess.run(command,capture_output=True,text=True,env=env)
        assert reply.returncode==0,reply.stdout+reply.stderr
    assert status(root)==('HEALTHY',1)


@pytest.mark.parametrize('configuration',['default','relative'])
def test_real_live_writer_blocks_even_default_or_relative(tmp_path,catalog,configuration):
    import time
    root=prepare(tmp_path,catalog)
    # The application command identity and runtime resolution are genuine OS
    # properties, although the controlled fixture deliberately performs no writes.
    configured=tmp_path/'var' if configuration=='default' else root
    if configuration=='default':
        root.rename(configured)
        root=configured
    env={**os.environ}
    env.pop('ASHARE_VAR_DIR',None)
    if configuration=='relative':env['ASHARE_VAR_DIR']='runtime'
    child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)','services.worker.main'],cwd=tmp_path,env=env)
    try:
        time.sleep(.05)
        with pytest.raises(ReleaseError) as error:recovery.preview_recovery(root)
        assert error.value.code=='RUNNING_WRITER'
        assert status(root)==('MISSING',0)
    finally:
        child.terminate();child.wait(timeout=5)


def test_confirmation_and_operation_conflict(missing):
    plan=recovery.preview_recovery(missing);args=request(plan)
    with pytest.raises(ReleaseError):recovery.approve_recovery(missing,**{**args,'confirmation':'yes'})
    recovery.approve_recovery(missing,**args)
    with pytest.raises(ReleaseError) as error:recovery.approve_recovery(missing,**{**args,'reason':'Different request'})
    assert error.value.code=='IDEMPOTENCY_CONFLICT'


def test_backup_restore_failure_never_creates_preview(missing,monkeypatch):
    def fail(*args):raise OSError('synthetic restore unavailable')
    monkeypatch.setattr(recovery.backup,'restore_backup',fail)
    with pytest.raises(OSError):recovery.preview_recovery(missing)
    assert not recovery._directory(missing).exists()
    assert status(missing)==('MISSING',0)
