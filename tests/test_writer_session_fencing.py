"""Actual kernel owner + SQLite proof; clock samples are synthetic, not Windows."""
import pytest
from apps.api import core,queue_clock as qc
from apps.api.jobs import init_jobs
from apps.api.workbench_writer import RuntimeWriter,owner_session
from test_cont33_queue_clock import value,job,claim


def setup_runtime(root,monkeypatch):
    writer=RuntimeWriter(root)
    monkeypatch.setattr(qc,'sample',lambda:value())
    core.init_core(root);init_jobs(root);qc.init_db(root)
    proof=claim((root,[value()]))
    return writer,proof


def test_live_owner_renews_and_restart_blocks_old_worker(tmp_path,monkeypatch):
    writer,proof=setup_runtime(tmp_path,monkeypatch)
    try:
        assert proof['writer_session']==owner_session(tmp_path)
        with core.database(tmp_path) as conn:
            assert qc.renew_lease(conn,job(conn))['writer_session']==proof['writer_session']
    finally:writer.close()
    with RuntimeWriter(tmp_path):
        assert owner_session(tmp_path)!=proof['writer_session']
        with core.database(tmp_path) as conn:
            before=dict(job(conn))
            for fn in (qc.validate_lease,qc.renew_lease):
                with pytest.raises(qc.ClockFault,match='QUEUE_WRITER_SESSION_CHANGED'):fn(conn,job(conn))
            assert dict(job(conn))==before
        with pytest.raises(Exception):qc.require_healthy(tmp_path)
        with core.database(tmp_path) as conn:
            assert qc.read_state(conn)['status']=='RECOVERY_REQUIRED'
            assert qc.read_state(conn)['fault']['reason']=='QUEUE_WRITER_SESSION_CHANGED'
            assert dict(job(conn))==before


def test_managed_proof_missing_session_cannot_downgrade(tmp_path,monkeypatch):
    writer,proof=setup_runtime(tmp_path,monkeypatch)
    try:
        with core.database(tmp_path) as conn:
            del proof['writer_session']
            conn.execute('UPDATE queue_lease_proofs SET payload=?,sha256=?',(qc._dump(proof),qc._sha(proof)))
            with pytest.raises(qc.ClockFault,match='QUEUE_WRITER_SESSION_CHANGED'):qc.validate_lease(conn,job(conn))
    finally:writer.close()


def test_lock_replacement_rejected(tmp_path,monkeypatch):
    writer,_=setup_runtime(tmp_path,monkeypatch)
    try:
        path=tmp_path/'.workbench-writer.lock';path.rename(tmp_path/'retained-old-lock');path.touch()
        with pytest.raises(Exception):owner_session(tmp_path)
    finally:writer.close()
