"""Candidate process-lifetime writer exclusion for a trusted local runtime.

Kernel lock ownership is authoritative, never a PID file or wall-clock expiry.
The Windows primitive is not a native acceptance result or a runtime enablement.
"""
import os
from pathlib import Path
import stat


class WriterUnavailable(RuntimeError):
    pass


class RuntimeWriter:
    def __init__(self, runtime):
        directory = Path(runtime).absolute()
        if directory.is_symlink():
            raise WriterUnavailable('WRITER_PATH_UNSAFE')
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / '.workbench-writer.lock'
        self.fd = None
        if self.path.is_symlink():
            raise WriterUnavailable('WRITER_PATH_UNSAFE')
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        try:
            opened = os.fstat(fd)
            if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1:
                raise WriterUnavailable('WRITER_PATH_UNSAFE')
            if os.name == 'posix':
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            elif os.name == 'nt':
                import msvcrt
                # Lock a fixed byte, including on a new empty file. Never truncate.
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                raise WriterUnavailable('WRITER_PLATFORM_UNSUPPORTED')
            named = self.path.stat(follow_symlinks=False)
            if not stat.S_ISREG(named.st_mode) or (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
                raise WriterUnavailable('WRITER_PATH_CHANGED')
            self.fd = fd
        except BaseException:
            os.close(fd)
            raise

    def close(self):
        if self.fd is not None:
            fd, self.fd = self.fd, None
            # Closing the handle releases kernel ownership on normal shutdown/crash.
            # Never unlink the name: another process may already be waiting on it.
            os.close(fd)
