"""Clock recovery transaction/CAS goldens; OS scan is stubbed in these unit tests.

Actual process ownership and CLI crash windows are verified separately by root.
No host-clock modification or external time service is used.
"""
from contextlib import closing
import json
import sqlite3

import pytest

from apps.api import queue_clock as clock
from apps.api.core import digest
from scripts import application_releases as releases
from scripts import queue_clock_recovery as recovery
from tests.test_cont30_facts import runtime

REAL_OFFLINE = releases._offline
REAL_PROCESS_PATHS = recovery._verify_process_paths


def sample(wall=1_000_000_000_000, mono=100_000_000_000, domain='a'*64):
    return {'domain_sha256': domain, 'clock_kind': 'CLOCK_BOOTTIME', 'wall_ns': wall,
            'mono_ns': mono, 'sampling_span_ns': 0}


@pytest.fixture
def blocked(tmp_path, monkeypatch):
    root = runtime(tmp_path)
    sampled = sample()
    monkeypatch.setattr(clock, 'sample', lambda: dict(sampled))
    def recent(path):
        raise releases.ReleaseError('RECENT_WORKER', 'synthetic future heartbeat; OS absence assumed for unit scope')
    monkeypatch.setattr(releases, '_offline', recent)
    monkeypatch.setattr(recovery, '_verify_process_paths', lambda runtime: None)
    with closing(sqlite3.connect(root/'business.sqlite')) as conn, conn:
        conn.row_factory = sqlite3.Row
        for identity, kind, status, attempt, fence in [('parse', 'document_parse', 'RUNNING', 2, 5),
                ('queued', 'document_parse', 'QUEUED', 0, 0), ('train', 'model_train', 'RUNNING', 1, 8),
                ('translate', 'document_translate', 'CANCEL_REQUESTED', 1, 3), ('done', 'backtest', 'SUCCEEDED', 1, 2)]:
            conn.execute('INSERT INTO jobs(id,kind,payload,status,attempt,fence,worker,lease_until,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                         (identity, kind, '{}', status, attempt, fence, 'old-worker', 99999999999., 'fixture', 'fixture'))
        conn.execute("INSERT INTO worker_presence VALUES('old-worker',99999999999)")
        conn.execute("UPDATE runtime_controls SET stopped=1,reason='pre-existing stop' WHERE id=1")
        conn.execute("INSERT INTO budgets(category,limit_cents,spent_cents,reserved_cents) VALUES('translation',100,11,20)")
        conn.execute("INSERT INTO training_attempts(job_id,attempt,status,started_at) VALUES('train',1,'RUNNING','fixture')")
        conn.execute("INSERT INTO training_reservations(job_id,snapshot,sha256,status) VALUES('train','{}',?,'RUNNING')", (digest({}),))
        clock.apply_schema(conn)
        clock.initialize_state(conn, sampled=sampled)
        state = clock.read_state(conn)
        if state['status'] != 'RECOVERY_REQUIRED':
            clock._persist_fault(conn, clock.ClockFault('QUEUE_CLOCK_WALL_JUMP', sampled))
    return root, sampled


def approval(preview, **updates):
    return {'preview_id': preview['preview_id'], 'preview_sha256': preview['preview_sha256'],
            'operation_id': 'clock-approve', 'actor': 'synthetic-owner',
            'reason': 'Synthetic local clock verified; retain all stopped work',
            'confirmation': recovery.CONFIRMATION, **updates}


def state(root):
    with closing(sqlite3.connect(root/'business.sqlite')) as conn:
        conn.row_factory = sqlite3.Row
        return clock.read_state(conn)


def test_atomic_epoch_fences_preserve_attempts_stop_budgets_heartbeat_and_unknown_training(blocked):
    root, _ = blocked
    preview = recovery.preview_recovery(root)
    assert preview['clock_epoch'] == 1 and preview['stopped'] is True
    assert preview['stop_evidence']['wall_heartbeat_replaced_by_current_os_evidence'] is True
    assert recovery.read_preview(root, preview_id=preview['preview_id']) == preview
    result = recovery.approve_recovery(root, **approval(preview))
    assert result['clock_epoch'] == 2 and result['affected_jobs_count'] == 4
    assert result['automatic_start'] is False and result['automatic_resume'] is False
    assert recovery.approve_recovery(root, **approval(preview)) == result
    with closing(sqlite3.connect(root/'business.sqlite')) as conn:
        rows = conn.execute('SELECT id,status,attempt,fence FROM jobs ORDER BY id').fetchall()
        assert rows == [('done', 'SUCCEEDED', 1, 2), ('parse', 'FAILED', 2, 6), ('queued', 'FAILED', 0, 1),
                        ('train', 'FAILED', 1, 9), ('translate', 'FAILED', 1, 4)]
        assert conn.execute('SELECT stopped,reason FROM runtime_controls').fetchone() == (1, 'pre-existing stop')
        assert conn.execute('SELECT limit_cents,spent_cents,reserved_cents FROM budgets').fetchone() == (100, 11, 20)
        assert conn.execute('SELECT last_seen FROM worker_presence').fetchone() == (99999999999.,)
        assert conn.execute('SELECT status FROM training_attempts').fetchone() == ('OUTCOME_UNKNOWN',)
        assert conn.execute('SELECT status,actual_wall_seconds FROM training_reservations').fetchone() == ('OUTCOME_UNKNOWN', None)
        assert conn.execute('SELECT COUNT(*) FROM queue_clock_recovery_receipts').fetchone() == (1,)
    assert state(root)['status'] == 'HEALTHY'


@pytest.mark.parametrize('change', ['job_fence', 'budget', 'stop', 'heartbeat', 'asset'])
def test_preview_cas_rejects_changed_facts_without_new_epoch(blocked, change):
    root, _ = blocked
    preview = recovery.preview_recovery(root)
    if change == 'asset':
        (root/'experiments').mkdir(exist_ok=True)
        (root/'experiments/unexpected.txt').write_text('preserve new evidence')
    else:
        with closing(sqlite3.connect(root/'business.sqlite')) as conn, conn:
            sql = {'job_fence': "UPDATE jobs SET fence=fence+1 WHERE id='parse'",
                   'budget': "UPDATE budgets SET reserved_cents=21", 'stop': "UPDATE runtime_controls SET reason='changed'",
                   'heartbeat': 'UPDATE worker_presence SET last_seen=last_seen+1'}[change]
            conn.execute(sql)
    with pytest.raises(releases.ReleaseError) as exc:
        recovery.approve_recovery(root, **approval(preview))
    assert exc.value.code == 'QUEUE_CLOCK_PREVIEW_STALE'
    assert state(root)['epoch'] == 1


@pytest.mark.parametrize('change', ['boot', 'forward', 'backward', 'monotonic_back'])
def test_preview_clock_progress_rejects_new_discontinuity(blocked, change):
    root, sampled = blocked
    preview = recovery.preview_recovery(root)
    if change == 'boot': sampled['domain_sha256'] = 'b'*64
    if change == 'forward': sampled['wall_ns'] += clock.TOLERANCE_NS + 1
    if change == 'backward': sampled['wall_ns'] -= 1
    if change == 'monotonic_back': sampled['mono_ns'] -= 1
    with pytest.raises(releases.ReleaseError) as exc:
        recovery.approve_recovery(root, **approval(preview))
    assert exc.value.code == 'QUEUE_CLOCK_PREVIEW_STALE'
    assert state(root)['epoch'] == 1


def test_normal_elapsed_time_is_allowed_and_same_operation_different_request_conflicts(blocked):
    root, sampled = blocked
    preview = recovery.preview_recovery(root)
    sampled['wall_ns'] += 10_000_000_000
    sampled['mono_ns'] += 10_000_000_000
    result = recovery.approve_recovery(root, **approval(preview))
    assert result['clock_epoch'] == 2
    with pytest.raises(releases.ReleaseError) as exc:
        recovery.approve_recovery(root, **approval(preview, reason='changed same operation request'))
    assert exc.value.code == 'IDEMPOTENCY_CONFLICT'


@pytest.mark.parametrize('code', ['RUNNING_WRITER', 'PROCESS_OWNERSHIP_UNKNOWN', 'RUNNING_OR_UNCERTAIN_PROCESS'])
def test_offline_proof_never_overrides_live_or_unknown_process_ownership(blocked, monkeypatch, code):
    root, _ = blocked
    monkeypatch.setattr(releases, '_offline', lambda runtime: (_ for _ in ()).throw(releases.ReleaseError(code, 'synthetic ownership failure')))
    with pytest.raises(releases.ReleaseError) as exc:
        recovery.preview_recovery(root)
    assert exc.value.code == code
    assert state(root)['epoch'] == 1


def test_epoch_failure_rolls_back_all_fences_and_receipt(blocked, monkeypatch):
    root, _ = blocked
    preview = recovery.preview_recovery(root)
    monkeypatch.setattr(clock, 'recover_epoch', lambda *a, **kw: (_ for _ in ()).throw(sqlite3.OperationalError('synthetic disk full')))
    with pytest.raises(sqlite3.OperationalError):
        recovery.approve_recovery(root, **approval(preview))
    assert state(root)['epoch'] == 1
    with closing(sqlite3.connect(root/'business.sqlite')) as conn:
        assert conn.execute("SELECT status,fence,attempt FROM jobs WHERE id='parse'").fetchone() == ('RUNNING', 5, 2)
        assert conn.execute('SELECT status FROM training_attempts').fetchone() == ('RUNNING',)
        assert conn.execute('SELECT COUNT(*) FROM queue_clock_recovery_receipts').fetchone() == (0,)


def test_missing_confirmation_never_changes_state(blocked):
    root, _ = blocked
    preview = recovery.preview_recovery(root)
    with pytest.raises(releases.ReleaseError) as exc:
        recovery.approve_recovery(root, **approval(preview, confirmation='YES'))
    assert exc.value.code == 'QUEUE_CLOCK_CONFIRMATION_REQUIRED'
    assert state(root)['epoch'] == 1


# Process tests below must run inside root's exclusive process-test window. Every
# child belongs to this pytest process and is reaped here; no manage.py processes.
def test_process_actual_worker_blocks_preview_then_future_heartbeat_is_preserved(blocked, monkeypatch):
    import os
    from pathlib import Path
    import subprocess
    import sys
    root, _ = blocked
    monkeypatch.setattr(releases, '_offline', REAL_OFFLINE)
    monkeypatch.setattr(recovery, '_verify_process_paths', REAL_PROCESS_PATHS)
    repository = Path(__file__).resolve().parents[1]
    env = {**os.environ, 'ASHARE_VAR_DIR': str(root), 'ASHARE_API_URL': 'http://127.0.0.1:9',
           'ASHARE_WORKER_TOKEN': 'SYNTHETIC_OFFLINE_TEST_TOKEN', 'ASHARE_WORKER_ID': 'clock-live-worker'}
    process = subprocess.Popen([sys.executable, '-m', 'services.worker.main'], cwd=repository,
                               env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert process.poll() is None
        with pytest.raises(releases.ReleaseError) as exc:
            recovery.preview_recovery(root)
        assert exc.value.code == 'RUNNING_WRITER'
        assert process.poll() is None
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)
    # The heartbeat remains far in the future; no quiet-period wait or deletion.
    preview = recovery.preview_recovery(root)
    assert preview['stop_evidence']['wall_heartbeat_replaced_by_current_os_evidence'] is True
    result = recovery.approve_recovery(root, **approval(preview))
    assert result['clock_epoch'] == 2
    with closing(sqlite3.connect(root/'business.sqlite')) as conn:
        assert conn.execute('SELECT last_seen FROM worker_presence').fetchone() == (99999999999.,)


@pytest.mark.parametrize('boundary', ['before_commit', 'after_commit'])
def test_process_real_cli_crash_receipt_and_epoch_remain_atomic(blocked, tmp_path, boundary):
    import os
    from pathlib import Path
    import subprocess
    import sys
    root, _ = blocked
    repository = Path(__file__).resolve().parents[1]
    request_path = tmp_path/'approval-request.json'
    script = '''import json,os,sys
from scripts import queue_clock_recovery as r
from apps.api import queue_clock as q
preview=r.preview_recovery(sys.argv[1])
request=dict(preview_id=preview['preview_id'],preview_sha256=preview['preview_sha256'],operation_id='crash-clock',actor='synthetic-local-owner',reason='Local clock checked; preserve stopped work and budget',confirmation=r.CONFIRMATION)
with open(sys.argv[2],'w') as f:
    json.dump(request,f);f.flush();os.fsync(f.fileno())
if sys.argv[3]=='before_commit':
    original=q.recover_epoch
    def crash(*a,**kw):
        original(*a,**kw)
        os._exit(83)
    q.recover_epoch=crash
r.approve_recovery(sys.argv[1],**request)
os._exit(84)
'''
    crashed = subprocess.run([sys.executable, '-c', script, str(root), str(request_path), boundary],
                             cwd=repository, capture_output=True, text=True, timeout=30)
    assert crashed.returncode == (83 if boundary == 'before_commit' else 84), crashed.stderr
    with closing(sqlite3.connect(root/'business.sqlite')) as conn:
        assert conn.execute("SELECT status,attempt,fence FROM jobs WHERE id='parse'").fetchone() == (
            ('RUNNING', 2, 5) if boundary == 'before_commit' else ('FAILED', 2, 6))
        assert conn.execute('SELECT COUNT(*) FROM queue_clock_recovery_receipts').fetchone() == (int(boundary == 'after_commit'),)
    assert state(root)['epoch'] == (1 if boundary == 'before_commit' else 2)
    request = json.loads(request_path.read_text())
    command = [sys.executable, str(repository/'scripts/queue_clock_recovery.py'), '--runtime', str(root), 'approve']
    for key, value in request.items():
        command.extend(['--' + key.replace('_', '-'), value])
    resumed = subprocess.run(command, cwd=repository, capture_output=True, text=True, timeout=30)
    assert resumed.returncode == 0, resumed.stdout + resumed.stderr
    result = json.loads(resumed.stdout)
    assert result['clock_epoch'] == 2 and result['automatic_start'] is False
    repeated = subprocess.run(command, cwd=repository, capture_output=True, text=True, timeout=30)
    assert repeated.returncode == 0 and json.loads(repeated.stdout) == result
    with closing(sqlite3.connect(root/'business.sqlite')) as conn:
        assert conn.execute("SELECT attempt,fence FROM jobs WHERE id='parse'").fetchone() == (2, 6)
        assert conn.execute('SELECT stopped,reason FROM runtime_controls').fetchone() == (1, 'pre-existing stop')
        assert conn.execute('SELECT spent_cents,reserved_cents FROM budgets').fetchone() == (11, 20)
        assert conn.execute('SELECT last_seen FROM worker_presence').fetchone() == (99999999999.,)
        assert conn.execute('SELECT COUNT(*) FROM queue_clock_recovery_receipts').fetchone() == (1,)


@pytest.mark.parametrize('configuration', ['default', 'relative'])
def test_process_real_worker_default_or_relative_runtime_must_block_recovery(blocked, monkeypatch, configuration):
    import os
    from pathlib import Path
    import subprocess
    import sys
    root, _ = blocked
    if configuration == 'default':
        destination = root.parent/'var'
        root.rename(destination)
        root = destination
    monkeypatch.setattr(releases, '_offline', REAL_OFFLINE)
    monkeypatch.setattr(recovery, '_verify_process_paths', REAL_PROCESS_PATHS)
    repository = Path(__file__).resolve().parents[1]
    env = {**os.environ, 'PYTHONPATH': str(repository), 'ASHARE_API_URL': 'http://127.0.0.1:9',
           'ASHARE_WORKER_TOKEN': 'SYNTHETIC_OFFLINE_TEST_TOKEN', 'ASHARE_WORKER_ID': 'clock-relative-worker'}
    if configuration == 'default':
        env.pop('ASHARE_VAR_DIR', None)
    else:
        env['ASHARE_VAR_DIR'] = './runtime'
    process = subprocess.Popen([sys.executable, '-m', 'services.worker.main'], cwd=root.parent,
                               env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert process.poll() is None
        with pytest.raises(releases.ReleaseError) as exc:
            recovery.preview_recovery(root)
        assert exc.value.code == 'RUNNING_WRITER'
        assert state(root)['epoch'] == 1
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)
    assert recovery.preview_recovery(root)['status'] == 'READY_FOR_EXPLICIT_APPROVAL'


@pytest.mark.parametrize('configured', [None, './runtime'])
def test_relative_runtime_ownership_cannot_be_assumed_when_cwd_is_unreadable(tmp_path, monkeypatch, configured):
    import psutil
    class Process:
        pid = 123456789
        info = {'cmdline': ['python', '-m', 'services.worker.main'], 'name': 'python'}
        def environ(self):
            return {} if configured is None else {'ASHARE_VAR_DIR': configured}
        def cwd(self):
            raise psutil.AccessDenied(self.pid)
    monkeypatch.setattr(psutil, 'process_iter', lambda attrs: [Process()])
    with pytest.raises(releases.ReleaseError) as exc:
        recovery._verify_process_paths(tmp_path/'runtime')
    assert exc.value.code == 'PROCESS_OWNERSHIP_UNKNOWN'
