"""Independent recovery preview probes over minimal synthetic SQLite evidence."""
import json
import sqlite3
import pytest
from apps.api import core,shadow_runtime as runtime,shadow_recovery as recovery
from apps.api.workbench_writer import RuntimeWriter


@pytest.fixture
def evidence(tmp_path):
    writer=RuntimeWriter(tmp_path);runtime.init_db(tmp_path)
    with core.database(tmp_path) as c:
        c.execute("INSERT INTO shadow_accounts(id,content) VALUES('a','{}')")
        c.execute("INSERT INTO shadow_strategies(id,account_id,content,sha,report_policy_id) VALUES('s','a','{}',?,'p')",(core.digest({}),))
        c.execute("INSERT INTO shadow_daily_runs(id,account_id,strategy_id,trade_date,status,fence,content) VALUES('r','a','s','2026-01-01','RUNNING',3,?)",(json.dumps({'execution_owner':runtime.execution_owner(tmp_path)}),))
    yield tmp_path,writer
    writer.close()


def test_preview_binds_run_and_never_grants_recovery(evidence):
    root,writer=evidence;before=dict(writer.storage_handles)
    out=recovery.preview(root,'r')
    assert out['status']=='BLOCKED' and out['recovery_allowed'] is False and out['automatic_retry'] is False
    assert out['ledger_integrity']=='SAVED_LEDGER_INTERNALLY_VERIFIED' and out['current_storage_identity']=='CURRENT_SESSION_PIN_VERIFIED_ONLY'
    assert writer.storage_handles==before
    with core.database(root) as c:c.execute("UPDATE shadow_daily_runs SET fence=4 WHERE id='r'")
    changed=recovery.preview(root,'r')
    assert changed['snapshot_sha256']!=out['snapshot_sha256'] and changed['preview_sha256']!=out['preview_sha256']


@pytest.mark.parametrize('bad_content',[[],{'execution_owner':[]},{'execution_owner':'invalid'}])
def test_malformed_pending_record_is_blocked_not_uncaught(evidence,bad_content):
    root,_=evidence
    with core.database(root) as c:c.execute('UPDATE shadow_daily_runs SET content=?',(json.dumps(bad_content),))
    out=recovery.preview(root,'r')
    assert out['status']=='BLOCKED' and out['recovery_allowed'] is False
    assert 'SHADOW_RECOVERY_EVIDENCE_UNVERIFIABLE' in out['blockers']


def test_missing_existing_pin_is_not_created_by_preview(evidence):
    root,old=evidence;old.close()
    with RuntimeWriter(root) as writer:
        assert writer.storage_handles=={}
        out=recovery.preview(root,'r')
        assert out['current_storage_identity']=='UNVERIFIABLE_NO_EXISTING_PIN'
        assert writer.storage_handles=={} and out['recovery_allowed'] is False


def test_database_replacement_during_collection_cannot_verify_current_storage(evidence,monkeypatch):
    root,_=evidence;original=runtime.check_history
    def changed(c,identifier):
        result=original(c,identifier)
        (root/'business.sqlite').rename(root/'retained.sqlite')
        with sqlite3.connect(root/'business.sqlite') as other:other.execute('CREATE TABLE unrelated(x)')
        return result
    monkeypatch.setattr(runtime,'check_history',changed)
    out=recovery.preview(root,'r')
    assert out['status']=='BLOCKED' and out['current_storage_identity']=='UNVERIFIABLE'
    assert 'SHADOW_RECOVERY_EVIDENCE_UNVERIFIABLE' in out['blockers']


def test_preview_explicitly_closes_sqlite_connection(evidence,monkeypatch):
    root,_=evidence;original=sqlite3.connect;closed=[];opened=[]
    class Tracked(sqlite3.Connection):
        def close(self):closed.append(id(self));return super().close()
    def connect(*args,**kwargs):
        kwargs['factory']=Tracked
        c=original(*args,**kwargs);opened.append(id(c));return c
    monkeypatch.setattr(sqlite3,'connect',connect)
    out=recovery.preview(root,'r')
    assert out['status']=='BLOCKED'
    assert opened and closed==opened
