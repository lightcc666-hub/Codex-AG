import json
from concurrent.futures import ThreadPoolExecutor
import pytest
from apps.api import workbench_migration_preview as preview
from apps.api.release_runtime import write_control_record, operation_lock, ReleaseRuntimeError


def test_preview_readonly_concurrent_and_credential_exclusion(tmp_path,monkeypatch):
    root=tmp_path/'legacy';root.mkdir()
    (root/'business.sqlite').write_bytes(b'not opened as sqlite')
    (root/'auth_tokens.json').write_text('synthetic-secret')
    monkeypatch.setattr(preview,'process_blockers',lambda *a,**kw:[])
    before={p.name:p.read_bytes() for p in root.iterdir()}
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(preview.preview,[root,root]))
    assert all(r['status']=='PREVIEW_COMPLETE' and not r['migration_authorized'] for r in results)
    assert results[0]['inventory_sha256']==results[1]['inventory_sha256']
    assert 'synthetic-secret' not in json.dumps(results)
    assert before=={p.name:p.read_bytes() for p in root.iterdir()}
    (root/'business.sqlite-wal').write_bytes(b'pending')
    assert 'DATABASE_JOURNAL_REQUIRES_OFFLINE_REVIEW' in preview.preview(root)['blockers']


def test_preview_rejects_links_and_concurrent_changes(tmp_path,monkeypatch):
    monkeypatch.setattr(preview,'process_blockers',lambda *a,**kw:[])
    (tmp_path/'business.sqlite').write_bytes(b'synthetic')
    (tmp_path/'link').symlink_to(tmp_path/'business.sqlite')
    assert preview.preview(tmp_path)['blockers']==['PREVIEW_LINK_REJECTED']
    (tmp_path/'link').unlink()
    original=preview._inventory
    def changing(root,**kw):
        result=original(root,**kw);(root/'new-directory').mkdir(exist_ok=True);return result
    monkeypatch.setattr(preview,'_inventory',changing)
    assert preview.preview(tmp_path)['blockers']==['PREVIEW_CHANGED']


def test_control_requires_real_lock_and_bound_generation(tmp_path):
    from apps.api.release_runtime import BINDING
    root=tmp_path/'install';var=root/'generations/g1';var.mkdir(parents=True)
    binding=dict(installation_root=str(root),runtime_generation='g1',installation_id='i',release_id='r',manifest_sha256='h',fencing_epoch=1)
    (var/BINDING).write_text(json.dumps(binding));(root/'activation.json').write_text(json.dumps(binding))
    payload={'runtime_generation':'g1','status':'STARTING'}
    with pytest.raises(ReleaseRuntimeError,match='OWNER_REQUIRED'):write_control_record(root,var,'processes.json',payload)
    with operation_lock(root):
        write_control_record(root,var,'processes.json',payload)
        with pytest.raises(ReleaseRuntimeError,match='INVALID'):write_control_record(root,var,'auth_tokens.json',payload)
        with pytest.raises(ReleaseRuntimeError,match='INVALID'):write_control_record(root,var,'processes.json',{**payload,'token':'secret'})
    assert json.loads((var/'processes.json').read_text())==payload


def test_actual_managed_release_handoff_restart(tmp_path):
    from test_cont28_runtime import make_install
    from scripts.release_processes import start_active,stop_active
    install,_,_=make_install(tmp_path)
    active=json.loads((install/'activation.json').read_text());var=install/'generations'/active['runtime_generation']
    # Only this newly generated synthetic fixture is marked. This is NOT adoption.
    (var/'.workbench-writer.lock').touch()
    first=start_active(install)
    try:
        identity=json.loads((var/'release-worker.json').read_text())
        assert identity['role']=='worker' and identity['live_enabled'] is False
        assert first['health']['worker']['worker_id']==identity['worker_id']
    finally:stop_active(install)
    second=start_active(install)
    try:
        current=json.loads((var/'release-worker.json').read_text())
        assert current['launch_id']!=identity['launch_id']
        assert len(list((var/'release-worker-history').glob('*.json')))==2
        import httpx
        tokens=json.loads((install/'controller/auth_tokens.json').read_text())
        with httpx.Client(base_url=f"http://127.0.0.1:{second['port']}",trust_env=False) as client:
            route='/api/v1/internal/release-worker/register'
            def post(role,launch,key):
                return client.post(route,json={'launch_id':launch},headers={'Authorization':'Bearer '+tokens[role],'Idempotency-Key':key})
            assert post('owner',current['launch_id'],'wrong-role').status_code==403
            assert post('research_worker',identity['launch_id'],'stale-launch').status_code==409
            assert post('research_worker',current['launch_id'],'same-launch').status_code==200
            assert post('research_worker',current['launch_id'],'same-launch').status_code==200
    finally:stop_active(install)
