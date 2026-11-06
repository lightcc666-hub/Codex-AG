"""Closed candidate supervisor. Only an explicit test-double backend can run it."""
import uuid
import os
import threading
from functools import wraps
from apps.api.process_start_gate import sha
from apps.api.windows_job_native import validate_spec

class SupervisorBlocked(RuntimeError):pass


def serialized(method):
    @wraps(method)
    def call(self,*args,**kwargs):
        if os.getpid()!=self.pid:raise SupervisorBlocked('JOB_SUPERVISOR_PROCESS_CHANGED')
        with self.lock:return method(self,*args,**kwargs)
    return call


class JobSupervisorCandidate:
    def __init__(self,*,persist,_api=None):
        if _api is None or getattr(_api,'backend_kind',None)!='TEST_DOUBLE':
            raise SupervisorBlocked('WINDOWS_JOB_SUPERVISOR_NOT_VALIDATED')
        self.pid=os.getpid();self.lock=threading.RLock()
        self.api=_api;self.persist=persist;self.job=None;self.child=None
        self.session=uuid.uuid4().hex;self.state='NEW';self.cleanup_errors=[];self.root_stop_failed=False
    def receipt(self,state,**extra):
        return {'schema_version':'windows-job-candidate-v1','session':self.session,'state':state,
                'backend':'TEST_DOUBLE','native_windows_verified':False,'recovery_allowed':False,
                'storage_rollback_verified':False,**extra}
    @serialized
    def start(self,executable,args,cwd,env):
        if self.state!='NEW':raise SupervisorBlocked('JOB_SUPERVISOR_REUSED')
        command,_=validate_spec(executable,args,cwd,env)
        self.persist(self.receipt('INTENT',command_sha256=sha(command)))
        self.state='PREPARING'
        try:
            self.job=self.api.create_job();self.api.configure(self.job)
            self.child=self.api.create_suspended(executable,args,cwd,env)
            identity=self.api.identity(self.child)
            self.api.assign(self.job,self.child)
            if not self.api.member(self.job,self.child):raise SupervisorBlocked('JOB_MEMBERSHIP_UNVERIFIED')
            self.api.verify_config(self.job)
            counts=self.api.accounting(self.job)
            if counts['active']!=1 or counts['total']!=1:raise SupervisorBlocked('JOB_INITIAL_MEMBERSHIP_UNEXPECTED')
            self.persist(self.receipt('BOUND_SUSPENDED',process=identity))
            if self.api.resume(self.child)!=1:raise SupervisorBlocked('JOB_SUSPEND_COUNT_UNEXPECTED')
            self.state='RUNNING';return self.receipt('RUNNING',process=identity)
        except BaseException:
            self.abort();raise
    @serialized
    def poll(self):
        if self.state not in ('RUNNING','CANCELLING'):raise SupervisorBlocked('JOB_NOT_OBSERVABLE')
        try:
            self.api.verify_config(self.job)
            counts=self.api.accounting(self.job);exit_code=self.api.root_exit(self.child)
            if any(type(counts.get(k)) is not int or counts[k]<0 for k in ('active','total','limit_terminated')) or counts['total']<1 or counts['active']>counts['total']:
                raise SupervisorBlocked('JOB_ACCOUNTING_INVALID')
            if exit_code is None or counts['active']!=0:return self.receipt(self.state,accounting=counts,root_exited=exit_code is not None)
            # limit_terminated is NOT a count of all normally exited processes.
            result=self.receipt('JOB_EMPTY_OBSERVED',accounting=counts,root_exit_code=exit_code)
            self.persist(result);self.state='OBSERVED_EMPTY';return result
        except BaseException:
            self.abort();raise
    @serialized
    def cancel(self):
        if self.state not in ('RUNNING','CANCELLING'):raise SupervisorBlocked('JOB_NOT_CANCELLABLE')
        try:
            self.api.terminate_job(self.job);self.state='CANCELLING'
            return self.poll()
        except BaseException:
            self.abort();raise
    @serialized
    def abort(self):
        self.state='CLEANUP_REQUIRED'
        # Root may still be unassigned if assignment failed; terminate both scopes.
        if self.child is not None and self.child.get('process') is not None:
            try:
                self.api.terminate_root(self.child);self.root_stop_failed=False
            except BaseException:
                self.root_stop_failed=True;self.cleanup_errors.append('ROOT_TERMINATION_UNCONFIRMED')
        if self.job is not None:
            try:self.api.terminate_job(self.job)
            except BaseException:self.cleanup_errors.append('JOB_TERMINATION_UNCONFIRMED')
        self.close()
    @serialized
    def close(self):
        # Closing the final job handle requests kill-on-close; it is NOT exit proof.
        for kind,handle in [('job',self.job),('thread',self.child.get('thread') if self.child else None),('process',self.child.get('process') if self.child else None)]:
            if handle is None:continue
            if kind=='process' and self.root_stop_failed:
                continue  # Keep the only handle for a later explicit cleanup retry.
            try:
                self.api.close(handle)
                if kind=='job':self.job=None
                else:self.child[kind]=None
            except BaseException:self.cleanup_errors.append('HANDLE_CLOSE_UNCONFIRMED')
        remaining=self.job is not None or self.child is not None and any(self.child.get(k) is not None for k in ('process','thread'))
        if remaining or self.root_stop_failed:self.state='CLEANUP_REQUIRED'
        elif self.state!='OBSERVED_EMPTY':self.state='CLOSED_EXIT_UNPROVEN'
        return self.receipt(self.state,cleanup_errors=list(self.cleanup_errors))


class CandidateJournal:
    """Exclusive durable synthetic receipts, not trusted native recovery evidence."""
    def __init__(self,directory,*,handshake=False):
        self.pid=os.getpid();self.lock=threading.RLock()
        from apps.api.release_runtime import safe_directory
        from apps.api.workbench_writer import require_owner,owner_session
        self.directory=safe_directory(directory);require_owner(self.directory)
        self.directory.mkdir(parents=True,exist_ok=True)
        self.owner_session=owner_session(self.directory)
        from scripts.local_evidence_pins import LocalEvidencePins
        self.handshake=handshake
        self.pins=LocalEvidencePins(self.directory,max_files=5 if handshake else 4)
        self.session=None;self.sequence=0;self.previous='GENESIS'
    @serialized
    def append(self,receipt):
        import os
        import re
        from apps.api.process_start_gate import canonical
        from apps.api.workbench_writer import owner_session
        from apps.api.release_runtime import safe_directory
        safe_directory(self.directory)
        if owner_session(self.directory)!=self.owner_session:raise SupervisorBlocked('JOB_JOURNAL_OWNER_CHANGED')
        self.pins.check()
        if (receipt.get('backend')!='TEST_DOUBLE' or receipt.get('recovery_allowed') is not False
                or receipt.get('native_windows_verified') is not False or receipt.get('storage_rollback_verified') is not False
                or not isinstance(receipt.get('session'),str) or not re.fullmatch('[a-f0-9]{32}',receipt.get('session',''))
                or self.session is not None and receipt['session']!=self.session):
            raise SupervisorBlocked('JOB_JOURNAL_SCOPE_INVALID')
        order=('INTENT','BOUND_SUSPENDED','READY','JOB_EMPTY_OBSERVED') if self.handshake else ('INTENT','BOUND_SUSPENDED','JOB_EMPTY_OBSERVED')
        if self.sequence>=len(order) or receipt.get('state')!=order[self.sequence]:raise SupervisorBlocked('JOB_JOURNAL_SEQUENCE_INVALID')
        value={'receipt':receipt,'sequence':self.sequence,'previous_sha256':self.previous}
        encoded=canonical(value)
        if len(encoded)>65536:raise SupervisorBlocked('JOB_JOURNAL_LIMIT')
        target=self.directory/(receipt['session']+'-'+str(self.sequence)+'.json')
        fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_NOFOLLOW',0),0o600)
        with os.fdopen(fd,'wb') as handle:
            handle.write(encoded);handle.flush();os.fsync(handle.fileno())
        directory_fd=os.open(self.directory,os.O_RDONLY|getattr(os,'O_DIRECTORY',0))
        try:os.fsync(directory_fd)
        finally:os.close(directory_fd)
        if owner_session(self.directory)!=self.owner_session:raise SupervisorBlocked('JOB_JOURNAL_OWNER_CHANGED')
        self.pins.bind(target.name,encoded)
        self.session=receipt['session'];self.sequence+=1;self.previous=sha(value)
