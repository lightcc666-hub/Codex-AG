"""Independent ctypes-call and supervisor doubles, never native Windows proof."""
import ctypes as C
import pytest
from apps.api.windows_job_native import NativeJobApi,ProcessInfo,Startup
from scripts.windows_job_supervisor import JobSupervisorCandidate,SupervisorBlocked

class Fake:
    backend_kind='TEST_DOUBLE'
    def __init__(self):self.calls=[];self.counts={'total':1,'active':1,'limit_terminated':0};self.exit_code=None;self.resume_count=1;self.fail=None
    def call(self,name):
        self.calls.append(name)
        if self.fail==name:raise OSError('synthetic '+name)
    def create_job(self):self.call('create_job');return 11
    def configure(self,job):self.call('configure')
    def create_suspended(self,*args):self.call('create_suspended');return {'process':22,'thread':33,'pid':44,'tid':55}
    def identity(self,child):self.call('identity');return {'pid':44,'created_filetime':'12345'}
    def assign(self,*args):self.call('assign')
    def member(self,*args):self.call('member');return True
    def verify_config(self,*args):self.call('verify_config')
    def accounting(self,*args):self.call('accounting');return dict(self.counts)
    def resume(self,*args):self.call('resume');return self.resume_count
    def root_exit(self,*args):self.call('root_exit');return self.exit_code
    def terminate_job(self,*args):self.call('terminate_job')
    def terminate_root(self,*args):self.call('terminate_root')
    def close(self,handle):self.call('close:'+str(handle))


def start(s):return s.start(r'C:\trusted\python.exe',['-c','pass'],r'C:\trusted',{})

@pytest.mark.parametrize('count',[0,2,0xffffffff])
def test_resume_unexpected_count_terminates_root_and_job_closes_every_handle(count):
    api=Fake();api.resume_count=count;s=JobSupervisorCandidate(persist=lambda _:None,_api=api)
    with pytest.raises(SupervisorBlocked,match='SUSPEND_COUNT'):start(s)
    assert {'terminate_root','terminate_job','close:11','close:22','close:33'}<=set(api.calls)
    assert s.state=='CLOSED_EXIT_UNPROVEN'


def test_bound_receipt_failure_never_resumes():
    api=Fake()
    def persist(value):
        if value['state']=='BOUND_SUSPENDED':raise OSError('synthetic durability failure')
    s=JobSupervisorCandidate(persist=persist,_api=api)
    with pytest.raises(OSError):start(s)
    assert 'resume' not in api.calls
    assert {'terminate_root','terminate_job','close:11','close:22','close:33'}<=set(api.calls)


def test_root_exit_with_live_descendant_does_not_observe_empty():
    api=Fake();receipts=[];s=JobSupervisorCandidate(persist=receipts.append,_api=api);start(s)
    api.counts={'total':2,'active':1,'limit_terminated':0};api.exit_code=0
    result=s.poll()
    assert result['state']=='RUNNING' and result['root_exited'] is True
    assert all(r['state']!='JOB_EMPTY_OBSERVED' for r in receipts)
    api.counts['active']=0;result=s.poll()
    assert result['state']=='JOB_EMPTY_OBSERVED'
    assert result['recovery_allowed'] is False and result['storage_rollback_verified'] is False and result['native_windows_verified'] is False
    s.close()


def test_one_close_failure_does_not_skip_other_handles_and_is_retained():
    api=Fake();s=JobSupervisorCandidate(persist=lambda _:None,_api=api);start(s);api.fail='close:11'
    result=s.close()
    assert {'close:11','close:22','close:33'}<=set(api.calls)
    assert result['cleanup_errors']==['HANDLE_CLOSE_UNCONFIRMED'] and s.job==11
    api.fail=None;s.close();assert s.job is None


def test_native_backend_is_never_accepted_by_supervisor():
    native=NativeJobApi.__new__(NativeJobApi)
    with pytest.raises(SupervisorBlocked,match='NOT_VALIDATED'):JobSupervisorCandidate(persist=lambda _:None,_api=native)


def test_createprocess_binding_uses_mutable_buffer_and_suspended_noninherit():
    api=NativeJobApi.__new__(NativeJobApi);calls=[]
    def create(exe,cmd,pa,ta,inherit,flags,env,cwd,si,pi):
        calls.append(1)
        assert exe==r'C:\trusted\python.exe' and inherit is False and flags==0x404
        assert pa is None and ta is None and isinstance(cmd,C.Array)
        assert C.cast(si,C.POINTER(Startup)).contents.cb==C.sizeof(Startup)
        assert env.value.startswith('TEST=synthetic')
        cmd[0]='X'
        out=C.cast(pi,C.POINTER(ProcessInfo)).contents
        out.process=22;out.thread=33;out.pid=44;out.tid=55
        return 1
    api.create=create
    child=api.create_suspended(r'C:\trusted\python.exe',['-c','pass'],r'C:\trusted',{'TEST':'synthetic'})
    assert calls==[1] and child=={'process':22,'thread':33,'pid':44,'tid':55}


def test_config_failure_closes_returned_job_without_creating_child():
    api=Fake();api.fail='configure';s=JobSupervisorCandidate(persist=lambda _:None,_api=api)
    with pytest.raises(OSError):start(s)
    assert 'create_suspended' not in api.calls and 'close:11' in api.calls


@pytest.mark.parametrize('flag',['native_windows_verified','storage_rollback_verified'])
def test_candidate_journal_rejects_positive_native_or_storage_claim(tmp_path,flag):
    from scripts.windows_job_supervisor import CandidateJournal
    receipt=JobSupervisorCandidate(persist=lambda _:None,_api=Fake()).receipt('INTENT')
    receipt[flag]=True;journal=CandidateJournal(tmp_path)
    with pytest.raises(SupervisorBlocked):journal.append(receipt)
    assert list(tmp_path.iterdir())==[]


def test_candidate_journal_cannot_write_after_owner_revoked(tmp_path):
    from scripts.windows_job_supervisor import CandidateJournal
    from apps.api.workbench_writer import RuntimeWriter,WriterUnavailable
    owner=RuntimeWriter(tmp_path);journal=CandidateJournal(tmp_path/'evidence');owner.close()
    receipt=JobSupervisorCandidate(persist=lambda _:None,_api=Fake()).receipt('INTENT')
    with pytest.raises(WriterUnavailable):journal.append(receipt)
    assert list((tmp_path/'evidence').iterdir())==[]


def test_root_termination_failure_preserves_process_handle_for_retry():
    api=Fake();s=JobSupervisorCandidate(persist=lambda _:None,_api=api);start(s)
    api.fail='terminate_root';s.abort()
    assert s.state=='CLEANUP_REQUIRED' and s.child['process']==22
    assert 'close:22' not in api.calls and 'close:11' in api.calls and 'close:33' in api.calls
    api.fail=None;s.abort()
    assert s.child['process'] is None and s.state=='CLOSED_EXIT_UNPROVEN'
    assert s.receipt(s.state)['recovery_allowed'] is False


def test_journal_skipped_state_and_new_owner_never_append(tmp_path):
    from scripts.windows_job_supervisor import CandidateJournal
    from apps.api.workbench_writer import RuntimeWriter
    owner=RuntimeWriter(tmp_path);journal=CandidateJournal(tmp_path/'evidence')
    s=JobSupervisorCandidate(persist=lambda _:None,_api=Fake())
    with pytest.raises(SupervisorBlocked,match='SEQUENCE'):journal.append(s.receipt('JOB_EMPTY_OBSERVED'))
    journal.append(s.receipt('INTENT'));owner.close()
    with RuntimeWriter(tmp_path):
        with pytest.raises(SupervisorBlocked,match='OWNER_CHANGED'):journal.append(s.receipt('BOUND_SUSPENDED'))
    assert len(list((tmp_path/'evidence').iterdir()))==1
