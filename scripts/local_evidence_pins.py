"""Current-process continuity only. Never proves durable storage or rollback absence."""
import hashlib
import os
import stat
import sys
from apps.api.release_runtime import safe_directory
from apps.api.workbench_writer import owner_session


class EvidenceChanged(RuntimeError):
    pass


class LocalEvidencePins:
    def __init__(self, directory, *, max_files=4):
        if sys.platform != 'linux':
            raise EvidenceChanged('EVIDENCE_NATIVE_PERSISTENCE_UNVERIFIED')
        if type(max_files) is not int or max_files not in (4, 5):
            raise EvidenceChanged('EVIDENCE_FILE_LIMIT_INVALID')
        self.max_files = max_files
        self.pid = os.getpid()
        self.directory = safe_directory(directory)
        self.owner = owner_session(self.directory)
        self.files = {}
        self.fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        self.check()

    def check(self):
        if os.getpid() != self.pid or self.fd is None:
            raise EvidenceChanged('EVIDENCE_SESSION_UNAVAILABLE')
        safe_directory(self.directory)
        if owner_session(self.directory) != self.owner:
            raise EvidenceChanged('EVIDENCE_OWNER_CHANGED')
        opened = os.fstat(self.fd)
        named = self.directory.stat(follow_symlinks=False)
        if not stat.S_ISDIR(named.st_mode) or (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
            raise EvidenceChanged('EVIDENCE_DIRECTORY_CHANGED')
        for name, (fd, digest) in self.files.items():
            self._verify(name, fd, digest)

    def _verify(self, name, fd, digest):
        before = os.fstat(fd)
        named = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
        if (not stat.S_ISREG(before.st_mode) or not stat.S_ISREG(named.st_mode)
                or before.st_nlink != 1 or named.st_nlink != 1
                or (before.st_dev, before.st_ino) != (named.st_dev, named.st_ino)
                or before.st_size > 65536):
            raise EvidenceChanged('EVIDENCE_FILE_CHANGED')
        content = os.pread(fd, 65537, 0)
        after = os.fstat(fd)
        if (hashlib.sha256(content).hexdigest() != digest
                or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) !=
                   (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
            raise EvidenceChanged('EVIDENCE_CONTENT_CHANGED')

    def bind(self, name, content):
        self.check()
        if '/' in name or '\\' in name or name in ('', '.', '..') or name in self.files or len(self.files) >= self.max_files:
            raise EvidenceChanged('EVIDENCE_BINDING_INVALID')
        if len(content) > 65536:
            raise EvidenceChanged('EVIDENCE_SIZE_LIMIT')
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        try:
            digest = hashlib.sha256(content).hexdigest()
            self._verify(name, fd, digest)
            self.files[name] = (fd, digest)
        except BaseException:
            os.close(fd)
            raise
        self.check()

    def close(self):
        for name, (fd, _) in list(self.files.items()):
            os.close(fd)
            del self.files[name]
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __del__(self):
        try:
            self.close()
        except (OSError, AttributeError):
            pass
