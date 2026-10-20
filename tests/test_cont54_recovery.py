"""One new synthetic product backup/restore drill; retain all paths.

Run only in the authorized final backend suite. Its runner must set
CONT54_RECOVERY_ROOT to a new absolute specialized-recovery directory below
/workspace/cont54-runs. Missing configuration fails at execution, never skips;
collection needs no external harness module. Do not run a second drill instance.
"""
import json
import os
import tempfile
from pathlib import Path
import uuid

from fastapi.testclient import TestClient
from fastapi import HTTPException
from apps.api.main import create_app
from apps.api.core import digest
from apps.api.platform import create_backup, restore_backup
from apps.api import research_strategy_governance as governance

MIB = 1024 * 1024


def recovery_path(relative):
    configured = os.environ.get('CONT54_RECOVERY_ROOT')
    if not configured:
        raise ValueError('CONT54_RECOVERY_ROOT must be set by the authorized final backend runner')
    root = Path(configured)
    allowed = Path('/workspace/cont54-runs')
    if (not root.is_absolute() or '..' in root.parts or
            root.name != 'specialized-recovery' or not root.is_relative_to(allowed)):
        raise ValueError('Reviewed specialized recovery root required')
    rel = Path(relative)
    if rel.is_absolute() or '..' in rel.parts:
        raise ValueError('Recovery path escapes authorized synthetic subtree')
    path = root / rel
    # Inspect every existing ancestor, including dangling symlinks; resolve alone
    # would accept a link pointing back inside the approved boundary.
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError('Recovery paths cannot cross symbolic links')
    if not root.resolve().is_relative_to(allowed) or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Recovery path escapes authorized synthetic subtree')
    return path


def _bytes(path, exclude_backups=False):
    total = 0
    for item in path.rglob('*'):
        assert not item.is_symlink(), 'Drill cannot cross a symlink'
        if exclude_backups and 'backups' in item.relative_to(path).parts:
            continue
        if item.is_file():
            total += max(item.stat().st_size, item.stat().st_blocks * 512)
    return total


def _post(client, path, body):
    response = client.post('/api/v1' + path, json=body,
                          headers={'Idempotency-Key': str(uuid.uuid4())})
    assert response.status_code < 300, response.text
    return response.json()


def test_nonempty_change_history_product_backup_restore_and_app_readback(monkeypatch):
    source, restored = recovery_path('source'), recovery_path('restored')
    assert not source.exists() and not restored.exists(), 'Never overwrite an earlier drill'
    scratch = recovery_path('tmp')
    assert not scratch.exists(), 'Never reuse an earlier recovery scratch directory'
    scratch.mkdir(parents=True, exist_ok=False)
    # Include numerical replay scratch in the same 256 MiB drill boundary.
    # pytest restores both tempfile's cached directory and the environment.
    monkeypatch.setattr(tempfile, 'tempdir', str(scratch))
    for variable in ('TMPDIR', 'TMP', 'TEMP'):
        monkeypatch.setenv(variable, str(scratch))
    app = create_app(source)
    with TestClient(app) as client:
        client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
        from test_change_control import prepare_decision, revalidate_change
        from apps.api import replay_exports
        version, _, numeric_change, _ = prepare_decision(client, app, revalidate=False)
        nh = client.get('/api/v1/change-controls/' + numeric_change['id']).json()
        def fail_export(*args, **kwargs):
            raise HTTPException(409, {'code': 'INDEPENDENT_RECOVERY_INJECTED_FAILURE'})
        with monkeypatch.context() as fault:
            fault.setattr(replay_exports, 'export', fail_export)
            failed = client.post('/api/v1/change-controls/' + numeric_change['id'] + '/revalidate',
                json={'expected_head_sha256': nh['head_sha256'],
                      'expected_plan_sha256': numeric_change['content']['preview']['plan']['sha256']},
                headers={'Idempotency-Key': str(uuid.uuid4())})
            assert failed.status_code == 409
        successful = revalidate_change(client, numeric_change)
        assert successful['status'] == 'SUCCEEDED'
        numeric_before = client.get('/api/v1/change-controls/' + numeric_change['id'] + '/bundle').json()
        actions = [event['content']['action'] for event in numeric_before['snapshot']['events']]
        assert 'REVALIDATION_FAILED' in actions and 'REVALIDATION_SUCCEEDED' in actions
        assert numeric_before['snapshot']['evidence'][0]['content']['result']['replay']['status'] == 'EXACT'
        # Finish all model publication before freezing the display inventory fingerprint.
        change = {'before_strategy_version_id': version['id'], 'display_patch': {'title': '恢复演练展示修订'},
                  'reason': 'New synthetic change history recovery drill'}
        preview = _post(client, '/change-controls/preview', change)
        registered = _post(client, '/change-controls', {**change, 'expected_preview_sha256': preview['preview_sha256']})
        cid = registered['id']
        history = client.get('/api/v1/change-controls/' + cid).json()
        rejected = client.post('/api/v1/change-controls/' + cid + '/decisions',
            json={'action': 'APPLY_DISPLAY', 'expected_head_sha256': '0' * 64, 'reason': 'Deliberately stale recovery request'},
            headers={'Idempotency-Key': str(uuid.uuid4())})
        assert rejected.status_code == 409
        _post(client, '/change-controls/' + cid + '/decisions', {'action': 'APPLY_DISPLAY',
              'expected_head_sha256': history['head_sha256'], 'reason': 'Apply only synthetic display revision'})
        before = client.get('/api/v1/change-controls/' + cid + '/bundle').json()
        assert before['snapshot']['events'] and before['snapshot']['status'] == 'DISPLAY_APPLIED'
        _post(client, '/runtime-controls/stop', {'reason': 'Preserve STOP through independent recovery'})
    # A planned cap, checked before copying; not a filesystem hard quota or measured maximum.
    assert _bytes(source, True) <= 64 * MIB
    backup = create_backup(source)
    backup_path = source / 'backups' / backup['id']
    assert backup_path.parent == recovery_path('source/backups')
    assert backup['credentials_included'] is False and backup['files']
    assert _bytes(backup_path) <= 64 * MIB
    manifest = restore_backup(backup_path, restored)
    assert manifest == backup
    for entry in manifest['files']:
        path = restored / entry['path']
        assert path.is_file() and digest(path.read_bytes()) == entry['sha256']
        assert path.stat().st_ino != (backup_path / entry['path']).stat().st_ino
    assert any((restored / entry['path']).stat().st_size for entry in manifest['files'])
    assert _bytes(restored) <= 64 * MIB
    recovered_app = create_app(restored)
    with TestClient(recovered_app) as client:
        client.headers['Authorization'] = 'Bearer ' + recovered_app.state.tokens['owner']
        controls = client.get('/api/v1/runtime-controls').json()
        assert controls['stopped'] is True
        actual = client.get('/api/v1/change-controls/' + cid + '/bundle')
        assert actual.status_code == 200, actual.text
        assert actual.json() == before
        verified = _post(client, '/change-controls/verify', before)
        assert verified['status'] == 'VERIFIED', verified
        assert verified['current_authority_restored'] is False
        numeric_actual = client.get('/api/v1/change-controls/' + numeric_change['id'] + '/bundle')
        assert numeric_actual.status_code == 200, numeric_actual.text
        assert numeric_actual.json() == numeric_before
        recomputed = _post(client, '/change-controls/verify', numeric_before)
        assert recomputed['status'] == 'VERIFIED', recomputed
        assert recomputed['current_authority_restored'] is False and recomputed['live_authorized'] is False
        denied = client.post('/api/v1/change-controls/' + cid + '/decisions',
            json={'action': 'SUSPEND', 'expected_head_sha256': before['snapshot']['head_sha256'], 'reason': 'STOP must deny new mutation'},
            headers={'Idempotency-Key': str(uuid.uuid4())})
        assert denied.status_code == 409 and 'RUNTIME_STOPPED' in denied.text
        recovered_version = governance.export_strategy_history(restored, version['id'])['snapshot']['version']
        # Catalog read adds a row timestamp; immutable version fields stay exact.
        assert {k: v for k, v in recovered_version.items() if k != 'created_at'} == {
            k: v for k, v in version.items() if k != 'created_at'}
    assert _bytes(source, True) <= 64 * MIB and _bytes(restored) <= 64 * MIB
    assert _bytes(recovery_path('.')) <= 256 * MIB
    recovery_path('drill-receipt.json').write_text(json.dumps({
        'status': 'PASS', 'source': str(source), 'backup': str(backup_path), 'restored': str(restored),
        'files': len(manifest['files']), 'change_id': cid, 'history_sha256': before['expected_sha256'],
        'stop_preserved': True, 'credentials_in_backup': False,
        'numeric_change_id': numeric_change['id'], 'numeric_history_sha256': numeric_before['expected_sha256'],
        'scope': 'NEW_SYNTHETIC_CHANGE_DISPLAY_AND_FAILED_SUCCESSFUL_NUMERICAL_HISTORY_APPLICATION_READBACK',
        'limitations': ['NO_OS_PROCESS_OR_SOCKET_RECOVERY', 'NO_REAL_DATA_OR_LIVE_AUTHORITY',
                        'CAPS_ARE_NOT_HARD_FILESYSTEM_QUOTAS']
    }, ensure_ascii=False, indent=2) + '\n')
