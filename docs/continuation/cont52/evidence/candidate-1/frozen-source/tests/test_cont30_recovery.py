"""Author integration: actual isolated recovery and durable failure boundaries."""
import json
import sqlite3
from pathlib import Path
import pytest
from scripts import application_releases as c, release_recovery as recovery


def rolled_install(tmp_path, change=None):
    from tests.test_cont28_runtime import make_install
    install, _, _ = make_install(tmp_path)
    check = c.precheck(install, release_id='fixture-b')
    upgraded = c.activate(install, release_id='fixture-b', precheck_id=check['precheck_id'], operation_id='upgrade', idempotency_key='upgrade', expected_generation=1)
    later = c._runtime(install, upgraded['activation'])
    if change:
        change(later)
    plan = c.plan_rollback(install, target_activation_id='upgrade')
    rolled = c.rollback(install, plan_id=plan['plan_id'], plan_sha256=plan['plan_sha256'], operation_id='rollback', idempotency_key='rollback', expected_generation=2)
    return install, rolled, later


def args(preview):
    return dict(preview_id=preview['preview_id'], preview_sha256=preview['preview_sha256'], expected_generation=preview['expected_generation'],
                operation_id='approve-recovery', idempotency_key='approve-recovery', actor='isolated-owner',
                reason='Reviewed complete retained branch; research remains stopped', confirmation=recovery.CONFIRMATION)


def test_actual_recovery_restores_report_and_serves_readable_api_with_stop(tmp_path):
    import httpx
    from scripts.release_processes import start_active, stop_active
    def report(var):
        (var/'experiments').mkdir(exist_ok=True)
        (var/'experiments/retained-report.json').write_text('{"scope":"SYNTHETIC","result":"INCONCLUSIVE"}')
    install, rolled, later = rolled_install(tmp_path, report)
    preview = recovery.preview_recovery(install, release_id='fixture-b')
    assert preview['status'] == 'READY_FOR_EXPLICIT_APPROVAL', preview
    assert preview['planned_effects']['business_stopped'] is True
    result = recovery.approve_recovery(install, **args(preview))
    var = c._runtime(install, result['activation'])
    assert (var/'experiments/retained-report.json').read_bytes() == (later/'experiments/retained-report.json').read_bytes()
    assert result['activation']['fencing_epoch'] == rolled['activation']['fencing_epoch'] + 1
    assert not (var/'processes.json').exists()
    tokens = json.loads((install/'controller/auth_tokens.json').read_text())
    running = start_active(install)
    try:
        assert 'worker' in running['health']
        with httpx.Client(base_url=f"http://127.0.0.1:{running['port']}", headers={'Authorization':'Bearer '+tokens['owner']}, trust_env=False) as client:
            assert client.get('/api/v1/jobs').status_code == 200
            controls = client.get('/api/v1/runtime-controls').json()
            assert controls['stopped'] is True and controls['live_enabled'] is False
            assert client.get('/api/v1/settings').status_code == 200
        with sqlite3.connect(var/'business.sqlite') as db:
            assert db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('QUEUED','RUNNING')").fetchone() == (0,)
    finally:
        stop_active(install)
    assert c.status(install)['activation']['mode'] == 'ACTIVE_RESEARCH'


@pytest.mark.parametrize('point', ['copy', 'candidate', 'after_pointer'])
def test_failed_recovery_retains_restricted_state_and_no_success(tmp_path, monkeypatch, point):
    install, rolled, later = rolled_install(tmp_path)
    preview = recovery.preview_recovery(install, release_id='fixture-b')
    old = c.status(install)['activation']
    if point == 'copy':
        monkeypatch.setattr(c, '_restore', lambda *a, **kw: (_ for _ in ()).throw(OSError('injected copy failure')))
    elif point == 'candidate':
        monkeypatch.setattr(c, '_candidate', lambda *a, **kw: (_ for _ in ()).throw(OSError('injected candidate failure')))
    else:
        event = c._event
        def fail(root, operation_id, state, **details):
            if operation_id == 'approve-recovery' and state == 'POINTER_COMMITTED':
                raise OSError('injected after pointer')
            return event(root, operation_id, state, **details)
        monkeypatch.setattr(c, '_event', fail)
    with pytest.raises(OSError):
        recovery.approve_recovery(install, **args(preview))
    active = c.status(install)['activation']
    assert active['mode'] == 'RECOVERY_REQUIRED'
    if point != 'after_pointer':
        assert active == old
    result = json.loads((install/'operations/approve-recovery/result.json').read_text())
    assert result['state'] in ('FAILED_OLD_INTACT', 'RECOVERY_REQUIRED')
    assert later.is_dir() and Path(rolled['retained_branch']['restored_copy']).is_dir()


def test_recovery_requires_specific_rollback_and_explicit_confirmation(tmp_path):
    from tests.test_cont28_runtime import make_install
    install, _, _ = make_install(tmp_path)
    with pytest.raises(c.ReleaseError, match='restricted completed rollback'):
        recovery.preview_recovery(install, release_id='fixture-a')
    with pytest.raises(c.ReleaseError) as error:
        recovery.approve_recovery(install, preview_id='missing', preview_sha256='wrong', expected_generation=1,
                                 operation_id='unauthorized', idempotency_key='unauthorized', actor='x', reason='No approval', confirmation='YES')
    assert error.value.code == 'RECOVERY_CONFIRMATION_REQUIRED'
    assert not (install/'operations/unauthorized').exists()


def test_complete_nonterminal_job_cannot_be_discarded_to_resume(tmp_path):
    def queued(var):
        with sqlite3.connect(var/'business.sqlite') as db:
            db.execute("INSERT INTO jobs(id,kind,payload,status,created_at,updated_at) VALUES('pending-research','backtest','{}','QUEUED','2026-10-01','2026-10-01')")
        db.close()  # A context manager commits but does not close SQLite.
    install, _, later = rolled_install(tmp_path, queued)
    preview = recovery.preview_recovery(install, release_id='fixture-b')
    assert preview['status'] == 'BLOCKED'
    assert any(x['code'] == 'RECOVERY_JOBS_NONTERMINAL' for x in preview['blockers'])
    with pytest.raises(c.ReleaseError) as error:
        recovery.approve_recovery(install, **args(preview))
    assert error.value.code == 'RECOVERY_BLOCKED'
    with sqlite3.connect(later/'business.sqlite') as db:
        assert db.execute("SELECT status FROM jobs WHERE id='pending-research'").fetchone() == ('QUEUED',)
