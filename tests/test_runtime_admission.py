"""Entrypoint checks with platform substitution, not native Windows evidence."""
import os
from pathlib import Path
import subprocess
import sys
import pytest
ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('entry',["import apps.api.main", "from apps.api.guarded_workbench import create_app;create_app()", "from services.worker.main import main;main()"])
@pytest.mark.parametrize('existing',[False,True])
def test_all_production_entries_reject_before_storage_or_business(tmp_path,entry,existing):
    runtime=tmp_path/'runtime'
    if existing:
        runtime.mkdir();(runtime/'untouched.txt').write_text('synthetic old data must not change')
    before={str(p.relative_to(tmp_path)):p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    # Patch only the policy module, never Linux stdlib's global sys.platform.
    code="import types;import apps.api.runtime_admission as a;a.sys=types.SimpleNamespace(platform='win32');"+entry
    r=subprocess.run([sys.executable,'-c',code],cwd=ROOT,env={**os.environ,'ASHARE_VAR_DIR':str(runtime),'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=15)
    assert r.returncode!=0 and 'WINDOWS_WORKBENCH_NOT_VALIDATED' in r.stderr
    after={str(p.relative_to(tmp_path)):p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    assert before==after and runtime.exists()==existing


def test_no_environment_switch_can_enable_candidate(monkeypatch):
    import types
    from apps.api import runtime_admission as a
    monkeypatch.setattr(a,'sys',types.SimpleNamespace(platform='win32'))
    monkeypatch.setenv('ASHARE_JOB_CANDIDATE','1')
    monkeypatch.setenv('ASHARE_ALLOW_WINDOWS','1')
    with pytest.raises(RuntimeError,match='WINDOWS_WORKBENCH_NOT_VALIDATED'):a.require_workbench_platform()
