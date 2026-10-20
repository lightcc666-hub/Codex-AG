"""Opt-in temporary paths for NEW CONT54 tests only; never patch old tests.
Explicit cleanup/finalizer retains the directory in place (no copy). Product-owned
synthetic backup/restore/delete operations still run normally and are not patched.
"""
import os,tempfile
from pathlib import Path

class TemporaryDirectory(tempfile.TemporaryDirectory):
    def __init__(self,*args,**kwargs):
        base=Path(kwargs.get('dir') or os.environ['TMPDIR'])
        if base.is_symlink() or not base.resolve().is_relative_to('/workspace/cont54-runs'):raise ValueError('New CONT54 temporary files must remain in approved runtime')
        kwargs['dir']=str(base);super().__init__(*args,**kwargs)
        self._finalizer.detach()
    def cleanup(self):
        # Retain this newly created test-owned directory, including failed content.
        self._finalizer.detach()

def recovery_path(relative):
    root=Path(os.environ['CONT54_RECOVERY_ROOT'])
    if root.is_symlink() or not root.resolve().is_relative_to('/workspace/cont54-runs') or root.name!='specialized-recovery':raise ValueError('Reviewed specialized recovery root required')
    path=root/relative
    if Path(relative).is_absolute() or '..' in Path(relative).parts or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):raise ValueError('Recovery path escapes authorized synthetic subtree')
    return path
