"""Independent CONT28 integrity goldens; controller fixture probe is explicitly stubbed.

These controller-only cases are not HTTP/process identity acceptance.
"""
import json
import sqlite3
from pathlib import Path

import pytest
from scripts import application_releases as c
from tests.test_cont28_releases import fixture, upgrade


def test_post_pointer_failure_never_claims_old_intact(tmp_path, monkeypatch):
    install, _, initial = fixture(tmp_path, monkeypatch)
    original = c._event
    def fail_after_pointer(root, operation_id, state, **details):
        if state == 'POINTER_COMMITTED':
            raise OSError('injected journal disk failure')
        return original(root, operation_id, state, **details)
    monkeypatch.setattr(c, '_event', fail_after_pointer)
    with pytest.raises(OSError):
        upgrade(install)
    current = c.status(install)['activation']
    assert current['runtime_generation'] != initial['activation']['runtime_generation']
    assert current['mode'] == 'RECOVERY_REQUIRED'
    result = json.loads((install/'operations/upgrade/result.json').read_text())
    assert result['state'] == 'RECOVERY_REQUIRED'
    assert c.recover(install)['activation']['mode'] == 'RECOVERY_REQUIRED'


def test_hard_interrupt_after_pointer_requires_recovery(tmp_path, monkeypatch):
    install, _, initial = fixture(tmp_path, monkeypatch)
    original = c._event
    def crash(root, operation_id, state, **details):
        if state == 'POINTER_COMMITTED':
            raise KeyboardInterrupt('simulated abrupt control-flow termination')
        return original(root, operation_id, state, **details)
    monkeypatch.setattr(c, '_event', crash)
    with pytest.raises(KeyboardInterrupt):
        upgrade(install)
    assert not (install/'operations/upgrade/result.json').exists()
    recovered = c.recover(install)
    assert recovered['activation']['mode'] == 'RECOVERY_REQUIRED'
    assert 'upgrade' in recovered['incomplete_operations']
    assert recovered['automatic_resume'] is False
    assert c.recover(install)['activation'] == recovered['activation']


def test_later_cost_task_stop_facts_retained_exact_without_reset_claim(tmp_path, monkeypatch):
    install, _, _ = fixture(tmp_path, monkeypatch)
    upgraded = upgrade(install)
    newer = c._runtime(install, upgraded['activation'])
    # Independent golden uses explicit amounts/unknowns, not inferred zero costs.
    rows = [('done','SUCCEEDED',37,0),('uncertain','OUTCOME_UNKNOWN',None,125),('queued','QUEUED',None,240)]
    with sqlite3.connect(newer/'business.sqlite') as db:
        db.execute('CREATE TABLE independent_task_cost(id TEXT PRIMARY KEY,status TEXT,actual_cents INTEGER,reserved_cents INTEGER)')
        db.executemany('INSERT INTO independent_task_cost VALUES(?,?,?,?)', rows)
        db.execute("INSERT INTO settings VALUES('independent_stop','true')")
    original_bytes = (newer/'business.sqlite').read_bytes()
    plan = c.plan_rollback(install,target_activation_id='upgrade')
    rb = c.rollback(install,plan_id=plan['plan_id'],plan_sha256=plan['plan_sha256'],operation_id='rollback-independent',idempotency_key='rollback-independent',expected_generation=2)
    branch = Path(rb['retained_branch']['restored_copy'])
    with sqlite3.connect(branch/'business.sqlite') as db:
        assert db.execute('SELECT * FROM independent_task_cost ORDER BY rowid').fetchall() == rows
        assert db.execute("SELECT value FROM settings WHERE key='independent_stop'").fetchone() == ('true',)
    assert (newer/'business.sqlite').read_bytes() == original_bytes
    assert rb['state'] == 'RECOVERY_REQUIRED'
    assert rb['recovery_gate']['paid_work_allowed'] is False
    assert rb['recovery_gate']['generic_resume_allowed'] is False
    assert c.rollback(install,plan_id=plan['plan_id'],plan_sha256=plan['plan_sha256'],operation_id='rollback-independent',idempotency_key='rollback-independent',expected_generation=2) == rb


def test_migration_transaction_failure_does_not_change_active_schema(tmp_path, monkeypatch):
    install, _, initial = fixture(tmp_path, monkeypatch)
    runtime = c._runtime(install, initial['activation'])
    before = (runtime/'business.sqlite').read_bytes()
    original = c._migration
    def fail(package, target, activation):
        original(package,target,activation)
        with sqlite3.connect(target/'business.sqlite') as db:
            assert db.execute('PRAGMA user_version').fetchone()[0] == 1
        raise OSError('injected after committed candidate migration')
    monkeypatch.setattr(c,'_migration',fail)
    with pytest.raises(OSError): upgrade(install)
    assert c.status(install)['activation'] == initial['activation']
    assert (runtime/'business.sqlite').read_bytes() == before
    with sqlite3.connect(runtime/'business.sqlite') as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 0
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name='application_release_history'").fetchone() is None


def test_changed_key_cannot_replace_existing_successful_operation(tmp_path, monkeypatch):
    install, _, _ = fixture(tmp_path,monkeypatch)
    result = upgrade(install)
    evidence = (install/'operations/upgrade/result.json').read_bytes()
    with pytest.raises(c.ReleaseError) as exc:
        c.activate(install,release_id='a',precheck_id='untrusted',operation_id='upgrade',idempotency_key='different-key',expected_generation=2)
    assert exc.value.code == 'OPERATION_EXISTS'
    assert (install/'operations/upgrade/result.json').read_bytes() == evidence
    assert c.status(install)['activation'] == result['activation']


def test_recovery_with_missing_credentials_cannot_become_active(tmp_path, monkeypatch):
    install, _, _ = fixture(tmp_path,monkeypatch)
    upgrade(install)
    plan=c.plan_rollback(install,target_activation_id='upgrade')
    result=c.rollback(install,plan_id=plan['plan_id'],plan_sha256=plan['plan_sha256'],operation_id='rb',idempotency_key='rb',expected_generation=2)
    credential=install/'controller/auth_tokens.json';credential.unlink()
    assert c.recover(install)['activation']['mode']=='RECOVERY_REQUIRED'
    assert not credential.exists()
    with pytest.raises(c.ReleaseError): c.precheck(install,release_id='b')
    assert c.status(install)['activation']==result['activation']


def test_digest_integrity_never_substitutes_for_preexisting_approval(tmp_path):
    from scripts import release_packages as p
    from tests.test_cont28_packages import build
    _, archive, inspection = build(tmp_path)
    assert p.inspect_package(archive)['archive_sha256'] == inspection['archive_sha256']
    install = tmp_path/'unapproved'
    with pytest.raises(p.PackageError):
        p.register_package(install,archive,'release-a')
    assert not (install/'releases/release-a').exists()
    assert not (install/'controller/approved-builds.json').exists()


def test_trust_withdrawal_prevents_precheck_without_modifying_active(tmp_path,monkeypatch):
    install, _, initial = fixture(tmp_path,monkeypatch)
    approvals=install/'controller/approved-builds.json'
    payload=json.loads(approvals.read_text());payload['entries']['b']['approved']=False
    approvals.write_text(json.dumps(payload))
    from scripts.release_packages import PackageError
    with pytest.raises(PackageError): c.precheck(install,release_id='b')
    assert c.status(install)['activation']==initial['activation']
    assert not (install/'prechecks').exists()


def test_actual_process_switch_retains_real_budget_facts_and_blocks_recovery_writes(tmp_path):
    """Real HTTP/API/worker and real budget producers; no candidate probe stub."""
    import httpx
    from scripts import release_processes as process
    from tests.test_cont28_runtime import make_install
    install, source, initial = make_install(tmp_path)
    token=json.loads((install/'controller/auth_tokens.json').read_text())['owner']
    def client(started):
        return httpx.Client(base_url=f"http://127.0.0.1:{started['port']}",headers={'Authorization':'Bearer '+token},trust_env=False,timeout=10)
    started_a=process.start_active(install)
    try:
        assert started_a['health']['worker']['runtime_generation']==initial['activation']['runtime_generation']
        with pytest.raises(Exception): c.precheck(install,release_id='fixture-b')
    finally:
        process.stop_active(install)
    check=c.precheck(install,release_id='fixture-b')
    changed=c.activate(install,release_id='fixture-b',precheck_id=check['precheck_id'],operation_id='independent-upgrade',idempotency_key='independent-upgrade',expected_generation=1)
    started_b=process.start_active(install)
    try:
        assert started_b['health']['api_module_sha256']!=started_a['health']['api_module_sha256']
        assert started_b['health']['worker']['worker_module_sha256']!=started_a['health']['worker']['worker_module_sha256']
        assert started_b['health']['frontend_sha256']!=started_a['health']['frontend_sha256']
        with client(started_b) as http:
            response=http.put('/api/v1/budgets',json={'category':'translation','limit':'10.00'},headers={'Idempotency-Key':'ind-budget'})
            assert response.status_code==200,response.text
            identifiers=[]
            for key,value in [('known','1.00'),('unknown','1.25')]:
                response=http.post('/api/v1/budget-reservations',json={'category':'translation','estimate':value},headers={'Idempotency-Key':'ind-'+key})
                assert response.status_code==201,response.text
                identifiers.append(response.json()['id'])
            response=http.post('/api/v1/budget-reservations/'+identifiers[0]+'/settle',json={'actual':'0.37'},headers={'Idempotency-Key':'ind-settle'})
            assert response.status_code==200,response.text
            assert response.json()['actual']=='0.37'
            response=http.post('/api/v1/budget-reservations/'+identifiers[1]+'/settle',json={'actual':None},headers={'Idempotency-Key':'ind-unknown-settle'})
            assert response.status_code==200 and response.json()['actual'] is None
            response=http.post('/api/v1/runtime-controls/stop',json={'reason':'Independent synthetic stop after unknown cost'},headers={'Idempotency-Key':'ind-stop'})
            assert response.status_code==200,response.text
        with pytest.raises(Exception):c.plan_rollback(install,target_activation_id='independent-upgrade')
    finally:
        process.stop_active(install)
    newer=c._runtime(install,changed['activation'])
    # Explicit synthetic tasks in the real schema; no external work is claimed.
    with sqlite3.connect(newer/'business.sqlite') as db:
        for jid,status in [('ind-done','SUCCEEDED'),('ind-failed','FAILED'),('ind-queued','QUEUED')]:
            db.execute('INSERT INTO jobs(id,kind,payload,status,created_at,updated_at) VALUES(?,?,?,?,?,?)',(jid,'document_translate','{}',status,'2026-10-10T00:00:00Z','2026-10-10T00:00:00Z'))
            db.execute('INSERT INTO job_events(job_id,at,event,detail) VALUES(?,?,?,?)',(jid,'2026-10-10T00:00:00Z',status,json.dumps({'private_fixture':token})))
        db.execute("UPDATE jobs SET payload=?,error=? WHERE id='ind-failed'",(json.dumps({'private_fixture':token}),token))
    plan=c.plan_rollback(install,target_activation_id='independent-upgrade')
    rb=c.rollback(install,plan_id=plan['plan_id'],plan_sha256=plan['plan_sha256'],operation_id='independent-rb',idempotency_key='independent-rb',expected_generation=2)
    with sqlite3.connect(Path(rb['retained_branch']['restored_copy'])/'business.sqlite') as db:
        assert db.execute('SELECT spent_cents,reserved_cents FROM budgets WHERE category=?',('translation',)).fetchone()==(37,125)
        assert db.execute('SELECT stopped FROM runtime_controls').fetchone()==(1,)
        assert db.execute("SELECT id,status FROM jobs WHERE id LIKE 'ind-%' ORDER BY id").fetchall()==[('ind-done','SUCCEEDED'),('ind-failed','FAILED'),('ind-queued','QUEUED')]
        assert db.execute("SELECT count(*) FROM job_events WHERE job_id LIKE 'ind-%'").fetchone()==(3,)
        assert db.execute('SELECT actual_cents,status FROM budget_reservations WHERE id=?',(identifiers[0],)).fetchone()==(37,'SETTLED')
        assert db.execute('SELECT actual_cents,status FROM budget_reservations WHERE id=?',(identifiers[1],)).fetchone()==(None,'RESERVED')
    # Actual CLI output must preserve numeric/null audit facts while excluding payload secrets.
    import subprocess,sys
    command=[sys.executable,str(Path(__file__).resolve().parents[1]/'scripts/release-manager.py'),'--installation',str(install),'audit']
    cli=subprocess.run(command,capture_output=True,text=True,timeout=20)
    assert cli.returncode==0,cli.stderr
    assert all(secret not in cli.stdout+cli.stderr for secret in json.loads((install/'controller/auth_tokens.json').read_text()).values())
    audit=json.loads(cli.stdout)
    later=next(g for g in audit['generations'] if g['runtime_generation']==changed['activation']['runtime_generation'])
    assert later['active'] is False
    budgets=later['facts']['budgets']['rows']
    assert next(r for r in budgets if r['category']=='translation')['spent_cents']==37
    assert next(r for r in budgets if r['category']=='translation')['reserved_cents']==125
    reservations=later['facts']['budget_reservations']['rows']
    assert next(r for r in reservations if r['id']==identifiers[1])['actual_cents'] is None
    assert audit['unknown_actual_cost']=='NULL_NOT_ZERO'
    assert {r['status'] for r in later['facts']['jobs']['rows'] if r['id'].startswith('ind-')}=={'SUCCEEDED','FAILED','QUEUED'}
    restored=c._runtime(install,rb['activation'])
    before={p.name:p.read_bytes() for p in restored.glob('*.sqlite')}
    recovery=process.start_active(install)
    try:
        assert recovery['status']=='RECOVERY_REQUIRED'
        assert 'worker' not in recovery['health']
        with client(recovery) as http:
            for method,path in [('GET','/api/v1/jobs'),('GET','/api/v1/budgets'),('POST','/api/v1/runtime/resume'),('POST','/api/v1/internal/jobs/claim'),('POST','/api/v1/budget-reservations')]:
                response=http.request(method,path,json={} if method=='POST' else None,headers={'Idempotency-Key':'ind-recovery-'+path.rsplit('/',1)[-1]})
                assert response.status_code==503,(path,response.status_code,response.text)
    finally:
        process.stop_active(install)
    assert {p.name:p.read_bytes() for p in restored.glob('*.sqlite')}==before
    assert json.loads((install/'controller/auth_tokens.json').read_text())['owner']==token


def test_actual_child_exit_after_pointer_is_restricted_by_explicit_recovery(tmp_path,monkeypatch):
    import subprocess,sys
    install,_,initial=fixture(tmp_path,monkeypatch)
    script="""
import os,sys
from scripts import application_releases as c
root=sys.argv[1]
c._candidate=lambda *args: {'scope':'EXPLICIT_CONTROLLER_STUB_NOT_HTTP'}
original=c._event
def terminate(root,operation_id,state,**details):
    if state=='POINTER_COMMITTED':os._exit(73)
    return original(root,operation_id,state,**details)
c._event=terminate
check=c.precheck(root,release_id='b')
c.activate(root,release_id='b',precheck_id=check['precheck_id'],operation_id='crash-child',idempotency_key='crash-child',expected_generation=1)
"""
    completed=subprocess.run([sys.executable,'-c',script,str(install)],capture_output=True,text=True,timeout=30)
    assert completed.returncode==73,completed.stderr
    assert not (install/'operations/crash-child/result.json').exists()
    from scripts.release_processes import start_active
    with pytest.raises(Exception,match='RELEASE_OPERATION_RECOVERY_REQUIRED'):
        start_active(install)
    recovered=c.recover(install)
    assert recovered['activation']['mode']=='RECOVERY_REQUIRED'
    assert recovered['activation']['generation']==2
    assert recovered['activation']['runtime_generation']!=initial['activation']['runtime_generation']
    receipt=json.loads((install/'operations/crash-child/result.json').read_text())
    assert receipt['state']=='RECOVERY_REQUIRED' and receipt['automatic_resume'] is False
    assert c.recover(install)['incomplete_operations']==[]


def test_actual_orphan_candidate_is_identified_stopped_and_journal_closed(tmp_path):
    import subprocess,sys,socket
    import psutil
    from tests.test_cont28_runtime import make_install
    from scripts import release_processes as process
    install,_,initial=make_install(tmp_path)
    script="""
import os,sys
from scripts import application_releases as c,release_processes as p
original=p._health
def die_after_real_health(*args,**kwargs):
    original(*args,**kwargs)
    os._exit(74)
p._health=die_after_real_health
root=sys.argv[1]
check=c.precheck(root,release_id='fixture-b')
c.activate(root,release_id='fixture-b',precheck_id=check['precheck_id'],operation_id='orphan-upgrade',idempotency_key='orphan-upgrade',expected_generation=1)
"""
    completed=subprocess.run([sys.executable,'-c',script,str(install)],capture_output=True,text=True,timeout=45)
    orphan=None
    try:
        assert completed.returncode==74,completed.stderr
        running=[json.loads(p.read_text()) for p in (install/'candidate-processes').glob('*.json') if json.loads(p.read_text())['state']=='RUNNING']
        assert len(running)==1
        orphan=running[0]
        child=psutil.Process(orphan['pid'])
        assert child.create_time()==orphan['created']
        assert child.environ()['ASHARE_RELEASE_MODE']=='CANDIDATE_READ_ONLY'
        with socket.socket() as sock:assert sock.connect_ex(('127.0.0.1',orphan['port']))==0
        with pytest.raises(Exception):c.precheck(install,release_id='fixture-b')
        with pytest.raises(Exception,match='RELEASE_OPERATION_RECOVERY_REQUIRED'):
            process.start_active(install)
        recovered=c.recover(install)
        assert recovered['activation']['runtime_generation']==initial['activation']['runtime_generation']
        assert recovered['activation']['mode']=='RECOVERY_REQUIRED'
        assert recovered['incomplete_operations']==['orphan-upgrade']
        assert len(recovered['candidate_cleanup'])==1
        assert recovered['candidate_cleanup'][0]['port_closed'] is True
        with socket.socket() as sock:assert sock.connect_ex(('127.0.0.1',orphan['port']))!=0
        assert not psutil.pid_exists(orphan['pid']) or psutil.Process(orphan['pid']).status()==psutil.STATUS_ZOMBIE
        assert json.loads((install/'operations/orphan-upgrade/result.json').read_text())['state']=='RECOVERY_REQUIRED'
        restricted=process.start_active(install)
        try:
            assert restricted['status']=='RECOVERY_REQUIRED'
            assert 'worker' not in restricted['health']
        finally:process.stop_active(install)
        again=c.recover(install)
        assert again['candidate_cleanup']==[] and again['incomplete_operations']==[]
        assert again['activation']==recovered['activation']
    finally:
        # Cleanup only the child identity proved by the persisted candidate receipt.
        if orphan is not None:
            try:
                proc=psutil.Process(orphan['pid'])
                if proc.create_time()==orphan['created'] and proc.status()!=psutil.STATUS_ZOMBIE:
                    proc.kill()
                    try:proc.wait(timeout=5)
                    except psutil.TimeoutExpired:pass
            except psutil.NoSuchProcess:pass


def test_candidate_receipt_disk_failure_does_not_leave_untracked_process(tmp_path,monkeypatch):
    import psutil
    from tests.test_cont28_runtime import make_install
    from scripts import release_processes as process
    install,_,initial=make_install(tmp_path)
    real_spawn=process._spawn;real_write=process.atomic_json;spawned=[]
    def observe(*args,**kwargs):
        child,record=real_spawn(*args,**kwargs);spawned.append((child,record));return child,record
    def disk_failure(path,value):
        if Path(path).parent.name=='candidate-processes' and value.get('state') in {'RUNNING','STOPPED'}:
            raise OSError('independent injected receipt disk failure')
        return real_write(path,value)
    monkeypatch.setattr(process,'_spawn',observe)
    monkeypatch.setattr(process,'atomic_json',disk_failure)
    check=c.precheck(install,release_id='fixture-b')
    try:
        with pytest.raises(OSError):
            c.activate(install,release_id='fixture-b',precheck_id=check['precheck_id'],operation_id='receipt-fail',idempotency_key='receipt-fail',expected_generation=1)
        assert len(spawned)==1
        child,record=spawned[0]
        assert child.poll() is not None, 'Candidate escaped cleanup when its process receipt write failed'
        assert c.status(install)['activation']==initial['activation']
    finally:
        for child,record in spawned:
            if child.poll() is None:
                try:
                    proc=psutil.Process(record['pid'])
                    if proc.create_time()==record['created']:proc.kill()
                except psutil.NoSuchProcess:pass
                child.wait(timeout=5)


def test_candidate_crash_between_spawn_and_pid_receipt_recovers_launch_intent(tmp_path):
    import subprocess,sys,time
    import psutil
    from tests.test_cont28_runtime import make_install
    install,_,initial=make_install(tmp_path)
    script="""
import os,sys
from scripts import application_releases as c,release_processes as p
spawn=p._spawn
def die_after_spawn(*args,**kwargs):
    spawn(*args,**kwargs)
    os._exit(75)
p._spawn=die_after_spawn
check=c.precheck(sys.argv[1],release_id='fixture-b')
c.activate(sys.argv[1],release_id='fixture-b',precheck_id=check['precheck_id'],operation_id='unrecorded-child',idempotency_key='unrecorded-child',expected_generation=1)
"""
    completed=subprocess.run([sys.executable,'-c',script,str(install)],capture_output=True,text=True,timeout=45)
    owned=[]
    try:
        assert completed.returncode==75,completed.stderr
        launches=[json.loads(p.read_text()) for p in (install/'candidate-processes').glob('*.json') if json.loads(p.read_text()).get('state')=='LAUNCHING']
        assert len(launches)==1,'Durable launch intent must precede creation of candidate process'
        generation=launches[0]['runtime_generation']
        for process in psutil.process_iter(['pid']):
            try:
                env=process.environ()
                if env.get('ASHARE_INSTALLATION_ROOT')==str(install) and env.get('ASHARE_RELEASE_GENERATION')==generation and env.get('ASHARE_RELEASE_MODE')=='CANDIDATE_READ_ONLY':
                    owned.append((process.pid,process.create_time()))
            except (psutil.NoSuchProcess,psutil.AccessDenied):pass
        assert len(owned)==1
        with pytest.raises(Exception):c.precheck(install,release_id='fixture-b')
        result=c.recover(install)
        assert result['activation']['runtime_generation']==initial['activation']['runtime_generation']
        assert result['activation']['mode']=='RECOVERY_REQUIRED'
        assert result['candidate_cleanup']
        for pid,created in owned:
            assert not psutil.pid_exists(pid) or psutil.Process(pid).status()==psutil.STATUS_ZOMBIE
        assert c.recover(install)['candidate_cleanup']==[]
    finally:
        # Include discovery on early assertion failure so an implementation defect cannot leak this fixture child.
        for process in psutil.process_iter(['pid']):
            try:
                env=process.environ()
                if env.get('ASHARE_INSTALLATION_ROOT')==str(install) and env.get('ASHARE_RELEASE_MODE')=='CANDIDATE_READ_ONLY':
                    process.kill()
            except (psutil.NoSuchProcess,psutil.AccessDenied):pass


def test_actual_active_startup_failure_cleans_api_and_keeps_recovery_gate(tmp_path,monkeypatch):
    import psutil,socket
    from tests.test_cont28_runtime import make_install
    from scripts import release_processes as process
    install,_,initial=make_install(tmp_path)
    real_health=process._health;seen=[]
    def fail_after_health(child,port,*args):
        result=real_health(child,port,*args)
        seen.append((child,port))
        raise OSError('independent failure after actual API health')
    monkeypatch.setattr(process,'_health',fail_after_health)
    with pytest.raises(OSError):process.start_active(install)
    assert len(seen)==1
    child,port=seen[0]
    assert child.poll() is not None
    with socket.socket() as sock:assert sock.connect_ex(('127.0.0.1',port))!=0
    state=c.status(install)['activation']
    assert state['runtime_generation']==initial['activation']['runtime_generation']
    assert state['mode']=='RECOVERY_REQUIRED' and state['startup_failure'] is True
    runtime=c._runtime(install,state)
    assert not (runtime/'processes.json').exists()
    assert json.loads((runtime/'release-stop.json').read_text())['startup_failed'] is True
    with sqlite3.connect(runtime/'business.sqlite') as db:
        assert db.execute('SELECT count(*) FROM worker_presence').fetchone()==(0,)
    monkeypatch.setattr(process,'_health',real_health)
    restricted=process.start_active(install)
    try:
        assert restricted['status']=='RECOVERY_REQUIRED'
        assert 'worker' not in restricted['health']
    finally:process.stop_active(install)
