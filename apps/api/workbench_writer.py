"""Candidate process-lifetime writer exclusion for a trusted local runtime.

Kernel lock ownership is authoritative, never a PID file or wall-clock expiry.
The Windows primitive is not a native acceptance result or a runtime enablement.
"""
import os
from pathlib import Path
import stat
import uuid
import threading

_owners = {}

def require_owner(runtime):
    directory = Path(runtime).resolve()
    for candidate in (directory, *directory.parents):
        path = candidate / '.workbench-writer.lock'
        owner = _owners.get((os.getpid(), str(candidate)))
        if owner is None and not path.exists() and not path.is_symlink():
            continue
        if owner is None or owner.fd is None or owner.pid != os.getpid():
            raise WriterUnavailable('WORKBENCH_OWNER_REQUIRED')
        try:
            opened = os.fstat(owner.fd)
            named = path.stat(follow_symlinks=False)
            if not stat.S_ISREG(named.st_mode) or opened.st_nlink != 1 or (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
                raise WriterUnavailable('WORKBENCH_OWNER_CHANGED')
        except OSError:
            raise WriterUnavailable('WORKBENCH_OWNER_UNAVAILABLE') from None


def owner_session(runtime):
    """Current kernel-lock acquisition identity, not a boot ID or time source."""
    directory=Path(runtime).resolve()
    require_owner(directory)
    sessions=[]
    for candidate in (directory,*directory.parents):
        owner=_owners.get((os.getpid(),str(candidate)))
        if owner is not None:
            sessions.append(owner.session)
    # Multiple enclosing owners must all remain the same; no omission of a parent.
    return sessions or None


def _after_fork():
    for owner in list(_owners.values()):
        # A vanished parent thread may have held this Python mutex at fork.
        owner.storage_lock = threading.RLock()
        owner.close()
    _owners.clear()


if hasattr(os, 'register_at_fork'):
    os.register_at_fork(after_in_child=_after_fork)


class WriterUnavailable(RuntimeError):
    pass


class RuntimeWriter:
    def __init__(self, runtime):
        directory = Path(runtime).absolute()
        if directory.is_symlink():
            raise WriterUnavailable('WRITER_PATH_UNSAFE')
        require_owner(directory.parent)
        directory.mkdir(parents=True, exist_ok=True)
        self.pid = os.getpid()
        self.key = (self.pid, str(directory.resolve()))
        self.path = directory / '.workbench-writer.lock'
        self.fd = None
        self.storage_handles = {}
        self.storage_lock = threading.RLock()
        if not self.path.exists() and not self.path.is_symlink() and (any(directory.glob('*.sqlite')) or (directory/'auth_tokens.json').exists()):
            raise WriterUnavailable('WORKBENCH_ADOPTION_REQUIRES_OFFLINE_MIGRATION')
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
                from .windows_primitives import lock_file_descriptor
                self.native_lock = lock_file_descriptor(fd)
            else:
                raise WriterUnavailable('WRITER_PLATFORM_UNSUPPORTED')
            named = self.path.stat(follow_symlinks=False)
            if not stat.S_ISREG(named.st_mode) or (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
                raise WriterUnavailable('WRITER_PATH_CHANGED')
            self.session = uuid.uuid4().hex
            self.fd = fd
            _owners[self.key] = self
        except BaseException:
            os.close(fd)
            raise

    def pin_storage(self, path):
        """Retain file identity for this owner lifetime; never a rollback proof."""
        require_owner(path.parent)
        with self.storage_lock:
            key=str(path)
            fd=self.storage_handles.get(key)
            if fd is None:
                fd=os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0))
                self.storage_handles[key]=fd
            opened=os.fstat(fd);named=path.stat(follow_symlinks=False)
            if (not stat.S_ISREG(opened.st_mode) or not stat.S_ISREG(named.st_mode) or opened.st_nlink!=1 or named.st_nlink!=1
                    or (opened.st_dev,opened.st_ino)!=(named.st_dev,named.st_ino)):
                raise WriterUnavailable('WORKBENCH_STORAGE_IDENTITY_CHANGED')

    def close(self):
        if self.fd is not None:
            fd, self.fd = self.fd, None
            if _owners.get(self.key) is self:
                _owners.pop(self.key, None)
            # Closing the handle releases kernel ownership on normal shutdown/crash.
            # Never unlink the name: another process may already be waiting on it.
            with self.storage_lock:
                for storage_fd in self.storage_handles.values():os.close(storage_fd)
                self.storage_handles.clear()
            os.close(fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


from contextlib import contextmanager

@contextmanager
def owner_connection(path, **kwargs):
    """Maintenance SQL: check ownership before opening and before commit."""
    import sqlite3
    require_owner(Path(path).parent)
    connection = sqlite3.connect(path, factory=OwnerConnection, **kwargs)
    try:
        with connection:
            yield connection
            require_owner(Path(path).parent)
    finally:
        connection.close()


import sqlite3

class OwnerCursor(sqlite3.Cursor):
    def execute(self, *args, **kwargs):
        self.connection.check_owner()
        return super().execute(*args, **kwargs)

    def executemany(self, *args, **kwargs):
        self.connection.check_owner()
        return super().executemany(*args, **kwargs)

    def executescript(self, *args, **kwargs):
        self.connection.check_owner()
        return super().executescript(*args, **kwargs)


class OwnerConnection(sqlite3.Connection):
    def __init__(self, path, *args, **kwargs):
        self.in_memory = str(path)==':memory:'
        raw_path = Path(path).absolute()
        if any(parent.is_symlink() for parent in raw_path.parents):
            raise WriterUnavailable('WORKBENCH_STORAGE_PATH_UNSAFE')
        self.storage_path = raw_path.parent.resolve() / raw_path.name
        self.owner_directory = self.storage_path.parent
        if self.storage_path.is_symlink():
            raise WriterUnavailable('WORKBENCH_STORAGE_PATH_UNSAFE')
        self.opening_session = owner_session(self.owner_directory)
        self._pin_storage() if not self.in_memory and self.storage_path.exists() else None
        super().__init__(':memory:' if self.in_memory else str(self.storage_path), *args, **kwargs)
        try:self.check_owner()
        except BaseException:
            super().close()
            raise

    def _pin_storage(self):
        if self.in_memory:return
        for directory in (self.owner_directory,*self.owner_directory.parents):
            owner=_owners.get((os.getpid(),str(directory)))
            if owner is not None:owner.pin_storage(self.storage_path)

    def check_owner(self):
        if owner_session(self.owner_directory)!=self.opening_session:
            raise WriterUnavailable('WORKBENCH_CONNECTION_OWNER_CHANGED')
        self._pin_storage()

    def execute(self, *args, **kwargs):
        self.check_owner()
        return self.cursor().execute(*args, **kwargs)

    def executemany(self, *args, **kwargs):
        self.check_owner()
        return self.cursor().executemany(*args, **kwargs)

    def executescript(self, *args, **kwargs):
        self.check_owner()
        return self.cursor().executescript(*args, **kwargs)

    def cursor(self, factory=OwnerCursor):
        self.check_owner()
        if not issubclass(factory, OwnerCursor):
            raise WriterUnavailable('WORKBENCH_CURSOR_FACTORY_REJECTED')
        return super().cursor(factory)

    def commit(self):
        self.check_owner()
        return super().commit()

    def __exit__(self, kind, value, traceback):
        if kind is None:
            try:self.check_owner()
            except BaseException:
                self.rollback()
                raise
        return super().__exit__(kind, value, traceback)
