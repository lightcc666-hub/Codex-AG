"""Documented Win32 primitives, not a validated Windows queue provider.

No inferred boot identity; samples are diagnostic and cannot be queue leases.
"""
import ctypes
import sys
import time


class WindowsPrimitiveUnavailable(RuntimeError):
    pass


def _kernel():
    if sys.platform != 'win32':
        raise WindowsPrimitiveUnavailable('WINDOWS_NATIVE_PLATFORM_REQUIRED')
    return ctypes.WinDLL('kernel32', use_last_error=True)


class Overlapped(ctypes.Structure):
    _fields_ = [('Internal',ctypes.c_size_t),('InternalHigh',ctypes.c_size_t),
                ('Offset',ctypes.c_uint32),('OffsetHigh',ctypes.c_uint32),('hEvent',ctypes.c_void_p)]


def lock_file_descriptor(fd):
    kernel = _kernel()
    import msvcrt
    handle = msvcrt.get_osfhandle(fd)
    if handle == -1:
        raise WindowsPrimitiveUnavailable('WINDOWS_INVALID_FILE_HANDLE')
    lock = kernel.LockFileEx
    lock.argtypes = [ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint32,
                     ctypes.c_uint32,ctypes.c_uint32,ctypes.POINTER(Overlapped)]
    lock.restype = ctypes.c_int
    overlapped = Overlapped()
    if not lock(handle, 0x1 | 0x2, 0, 1, 0, ctypes.byref(overlapped)):
        raise ctypes.WinError(ctypes.get_last_error())
    # Descriptor owner retains this structure until closing its file handle.
    return overlapped


def _diagnostic_sample(tick_ms, wall_ns):
    before = tick_ms();wall = wall_ns();after = tick_ms()
    if any(type(v) is not int or v < 0 for v in (before,wall,after)) or after < before:
        raise WindowsPrimitiveUnavailable('WINDOWS_CLOCK_INVALID')
    if after-before > 1000:
        raise WindowsPrimitiveUnavailable('WINDOWS_CLOCK_UNCERTAIN')
    return {'schema_version':'windows-clock-diagnostic-v1','clock_kind':'GET_TICK_COUNT_64',
            'mono_ns':((before+after)*1_000_000)//2,'wall_ns':wall,
            'sampling_span_ns':(after-before)*1_000_000,
            'domain_status':'UNVERIFIED','queue_usable':False}


def read_clock_diagnostic():
    kernel = _kernel()
    tick = kernel.GetTickCount64
    tick.argtypes = []
    tick.restype = ctypes.c_uint64
    return _diagnostic_sample(tick, time.time_ns)
