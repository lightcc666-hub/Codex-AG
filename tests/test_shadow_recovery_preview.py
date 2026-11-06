import hashlib,json
import pytest
from apps.api import shadow_runtime as runtime,shadow_engine,shadow_recovery
from apps.api.core import database
from tests.test_shadow_session_fencing import managed

class Interrupted(BaseException):pass


def unresolved(managed,monkeypatch):
    app,f,owners=managed
    original=shadow_engine.advance_shadow
    def interrupted(*a,**kw):
        original(*a,**kw)
        raise Interrupted('synthetic failure before publication')
    monkeypatch.setattr(shadow_engine,'advance_shadow',interrupted)
    with pytest.raises(Interrupted):runtime.advance(app.state.var_dir,f['strategy']['id'],f['dates'][62])
    with database(app.state.var_dir) as c:
        return c.execute('SELECT id FROM shadow_daily_runs').fetchone()[0]


def test_actual_interrupted_computation_preview_is_bound_readonly_and_blocked(managed,monkeypatch):
    app,_,_=managed;run=unresolved(managed,monkeypatch);path=app.state.var_dir/'business.sqlite'
    before=path.read_bytes()
    result=shadow_recovery.preview(app.state.var_dir,run)
    assert result['status']=='BLOCKED' and result['ledger_integrity']=='SAVED_LEDGER_INTERNALLY_VERIFIED'
    assert result['current_storage_identity']=='CURRENT_SESSION_PIN_VERIFIED_ONLY'
    assert result['owner_session_relation']=='SAME_WRITER_SESSION'
    assert not result['recovery_allowed'] and not result['automatic_retry']
    assert result['old_process_tree_exit']=='UNPROVEN_NO_CAPTURED_TREE_CONTAINER'
    assert path.read_bytes()==before
    from fastapi.testclient import TestClient
    # The managed fixture already owns the app lifespan; do not start it twice.
    client=TestClient(app)
    try:
        response=client.get('/api/v1/shadow-runs/'+run+'/recovery-preview',headers={'Authorization':'Bearer '+app.state.tokens['owner']})
        assert response.status_code==200 and response.json()==result
    finally:client.close()
    assert path.read_bytes()==before
    with database(app.state.var_dir) as c:
        c.execute('UPDATE shadow_daily_runs SET fence=fence+1 WHERE id=?',(run,))
    updated=shadow_recovery.preview(app.state.var_dir,run)
    assert updated['snapshot_sha256']!=result['snapshot_sha256'] and updated['preview_sha256']!=result['preview_sha256']
    assert updated['recovery_allowed'] is False


def test_caller_like_boolean_evidence_cannot_authorize_and_missing_owner_blocks(managed,monkeypatch):
    app,_,owners=managed;run=unresolved(managed,monkeypatch)
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT content FROM shadow_daily_runs WHERE id=?',(run,)).fetchone()
        data=json.loads(row[0]);data.update(process_tree_exited=True,storage_verified=True,recovery_authorized=True)
        c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(data),run))
    result=shadow_recovery.preview(app.state.var_dir,run)
    assert result['recovery_allowed'] is False and 'SHADOW_PROCESS_TREE_EXIT_UNPROVEN' in result['blockers']
    owners[0].close()
    result=shadow_recovery.preview(app.state.var_dir,run)
    assert 'SHADOW_RECOVERY_EVIDENCE_UNVERIFIABLE' in result['blockers']
    assert result['ledger_integrity']=='NOT_CHECKED'
