"""Independent platform gate checks, Linux-only simulation, no running service."""
import os
from pathlib import Path
import subprocess
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('platform', ['darwin','freebsd14','win32'])
def test_cached_app_factory_rechecks_platform(tmp_path, platform):
    source='''
import os, types
from pathlib import Path
import apps.api.main as main
from apps.api import runtime_admission as policy
policy.sys=types.SimpleNamespace(platform=PLATFORM)
target=Path(os.environ['ASHARE_VAR_DIR']).parent/'must-not-exist'
try:main.create_app(target)
except RuntimeError as e:assert str(e)=='WINDOWS_WORKBENCH_NOT_VALIDATED'
else:raise AssertionError('cached factory admitted non-Linux')
assert not target.exists()
'''.replace('PLATFORM',repr(platform))
    p=subprocess.run([sys.executable,'-c',source],cwd=ROOT,
        env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'initial-linux-runtime'),'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=20)
    assert p.returncode==0,p.stderr


def test_worker_gate_precedes_gate_pipe_and_http_client(monkeypatch,tmp_path):
    import types
    import apps.api.runtime_admission as policy
    import services.worker.main as worker
    monkeypatch.setattr(policy,'sys',types.SimpleNamespace(platform='win32'))
    monkeypatch.setenv('ASHARE_VAR_DIR',str(tmp_path/'untouched'))
    monkeypatch.setenv('ASHARE_PREEXEC_NONCE','would-wait-for-stdin')
    monkeypatch.setenv('ASHARE_WORKER_TOKEN','synthetic-not-a-real-token')
    monkeypatch.setattr(worker.httpx,'Client',lambda **kw:pytest.fail('constructed HTTP client'))
    with pytest.raises(RuntimeError,match='WINDOWS_WORKBENCH_NOT_VALIDATED'):worker.main()
    assert not (tmp_path/'untouched').exists()
