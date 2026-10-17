"""Require a new pytest temp root and retain every pytest tmp_path."""
from pathlib import Path
import pytest,os,tempfile,shutil,json,uuid,stat
_original_cleanup=tempfile.TemporaryDirectory.cleanup
def preserved_cleanup(self):
    root=os.environ.get('CONT52_RUNTIME')
    source=Path(self.name)
    if root and source.exists() and source.resolve().is_relative_to(Path(root).resolve()):
        target=Path(root)/'temporary-directory-retained'/uuid.uuid4().hex
        sockets=[]
        def ignore(directory,names):
            skipped=[]
            for name in names:
                path=Path(directory)/name
                if stat.S_ISSOCK(path.lstat().st_mode):skipped.append(name);sockets.append(str(path))
            return skipped
        shutil.copytree(source,target,symlinks=True,copy_function=shutil.copy2,ignore=ignore)
        with (Path(root)/'temporary-directory-retained.jsonl').open('a') as stream:
            stream.write(json.dumps({'original':str(source),'retained':str(target),'sockets_not_restorable':sockets,'scope':'parent-process explicit cleanup only; finalizers and subprocesses not hooked'})+'\n')
    return _original_cleanup(self)
@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    factory=config._tmp_path_factory
    root=factory._given_basetemp
    if root is None or root.exists() or root.is_symlink():raise pytest.UsageError('CONT52 needs a nonexistent explicit basetemp')
    if factory._retention_policy!='all':raise pytest.UsageError('CONT52 requires retention all')
    if not Path(root).resolve().is_relative_to(Path('/workspace')):raise pytest.UsageError('Temp root must be workspace')
    tempfile.TemporaryDirectory.cleanup=preserved_cleanup
