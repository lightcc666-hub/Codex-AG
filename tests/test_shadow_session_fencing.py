import json,shutil,sqlite3
from datetime import timedelta
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from apps.api import shadow_runtime as runtime,shadow_engine
from apps.api.core import database
from apps.api.main import create_app
from apps.api.workbench_writer import RuntimeWriter,WriterUnavailable
from tests.test_shadow_runtime import prepare_shadow

@pytest.fixture
def managed(tmp_path,monkeypatch):
    owners=[RuntimeWriter(tmp_path)];app=create_app(tmp_path)
    with TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        fixture=prepare_shadow(client,app,monkeypatch)
        yield app,fixture,owners
    for owner in owners:owner.close()


def test_real_compute_owner_handoff_cannot_publish_or_mark_failed(managed,monkeypatch):
    app,f,owners=managed;root=app.state.var_dir;original=shadow_engine.advance_shadow
    def handoff(*a,**kw):
        result=original(*a,**kw)
        owners[0].close();owners.append(RuntimeWriter(root))
        return result
    monkeypatch.setattr(shadow_engine,'advance_shadow',handoff)
    with pytest.raises(HTTPException) as error:runtime.advance(root,f['strategy']['id'],f['dates'][62])
    assert error.value.detail['code']=='SHADOW_EXECUTION_OWNER_CHANGED'
    with database(root) as c:
        row=c.execute('SELECT * FROM shadow_daily_runs').fetchone()
        assert row['status']=='RUNNING' and row['fence']==1
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0]==0
    f['clock'][0]+=timedelta(hours=2)
    repeated=runtime.advance(root,f['strategy']['id'],f['dates'][62])
    assert repeated['status']=='RUNNING' and repeated['fence']==1
    with pytest.raises(HTTPException):runtime.advance(root,f['strategy']['id'],f['dates'][63])
    with pytest.raises(HTTPException):runtime.recover_through(root,f['strategy']['id'],f['dates'][63],'test','no exit evidence')
    with pytest.raises(HTTPException):runtime.resume_account(root,f['account']['id'],'no exit evidence','test')


def test_storage_replacement_during_real_compute_keeps_unresolved(managed,monkeypatch):
    app,f,_=managed;root=app.state.var_dir;original=shadow_engine.advance_shadow
    def replaced(*a,**kw):
        result=original(*a,**kw)
        path=root/'business.sqlite'
        # Consolidate this synthetic fixture before replacing the inode. Copying
        # only a live WAL database's main file produces an invalid SQLite image.
        connection=sqlite3.connect(path)
        try:assert connection.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0]==0
        finally:connection.close()
        shutil.copy2(path,root/'new.sqlite')
        path.rename(root/'retained-original.sqlite');(root/'new.sqlite').rename(path)
        return result
    monkeypatch.setattr(shadow_engine,'advance_shadow',replaced)
    with pytest.raises(WriterUnavailable,match='STORAGE_IDENTITY_CHANGED'):runtime.advance(root,f['strategy']['id'],f['dates'][62])
    for name in ('business.sqlite','retained-original.sqlite'):
        wal=root/(name+'-wal')
        assert not wal.exists() or wal.stat().st_size==0, 'No post-replacement write may hide in WAL'
        with sqlite3.connect((root/name).as_uri()+'?immutable=1',uri=True) as c:
            assert c.execute('SELECT status,fence FROM shadow_daily_runs').fetchone()==('RUNNING',1)
            assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0]==0


def test_gap_recovery_old_owner_cannot_commit_or_pause_new_owner(managed,monkeypatch):
    app,f,owners=managed;root=app.state.var_dir
    assert runtime.advance(root,f['strategy']['id'],f['dates'][62])['status']=='COMPLETED'
    original=shadow_engine.recover_missing_session
    def handoff(*a,**kw):
        result=original(*a,**kw)
        owners[0].close();owners.append(RuntimeWriter(root))
        return result
    monkeypatch.setattr(shadow_engine,'recover_missing_session',handoff)
    with pytest.raises(HTTPException) as error:runtime.recover_gap_day(root,f['strategy']['id'],f['dates'][63],'synthetic','gap only')
    assert error.value.detail['code']=='SHADOW_EXECUTION_OWNER_CHANGED'
    with database(root) as c:
        row=c.execute('SELECT status,fence FROM shadow_daily_runs WHERE trade_date=?',(f['dates'][63],)).fetchone()
        assert tuple(row)==('RUNNING',1)
        assert c.execute('SELECT paused FROM shadow_accounts WHERE id=?',(f['account']['id'],)).fetchone()[0]==0
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind IN ('GAP_RECOVERY_COMMITTED','GAP_RECOVERY_FAILED')").fetchone()[0]==0
