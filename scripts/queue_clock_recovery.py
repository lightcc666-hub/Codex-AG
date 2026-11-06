"""Offline, explicit queue-clock recovery. Never starts services or resumes work.

The local operator declaration is not external clock synchronization evidence.
Original heartbeat rows, lease proofs, attempts and unknown costs are retained.
"""
from __future__ import annotations

import argparse
import errno
from contextlib import contextmanager, ExitStack, closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import uuid

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import application_releases as releases
from apps.api import queue_clock
from apps.api.core import digest, now
from apps.api.release_runtime import _file_lock

CONFIRMATION = 'CLOCK_CHECKED_KEEP_STOP_BUDGET_AND_TASKS_STOPPED'


def _fail(code, message):
    raise releases.ReleaseError(code, message)


def _sample():
    # Use the same validation and thresholds as live queue admission.
    return queue_clock._validate_sample(queue_clock.sample())


def _progress(before, after):
    if (before['domain_sha256'] != after['domain_sha256'] or before['clock_kind'] != after['clock_kind']
            or after['mono_ns'] < before['mono_ns'] or after['wall_ns'] < before['wall_ns']
            or abs((after['wall_ns'] - before['wall_ns']) - (after['mono_ns'] - before['mono_ns'])) > queue_clock.TOLERANCE_NS):
        _fail('QUEUE_CLOCK_PREVIEW_STALE', 'Clock domain or clock progression changed; inspect and preview again')


def _context(runtime):
    runtime = releases._root(runtime)
    if not (runtime / 'business.sqlite').is_file():
        _fail('QUEUE_CLOCK_RUNTIME_MISSING', 'An existing runtime database is required')
    binding_path = runtime / '.application-binding.json'
    binding = releases._read(binding_path) if binding_path.exists() else None
    installation = releases._root(binding['installation_root']) if binding else None
    if installation:
        active = releases._active(installation)
        if releases._runtime(installation, active) != runtime or any(binding.get(k) != active.get(k) for k in
                ('installation_id', 'runtime_generation', 'release_id', 'manifest_sha256', 'fencing_epoch')):
            _fail('QUEUE_CLOCK_RUNTIME_BINDING', 'Runtime is not the bound active installation generation')
    else:
        active = None
    return runtime, installation, binding, active


@contextmanager
def _locked(runtime):
    runtime, installation, binding, active = _context(runtime)
    with ExitStack() as stack:
        if installation:
            stack.enter_context(releases._locks(installation))
        # Legacy start/stop also owns this kernel lock. Managed processes additionally
        # retain the installation writer lease, acquired above exclusively here.
        stack.enter_context(_file_lock(runtime / 'lifecycle.lock'))
        from apps.api.workbench_writer import RuntimeWriter
        marker = runtime / '.workbench-writer.lock'
        if marker.exists() or marker.is_symlink():
            stack.enter_context(RuntimeWriter(runtime))
        if _context(runtime)[1:] != (installation, binding, active):
            _fail('QUEUE_CLOCK_RUNTIME_BINDING', 'Installation changed while acquiring recovery exclusion')
        yield runtime, installation, binding, active


def _verify_process_paths(runtime):
    """Resolve legacy default/relative runtime paths using the real process cwd.

    The ordinary release offline gate stays unchanged. Recovery adds this stricter
    check because a direct worker can use ASHARE_VAR_DIR=relative or default var.
    """
    import psutil
    for process in psutil.process_iter(['pid', 'name', 'cmdline']):
        if process.pid == os.getpid():
            continue
        try:
            command = process.info.get('cmdline')
            if command is None and any(marker in (process.info.get('name') or '').lower() for marker in ('python', 'uvicorn', 'manage')):
                command = process.cmdline()  # AccessDenied must not hide a possible worker.
            if not any(marker in ' '.join(command or []) for marker in ('uvicorn', 'services.worker.main', 'scripts/manage.py')):
                continue
            environment = process.environ()
            configured = environment.get('ASHARE_VAR_DIR', 'var')
            if not isinstance(configured, str) or not configured or '\x00' in configured:
                _fail('PROCESS_OWNERSHIP_UNKNOWN', 'Cannot resolve application runtime ownership')
            path = Path(configured)
            if not path.is_absolute():
                directory = process.cwd()
                if not directory or not Path(directory).is_absolute():
                    _fail('PROCESS_OWNERSHIP_UNKNOWN', 'Cannot resolve application process working directory')
                path = Path(directory) / path
            if path.resolve() == runtime:
                _fail('RUNNING_WRITER', 'An application process still references this runtime')
        except psutil.NoSuchProcess:
            continue
        except (psutil.AccessDenied, OSError, ValueError) as exc:
            if isinstance(exc, releases.ReleaseError):
                raise
            _fail('PROCESS_OWNERSHIP_UNKNOWN', 'Cannot verify application process runtime ownership')


def _offline_evidence(runtime):
    sampled = _sample()
    heartbeat_override = False
    try:
        releases._offline(runtime)
    except releases.ReleaseError as exc:
        # _offline completes its conservative OS ownership scan BEFORE this one
        # wall-time-only check. Never catch RUNNING/UNKNOWN/process record errors.
        if exc.code != 'RECENT_WORKER':
            raise
        heartbeat_override = True
    _verify_process_paths(runtime)
    after = _sample()
    _progress(sampled, after)
    return {'proof': 'CURRENT_OS_SCAN_UNDER_LIFECYCLE_WRITER_EXCLUSION',
            'sample': after, 'historical_heartbeat_preserved': True,
            'wall_heartbeat_replaced_by_current_os_evidence': heartbeat_override,
            'ownership_resolution': 'ABSOLUTE_ENV_OR_PROCESS_CWD_WITH_RELATIVE_OR_DEFAULT_VAR',
            'scope': 'COOPERATIVE_LOCAL_PROCESSES_NOT_HOSTILE_OS_USER'}


@contextmanager
def _read_conn(runtime):
    conn = sqlite3.connect((runtime / 'business.sqlite').as_uri() + '?mode=ro', uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def _snapshot(runtime, installation, binding, active):
    from scripts.release_recovery_facts import facts, MAX_TABLE_ROWS
    all_facts = facts(runtime)
    with _read_conn(runtime) as conn:
        queue_clock.validate_schema(conn)
        state = queue_clock.read_state(conn)
        if state is None or state['status'] != 'RECOVERY_REQUIRED':
            _fail('QUEUE_CLOCK_NOT_BLOCKED', 'Queue clock does not require recovery')
        if conn.execute('SELECT COUNT(*) FROM worker_presence').fetchone()[0] > MAX_TABLE_ROWS:
            _fail('QUEUE_CLOCK_REVIEW_LIMIT', 'Worker evidence exceeds the bounded review capacity')
        jobs = [dict(r) for r in conn.execute('SELECT id,kind,status,attempt,fence,cancel_requested FROM jobs ORDER BY id')]
        heartbeats = [list(r) for r in conn.execute('SELECT id,last_seen FROM worker_presence ORDER BY id')]
        stop = dict(conn.execute('SELECT * FROM runtime_controls WHERE id=1').fetchone())
        budgets = [dict(r) for r in conn.execute('SELECT * FROM budgets ORDER BY category')]
    control_files = {}
    for path in (runtime / '.application-binding.json', runtime / 'auth_tokens.json', runtime / 'release-stop.json'):
        if path.exists():
            releases._root(path)
            control_files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    if installation:
        control_files['installation-auth'] = hashlib.sha256((installation/'controller/auth_tokens.json').read_bytes()).hexdigest()
    return {'format_version': 1, 'runtime': str(runtime), 'installation': str(installation) if installation else None,
            'binding_sha256': digest(binding), 'activation': active, 'clock': state,
            'business_and_assets_sha256': all_facts['digest'], 'worker_presence_sha256': digest(heartbeats),
            'worker_presence_count': len(heartbeats), 'jobs_sha256': digest(jobs),
            'affected_jobs': [r for r in jobs if r['status'] not in ('SUCCEEDED', 'FAILED', 'CANCELLED')],
            'stop_sha256': digest(stop), 'stopped': bool(stop['stopped']), 'budgets_sha256': digest(budgets),
            'control_files_sha256': control_files,
            'implementation_sha256': {name: hashlib.sha256(Path(path).read_bytes()).hexdigest() for name, path in
                [('recovery', __file__), ('clock', queue_clock.__file__)]}}


def _directory(runtime):
    # Existing excluded controller-log subtree: no new unrecognized runtime assets.
    return runtime / 'logs' / 'queue-clock-recovery'


def _public(plan):
    snapshot = plan['snapshot']
    return {'preview_id': plan['preview_id'], 'preview_sha256': plan['preview_sha256'],
            'status': 'READY_FOR_EXPLICIT_APPROVAL', 'clock_epoch': snapshot['clock']['epoch'],
            'clock_fault': snapshot['clock']['fault'], 'affected_jobs': snapshot['affected_jobs'],
            'stopped': snapshot['stopped'], 'worker_presence_count': snapshot['worker_presence_count'],
            'facts_sha256': snapshot['business_and_assets_sha256'], 'stop_evidence': plan['stop_evidence'],
            'planned_effects': {'automatic_start': False, 'automatic_resume': False, 'attempts_reset': False,
                               'budget_reset': False, 'stop_changed': False, 'live_enabled': False,
                               'old_lease_proofs_deleted': False, 'unknown_costs_settled': False},
            'identity_scope': 'LOCAL_OPERATOR_DECLARATION_NOT_EXTERNAL_TIME_VERIFICATION'}


def preview_recovery(runtime):
    with _locked(runtime) as (runtime, installation, binding, active):
        proof = _offline_evidence(runtime)
        snapshot = _snapshot(runtime, installation, binding, active)
        after = _sample()
        _progress(proof['sample'], after)
        plan = {'preview_id': 'clock_' + uuid.uuid4().hex, 'created_at': now(),
                'snapshot': snapshot, 'stop_evidence': proof, 'sample': after}
        plan['preview_sha256'] = digest({k: v for k, v in plan.items() if k != 'preview_sha256'})
        releases._immutable(_directory(runtime) / (plan['preview_id'] + '.json'), plan)
        return _public(plan)


def _read_preview(runtime, preview_id):
    plan = releases._read(_directory(runtime) / (releases._id(preview_id) + '.json'))
    if plan['preview_sha256'] != digest({k: v for k, v in plan.items() if k != 'preview_sha256'}):
        _fail('QUEUE_CLOCK_PREVIEW_INTEGRITY', 'Recovery preview integrity failed')
    return plan


def read_preview(runtime, *, preview_id):
    with _locked(runtime) as (runtime, *_):
        return _public(_read_preview(runtime, preview_id))


def _receipt(conn, operation_id, request_sha256):
    queue_clock.validate_schema(conn)
    row = conn.execute('SELECT * FROM queue_clock_recovery_receipts WHERE operation_id=?', (operation_id,)).fetchone()
    if row is None:
        return None
    value = json.loads(row['payload'])
    if (digest(value) != row['sha256'] or value.get('operation_id') != operation_id
            or value.get('request_sha256') != row['request_sha256']):
        _fail('QUEUE_CLOCK_RECEIPT_INTEGRITY', 'Recovery receipt integrity failed')
    if row['request_sha256'] != request_sha256:
        _fail('IDEMPOTENCY_CONFLICT', 'Operation ID already belongs to a different recovery request')
    return value


def approve_recovery(runtime, *, preview_id, preview_sha256, operation_id, actor, reason, confirmation):
    if confirmation != CONFIRMATION:
        _fail('QUEUE_CLOCK_CONFIRMATION_REQUIRED', 'Explicit clock verification and no automatic resume confirmation is required')
    if (not isinstance(actor, str) or not 1 <= len(actor.strip()) <= 120
            or not isinstance(reason, str) or not 3 <= len(reason.strip()) <= 500):
        _fail('QUEUE_CLOCK_APPROVAL_INVALID', 'Bounded local operator and reason are required')
    releases._id(operation_id)
    request = {'preview_id': preview_id, 'preview_sha256': preview_sha256, 'operation_id': operation_id,
               'actor': actor, 'reason': reason, 'confirmation': confirmation, 'local_uid': os.getuid()}
    with _locked(runtime) as (runtime, installation, binding, active):
        # Durable transaction receipt is authoritative after a lost response.
        with _read_conn(runtime) as reader:
            prior = _receipt(reader, operation_id, digest(request))
        if prior is not None:
            return prior
        proof = _offline_evidence(runtime)
        plan = _read_preview(runtime, preview_id)
        if plan['preview_sha256'] != preview_sha256:
            _fail('QUEUE_CLOCK_PREVIEW_STALE', 'Approval does not match the stored preview')
        _progress(plan['sample'], proof['sample'])
        from apps.api.workbench_writer import require_owner, owner_connection
        require_owner(runtime)
        with owner_connection(runtime / 'business.sqlite', timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('BEGIN IMMEDIATE')
            prior = _receipt(conn, operation_id, digest(request))
            if prior is not None:
                return prior
            snapshot = _snapshot(runtime, installation, binding, active)
            if snapshot != plan['snapshot']:
                _fail('QUEUE_CLOCK_PREVIEW_STALE', 'Clock, tasks, STOP, budgets, files or installation changed')
            sampled = _sample()
            _progress(plan['sample'], sampled)
            from apps.api.jobs import event
            affected = snapshot['affected_jobs']
            for job in affected:
                if job['kind'] == 'model_train' and job['status'] in ('RUNNING', 'CANCEL_REQUESTED'):
                    # Retain all concurrency and fee uncertainty, including legacy jobs.
                    conn.execute("UPDATE training_attempts SET status='OUTCOME_UNKNOWN' WHERE job_id=? AND status='RUNNING'", (job['id'],))
                    conn.execute("UPDATE training_reservations SET status='OUTCOME_UNKNOWN' WHERE job_id=? AND status IN ('RUNNING','RESERVED','RETRY_PENDING')", (job['id'],))
                conn.execute("UPDATE jobs SET status='FAILED',worker=NULL,lease_until=NULL,fence=fence+1,error=?,updated_at=? WHERE id=?",
                             ('队列时钟恢复使旧执行失效；保留检查点和未知费用，需单独核对后继续', now(), job['id']))
                event(conn, job['id'], 'QUEUE_CLOCK_RECOVERY_FENCED', {'operation_id': operation_id,
                    'old_status': job['status'], 'old_fence': job['fence'], 'new_fence': job['fence'] + 1,
                    'attempt': job['attempt'], 'automatic_resume': False})
            state = queue_clock.recover_epoch(conn, expected_epoch=snapshot['clock']['epoch'], actor=actor,
                reason=reason, evidence={'preview_sha256': preview_sha256, 'operation_id': operation_id,
                    'stop_proof': proof, 'previous_facts_sha256': snapshot['business_and_assets_sha256'],
                    'historical_worker_presence_sha256': snapshot['worker_presence_sha256']}, sampled=sampled)
            result = {'operation_id': operation_id, 'status': 'CLOCK_RECOVERED_TASKS_STOPPED',
                'previous_epoch': snapshot['clock']['epoch'], 'clock_epoch': state['epoch'],
                'affected_jobs_count': len(affected), 'automatic_start': False, 'automatic_resume': False,
                'attempts_reset': False, 'budget_reset': False, 'stop_changed': False, 'live_enabled': False,
                'unknown_costs_settled': False, 'preview_sha256': preview_sha256,
                'request_sha256': digest(request), 'actor': actor, 'reason': reason, 'local_uid': os.getuid(),
                'identity_scope': 'LOCAL_OPERATOR_DECLARATION_NOT_EXTERNAL_TIME_VERIFICATION'}
            conn.execute('INSERT INTO queue_clock_recovery_receipts(operation_id,request_sha256,payload,sha256) VALUES(?,?,?,?)',
                         (operation_id, digest(request), json.dumps(result, ensure_ascii=False, sort_keys=True), digest(result)))
        return result


def main():
    parser = argparse.ArgumentParser(description='本地停机后队列时钟核对恢复；不启动服务或继续任务')
    parser.add_argument('--runtime', required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('preview')
    show = commands.add_parser('show'); show.add_argument('--preview-id', required=True)
    approve = commands.add_parser('approve')
    for name in ('preview-id', 'preview-sha256', 'operation-id', 'actor', 'reason', 'confirmation'):
        approve.add_argument('--' + name, required=True)
    args = vars(parser.parse_args()); runtime = args.pop('runtime'); command = args.pop('command')
    try:
        result = preview_recovery(runtime) if command == 'preview' else read_preview(runtime, **args) if command == 'show' else approve_recovery(runtime, **args)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except Exception as exc:
        code = getattr(exc, 'code', None) or getattr(exc, 'reason', None)
        if code is None and isinstance(getattr(exc, 'detail', None), dict):
            code = exc.detail.get('code')
        if code is None and isinstance(exc, sqlite3.Error):
            code = 'QUEUE_CLOCK_STORAGE_FULL' if getattr(exc, 'sqlite_errorcode', None) == sqlite3.SQLITE_FULL else 'QUEUE_CLOCK_STORAGE_UNAVAILABLE'
        if code is None and isinstance(exc, OSError):
            code = 'QUEUE_CLOCK_STORAGE_FULL' if exc.errno == errno.ENOSPC else 'QUEUE_CLOCK_STORAGE_UNAVAILABLE'
        print(json.dumps({'error': {'code': code or 'QUEUE_CLOCK_RECOVERY_FAILED',
                         'message': '恢复未完成；保留事实，检查停止证据、时钟与预览后重试。'}}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
