"""User entrypoint checks without server/database/credential side effects."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('first_use_readiness',ROOT/'scripts/first_use_readiness.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def checkout(tmp_path,monkeypatch):
    venv=tmp_path/'.venv';binary=venv/('Scripts/python.exe' if sys.platform=='win32' else 'bin/python')
    binary.parent.mkdir(parents=True);binary.write_text('fixture only')
    monkeypatch.setattr(sys,'prefix',str(venv))
    (tmp_path/'requirements.lock').write_text('fastapi==0.115.12\n')
    dist=tmp_path/'apps/web/dist';(dist/'assets').mkdir(parents=True)
    (dist/'index.html').write_text('fixture')
    (dist/'assets/app.js').write_text('fixture')
    return tmp_path


def test_complete_prerequisites_probe_does_not_initialize_runtime(tmp_path,monkeypatch):
    root=checkout(tmp_path,monkeypatch)
    monkeypatch.setattr(module.metadata,'version',lambda _: '0.115.12')
    from apps.api import queue_clock
    monkeypatch.setattr(queue_clock,'sample',lambda: {'do_not_export':'machine identity'})
    before=sorted(str(p) for p in root.rglob('*'))
    r=module.inspect_checkout(root)
    assert r['status']=='LOCAL_PREREQUISITES_PRESENT'
    assert sorted(str(p) for p in root.rglob('*'))==before
    assert 'machine identity' not in json.dumps(r)
    assert r['live_enabled'] is False


def test_missing_dependencies_does_not_attempt_clock_import_probe(tmp_path,monkeypatch):
    root=checkout(tmp_path,monkeypatch)
    def missing(_):raise module.metadata.PackageNotFoundError
    monkeypatch.setattr(module.metadata,'version',missing)
    from apps.api import queue_clock
    monkeypatch.setattr(queue_clock,'sample',lambda: (_ for _ in ()).throw(AssertionError('must not probe')))
    r=module.inspect_checkout(root)
    assert r['status']=='BLOCKED' and not r['next_steps']
    assert next(c for c in r['checks'] if c['check']=='python_dependencies')['detail'][0]['installed'] is None


def test_windows_adapter_rejection_is_actionable_not_bypassed(tmp_path,monkeypatch):
    root=checkout(tmp_path,monkeypatch)
    monkeypatch.setattr(module.metadata,'version',lambda _: '0.115.12')
    from apps.api import queue_clock
    def unsupported():raise queue_clock.ClockFault('QUEUE_CLOCK_UNSUPPORTED_PLATFORM')
    monkeypatch.setattr(queue_clock,'sample',unsupported)
    r=module.inspect_checkout(root)
    assert r['status']=='BLOCKED'
    assert r['checks'][-1]['detail']=='QUEUE_CLOCK_UNSUPPORTED_PLATFORM'
    assert 'Windows' in r['checks'][-1]['next_step']


def test_missing_assets_or_lock_fail_closed(tmp_path):
    r=module.inspect_checkout(tmp_path)
    assert r['status']=='BLOCKED'
    assert all(c['status']=='BLOCKED' for c in r['checks'] if c['check']!='python')


def test_manage_check_real_cli_has_no_runtime_side_effects(tmp_path):
    target=tmp_path/'must-not-create'
    env={**os.environ,'ASHARE_VAR_DIR':str(target),'PYTHONDONTWRITEBYTECODE':'1'}
    r=subprocess.run([sys.executable,str(ROOT/'scripts/manage.py'),'check'],cwd=tmp_path,
        env=env,capture_output=True,text=True,timeout=15)
    assert r.returncode in (0,2),r.stderr
    assert '首次使用检查' in r.stdout and 'queue_clock' in r.stdout
    assert not target.exists()
    assert 'Bearer' not in r.stdout


def test_named_js_directory_is_not_a_build(tmp_path,monkeypatch):
    root=checkout(tmp_path,monkeypatch)
    file=root/'apps/web/dist/assets/app.js';file.unlink();file.mkdir()
    r=module.inspect_checkout(root)
    assert next(c for c in r['checks'] if c['check']=='frontend_build')['status']=='BLOCKED'
