import json
import pytest
from scripts.windows_job_supervisor import JobSupervisorCandidate,CandidateJournal,SupervisorBlocked
from apps.api.windows_job_native import validate_spec,NativeJobError

class JobDouble:
    backend_kind='TEST_DOUBLE'
    def __init__(self):self.calls=[];self.active=1;self.total=1;self.exit=None;self.closed=[]
    def create_job(self):self.calls.append('create_job');return 10
    def configure(self,j):self.calls.append('configure')
    def create_suspended(self,*a):self.calls.append('create_suspended');return {'process':20,'thread':30,'pid':100,'tid':101}
    def identity(self,c):return {'pid':100,'created_filetime':'123'}
    def assign(self,j,c):self.calls.append('assign')
    def member(self,j,c):return True
    def verify_config(self,j):self.calls.append('verify_config')
    def accounting(self,j):return {'total':self.total,'active':self.active,'limit_terminated':0}
    def resume(self,c):self.calls.append('resume');return 1
    def terminate_root(self,c):self.calls.append('terminate_root');self.exit=1
    def terminate_job(self,j):self.calls.append('terminate_job')
    def root_exit(self,c):return self.exit
    def close(self,h):self.calls.append('close');self.closed.append(h)


def start(s):return s.start(r'C:\trusted\python.exe',['-m','synthetic_probe'],r'C:\trusted',{'SystemRoot':r'C:\Windows'})


def test_durable_binding_precedes_resume_and_root_exit_not_tree_exit(tmp_path):
    api=JobDouble();journal=CandidateJournal(tmp_path/'receipts')
    def persist(value):journal.append(value);api.calls.append('persist_'+value['state'])
    s=JobSupervisorCandidate(persist=persist,_api=api);start(s)
    assert api.calls.index('persist_BOUND_SUSPENDED')<api.calls.index('resume')
    assert api.calls.index('assign')<api.calls.index('persist_BOUND_SUSPENDED')
    api.total=2;api.active=1;api.exit=0
    assert s.poll()['state']=='RUNNING'
    assert journal.sequence==2
    api.active=0
    result=s.poll();assert result['state']=='JOB_EMPTY_OBSERVED' and result['recovery_allowed'] is False
    files=sorted((tmp_path/'receipts').glob('*.json'))
    assert len(files)==3 and json.loads(files[-1].read_text())['receipt']['backend']=='TEST_DOUBLE'
    s.close();assert set(api.closed)=={10,20,30}

@pytest.mark.parametrize('point',['configure','identity','assign','member','verify_config','resume','persist'])
def test_start_failure_never_leaves_unowned_handles(point):
    api=JobDouble();events=[]
    def fail(*a):raise OSError('synthetic fault')
    if point=='member':api.member=lambda *a:False
    elif point!='persist':setattr(api,point,fail)
    def persist(e):
        events.append(e)
        if point=='persist' and e['state']=='BOUND_SUSPENDED':raise OSError('disk failed')
    s=JobSupervisorCandidate(persist=persist,_api=api)
    with pytest.raises((OSError,SupervisorBlocked)):start(s)
    if point not in ('resume',):assert 'resume' not in api.calls
    assert 10 in api.closed
    if point!='configure':assert 20 in api.closed and 30 in api.closed and 'terminate_root' in api.calls
    assert not any(e['state']=='JOB_EMPTY_OBSERVED' for e in events)

@pytest.mark.parametrize('count',[0,2,0xffffffff])
def test_resume_requires_exact_one(count):
    api=JobDouble();api.resume=lambda _:count
    s=JobSupervisorCandidate(persist=lambda _:None,_api=api)
    with pytest.raises(SupervisorBlocked,match='SUSPEND_COUNT'):start(s)
    assert 20 in api.closed


def test_cancel_waits_for_children_and_crash_close_never_proves_exit():
    api=JobDouble();s=JobSupervisorCandidate(persist=lambda _:None,_api=api);start(s)
    api.exit=0;api.total=2
    assert s.cancel()['state']=='CANCELLING' and 'terminate_job' in api.calls
    result=s.close();assert result['state']=='CLOSED_EXIT_UNPROVEN' and result['recovery_allowed'] is False


def test_default_and_native_backend_remain_disabled():
    with pytest.raises(SupervisorBlocked):JobSupervisorCandidate(persist=lambda _:None)
    api=JobDouble();api.backend_kind='NATIVE_UNVALIDATED'
    with pytest.raises(SupervisorBlocked):JobSupervisorCandidate(persist=lambda _:None,_api=api)
    assert not api.calls

@pytest.mark.parametrize('env',[{'Path':'a','PATH':'b'},{'BAD=KEY':'x'},{'X':'bad\0value'}])
def test_environment_alias_or_nul_rejected_before_job(env):
    api=JobDouble();s=JobSupervisorCandidate(persist=lambda _:None,_api=api)
    with pytest.raises(NativeJobError):s.start(r'C:\python.exe',[],r'C:\trusted',env)
    assert not api.calls


def test_termination_failure_retains_root_handle_for_explicit_cleanup_retry():
    api=JobDouble();api.assign=lambda *a:(_ for _ in ()).throw(OSError('assign failed'))
    api.terminate_root=lambda *a:(_ for _ in ()).throw(OSError('terminate failed'))
    s=JobSupervisorCandidate(persist=lambda _:None,_api=api)
    with pytest.raises(OSError):start(s)
    assert s.state=='CLEANUP_REQUIRED' and s.child['process']==20 and 20 not in api.closed
    api.terminate_root=lambda _:None
    s.abort()
    assert 20 in api.closed and s.child['process'] is None


def test_root_exit_code_259_is_not_liveness_if_handle_signalled():
    import ctypes as C
    from apps.api.windows_job_native import NativeJobApi,NativeJobError,U
    api=NativeJobApi.__new__(NativeJobApi);api.wait_fn=lambda *a:0
    def exit_code(handle,out):C.cast(out,C.POINTER(U))[0]=259;return 1
    api.exit_fn=exit_code
    assert api.root_exit({'process':1})==259
    api.wait_fn=lambda *a:258
    assert api.root_exit({'process':1}) is None
    api.wait_fn=lambda *a:0xffffffff
    with pytest.raises(NativeJobError):api.root_exit({'process':1})


def test_journal_cannot_skip_binding_or_cross_owner(tmp_path):
    from apps.api.workbench_writer import RuntimeWriter
    first=RuntimeWriter(tmp_path);journal=CandidateJournal(tmp_path/'receipts')
    s=JobSupervisorCandidate(persist=journal.append,_api=JobDouble())
    with pytest.raises(SupervisorBlocked,match='SEQUENCE'):journal.append(s.receipt('JOB_EMPTY_OBSERVED'))
    first.close()
    with RuntimeWriter(tmp_path):
        with pytest.raises(SupervisorBlocked,match='OWNER_CHANGED'):journal.append(s.receipt('INTENT'))
    assert not list((tmp_path/'receipts').glob('*.json'))


def test_concurrent_start_creates_only_one_suspended_process():
    from concurrent.futures import ThreadPoolExecutor
    api=JobDouble();s=JobSupervisorCandidate(persist=lambda _:None,_api=api)
    def attempt(_):
        try:return start(s)['state']
        except SupervisorBlocked:return 'REJECTED'
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(attempt,range(2)))
    assert sorted(results)==['REJECTED','RUNNING']
    assert api.calls.count('create_suspended')==1
    s.close()


def test_empty_observation_does_not_hide_close_failure():
    api=JobDouble();s=JobSupervisorCandidate(persist=lambda _:None,_api=api);start(s)
    api.exit=0;api.active=0;assert s.poll()['state']=='JOB_EMPTY_OBSERVED'
    original=api.close
    def fail_job(h):
        if h==10:raise OSError('close failed')
        return original(h)
    api.close=fail_job
    result=s.close();assert result['state']=='CLEANUP_REQUIRED' and s.job==10
    assert set(api.closed)=={20,30} and not result['recovery_allowed']
