"""Independent actual file-lock/SQLite tests with synthetic queue time; no API starts."""
import os
import sqlite3
import subprocess
import sys
import textwrap
import pytest
from apps.api import core, queue_clock as qc
from apps.api.workbench_writer import RuntimeWriter, owner_session, WriterUnavailable
from test_writer_session_fencing import setup_runtime
from test_cont33_queue_clock import value,job,claim
from apps.api.jobs import init_jobs


def test_readonly_without_current_owner_cannot_authorize_active_job(tmp_path,monkeypatch):
    w,proof=setup_runtime(tmp_path,monkeypatch);w.close()
    out=qc.diagnose(tmp_path)
    assert out['status']=='RECOVERY_REQUIRED' and out['reason_code']=='QUEUE_WRITER_OWNER_UNAVAILABLE'
    assert qc.job_owner_state(tmp_path,'j')=='UNKNOWN'
    with sqlite3.connect(tmp_path/'business.sqlite') as c:
        assert c.execute('select status from jobs').fetchone()[0]=='RUNNING'
        assert c.execute('select payload from queue_lease_proofs').fetchone()[0]==qc._dump(proof)


def test_terminal_history_survives_owner_restart(tmp_path,monkeypatch):
    w,proof=setup_runtime(tmp_path,monkeypatch)
    with core.database(tmp_path) as c:c.execute("UPDATE jobs SET status='SUCCEEDED' WHERE id='j'")
    w.close()
    with RuntimeWriter(tmp_path):
        assert qc.startup_check(tmp_path)['status']=='HEALTHY'
        with core.database(tmp_path) as c:
            assert c.execute('select payload from queue_lease_proofs').fetchone()[0]==qc._dump(proof)
        assert qc.job_owner_state(tmp_path,'j')=='ORPHAN'


def test_parent_owner_restart_invalidates_unchanged_child_owner(tmp_path,monkeypatch):
    parent=RuntimeWriter(tmp_path);child,proof=setup_runtime(tmp_path/'child',monkeypatch)
    try:
        assert len(proof['writer_session'])==2
        first=proof['writer_session'][0];parent.close();parent=RuntimeWriter(tmp_path)
        assert owner_session(tmp_path/'child')[0]==first
        with core.database(tmp_path/'child') as c:
            with pytest.raises(qc.ClockFault,match='QUEUE_WRITER_SESSION_CHANGED'):qc.validate_lease(c,job(c))
    finally:child.close();parent.close()


def test_legacy_proof_without_field_stays_compatible(tmp_path,monkeypatch):
    monkeypatch.setattr(qc,'sample',lambda:value())
    core.init_core(tmp_path);init_jobs(tmp_path);qc.init_db(tmp_path)
    proof=claim((tmp_path,[value()]));assert proof['writer_session'] is None
    del proof['writer_session']
    with core.database(tmp_path) as c:
        c.execute('UPDATE queue_lease_proofs SET payload=?,sha256=?',(qc._dump(proof),qc._sha(proof)))
        assert qc.validate_lease(c,job(c))==proof


def test_cancel_requested_old_session_cannot_be_expired_or_recovered_implicitly(tmp_path,monkeypatch):
    w,proof=setup_runtime(tmp_path,monkeypatch)
    with core.database(tmp_path) as c:c.execute("UPDATE jobs SET status='CANCEL_REQUESTED' WHERE id='j'")
    w.close()
    with RuntimeWriter(tmp_path):
        with core.database(tmp_path) as c:
            with pytest.raises(qc.ClockFault,match='QUEUE_WRITER_SESSION_CHANGED'):qc.expired_jobs(c)
            assert job(c)['status']=='CANCEL_REQUESTED' and job(c)['fence']==2
        out=qc.startup_check(tmp_path);assert out['status']=='RECOVERY_REQUIRED'
        with core.database(tmp_path) as c:
            with pytest.raises(qc.ClockFault,match='QUEUE_CLOCK_EXECUTION_UNRESOLVED'):
                qc.recover_epoch(c,expected_epoch=out['clock_epoch'],actor='synthetic',reason='test',evidence={'synthetic':True})


@pytest.mark.skipif(not hasattr(os,'fork'),reason='actual fork semantics require POSIX')
def test_fork_cannot_inherit_session_or_readonly_lease_authority(tmp_path,monkeypatch):
    # Do not fork pytest's potentially multithreaded process (conftest imports API).
    code=textwrap.dedent('''
        import os,sys,sqlite3
        from pathlib import Path
        from apps.api.workbench_writer import RuntimeWriter,owner_session,WriterUnavailable
        from apps.api import queue_clock as qc
        root=Path(sys.argv[1]);writer=RuntimeWriter(root)
        connection=sqlite3.connect(root/'session.sqlite')
        original=owner_session(root);read,write=os.pipe();pid=os.fork()
        if pid==0:
            os.close(read)
            try:
                try:owner_session(root)
                except WriterUnavailable:
                    try:qc._writer_session(connection)
                    except qc.ClockFault as error:
                        if error.reason=='QUEUE_WRITER_OWNER_UNAVAILABLE':os.write(write,b'rejected')
            finally:os._exit(0)
        os.close(write)
        try:
            assert os.read(read,30)==b'rejected'
            assert os.waitpid(pid,0)[1]==0
            assert owner_session(root)==original
        finally:os.close(read);connection.close();writer.close()
    ''')
    result=subprocess.run([sys.executable,'-B','-c',code,str(tmp_path)],
                          capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr
