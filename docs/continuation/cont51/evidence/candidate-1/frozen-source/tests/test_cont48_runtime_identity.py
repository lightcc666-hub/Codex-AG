"""Restoration admission counterexamples independent of STOP or withdrawn data."""
import json
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.platform import create_backup, restore_backup
from apps.api.release_runtime import BINDING
from test_cont48_bindings import bound_input, register
from test_cont48_admission_recovery import _retained_rows, _application
from test_portfolio_research import ok, post


def test_zero_binding_old_preview_cannot_register_after_new_directory_restore(client,app,bound_input,tmp_path):
    aid,body,_=bound_input
    preview=ok(client,'/accounts/'+aid+'/research-bindings/preview',body)
    request={**body,'business_key':'old-preview','expected_preview_sha256':preview['preview_sha256'],
             'expected_head_sha256':preview['preview']['account_head_sha256'],'approval_confirmed':True}
    backup=create_backup(app.state.var_dir); restored=tmp_path/'empty-binding-restore'
    restore_backup(app.state.var_dir/'backups'/backup['id'],restored)
    recovered_app=create_app(restored)
    with TestClient(recovered_app) as recovered:
        recovered.headers['Authorization']='Bearer '+recovered_app.state.tokens['owner']
        rejected=post(recovered,'/accounts/'+aid+'/research-bindings',request)
        assert rejected.status_code==409 and 'SIMULATION_PREVIEW_STALE' in rejected.text,rejected.text
    assert _retained_rows(restored,aid)==_retained_rows(app.state.var_dir,aid)
    assert not _retained_rows(restored,aid)['bindings']


def test_wholly_unconsumed_binding_new_directory_is_history_only(client,app,bound_input,tmp_path):
    aid,body,_=bound_input; binding,registration=register(client,aid,body)
    before=_retained_rows(app.state.var_dir,aid);assert not before['applications'] and not before['orders']
    backup=create_backup(app.state.var_dir);restored=tmp_path/'unconsumed-restore'
    restore_backup(app.state.var_dir/'backups'/backup['id'],restored)
    recovered_app=create_app(restored)
    with TestClient(recovered_app) as recovered:
        recovered.headers['Authorization']='Bearer '+recovered_app.state.tokens['owner']
        assert ok(recovered,'/accounts/'+aid+'/research-bindings',registration)==binding
        base='/accounts/'+aid+'/research-bindings/'+binding['binding_id']
        assert recovered.get('/api/v1'+base+'/bundle').status_code==200
        for path,body in [(base+'/applications',_application(binding)),('/accounts/'+aid+'/research-bindings/preview',body)]:
            rejected=post(recovered,path,body)
            assert rejected.status_code==409 and 'SIMULATION_RUNTIME_REVIEW_REQUIRED' in rejected.text,rejected.text
    assert _retained_rows(restored,aid)==before


def test_same_path_generation_change_domain_gate_only(tmp_path):
    """Unit scope only: identity reader and gate; NOT managed-release admission.

    A marker containing only runtime_generation is sufficient input to the identity
    reader, but is intentionally NOT a valid managed installation. Never pass this
    directory through create_app, HTTP, core.database or a release transaction.
    Actual controller-approved generation transitions remain a separate acceptance
    requirement; no release guard is mocked or bypassed in this test.
    """
    import sqlite3
    import pytest
    from fastapi import HTTPException
    from apps.api.core import digest
    from apps.api.research_simulation_bindings import runtime_identity, assert_runtime_admission

    directory=tmp_path/'identity-reader-unit-input'
    directory.mkdir()
    marker=directory/BINDING
    marker.write_text(json.dumps({'runtime_generation':'unit-generation-before'}))
    before=runtime_identity(directory)
    assert before['managed_binding_generation']=='unit-generation-before'
    assert before['absolute_var_path']==str(directory.resolve())
    assert before['sha256']==digest({k:before[k] for k in ('absolute_var_path','managed_binding_generation')})
    # Minimal projection consumed by this gate, not a fabricated valid binding or
    # a substitute for the formal schema and the full replay verifier.
    retained={'runtime_identity':before}
    with sqlite3.connect(':memory:') as connection:
        connection.row_factory=sqlite3.Row
        connection.execute('CREATE TABLE research_simulation_bindings(manifest_json TEXT,sha256 TEXT)')
        connection.execute('INSERT INTO research_simulation_bindings VALUES(?,?)',
                           (json.dumps(retained),digest(retained)))
        assert assert_runtime_admission(connection,directory)==before
        marker.write_text(json.dumps({'runtime_generation':'unit-generation-after'}))
        after=runtime_identity(directory)
        assert after['absolute_var_path']==before['absolute_var_path']
        assert after['managed_binding_generation']=='unit-generation-after'
        assert after['sha256']!=before['sha256']
        with pytest.raises(HTTPException) as error:
            assert_runtime_admission(connection,directory)
        assert error.value.status_code==409
        assert error.value.detail['code']=='SIMULATION_RUNTIME_REVIEW_REQUIRED'
        row=connection.execute('SELECT manifest_json,sha256 FROM research_simulation_bindings').fetchone()
        assert json.loads(row['manifest_json'])==retained
        assert row['sha256']==digest(retained)
