"""External validation-only storage router; no product test selection or result changes.
Uses two new, retained pytest directories, and the original TempPathFactory.mktemp.
Repeated basename allocations stay on one filesystem to retain uniqueness semantics.
"""
import datetime
import json
import os
from pathlib import Path
import shutil
import threading
import pytest
from _pytest.tmpdir import TempPathFactory

GIB = 1024 ** 3

class Router:
    def __init__(self, primary, secondary, journal, floor_bytes=int(.5 * GIB), usage=shutil.disk_usage):
        self.factories = (primary, secondary)
        self.methods = tuple(f.mktemp for f in self.factories)
        self.roots = tuple(f.getbasetemp() for f in self.factories)
        self.journal = Path(journal)
        self.floor_bytes = floor_bytes
        self.usage = usage
        self.bindings = {}
        self.lock = threading.RLock()

    def mktemp(self, basename, numbered=True):
        with self.lock:
            # Same normalization / traversal protection as the unmodified factory.
            name = self.factories[0]._ensure_relative_to_basetemp(basename)
            before = [self.usage(p).free for p in self.roots]
            index = self.bindings.get(name)
            if index is None:
                index = max(range(2), key=lambda i: before[i])
            if min(before) < self.floor_bytes:
                raise OSError('CONT46 retained-storage reserve below 0.5 GiB; preserve state and diagnose')
            path = self.methods[index](name, numbered=numbered)
            self.bindings[name] = index
            with self.journal.open('a') as f:
                f.write(json.dumps({'at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    'basename': name, 'numbered': numbered, 'root_index': index,
                    'path': str(path), 'free_before': before,
                    'free_after': [self.usage(p).free for p in self.roots]}) + '\n')
            return path

@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    secondary_path = os.environ.get('CONT46_SECONDARY_TEMP')
    journal = os.environ.get('CONT46_TEMP_JOURNAL')
    if not secondary_path or not journal:
        raise pytest.UsageError('CONT46 storage router requires explicit new secondary path and journal')
    primary = config._tmp_path_factory
    if primary._given_basetemp is None or (primary._given_basetemp.exists() or primary._given_basetemp.is_symlink()):
        raise pytest.UsageError('CONT46 primary basetemp must be explicit and not exist; never erase prior evidence')
    secondary_path = Path(secondary_path).absolute()
    if secondary_path.exists() or secondary_path.is_symlink() or Path(journal).exists():
        raise pytest.UsageError('CONT46 secondary path and journal must not exist; never replace prior evidence')
    if primary._retention_policy != 'all':
        raise pytest.UsageError('CONT46 requires tmp_path_retention_policy=all')
    secondary_path.mkdir(parents=True, mode=0o700)
    secondary = TempPathFactory(given_basetemp=secondary_path, retention_count=3,
        retention_policy='all', trace=primary._trace, basetemp=secondary_path.resolve(), _ispytest=True)
    router = Router(primary, secondary, journal)
    primary.mktemp = router.mktemp
    config._cont46_storage_router = router
