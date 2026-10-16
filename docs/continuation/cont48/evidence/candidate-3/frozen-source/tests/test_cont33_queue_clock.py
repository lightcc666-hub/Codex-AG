"""Synthetic clock inputs over real SQLite; host clocks are never changed."""
import json
import sqlite3
from copy import deepcopy
import pytest
from fastapi import HTTPException
from apps.api import core
from apps.api import queue_clock as qc
from apps.api.jobs import init_jobs


def value(wall=100, mono=1000, domain='a'):
    return {'domain_sha256': domain*64, 'clock_kind': 'CLOCK_BOOTTIME',
            'wall_ns': int(wall*1_000_000_000), 'mono_ns': int(mono*1_000_000_000), 'sampling_span_ns': 0}


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    core.init_core(tmp_path); init_jobs(tmp_path)
    current = [value()]
    monkeypatch.setattr(qc, 'sample', lambda: deepcopy(current[0]))
    qc.init_db(tmp_path)
    return tmp_path, current


def job(conn, identifier='j'):
    return conn.execute('SELECT * FROM jobs WHERE id=?', (identifier,)).fetchone()


def claim(runtime):
    root, current = runtime
    with core.database(root) as conn:
        conn.execute("INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,attempt,fence,worker,lease_until) VALUES('j','document_parse','{}','RUNNING','now','now',1,2,'worker',145)")
        return qc.register_lease(conn, job(conn))


def read(root):
    with core.database(root) as conn: return qc.read_state(conn)


@pytest.mark.parametrize('elapsed,valid', [(44.999999999, True), (45, False), (46, False)])
def test_boottime_deadline_boundary(runtime, elapsed, valid):
    root, current = runtime; proof = claim(runtime)
    assert proof['deadline_ns'] == 1_045_000_000_000
    current[0] = value(100+elapsed, 1000+elapsed)
    with core.database(root) as conn:
        if valid:
            assert qc.validate_lease(conn, job(conn)) == proof
            assert qc.expired_jobs(conn) == []
        else:
            with pytest.raises(HTTPException): qc.validate_lease(conn, job(conn))
            assert [x['id'] for x in qc.expired_jobs(conn)] == ['j']


def test_small_wall_rollback_cannot_revive_expired_monotonic_lease(runtime):
    root, current = runtime; claim(runtime)
    current[0] = value(144, 1046)  # Wall deadline 145 still appears future; 2s tolerated drift.
    qc.require_healthy(root)
    with core.database(root) as conn:
        with pytest.raises(HTTPException): qc.validate_lease(conn, job(conn))
        with pytest.raises(HTTPException): qc.renew_lease(conn, job(conn))


@pytest.mark.parametrize('changed,reason', [(value(40,1001),'QUEUE_CLOCK_WALL_DRIFT'), (value(3700,1001),'QUEUE_CLOCK_WALL_DRIFT'), (value(101,999),'QUEUE_CLOCK_MONOTONIC_REGRESSION'), (value(101,1001,'b'),'QUEUE_CLOCK_DOMAIN_CHANGED')])
def test_fault_is_committed_before_http_error_and_survives_restart(runtime, changed, reason):
    root, current = runtime; current[0] = changed
    with pytest.raises(HTTPException): qc.require_healthy(root)
    blocked = read(root)
    assert blocked['status'] == 'RECOVERY_REQUIRED' and blocked['fault']['reason'] == reason
    current[0] = value(102,1002)
    assert qc.startup_check(root)['status'] == 'RECOVERY_REQUIRED'
    qc.init_db(root)
    assert read(root) == blocked


def test_fixed_anchor_detects_small_cumulative_drift(runtime):
    root, current = runtime
    for i in range(1, 51):
        current[0] = value(100 + i*1.1, 1000+i)
        qc.require_healthy(root)
    current[0] = value(156.1,1051)
    with pytest.raises(HTTPException): qc.require_healthy(root)
    assert read(root)['anchor'] == value()
    assert read(root)['fault']['reason'] == 'QUEUE_CLOCK_WALL_DRIFT'


def test_last_sample_detects_offset_reversal_within_anchor_tolerance(runtime):
    root, current = runtime
    current[0] = value(114,1010); qc.require_healthy(root)  # +4s versus anchor.
    current[0] = value(111,1015)  # -4s versus anchor, but -8s versus last.
    with pytest.raises(HTTPException): qc.require_healthy(root)
    assert read(root)['fault']['last_trusted']['wall_ns'] == 114_000_000_000


def test_internal_fault_rollback_then_outer_persistence(runtime):
    root, current = runtime; claim(runtime)
    current[0] = value(3700,1001)
    with pytest.raises(qc.ClockFault) as error:
        with core.database(root) as conn:
            conn.execute("UPDATE jobs SET error='must rollback' WHERE id='j'")
            qc.validate_lease(conn, job(conn))
    assert read(root)['status'] == 'HEALTHY'
    qc.record_fault(root, error.value)
    assert read(root)['status'] == 'RECOVERY_REQUIRED'
    with core.database(root) as conn: assert job(conn)['error'] is None


def test_durable_guard_rejects_nesting_in_business_transaction(runtime):
    root, _ = runtime
    with core.database(root):
        with pytest.raises(RuntimeError, match='outside'): qc.require_healthy(root)
        with pytest.raises(RuntimeError, match='outside'): qc.record_fault(root, qc.ClockFault('x'))


def test_legacy_active_job_initialization_blocks_without_inventing_proof(tmp_path, monkeypatch):
    core.init_core(tmp_path); init_jobs(tmp_path)
    monkeypatch.setattr(qc,'sample',lambda:value())
    with core.database(tmp_path) as conn:
        conn.execute("INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,attempt,fence,worker,lease_until) VALUES('j','model_train','{}','RUNNING','now','now',1,2,'worker',145)")
    qc.init_db(tmp_path)
    assert read(tmp_path)['fault']['reason'] == 'QUEUE_CLOCK_LEGACY_ACTIVE_LEASE'
    with core.database(tmp_path) as conn:
        assert conn.execute('SELECT COUNT(*) FROM queue_lease_proofs').fetchone()[0] == 0
        assert job(conn)['attempt'] == 1 and job(conn)['fence'] == 2


def test_new_active_job_without_proof_locks_on_admission(runtime):
    root, _ = runtime
    with core.database(root) as conn:
        conn.execute("INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,attempt,fence,worker) VALUES('j','document_parse','{}','RUNNING','now','now',1,2,'worker')")
    with pytest.raises(HTTPException): qc.require_healthy(root)
    assert read(root)['fault']['reason'] == 'QUEUE_CLOCK_LEASE_PROOF_MISSING'


def test_explicit_new_epoch_retains_old_proof_and_rejects_old_identity(runtime):
    root, current = runtime; old = claim(runtime)
    current[0] = value(3700,1001)
    with pytest.raises(HTTPException): qc.require_healthy(root)
    with core.database(root) as conn:
        with pytest.raises(qc.ClockFault): qc.recover_epoch(conn, expected_epoch=1,actor='owner',reason='clock checked',evidence={'stopped':True})
        conn.execute("UPDATE jobs SET status='FAILED',fence=fence+1 WHERE id='j'")
        updated = qc.recover_epoch(conn, expected_epoch=1,actor='owner',reason='clock checked',evidence={'stopped':True})
        assert updated['epoch'] == 2 and updated['status'] == 'HEALTHY'
        assert conn.execute('SELECT COUNT(*) FROM queue_lease_proofs').fetchone()[0] == 1
        assert job(conn)['attempt'] == 1
    with core.database(root) as conn:
        fake = dict(job(conn)); fake.update(status='RUNNING',fence=2)
        with pytest.raises(qc.ClockFault): qc.validate_lease(conn, fake)
    assert old['epoch'] == 1


def test_read_only_diagnostic_never_commits_observed_fault(runtime):
    root, current = runtime
    before = read(root)
    current[0] = value(3700,1001)
    assert qc.diagnose(root)['reason_code'] == 'QUEUE_CLOCK_WALL_DRIFT'
    assert read(root) == before


def test_owner_state_uses_proven_monotonic_time_and_unknown_on_fault(runtime):
    root, current = runtime; claim(runtime)
    assert qc.job_owner_state(root,'j') == 'ACTIVE'
    current[0] = value(144,1046)
    assert qc.job_owner_state(root,'j') == 'ORPHAN'
    current[0] = value(40,1046)
    assert qc.job_owner_state(root,'j') == 'UNKNOWN'


@pytest.mark.parametrize('mutation', ['digest','shape','epoch'])
def test_lease_proof_corruption_blocks_queue(runtime, mutation):
    root, _ = runtime; claim(runtime)
    with core.database(root) as conn:
        row = conn.execute('SELECT payload,sha256 FROM queue_lease_proofs').fetchone()
        p = json.loads(row[0])
        if mutation == 'shape': p = []
        elif mutation == 'epoch': p['epoch'] = 99
        conn.execute('UPDATE queue_lease_proofs SET payload=?,sha256=?', (qc._dump(p), '0'*64 if mutation=='digest' else qc._sha(p)))
    with pytest.raises(HTTPException): qc.require_healthy(root)
    assert read(root)['status'] == 'RECOVERY_REQUIRED'
    assert qc.job_owner_state(root,'j') == 'UNKNOWN'


def test_missing_schema_is_not_created_by_startup(tmp_path, monkeypatch):
    core.init_core(tmp_path); init_jobs(tmp_path)
    monkeypatch.setattr(qc,'sample',lambda:value())
    assert qc.startup_check(tmp_path)['reason_code'] == 'QUEUE_CLOCK_SCHEMA_MISSING'
    with core.database(tmp_path) as conn:
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='queue_clock_state'").fetchone()


def test_schema_ddl_is_transactional_and_evidence_immutable(tmp_path):
    with sqlite3.connect(tmp_path/'schema.sqlite') as conn:
        conn.execute('BEGIN'); qc.apply_schema(conn); conn.rollback()
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='queue_clock_state'").fetchone()
        conn.execute('BEGIN'); qc.apply_schema(conn); conn.commit()
        conn.execute("INSERT INTO queue_clock_recovery_receipts VALUES('op','request','{}','sha')")
        with pytest.raises(sqlite3.IntegrityError): conn.execute('DELETE FROM queue_clock_recovery_receipts')
        conn.execute('DROP TRIGGER queue_clock_events_no_update')
        with pytest.raises(qc.ClockFault): qc.validate_schema(conn)


@pytest.mark.parametrize('field,bad', [('wall_ns',float('nan')), ('mono_ns',-1),('sampling_span_ns',1_000_000_001),('domain_sha256','unknown'),('mono_ns',True)])
def test_invalid_samples_cannot_be_accepted_or_break_fault_serialization(runtime,field,bad):
    root,current=runtime; current[0][field]=bad
    with pytest.raises(HTTPException): qc.require_healthy(root)
    assert read(root)['status']=='RECOVERY_REQUIRED'


def test_suspend_advances_boottime_and_wall_equally_without_false_drift(runtime):
    root,current=runtime; claim(runtime)
    current[0]=value(7300,8200)
    qc.require_healthy(root)
    with core.database(root) as conn: assert [j['id'] for j in qc.expired_jobs(conn)]==['j']


def test_renewal_preserves_origin_and_registration_replay_does_not_extend(runtime):
    root,current=runtime; original=claim(runtime)
    current[0]=value(110,1010)
    with core.database(root) as conn:
        assert qc.register_lease(conn,job(conn))==original
        renewed=qc.renew_lease(conn,job(conn))
        assert renewed['issued_ns']==original['issued_ns'] and renewed['deadline_ns']==1_055_000_000_000


def test_real_linux_sample_is_bound_without_exposing_raw_boot_ids():
    observed = qc.sample()
    assert observed['clock_kind'] == 'CLOCK_BOOTTIME'
    assert len(observed['domain_sha256']) == 64
    assert observed['mono_ns'] >= 0 and observed['sampling_span_ns'] >= 0
    assert 'boot_id' not in observed


@pytest.mark.parametrize('failure', ['permission_time', 'permission_children', 'permission_offsets', 'present_children', 'present_offsets', 'invalid_pid'])
def test_time_domain_fallback_never_ignores_permission_or_inconsistent_exposure(monkeypatch, failure):
    import errno
    import stat
    from types import SimpleNamespace
    def link(path):
        if path.endswith('/pid'): return 'bad' if failure == 'invalid_pid' else 'pid:[123]'
        if failure == 'permission_time' and path.endswith('/time'): raise PermissionError(errno.EACCES, 'denied')
        if path.endswith('/time_for_children'):
            if failure == 'permission_children': raise PermissionError(errno.EACCES, 'denied')
            if failure == 'present_children': return 'time:[123]'
        raise FileNotFoundError(errno.ENOENT, 'absent')
    def contents(path, *a, **k):
        if failure == 'permission_offsets': raise PermissionError(errno.EACCES, 'denied')
        if failure == 'present_offsets': return ''
        raise FileNotFoundError(errno.ENOENT, 'absent')
    monkeypatch.setattr(qc.os, 'readlink', link)
    monkeypatch.setattr(qc.Path, 'read_text', contents)
    monkeypatch.setattr(qc.os, 'stat', lambda *a, **k: SimpleNamespace(st_mode=stat.S_IFDIR))
    with pytest.raises((OSError, ValueError)): qc._time_domain_identity()


def test_absent_time_namespace_surfaces_use_explicit_pid_domain(monkeypatch):
    import errno
    import stat
    from types import SimpleNamespace
    def link(path):
        if path.endswith('/pid'): return 'pid:[123]'
        raise FileNotFoundError(errno.ENOENT, 'absent')
    def absent(*a, **k): raise FileNotFoundError(errno.ENOENT, 'absent')
    monkeypatch.setattr(qc.os, 'readlink', link)
    monkeypatch.setattr(qc.Path, 'read_text', absent)
    monkeypatch.setattr(qc.os, 'stat', lambda *a, **k: SimpleNamespace(st_mode=stat.S_IFDIR))
    assert qc._time_domain_identity() == {'scope': 'NO_TIMENS_SURFACES_PID_DOMAIN', 'identity': 'pid:[123]'}


def test_existing_partial_clock_schema_is_not_repaired_on_restart(runtime):
    root, _ = runtime
    with core.database(root) as conn: conn.execute('DROP TRIGGER queue_clock_events_no_update')
    with pytest.raises(qc.ClockFault): qc.init_db(root)
    with core.database(root) as conn:
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='queue_clock_events_no_update'").fetchone()


def test_missing_state_with_historical_evidence_is_not_reinitialized(runtime):
    root, _ = runtime
    with core.database(root) as conn: conn.execute('DELETE FROM queue_clock_state')
    with pytest.raises(qc.ClockFault, match='STATE_MISSING_WITH_HISTORY'): qc.init_db(root)
    with core.database(root) as conn:
        assert conn.execute('SELECT COUNT(*) FROM queue_clock_state').fetchone()[0] == 0
        assert conn.execute('SELECT COUNT(*) FROM queue_clock_events').fetchone()[0] == 1
