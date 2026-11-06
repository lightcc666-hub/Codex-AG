"""Linux direct-root parent lifetime binding, never process-tree containment."""
import ctypes as C
import os
import signal
import sys


def arm_parent_death(expected_pid):
    if sys.platform!='linux' or os.getppid()!=expected_pid:
        raise RuntimeError('PARENT_LIFETIME_UNVERIFIED')
    libc=C.CDLL(None,use_errno=True)
    prctl=libc.prctl
    prctl.argtypes=[C.c_int,C.c_ulong,C.c_ulong,C.c_ulong,C.c_ulong]
    prctl.restype=C.c_int
    observed=C.c_int()
    if prctl(1,signal.SIGKILL,0,0,0)!=0 or prctl(2,C.addressof(observed),0,0,0)!=0:
        raise RuntimeError('PARENT_LIFETIME_UNAVAILABLE')
    if observed.value!=signal.SIGKILL or os.getppid()!=expected_pid:
        raise RuntimeError('PARENT_LIFETIME_UNVERIFIED')
