"""Real CLI and abrupt-process boundaries; isolated synthetic installations only."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from scripts import application_releases as c
from scripts import release_recovery as recovery
from scripts.release_recovery_facts import facts
from tests.test_cont30_recovery import rolled_install, args

ROOT = Path(__file__).resolve().parents[1]


def cli(install, *arguments):
    result = subprocess.run([sys.executable, str(ROOT/'scripts/release-manager.py'),
                             '--installation', str(install), *arguments],
                            cwd=ROOT, text=True, capture_output=True, timeout=90)
    assert result.returncode == 0, result.stdout
    return json.loads(result.stdout)


def test_actual_cli_preview_read_approve_idempotent_no_automatic_start(tmp_path):
    install, _, _ = rolled_install(tmp_path)
    preview = cli(install, 'recovery-preview', '--release-id', 'fixture-b')
    assert preview['status'] == 'READY_FOR_EXPLICIT_APPROVAL'
    assert cli(install, 'show-recovery', '--preview-id', preview['preview_id']) == preview
    arguments = ['approve-recovery', '--preview-id', preview['preview_id'],
                 '--preview-sha256', preview['preview_sha256'], '--expected-generation',
                 str(preview['expected_generation']), '--operation-id', 'cli-approved',
                 '--idempotency-key', 'cli-approved', '--actor', 'isolated-cli-owner',
                 '--reason', '审查隔离合成夹具，保留停止状态', '--confirmation', recovery.CONFIRMATION]
    approved = cli(install, *arguments)
    assert approved['state'] == 'ACTIVE_RESEARCH'
    assert approved['recovery']['stop_audit']['after_stopped'] is True
    assert approved['recovery']['automatic_start'] is False
    assert cli(install, *arguments) == approved
    active = c.status(install)['activation']
    assert not (c._runtime(install, active)/'processes.json').exists()
    output = json.dumps([preview, approved])
    assert 'credential_binding' not in output and 'build_approval_binding' not in output


@pytest.mark.parametrize('event', ['POINTER_PREPARED', 'POINTER_COMMITTED'])
def test_abrupt_process_exit_preserves_facts_and_requires_explicit_journal_recovery(tmp_path, event):
    install, rolled, original = rolled_install(tmp_path)
    retained = Path(rolled['retained_branch']['restored_copy'])
    before = {str(p): facts(p)['digest'] for p in (original, retained)}
    preview = recovery.preview_recovery(install, release_id='fixture-b')
    payload = tmp_path/'approval.json'
    payload.write_text(json.dumps(args(preview)))
    script = '''import json,os,sys
from scripts import application_releases as c, release_recovery as r
original=c._event
def event(root,operation_id,state,**details):
    result=original(root,operation_id,state,**details)
    if operation_id=='approve-recovery' and state==sys.argv[3]: os._exit(73)
    return result
c._event=event
r.approve_recovery(sys.argv[1],**json.load(open(sys.argv[2])))
'''
    child = subprocess.run([sys.executable, '-c', script, str(install), str(payload), event],
                           cwd=ROOT, env={**os.environ, 'PYTHONPATH': str(ROOT)},
                           capture_output=True, timeout=90)
    assert child.returncode == 73, child.stderr.decode()
    assert not (install/'operations/approve-recovery/result.json').exists()
    with pytest.raises(c.ReleaseError) as error:
        recovery.preview_recovery(install, release_id='fixture-b')
    assert error.value.code == 'RECOVERY_REQUIRED'
    closed = c.recover(install)
    assert closed['state'] == 'RECOVERY_REQUIRED'
    assert closed['automatic_resume'] is False
    assert closed['incomplete_operations'] == ['approve-recovery']
    active = c.status(install)['activation']
    assert active['mode'] == 'RECOVERY_REQUIRED'
    assert not (c._runtime(install, active)/'processes.json').exists()
    assert all(facts(Path(path))['digest'] == digest for path, digest in before.items())
    if event == 'POINTER_PREPARED':
        assert active == rolled['activation']
        assert recovery.preview_recovery(install, release_id='fixture-b')['status'] == 'READY_FOR_EXPLICIT_APPROVAL'
    else:
        # This bounded workflow cannot silently undo an uncertain committed recovery.
        with pytest.raises(c.ReleaseError) as error:
            recovery.preview_recovery(install, release_id='fixture-b')
        assert error.value.code == 'RECOVERY_NOT_ROLLBACK'
