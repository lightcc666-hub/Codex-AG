"""Fresh synthetic storage faults on the actual live-supervisor application path."""
from concurrent.futures import ThreadPoolExecutor
import json
import hashlib
import os
from pathlib import Path
import sqlite3
import sys
import threading

import pytest
from apps.api import shadow_compute,shadow_sessions,shadow_runtime,workbench_writer
from apps.api.core import database
from tests.test_shadow_live_session import prepare_session,checked
from tests.test_shadow_runtime import daily

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Linux synthetic storage capabilities only')


def runs(client,f):
    response=client.get('/api/v1/shadow-runs',params={'strategy_version':f['strategy']['id']})
    assert response.status_code==200,response.text
    return response.json()['items']


def test_prepare_precedes_actual_commit_and_binds_storage(client,app,monkeypatch,tmp_path):
    f=prepare_session(client,app,monkeypatch);original=shadow_sessions.Session.rpc;trace=[]
    def recorded(self,op,**fields):
        reply=original(self,op,**fields)
        if op in ('PREPARE','COMMIT'):
            # Separate read-only connection sees durable state, not the API's uncommitted writes.
            with sqlite3.connect((app.state.var_dir/'business.sqlite').as_uri()+'?mode=ro',uri=True) as c:
                status=c.execute('SELECT status FROM shadow_daily_runs WHERE id=?',(self.run,)).fetchone()[0]
            trace.append({'operation':op,'reply':reply['state'],'visible_status':status})
        return reply
    monkeypatch.setattr(shadow_sessions.Session,'rpc',recorded)
    response=daily(client,f,62);assert response.status_code==200,response.text
    info=checked(client,response.json()['id'])
    assert trace==[{'operation':'PREPARE','reply':'PREPARED','visible_status':'RUNNING'},
                   {'operation':'COMMIT','reply':'CHECKPOINTED','visible_status':'COMPLETED'}]
    actual=(app.state.var_dir/'business.sqlite').stat()
    assert info['storage_identity']['database']=={'device':actual.st_dev,'inode':actual.st_ino}
    assert info['anchor']['storage_identity']==info['reservation']['storage_identity']==info['storage_identity']
    assert info['commit_protocol']=='PREPARE_COMMIT_ACK' and not info['recovery_allowed'] and info['real_forward_days']==0
    (tmp_path/'continuity-proof.json').write_text(json.dumps({'trace':trace,'status':info},indent=2))


@pytest.mark.parametrize('fault,expected_status',[
    ('prepare_ack_lost','RUNNING'),('commit_ack_lost','COMPLETED'),
    ('supervisor_dies_prepared','COMPLETED'),('sqlite_commit_fails','RUNNING'),
    ('postcommit_change','COMPLETED')])
def test_uncertain_transition_never_confirms_or_retries(client,app,monkeypatch,fault,expected_status):
    f=prepare_session(client,app,monkeypatch)
    receive=shadow_compute._receive;rpc=shadow_sessions.Session.rpc;prepare=shadow_sessions.Session.prepare
    commit=workbench_writer.OwnerConnection.commit;checkpoint=shadow_sessions.Session.checkpoint;target=[]
    def lost(*args):
        value=receive(*args)
        if (fault=='prepare_ack_lost' and value.get('state')=='PREPARED' or
                fault=='commit_ack_lost' and value.get('state')=='CHECKPOINTED'):
            raise OSError('synthetic lost acknowledgement')
        return value
    def interrupted(self,op,**fields):
        reply=rpc(self,op,**fields)
        if fault=='supervisor_dies_prepared' and op=='PREPARE':self.child.kill();self.child.wait(timeout=3)
        return reply
    def prepared(self,c):
        prepare(self,c)
        if fault=='sqlite_commit_fails':target.append(c)
    def fail_commit(self):
        if target and self is target[0]:
            target.clear();raise sqlite3.OperationalError('synthetic commit rejection')
        return commit(self)
    def changed(self):
        if fault=='postcommit_change':
            with database(self.var) as c:c.execute('UPDATE shadow_accounts SET reason=?',('synthetic intervening write',))
        return checkpoint(self)
    monkeypatch.setattr(shadow_compute,'_receive',lost)
    monkeypatch.setattr(shadow_sessions.Session,'rpc',interrupted)
    monkeypatch.setattr(shadow_sessions.Session,'prepare',prepared)
    monkeypatch.setattr(workbench_writer.OwnerConnection,'commit',fail_commit)
    monkeypatch.setattr(shadow_sessions.Session,'checkpoint',changed)
    response=daily(client,f,62)
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    rows=runs(client,f);assert len(rows)==1 and rows[0]['completion_state']==expected_status
    session=shadow_sessions.get(app.state.var_dir,rows[0]['id'])
    assert session.state=='UNKNOWN'
    assert client.get('/api/v1/shadow-runs/'+session.run+'/supervisor').status_code==409
    assert daily(client,f,63).status_code==409 and len(runs(client,f))==1
    preview=client.get('/api/v1/shadow-runs/'+session.run+'/recovery-preview').json()
    assert preview['recovery_allowed'] is False


def test_concurrent_write_after_computation_cannot_become_new_baseline(client,app,monkeypatch):
    f=prepare_session(client,app,monkeypatch);execute=shadow_compute.execute;written=[]
    def competing(*args,**kwargs):
        value=execute(*args,**kwargs)
        def write():
            with database(app.state.var_dir) as c:
                c.execute('UPDATE shadow_accounts SET reason=? WHERE id=?',('synthetic concurrent change',f['account']['id']))
            written.append(True)
        with ThreadPoolExecutor(max_workers=1) as pool:pool.submit(write).result(timeout=5)
        return value
    monkeypatch.setattr(shadow_compute,'execute',competing)
    response=daily(client,f,62)
    assert written and response.status_code==409,response.text
    rows=runs(client,f);assert len(rows)==1 and rows[0]['completion_state']=='RUNNING' and 'result' not in rows[0]
    session=shadow_sessions.get(app.state.var_dir,rows[0]['id'])
    assert session.state=='UNKNOWN' and session.prepared is None


@pytest.mark.parametrize('kind',['database','directory','directory_symlink'])
def test_replacement_cannot_be_adopted_or_written(client,app,monkeypatch,tmp_path,kind):
    f=prepare_session(client,app,monkeypatch);response=daily(client,f,62);assert response.status_code==200,response.text
    session=shadow_sessions.get(app.state.var_dir,response.json()['id']);root=app.state.var_dir
    original=(root/'business.sqlite').stat();other=root/'new-synthetic-replacement.sqlite'
    with sqlite3.connect(other) as c:c.execute('CREATE TABLE marker(value)');c.execute("INSERT INTO marker VALUES('synthetic-only')")
    if kind=='database':
        (root/'business.sqlite').rename(root/'original-business-retained.sqlite')
        other.rename(root/'business.sqlite')
        replacement=root/'business.sqlite'
    else:
        retained=root.with_name(root.name+'-retained-synthetic');root.rename(retained)
        destination=root if kind=='directory' else root.with_name(root.name+'-synthetic-target')
        destination.mkdir()
        (retained/'new-synthetic-replacement.sqlite').rename(destination/'business.sqlite')
        if kind=='directory_symlink':root.symlink_to(destination,target_is_directory=True)
        replacement=destination/'business.sqlite'
    before=hashlib.sha256(replacement.read_bytes()).hexdigest()
    try:
        with pytest.raises((OSError,workbench_writer.WriterUnavailable)):workbench_writer.require_owner(root)
        assert client.get('/api/v1/shadow-runs/'+session.run+'/supervisor').status_code>=400
        assert daily(client,f,63).status_code>=400
        assert hashlib.sha256(replacement.read_bytes()).hexdigest()==before
        # Ignore retained old WAL sidecars while inspecting this deliberately
        # unrelated marker file. The product must never open/adopt either image.
        with sqlite3.connect(replacement.as_uri()+'?mode=ro&immutable=1',uri=True) as c:
            assert c.execute('SELECT * FROM marker').fetchall()==[('synthetic-only',)]
            assert c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()==[('marker',)]
        assert os.fstat(session.storage.db_fd).st_ino==original.st_ino
    finally:
        # Lifespan closes the exact handles; do not restore or overwrite either retained file.
        shadow_sessions.close_all(root)
        assert session.child.poll() is not None and session.storage.root_fd is None


def test_same_inode_logical_rollback_is_detected(client,app,monkeypatch):
    f=prepare_session(client,app,monkeypatch);assert daily(client,f,62).status_code==200
    from apps.api.core import storage_coordinator
    saved=sqlite3.connect(':memory:')
    with storage_coordinator(app.state.var_dir), sqlite3.connect(app.state.var_dir/'business.sqlite') as source:
        size=source.execute('PRAGMA page_count').fetchone()[0]*source.execute('PRAGMA page_size').fetchone()[0]
        assert size<16*1024*1024 # Fresh synthetic data only; bounded RAM copy, no project backup file.
        source.backup(saved)
    first_identity=(app.state.var_dir/'business.sqlite').stat()
    response=daily(client,f,63);assert response.status_code==200,response.text
    run=response.json()['id'];checked(client,run)
    latest=sqlite3.connect(':memory:')
    with storage_coordinator(app.state.var_dir), sqlite3.connect(app.state.var_dir/'business.sqlite') as source:
        assert source.execute('PRAGMA page_count').fetchone()[0]*source.execute('PRAGMA page_size').fetchone()[0]<16*1024*1024
        source.backup(latest)
    # Real SQLite page-level restoration of this new synthetic database. Existing
    # immutable-event triggers remain intact; no security setting is disabled.
    try:
        with storage_coordinator(app.state.var_dir), sqlite3.connect(app.state.var_dir/'business.sqlite') as destination:
            saved.backup(destination)
    finally:saved.close()
    assert (app.state.var_dir/'business.sqlite').stat().st_ino==first_identity.st_ino
    assert client.get('/api/v1/shadow-runs/'+run+'/supervisor').status_code==409
    assert daily(client,f,63).status_code==409 and len(runs(client,f))==1
    # Restoring the most recent image cannot erase an already observed discontinuity.
    try:
        with storage_coordinator(app.state.var_dir), sqlite3.connect(app.state.var_dir/'business.sqlite') as destination:latest.backup(destination)
    finally:latest.close()
    assert shadow_sessions.get(app.state.var_dir,run).state=='UNKNOWN'
    assert client.get('/api/v1/shadow-runs/'+run+'/supervisor').status_code==409
    assert daily(client,f,64).status_code==409


def test_nested_transaction_cannot_claim_commit(client,app,monkeypatch):
    f=prepare_session(client,app,monkeypatch);response=daily(client,f,62);assert response.status_code==200
    with database(app.state.var_dir) as c:
        s=shadow_runtime.strategy(c,f['strategy']['id'])
        with pytest.raises(Exception,match='SHADOW_SESSION_OUTER_TRANSACTION'):
            with shadow_sessions.publication_database(app.state.var_dir,s,response.json()['id']):pass


def test_replacement_after_prepare_blocks_sqlite_commit(client,app,monkeypatch):
    f=prepare_session(client,app,monkeypatch);rpc=shadow_sessions.Session.rpc;held=[]
    prepare=shadow_sessions.Session.prepare;commit=workbench_writer.OwnerConnection.commit;targets=[];attempts=[]
    root=app.state.var_dir;other=root/'new-synthetic-marker.sqlite'
    with sqlite3.connect(other) as c:c.execute('CREATE TABLE marker(value)')
    before=hashlib.sha256(other.read_bytes()).hexdigest()
    def replace(self,op,**fields):
        reply=rpc(self,op,**fields)
        if op=='PREPARE':
            held.append(self)
            (root/'business.sqlite').rename(root/'retained-before-commit.sqlite')
            other.rename(root/'business.sqlite')
        return reply
    def preparing(self,c):
        targets.append(c);return prepare(self,c)
    def committing(self):
        if any(self is c for c in targets):attempts.append(True)
        return commit(self)
    monkeypatch.setattr(shadow_sessions.Session,'rpc',replace)
    monkeypatch.setattr(shadow_sessions.Session,'prepare',preparing)
    monkeypatch.setattr(workbench_writer.OwnerConnection,'commit',committing)
    try:
        response=daily(client,f,62);assert response.status_code>=400,response.text
        assert len(held)==1 and held[0].state=='UNKNOWN'
        assert hashlib.sha256((root/'business.sqlite').read_bytes()).hexdigest()==before
        assert len(targets)==1 and attempts==[] # Storage rejection occurs before SQLite commit invocation.
        # Retain main/WAL evidence. A renamed main file alone is not a consistent
        # historical database and must not be misreported as its complete state.
    finally:shadow_sessions.close_all(root)


def test_pin_close_serializes_with_owner_check(tmp_path,monkeypatch):
    root=tmp_path/'pin-only';root.mkdir()
    with sqlite3.connect(root/'business.sqlite') as c:c.execute('CREATE TABLE synthetic(value)')
    pin=workbench_writer.ResearchStoragePin(root);entered=threading.Event();release=threading.Event()
    original=workbench_writer.check_research_storage_fds
    def held(*args,**kwargs):
        entered.set();assert release.wait(5);return original(*args,**kwargs)
    monkeypatch.setattr(workbench_writer,'check_research_storage_fds',held)
    with ThreadPoolExecutor(max_workers=2) as pool:
        verifying=pool.submit(workbench_writer.require_owner,root);assert entered.wait(3)
        closing=pool.submit(pin.close)
        try:assert not closing.done()
        finally:release.set()
        verifying.result(timeout=5);closing.result(timeout=5)
    pin.verify(allow_closed=True)
    with pytest.raises(workbench_writer.WriterUnavailable,match='PIN_CLOSED'):pin.verify()


def test_partial_descriptor_close_is_explicitly_unavailable(tmp_path,monkeypatch):
    root=tmp_path/'partial-pin';root.mkdir()
    with sqlite3.connect(root/'business.sqlite') as c:c.execute('CREATE TABLE synthetic(value)')
    pin=workbench_writer.ResearchStoragePin(root);close=os.close;root_fd=pin.root_fd
    def denied(fd):
        if fd==root_fd:raise OSError('synthetic directory handle close failure')
        return close(fd)
    monkeypatch.setattr(os,'close',denied)
    try:
        with pytest.raises(OSError):pin.close()
        with pytest.raises(workbench_writer.WriterUnavailable,match='PARTIALLY_CLOSED'):pin.verify()
        with pytest.raises(workbench_writer.WriterUnavailable,match='PARTIALLY_CLOSED'):workbench_writer.require_owner(root)
    finally:
        monkeypatch.setattr(os,'close',close);pin.close()


def test_observed_identity_break_stays_blocked_after_original_inode_returns(client,app,monkeypatch):
    f=prepare_session(client,app,monkeypatch);response=daily(client,f,62);assert response.status_code==200,response.text
    session=shadow_sessions.get(app.state.var_dir,response.json()['id']);root=app.state.var_dir
    original=root/'retained-original.sqlite';replacement=root/'retained-replacement.sqlite'
    with sqlite3.connect(replacement) as c:c.execute('CREATE TABLE marker(value)')
    (root/'business.sqlite').rename(original)
    replacement.rename(root/'business.sqlite')
    try:
        with pytest.raises(workbench_writer.WriterUnavailable):workbench_writer.require_owner(root)
        assert session.storage.uncertain
        (root/'business.sqlite').rename(replacement);original.rename(root/'business.sqlite')
        with pytest.raises(workbench_writer.WriterUnavailable,match='PIN_UNCERTAIN'):workbench_writer.require_owner(root)
        assert client.get('/api/v1/shadow-runs/'+session.run+'/supervisor').status_code>=400
        assert daily(client,f,63).status_code>=400
    finally:shadow_sessions.close_all(root)
    assert session.child.poll() is not None and session.storage.root_fd is None


def test_storage_descriptors_reach_supervisor_but_not_compute_worker(client,app,monkeypatch,tmp_path):
    f=prepare_session(client,app,monkeypatch)
    repo=Path(__file__).resolve().parents[1];proof=tmp_path/'worker-fd-proof.json'
    expected=[(p.stat().st_dev,p.stat().st_ino) for p in (app.state.var_dir,app.state.var_dir/'business.sqlite')]
    worker=tmp_path/'descriptor-worker.py'
    worker.write_text('''import os,sys,json
from pathlib import Path
repo,proof,expected=sys.argv[1:]
sys.path.insert(0,repo)
from apps.api import shadow_compute,shadow_engine
original=shadow_engine.advance_shadow
def checked(*args,**kwargs):
    identities=[]
    for name in os.listdir('/proc/self/fd'):
        try:s=os.fstat(int(name))
        except OSError:continue
        identities.append([s.st_dev,s.st_ino])
    assert not any(value in identities for value in json.loads(expected))
    Path(proof).write_text(json.dumps({'storage_descriptors_inherited':False}))
    return original(*args,**kwargs)
shadow_engine.advance_shadow=checked
shadow_compute.worker()
''')
    supervisor=tmp_path/'descriptor-supervisor.py'
    supervisor.write_text('''import sys,subprocess
repo,worker,proof,expected=sys.argv[1:]
sys.path.insert(0,repo)
from apps.api import shadow_compute
popen=subprocess.Popen
def spawn(command,**kwargs):
    assert command[-1]=='--worker' and not kwargs.get('pass_fds') and kwargs['close_fds']
    return popen([sys.executable,'-I','-B',worker,repo,proof,expected],**kwargs)
shadow_compute.subprocess.Popen=spawn
shadow_compute.supervised_worker(persistent=True)
''')
    popen=shadow_compute.subprocess.Popen;passed=[]
    def spawn(command,**kwargs):
        import fcntl
        assert command[-1]=='--session-supervisor' and len(kwargs['pass_fds'])==2
        assert all(fcntl.fcntl(fd,fcntl.F_GETFL)&os.O_ACCMODE==os.O_RDONLY for fd in kwargs['pass_fds'])
        passed.append(True)
        return popen([sys.executable,'-I','-B',str(supervisor),str(repo),str(worker),str(proof),json.dumps(expected)],**kwargs)
    monkeypatch.setattr(shadow_compute.subprocess,'Popen',spawn)
    response=daily(client,f,62);assert response.status_code==200,response.text
    assert passed==[True] and json.loads(proof.read_text())=={'storage_descriptors_inherited':False}
    assert checked(client,response.json()['id'])['commit_protocol']=='PREPARE_COMMIT_ACK'
