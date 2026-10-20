"""Retain the three legacy unittest temporary trees in the final CONT55 run."""
import os
from pathlib import Path
import tempfile


def TemporaryDirectory():
    if os.environ.get('CONT55_RECOVERY_ROOT') is None:
        return tempfile.TemporaryDirectory()
    expected = Path('/workspace/cont55-runs/candidate-1/backend/tmp')
    if os.environ.get('TMPDIR') != str(expected) or any(p.is_symlink() for p in (expected, *expected.parents)):
        raise ValueError('Final legacy temporary fixtures require exact safe backend TMPDIR')
    class RetainedDirectory:
        def __init__(self):
            self.name = tempfile.mkdtemp(prefix='retained-legacy-', dir=expected)
        def __enter__(self):
            return self.name
        def __exit__(self, *args):
            return False
        def cleanup(self):
            # Deliberately retain only this newly created test tree, including failures.
            pass
    return RetainedDirectory()
