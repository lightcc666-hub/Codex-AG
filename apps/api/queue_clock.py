"""Linux queue time domains and durable fail-closed clock recovery.

Wall time is audit metadata; BOOTTIME deadlines decide lease expiry. Public
callers cannot supply clock samples. Injectable samples below are trusted Python
integration/test seams, never an API request schema.
"""
from __future__ import annotations
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time
import uuid
import contextvars
from contextlib import contextmanager, ExitStack
import threading

_candidate = contextvars.ContextVar("queue_candidate_session", default=None)
from fastapi import HTTPException
from . import core

TOLERANCE_NS = 5_000_000_000
MAX_SAMPLE_SPAN_NS = 1_000_000_000
ACTIVE = ('RUNNING', 'CANCEL_REQUESTED')


class ClockFault(Exception):
    def __init__(self, reason, observed=None):
        self.reason = reason
        self.observed = _safe(observed)
        super().__init__(reason)


def _safe(value):
    if value is None or type(value) in (bool, int, str): return value
    if isinstance(value, dict): return {str(k): _safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)): return [_safe(v) for v in value]
    return repr(value)[:200]


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _sha(value):
    return hashlib.sha256(_dump(value).encode()).hexdigest()


SCHEMA_STATEMENTS = {
    'queue_clock_state': 'CREATE TABLE IF NOT EXISTS queue_clock_state(id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT NOT NULL,sha256 TEXT NOT NULL)',
    'queue_clock_events': 'CREATE TABLE IF NOT EXISTS queue_clock_events(id TEXT PRIMARY KEY,payload TEXT NOT NULL,sha256 TEXT NOT NULL)',
    'queue_lease_proofs': 'CREATE TABLE IF NOT EXISTS queue_lease_proofs(job_id TEXT NOT NULL,fence INTEGER NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL,PRIMARY KEY(job_id,fence))',
    'queue_clock_recovery_receipts': 'CREATE TABLE IF NOT EXISTS queue_clock_recovery_receipts(operation_id TEXT PRIMARY KEY,request_sha256 TEXT NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL)',
}
for _table in ('queue_clock_events', 'queue_clock_recovery_receipts'):
    for _verb in ('UPDATE', 'DELETE'):
        _name = f'{_table}_no_{_verb.lower()}'
        SCHEMA_STATEMENTS[_name] = f"CREATE TRIGGER IF NOT EXISTS {_name} BEFORE {_verb} ON {_table} BEGIN SELECT RAISE(ABORT,'immutable queue clock evidence'); END"


def validate_schema(conn):
    def norm(sql): return re.sub(r'\s+', '', sql.lower().replace('if not exists ', '')).rstrip(';')
    for name, sql in SCHEMA_STATEMENTS.items():
        row = conn.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()
        if row is None:
            raise ClockFault('QUEUE_CLOCK_SCHEMA_MISSING')
        if not row[0] or norm(row[0]) != norm(sql):
            raise ClockFault('QUEUE_CLOCK_SCHEMA_INVALID')
    return {'schema': 'linux-queue-clock-v1', 'validated': True}


def apply_schema(conn):
    """Caller controls transaction and schema version; no executescript commits."""
    existing = {row[0] for row in conn.execute('SELECT name FROM sqlite_master')}
    if existing.intersection(SCHEMA_STATEMENTS):
        # Existing evidence must be validated, never silently repaired on restart
        # or a nominal migration. Missing triggers are an integrity incident.
        return validate_schema(conn)
    for sql in SCHEMA_STATEMENTS.values(): conn.execute(sql)
    return validate_schema(conn)


def _time_domain_identity():
    """No permission-error fallback. Some Linux/proc sandboxes lack timens files.

    In that explicitly absent case, use a narrower process namespace domain;
    restart/PID-namespace changes still require recovery. This does not claim
    that the kernel globally disables time namespaces.
    """
    try:
        identity = os.readlink('/proc/self/ns/time')
        if not re.fullmatch(r'time:\[[0-9]+\]', identity):
            raise ValueError('invalid time namespace identity')
        return {'scope': 'TIME_NAMESPACE', 'identity': identity}
    except OSError as exc:
        if exc.errno != errno.ENOENT: raise
    # All three independent proc surfaces must be positively absent.
    for path, reader in (('/proc/self/ns/time_for_children', os.readlink),
                         ('/proc/self/timens_offsets', lambda p: Path(p).read_text())):
        try:
            reader(path)
        except OSError as exc:
            if exc.errno == errno.ENOENT: continue
            raise
        raise ValueError('inconsistent time namespace exposure')
    if not stat.S_ISDIR(os.stat('/proc/self/ns').st_mode):
        raise ValueError('proc namespace directory unavailable')
    identity = os.readlink('/proc/self/ns/pid')
    if not re.fullmatch(r'pid:\[[0-9]+\]', identity):
        raise ValueError('invalid PID namespace identity')
    return {'scope': 'NO_TIMENS_SURFACES_PID_DOMAIN', 'identity': identity}


@contextmanager
def candidate_session(services):
    """Closed engineering seam; never an environment/API or Windows admission.

    Both roles have completed the synthetic handshake. The API-side owner lock
    must independently be held for the data directory; no owner is acquired here.
    """
    from .workbench_writer import owner_session
    if _candidate.get() is not None or len(services)!=2 or {s.role for s in services}!={'api','worker'}:
        raise ClockFault('QUEUE_SESSION_BINDING_INVALID')
    if any(s.pid!=os.getpid() or s.supervisor.pid!=os.getpid() for s in services):
        raise ClockFault('QUEUE_SESSION_PROCESS_CHANGED')
    # Scope one synthetic API operation; close/cancel cannot race its transaction.
    with ExitStack() as locks:
        for service in sorted(services,key=lambda s:s.role):locks.enter_context(service.lock)
        first=services[0];owner=owner_session(first.runtime)
        if not owner:raise ClockFault('QUEUE_SESSION_OWNER_REQUIRED')
        binding={'services':tuple(services),'runtime':first.runtime,'owner':owner,
                 'pid':os.getpid(),'thread':threading.get_ident(),'active':True}
        token=_candidate.set(binding)
        try:
            _session_sample()
            yield
        finally:
            binding['active']=False
            _candidate.reset(token)


def _session_sample():
    from .workbench_writer import owner_session
    binding=_candidate.get()
    if binding is None:raise ClockFault('QUEUE_SESSION_BINDING_REQUIRED')
    try:
        services=binding['services'];first=services[0]
        if not binding['active'] or binding['pid']!=os.getpid() or binding['thread']!=threading.get_ident() or owner_session(binding['runtime'])!=binding['owner']:
            raise ValueError()
        for service in services:
            if (service.pid!=os.getpid() or service.failed or not service.ready
                    or service.supervisor.state!='RUNNING'
                    or service.supervisor.api.backend_kind!='TEST_DOUBLE'
                    or service.control!=first.control or service.runtime!=binding['runtime']
                    or service.owner!=first.owner):raise ValueError()
            service._check()
        domain=_sha({'owner':binding['owner'],'control':first.owner,
                     'sessions':sorted(s.supervisor.session for s in services),
                     'runtime':str(binding['runtime'])})
        return {'domain_sha256':domain,'clock_kind':'SESSION_HELD',
                'wall_ns':time.time_ns(),'mono_ns':time.monotonic_ns(),'sampling_span_ns':0}
    except Exception as exc:
        raise ClockFault('QUEUE_SESSION_OWNERSHIP_UNVERIFIED') from exc


def sample():
    if _candidate.get() is not None:return _session_sample()
    if sys.platform != 'linux' or not hasattr(time, 'CLOCK_BOOTTIME'):
        raise ClockFault('QUEUE_CLOCK_UNSUPPORTED_PLATFORM')
    try:
        identity = [Path('/etc/machine-id').read_text().strip(),
                    Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                    _time_domain_identity()]
        if not all(identity): raise ValueError('empty boot identity')
        before = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
        wall = time.time_ns()
        after = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
        value = {'domain_sha256': _sha(identity), 'clock_kind': 'CLOCK_BOOTTIME',
                 'wall_ns': wall, 'mono_ns': (before + after) // 2,
                 'sampling_span_ns': after - before}
        return _validate_sample(value)
    except (OSError, ValueError):
        raise ClockFault('QUEUE_CLOCK_DOMAIN_UNAVAILABLE') from None


def _validate_sample(value):
    if (not isinstance(value, dict) or set(value) != {'domain_sha256', 'clock_kind', 'wall_ns', 'mono_ns', 'sampling_span_ns'}
            or not isinstance(value.get('domain_sha256'), str) or not re.fullmatch(r'[a-f0-9]{64}', value['domain_sha256'])
            or value.get('clock_kind') not in ('CLOCK_BOOTTIME','SESSION_HELD')
            or any(type(value.get(k)) is not int or value[k] < 0 for k in ('wall_ns', 'mono_ns', 'sampling_span_ns'))):
        raise ClockFault('QUEUE_CLOCK_SAMPLE_INVALID', value)
    if value['sampling_span_ns'] > MAX_SAMPLE_SPAN_NS:
        raise ClockFault('QUEUE_CLOCK_SAMPLE_UNCERTAIN', value)
    return value


def _sample(value):
    if _candidate.get() is not None:
        _session_sample()
        if value is not None and (not isinstance(value,dict) or value.get('clock_kind')!='SESSION_HELD'):
            raise ClockFault('QUEUE_SESSION_SAMPLE_MODE_INVALID')
    if isinstance(value,dict) and value.get('clock_kind')=='SESSION_HELD':
        current=_session_sample()
        if value!=current:
            # Internal call chains may pass a prior observation, never a new authority.
            if value.get('domain_sha256')!=current['domain_sha256'] or value.get('mono_ns',-1)>current['mono_ns']:
                raise ClockFault('QUEUE_SESSION_BINDING_INVALID')
    return _validate_sample(sample() if value is None else value)


def _decode(row, reason):
    try:
        value = json.loads(row[0])
        if _sha(value) != row[1]: raise ValueError('digest')
        return value
    except (ValueError, TypeError, KeyError):
        raise ClockFault(reason) from None


def read_state(conn):
    validate_schema(conn)
    row = conn.execute('SELECT payload,sha256 FROM queue_clock_state WHERE id=1').fetchone()
    if row is None: return None
    value = _decode(row, 'QUEUE_CLOCK_STATE_INTEGRITY')
    if (not isinstance(value, dict) or value.get('format_version') != 1
            or type(value.get('epoch')) is not int or value['epoch'] < 1
            or value.get('status') not in ('HEALTHY', 'RECOVERY_REQUIRED')
            or (value['status'] == 'RECOVERY_REQUIRED' and not isinstance(value.get('fault'), dict))):
        raise ClockFault('QUEUE_CLOCK_STATE_INTEGRITY')
    if value['status'] == 'HEALTHY':
        try:
            _validate_sample(value['anchor']); _validate_sample(value['last'])
        except (ClockFault, KeyError):
            raise ClockFault('QUEUE_CLOCK_STATE_INTEGRITY') from None
    return value


def _save(conn, state):
    conn.execute('INSERT INTO queue_clock_state VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,sha256=excluded.sha256', (_dump(state), _sha(state)))


def _event(conn, action, detail):
    payload = {'action': action, **detail}
    conn.execute('INSERT INTO queue_clock_events VALUES(?,?,?)', ('clock_' + uuid.uuid4().hex, _dump(payload), _sha(payload)))


def initialize_state(conn, *, sampled=None):
    """Explicit schema initialization/migration only; legacy executions lock it."""
    if _candidate.get() is not None:_session_storage(conn)
    old = read_state(conn)
    if old is not None: return old
    if any(conn.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone() for table in
           ('queue_clock_events', 'queue_lease_proofs', 'queue_clock_recovery_receipts')):
        raise ClockFault('QUEUE_CLOCK_STATE_MISSING_WITH_HISTORY')
    try:
        observed = _sample(sampled)
        fault = None
    except ClockFault as exc:
        observed = None; fault = exc
    if observed and observed['clock_kind']=='SESSION_HELD' and conn.execute('SELECT 1 FROM jobs LIMIT 1').fetchone():
        fault=ClockFault('QUEUE_SESSION_FRESH_QUEUE_REQUIRED',observed)
    if fault is None and conn.execute("SELECT 1 FROM jobs WHERE status IN ('RUNNING','CANCEL_REQUESTED') LIMIT 1").fetchone():
        fault = ClockFault('QUEUE_CLOCK_LEGACY_ACTIVE_LEASE', observed)
    state = {'format_version': 1, 'epoch': 1, 'status': 'RECOVERY_REQUIRED' if fault else 'HEALTHY',
             'anchor': observed, 'last': observed,
             'fault': {'reason': fault.reason, 'observed': fault.observed, 'last_trusted': None} if fault else None}
    _save(conn, state)
    _event(conn, 'CLOCK_INITIALIZED', {'state_sha256': _sha(state), 'epoch': 1, 'status': state['status']})
    return state


def init_db(var_dir):
    if _candidate.get() is not None:
        _session_sample()
        if Path(var_dir).resolve()!=_candidate.get()['runtime'].resolve():
            raise ClockFault('QUEUE_SESSION_STORAGE_MISMATCH')
    with core.database(var_dir) as conn:
        apply_schema(conn); initialize_state(conn)


def compare(state, observed):
    """Fixed initial anchor AND latest sample prevent gradual drift bypass."""
    observed = _validate_sample(observed)
    if state['status'] != 'HEALTHY': raise ClockFault('QUEUE_CLOCK_RECOVERY_REQUIRED', observed)
    session_mode=observed['clock_kind']=='SESSION_HELD'
    for reference in (state['anchor'], state['last']):
        if reference['domain_sha256'] != observed['domain_sha256'] or reference['clock_kind'] != observed['clock_kind']:
            raise ClockFault('QUEUE_CLOCK_DOMAIN_CHANGED', observed)
        wall_delta = observed['wall_ns'] - reference['wall_ns']
        mono_delta = observed['mono_ns'] - reference['mono_ns']
        if mono_delta < 0: raise ClockFault('QUEUE_CLOCK_MONOTONIC_REGRESSION', observed)
        # Small negative wall increments within sampling uncertainty are covered
        # by the same fixed drift tolerance; lease deadlines remain monotonic.
        if not session_mode and abs(wall_delta - mono_delta) > TOLERANCE_NS:
            raise ClockFault('QUEUE_CLOCK_WALL_DRIFT', observed)
    return observed


def check(conn, sampled=None):
    """Inside a caller transaction: no fault writes; outer caller records fault."""
    state = read_state(conn)
    if state is None: raise ClockFault('QUEUE_CLOCK_UNINITIALIZED')
    observed = compare(state, _sample(sampled))
    if observed['clock_kind']=='SESSION_HELD':_session_storage(conn)
    return {'state': state, 'sample': observed}


def _session_storage(conn):
    _session_sample()
    rows=conn.execute('PRAGMA database_list').fetchall()
    main=next((r[2] for r in rows if r[1]=='main'),None)
    if not main or Path(main).resolve().parent!=_candidate.get()['runtime'].resolve():
        raise ClockFault('QUEUE_SESSION_STORAGE_MISMATCH')


def _writer_session(conn):
    from .workbench_writer import owner_session, WriterUnavailable
    rows=conn.execute('PRAGMA database_list').fetchall()
    main=next((row[2] for row in rows if row[1]=='main'),None)
    if not main:return None  # In-memory engineering fixtures are unmanaged.
    try:return owner_session(Path(main).parent)
    except WriterUnavailable:raise ClockFault('QUEUE_WRITER_OWNER_UNAVAILABLE') from None


def _proof(conn, job, state, observed):
    row = conn.execute('SELECT payload,sha256 FROM queue_lease_proofs WHERE job_id=? AND fence=?', (job['id'], job['fence'])).fetchone()
    if row is None: raise ClockFault('QUEUE_CLOCK_LEASE_PROOF_MISSING', observed)
    p = _decode(row, 'QUEUE_CLOCK_LEASE_PROOF_INTEGRITY')
    session=_writer_session(conn)
    if not isinstance(p,dict) or p.get('writer_session')!=session:
        raise ClockFault('QUEUE_WRITER_SESSION_CHANGED',observed)
    if (not isinstance(p, dict) or p.get('job_id') != job['id'] or p.get('worker_id') != job['worker']
            or p.get('attempt') != job['attempt'] or p.get('fence') != job['fence']
            or p.get('epoch') != state['epoch'] or p.get('domain_sha256') != observed['domain_sha256']
            or p.get('clock_kind') != observed['clock_kind']
            or any(type(p.get(k)) is not int or p[k] < 0 for k in ('issued_ns', 'renewed_ns', 'deadline_ns'))
            or not p['issued_ns'] <= p['renewed_ns'] < p['deadline_ns']
            or observed['mono_ns'] < p['renewed_ns']):
        raise ClockFault('QUEUE_CLOCK_LEASE_PROOF_INTEGRITY', observed)
    return p


def _active_proofs(conn, state, observed):
    rows = conn.execute("SELECT * FROM jobs WHERE status IN ('RUNNING','CANCEL_REQUESTED') ORDER BY id").fetchall()
    return [(job, _proof(conn, job, state, observed)) for job in rows]


def _persist_fault(conn, fault):
    state = read_state(conn)
    if state is None: raise ClockFault('QUEUE_CLOCK_UNINITIALIZED')
    if state['status'] == 'RECOVERY_REQUIRED': return state
    state = {**state, 'status': 'RECOVERY_REQUIRED',
             'fault': {'reason': fault.reason, 'observed': fault.observed, 'last_trusted': state['last']}}
    _save(conn, state)
    _event(conn, 'CLOCK_BLOCKED', {'epoch': state['epoch'], 'fault': state['fault'], 'state_sha256': _sha(state)})
    return state


def _outside_transaction(var_dir):
    key = str((Path(var_dir) / 'business.sqlite').resolve())
    if key in getattr(core._local, 'connections', {}):
        raise RuntimeError('Queue clock durable guard must run outside the business transaction')


def _http_fault(reason):
    status = 503 if any(x in reason for x in ('SCHEMA', 'INTEGRITY', 'UNSUPPORTED', 'UNAVAILABLE', 'UNINITIALIZED')) else 409
    return HTTPException(status, {'code': reason, 'message': '队列时钟或租约证据异常；保持受限，先诊断并按显式时钟恢复流程处理。'})


def record_fault(var_dir, fault):
    """Call after the transaction that raised ClockFault has rolled back."""
    _outside_transaction(var_dir)
    try:
        with core.database(var_dir) as conn: state = _persist_fault(conn, fault)
    except ClockFault as exc: raise _http_fault(exc.reason) from None
    except (sqlite3.Error, OSError): raise _http_fault('QUEUE_CLOCK_STORAGE_UNAVAILABLE') from None
    return state


def require_healthy(var_dir):
    """Commit a detected fault first, THEN reject the business request."""
    _outside_transaction(var_dir)
    fault = None
    try:
        with core.database(var_dir) as conn:
            try:
                checked = check(conn)
                _active_proofs(conn, checked['state'], checked['sample'])
                state = {**checked['state'], 'last': checked['sample']}
                _save(conn, state)
            except ClockFault as exc:
                fault = exc
                state = _persist_fault(conn, exc)
    except ClockFault as exc: raise _http_fault(exc.reason) from None
    except (sqlite3.Error, OSError): raise _http_fault('QUEUE_CLOCK_STORAGE_UNAVAILABLE') from None
    if fault: raise _http_fault(fault.reason)
    return state


def startup_check(var_dir):
    """No implicit schema/init; caller can keep a diagnostics-only API alive."""
    try: require_healthy(var_dir)
    except HTTPException: pass
    return diagnose(var_dir)


def diagnose(var_dir):
    """Read-only state and current observation; never clears or rewrites a fault."""
    path = Path(var_dir).resolve() / 'business.sqlite'
    try:
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('BEGIN')
            state = read_state(conn)
            if state is None: raise ClockFault('QUEUE_CLOCK_UNINITIALIZED')
            count = conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('RUNNING','CANCEL_REQUESTED')").fetchone()[0]
            try:
                observed = _sample(None)
                check(conn, sampled=observed)
                _active_proofs(conn, state, observed)
                reason = None
            except ClockFault as exc:
                observed = exc.observed; reason = exc.reason
            if state['status'] == 'RECOVERY_REQUIRED': reason = state['fault']['reason']
            return {'status': 'HEALTHY' if reason is None else 'RECOVERY_REQUIRED', 'persisted_status': state['status'],
                    'reason_code': reason, 'clock_epoch': state['epoch'], 'state_sha256': _sha(state),
                    'anchor': state['anchor'], 'last_trusted': state['last'], 'observed': observed,
                    'affected_jobs_count': count, 'tolerance_seconds': 5, 'automatic_recovery': False,
                    'next_action': None if reason is None else '停止受影响worker；核对本机时间后运行时钟恢复预览与显式批准；不修改历史费用或尝试计数。'}
    except ClockFault as exc: return {'status': 'RECOVERY_REQUIRED', 'reason_code': exc.reason, 'automatic_recovery': False}
    except (sqlite3.Error, OSError): return {'status': 'RECOVERY_REQUIRED', 'reason_code': 'QUEUE_CLOCK_STORAGE_UNAVAILABLE', 'automatic_recovery': False}


def _duration(seconds):
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 < seconds <= 300:
        raise ValueError('Lease duration must be finite, positive and at most 300 seconds')
    duration = int(seconds * 1_000_000_000)
    if duration < 1: raise ValueError('Lease duration is below clock resolution')
    return duration


def register_lease(conn, job, *, seconds=45, sampled=None):
    checked = check(conn, sampled); state, observed = checked['state'], checked['sample']
    if job['status'] != 'RUNNING' or not job['worker'] or job['attempt'] < 1 or job['fence'] < 1:
        raise ValueError('New lease requires a claimed job')
    existing = conn.execute('SELECT 1 FROM queue_lease_proofs WHERE job_id=? AND fence=?', (job['id'], job['fence'])).fetchone()
    if existing:
        # Replaying registration must not revive/extend an expired lease.
        return validate_lease(conn, job, sampled=observed)
    p = {'writer_session':_writer_session(conn),'job_id': job['id'], 'worker_id': job['worker'], 'attempt': job['attempt'], 'fence': job['fence'],
         'epoch': state['epoch'], 'domain_sha256': observed['domain_sha256'], 'clock_kind': observed['clock_kind'],
         'issued_ns': observed['mono_ns'], 'renewed_ns': observed['mono_ns'],
         'deadline_ns': observed['mono_ns'] + _duration(seconds)}
    conn.execute('INSERT INTO queue_lease_proofs VALUES(?,?,?,?)', (job['id'], job['fence'], _dump(p), _sha(p)))
    _save(conn, {**state, 'last': observed})
    return p


def validate_lease(conn, job, *, sampled=None):
    if job['status'] not in ACTIVE:
        raise HTTPException(409, {'code': 'STALE_LEASE', 'message': '任务已不处于活动租约状态。'})
    checked = check(conn, sampled); observed = checked['sample']
    p = _proof(conn, job, checked['state'], observed)
    if observed['clock_kind']!='SESSION_HELD' and observed['mono_ns'] >= p['deadline_ns']:
        raise HTTPException(409, {'code': 'STALE_LEASE', 'message': '单调租约已到期，禁止旧worker提交或续租。'})
    return p


def renew_lease(conn, job, *, seconds=45, sampled=None):
    observed = _sample(sampled)
    p = validate_lease(conn, job, sampled=observed)
    updated = {**p, 'renewed_ns': observed['mono_ns'], 'deadline_ns': observed['mono_ns'] + _duration(seconds)}
    conn.execute('UPDATE queue_lease_proofs SET payload=?,sha256=? WHERE job_id=? AND fence=?', (_dump(updated), _sha(updated), job['id'], job['fence']))
    state = read_state(conn); _save(conn, {**state, 'last': observed})
    return updated


def expired_jobs(conn, *, sampled=None):
    checked = check(conn, sampled)
    proofs=_active_proofs(conn, checked['state'], checked['sample'])
    if checked['sample']['clock_kind']=='SESSION_HELD':return []
    return [job for job, proof in proofs if checked['sample']['mono_ns'] >= proof['deadline_ns']]


def recover_epoch(conn, *, expected_epoch, actor, reason, evidence, sampled=None):
    """Trusted offline approval only; caller invalidates executions in same txn."""
    state = read_state(conn)
    if _candidate.get() is not None or state and (state.get('anchor') or {}).get('clock_kind')=='SESSION_HELD':
        raise ClockFault('QUEUE_SESSION_RECOVERY_UNPROVEN')
    if state is None or state['status'] != 'RECOVERY_REQUIRED' or state['epoch'] != expected_epoch:
        raise ClockFault('QUEUE_CLOCK_RECOVERY_STALE')
    if conn.execute("SELECT 1 FROM jobs WHERE status IN ('RUNNING','CANCEL_REQUESTED') LIMIT 1").fetchone():
        raise ClockFault('QUEUE_CLOCK_EXECUTION_UNRESOLVED')
    if not isinstance(actor, str) or not actor.strip() or not isinstance(reason, str) or not reason.strip() or not isinstance(evidence, dict) or not evidence:
        raise ValueError('Explicit actor, reason and recovery evidence required')
    observed = _sample(sampled)
    updated = {'format_version': 1, 'epoch': state['epoch'] + 1, 'status': 'HEALTHY',
               'anchor': observed, 'last': observed, 'fault': None}
    _save(conn, updated)
    _event(conn, 'CLOCK_RECOVERED', {'previous_state_sha256': _sha(state), 'epoch': updated['epoch'],
                                   'actor': actor, 'reason': reason, 'evidence': evidence, 'sample': observed,
                                   'automatic_start': False, 'attempts_reset': False, 'budget_reset': False})
    return updated


def job_owner_state(var_dir, job_id):
    """Read-only publication ownership; wall-clock expiry never means orphan."""
    try:
        with sqlite3.connect((Path(var_dir).resolve() / 'business.sqlite').as_uri() + '?mode=ro', uri=True) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('BEGIN')
            check(conn)
            job = conn.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if job is None: return 'UNKNOWN'
            if job['status'] not in ACTIVE: return 'ORPHAN' if job['status'] in ('SUCCEEDED', 'FAILED', 'CANCELLED') else 'UNKNOWN'
            try: validate_lease(conn, job)
            except HTTPException as exc:
                return 'ORPHAN' if exc.detail.get('code') == 'STALE_LEASE' else 'UNKNOWN'
            return 'ACTIVE'
    except (ClockFault, sqlite3.Error, OSError, ValueError, TypeError, KeyError):
        return 'UNKNOWN'


# Explicit alias used by the API diagnostics route; both remain strictly read-only.
diagnostic = diagnose
