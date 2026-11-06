"""Process-local Linux descendant cleanup for one fixed trusted computation.

No cgroup, privileges or global settings. This is not hostile-code containment,
external-service cleanup, persistent storage evidence or recovery authorization.
"""
import ctypes
import os
from pathlib import Path
import signal
import sys
import time

WAIT_ALL=0x40000000 # Linux __WALL: clone and non-clone children


def _prctl(option,value):
    libc=ctypes.CDLL(None,use_errno=True)
    if libc.prctl(option,value,0,0,0)!=0:raise OSError(ctypes.get_errno(),'SUBREAPER_UNAVAILABLE')


def _check():
    state=ctypes.c_int()
    _prctl(37,ctypes.byref(state)) # PR_GET_CHILD_SUBREAPER
    if state.value!=1 or signal.getsignal(signal.SIGCHLD)!=signal.SIG_DFL:
        raise RuntimeError('SCOPE_REAPER_STATE_CHANGED')
    if len(list(Path('/proc/self/task').iterdir()))!=1:raise RuntimeError('SCOPE_NOT_SINGLE_THREADED')


def enable():
    if sys.platform!='linux' or not hasattr(os,'pidfd_open') or not hasattr(signal,'pidfd_send_signal'):
        raise RuntimeError('SCOPE_PLATFORM_UNAVAILABLE')
    if signal.getsignal(signal.SIGCHLD)!=signal.SIG_DFL:raise RuntimeError('SCOPE_SIGCHLD_NOT_DEFAULT')
    try:os.waitpid(-1,os.WNOHANG|WAIT_ALL)
    except ChildProcessError:pass
    else:raise RuntimeError('SCOPE_ALREADY_HAS_CHILDREN')
    _prctl(36,1) # PR_SET_CHILD_SUBREAPER: only this dedicated supervisor process
    _check()


def confirm_empty():
    """Fresh observation for an already quiescent trusted computation; never kill."""
    _check()
    try:os.waitpid(-1,os.WNOHANG|WAIT_ALL)
    except ChildProcessError:return True
    raise RuntimeError('SCOPE_NO_LONGER_EMPTY')


def _ppid(pid):
    return int(Path('/proc',str(pid),'stat').read_text().rsplit(')',1)[1].split()[1])


def reap_descendants(budget=3):
    """Only ECHILD proves this live, single-threaded supervisor has no children.

    /proc enumerates candidates, never grants exit proof. pidfds prevent recycled
    PID signalling; recheck parent identity after opening the descriptor.
    """
    _check();deadline=time.monotonic()+budget;reaped=[];signalled=set()
    while time.monotonic()<deadline:
        _check()
        try:pid,status=os.waitpid(-1,os.WNOHANG|WAIT_ALL)
        except ChildProcessError:
            return {'schema':'local-subreaper-cleanup-v1','supervisor_pid':os.getpid(),
                    'local_descendants_empty':True,'kernel_observation':'ECHILD',
                    'reaped':[{'pid':p,'wait_status':s} for p,s in reaped],
                    'signalled_pids':sorted(signalled),'tree_exit_proven':False,'recovery_allowed':False}
        if pid:reaped.append((pid,status));continue
        # Some kernels omit /proc/<pid>/task/<tid>/children; scan parent metadata.
        for path in Path('/proc').iterdir():
            if not path.name.isdecimal():continue
            target=int(path.name)
            try:parent=_ppid(target)
            except (FileNotFoundError,ProcessLookupError,PermissionError):continue
            if parent!=os.getpid():continue
            try:fd=os.pidfd_open(target)
            except ProcessLookupError:continue
            try:
                try:parent=_ppid(target)
                except (FileNotFoundError,ProcessLookupError):continue
                if parent!=os.getpid():continue
                try:signal.pidfd_send_signal(fd,signal.SIGKILL)
                except ProcessLookupError:continue
                signalled.add(target)
            finally:os.close(fd)
        time.sleep(.01)
    raise TimeoutError('SCOPE_DESCENDANTS_EXIT_UNCONFIRMED')
