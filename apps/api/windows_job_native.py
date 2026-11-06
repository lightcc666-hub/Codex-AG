"""Unvalidated Win32 bindings; no product launcher uses this backend."""
import ctypes as C
from pathlib import PureWindowsPath
import subprocess
import sys
from .windows_security import path_chain

U=C.c_uint32;P=C.c_void_p;S=C.c_size_t
KILL_ON_CLOSE=0x2000

class NativeJobError(RuntimeError):pass
class BasicLimits(C.Structure):
    _fields_=[('user',C.c_int64),('job',C.c_int64),('flags',U),('min_ws',S),('max_ws',S),('active_limit',U),('affinity',S),('priority',U),('scheduling',U)]
class ExtendedLimits(C.Structure):
    _fields_=[('basic',BasicLimits),('io',C.c_uint64*6),('process_memory',S),('job_memory',S),('peak_process',S),('peak_job',S)]
class Accounting(C.Structure):
    _fields_=[('times',C.c_int64*4),('faults',U),('total',U),('active',U),('limit_terminated',U)]
class Startup(C.Structure):
    _fields_=[('cb',U),('reserved',C.c_wchar_p),('desktop',C.c_wchar_p),('title',C.c_wchar_p),
              ('x',U),('y',U),('xsize',U),('ysize',U),('xchars',U),('ychars',U),('fill',U),('flags',U),
              ('show',C.c_uint16),('reserved_size',C.c_uint16),('reserved_bytes',P),('stdin',P),('stdout',P),('stderr',P)]
class ProcessInfo(C.Structure):
    _fields_=[('process',P),('thread',P),('pid',U),('tid',U)]
class FileTime(C.Structure):
    _fields_=[('low',U),('high',U)]


def validate_spec(executable,args,cwd,env):
    path_chain(executable);path_chain(cwd)
    if not isinstance(args,(list,tuple)) or any(not isinstance(x,str) or '\0' in x for x in args):raise NativeJobError('JOB_COMMAND_INVALID')
    if not executable.lower().endswith('.exe'):raise NativeJobError('JOB_EXECUTABLE_INVALID')
    if not isinstance(env,dict) or any(not isinstance(k,str) or not k or '=' in k or '\0' in k or not isinstance(v,str) or '\0' in v for k,v in env.items()):raise NativeJobError('JOB_ENVIRONMENT_INVALID')
    if len({k.upper() for k in env})!=len(env):raise NativeJobError('JOB_ENVIRONMENT_AMBIGUOUS')
    command=subprocess.list2cmdline([executable,*args])
    block='\0'.join(k+'='+env[k] for k in sorted(env,key=str.upper))+'\0\0'
    if len(command)>32766 or len(block)>32767:raise NativeJobError('JOB_INPUT_TOO_LARGE')
    return command,block


class NativeJobApi:
    backend_kind='NATIVE_UNVALIDATED'
    def __init__(self):
        if sys.platform!='win32':raise NativeJobError('WINDOWS_NATIVE_PLATFORM_REQUIRED')
        self.kernel=C.WinDLL('kernel32',use_last_error=True)
        def bind(name,args,result):
            f=getattr(self.kernel,name);f.argtypes=args;f.restype=result;return f
        self.create_job_fn=bind('CreateJobObjectW',[P,C.c_wchar_p],P)
        self.set_job=bind('SetInformationJobObject',[P,C.c_int,P,U],C.c_int)
        self.query=bind('QueryInformationJobObject',[P,C.c_int,P,U,C.POINTER(U)],C.c_int)
        self.create=bind('CreateProcessW',[C.c_wchar_p,C.c_wchar_p,P,P,C.c_int,U,P,C.c_wchar_p,C.POINTER(Startup),C.POINTER(ProcessInfo)],C.c_int)
        self.assign_fn=bind('AssignProcessToJobObject',[P,P],C.c_int)
        self.member_fn=bind('IsProcessInJob',[P,P,C.POINTER(C.c_int)],C.c_int)
        self.resume_fn=bind('ResumeThread',[P],U)
        self.terminate_job_fn=bind('TerminateJobObject',[P,U],C.c_int)
        self.terminate_process_fn=bind('TerminateProcess',[P,U],C.c_int)
        self.close_fn=bind('CloseHandle',[P],C.c_int)
        self.flags_fn=bind('GetHandleInformation',[P,C.POINTER(U)],C.c_int)
        self.wait_fn=bind('WaitForSingleObject',[P,U],U)
        self.exit_fn=bind('GetExitCodeProcess',[P,C.POINTER(U)],C.c_int)
        self.times_fn=bind('GetProcessTimes',[P,C.POINTER(FileTime),C.POINTER(FileTime),C.POINTER(FileTime),C.POINTER(FileTime)],C.c_int)
    def _ok(self,value):
        if not value:raise NativeJobError('WINDOWS_JOB_CALL_FAILED')
        return value
    def noninherited(self,handle):
        flags=U();self._ok(self.flags_fn(handle,C.byref(flags)))
        if flags.value&1:raise NativeJobError('WINDOWS_JOB_HANDLE_INHERITABLE')
    def create_job(self):
        # Transfer ownership immediately; configure verifies inheritance before
        # any child exists, so cleanup never loses an unreturned handle.
        return self._ok(self.create_job_fn(None,None))
    def configure(self,job):
        value=ExtendedLimits();value.basic.flags=KILL_ON_CLOSE
        self._ok(self.set_job(job,9,C.byref(value),C.sizeof(value)))
        self.verify_config(job)
    def verify_config(self,job):
        value=ExtendedLimits();self._ok(self.query(job,9,C.byref(value),C.sizeof(value),None))
        if value.basic.flags!=KILL_ON_CLOSE:raise NativeJobError('WINDOWS_JOB_LIMITS_UNSAFE')
        self.noninherited(job)
    def create_suspended(self,executable,args,cwd,env):
        command,block=validate_spec(executable,args,cwd,env)
        si=Startup();si.cb=C.sizeof(si);pi=ProcessInfo()
        cmd=C.create_unicode_buffer(command);environment=C.create_unicode_buffer(block)
        self._ok(self.create(executable,cmd,None,None,False,0x4|0x400,environment,cwd,C.byref(si),C.byref(pi)))
        # Return handles immediately so supervisor cleanup owns every failure path.
        return {'process':pi.process,'thread':pi.thread,'pid':pi.pid,'tid':pi.tid}
    def identity(self,child):
        self.noninherited(child['process']);self.noninherited(child['thread'])
        times=[FileTime() for _ in range(4)]
        self._ok(self.times_fn(child['process'],*(C.byref(t) for t in times)))
        return {'pid':child['pid'],'created_filetime':str((times[0].high<<32)|times[0].low)}
    def assign(self,job,child):self._ok(self.assign_fn(job,child['process']))
    def member(self,job,child):
        result=C.c_int();self._ok(self.member_fn(child['process'],job,C.byref(result)))
        return bool(result.value)
    def resume(self,child):return int(self.resume_fn(child['thread']))
    def accounting(self,job):
        value=Accounting();self._ok(self.query(job,1,C.byref(value),C.sizeof(value),None))
        return {'total':value.total,'active':value.active,'limit_terminated':value.limit_terminated}
    def root_exit(self,child):
        wait=self.wait_fn(child['process'],0)
        if wait==258:return None
        if wait!=0:raise NativeJobError('WINDOWS_PROCESS_WAIT_FAILED')
        code=U();self._ok(self.exit_fn(child['process'],C.byref(code)));return code.value
    def terminate_job(self,job):self._ok(self.terminate_job_fn(job,1))
    def terminate_root(self,child):self._ok(self.terminate_process_fn(child['process'],1))
    def close(self,handle):self._ok(self.close_fn(handle))
