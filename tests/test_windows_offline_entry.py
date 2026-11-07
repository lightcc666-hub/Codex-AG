import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import pytest
import hashlib

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('entry_readiness',ROOT/'scripts/first_use_readiness.py')
readiness=importlib.util.module_from_spec(spec);spec.loader.exec_module(readiness)


def test_offline_windows_probe_does_not_require_frontend_or_clock(tmp_path,monkeypatch):
    monkeypatch.setattr(sys,'platform','win32')
    monkeypatch.setattr(sys,'prefix',str(tmp_path/'.venv'))
    monkeypatch.setattr(readiness.metadata,'version',lambda _: '1.0')
    (tmp_path/'requirements.lock').write_text('fixture==1.0\n')
    (tmp_path/'scripts').mkdir()
    (tmp_path/'scripts/requirements-windows.lock').write_text('colorama==1.0\n')
    for name in ['.venv/Scripts/python.exe','scripts/offline-research.py','apps/api/offline_research.py']+[
            'examples/offline-research/'+n for n in ('sample.json','reference.json','license.txt','declaration.json','config.json')]:
        p=tmp_path/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('fixture')
    before=sorted(str(p) for p in tmp_path.rglob('*'))
    result=readiness.inspect_checkout(tmp_path,mode='offline-research')
    assert result['status']=='OFFLINE_RESEARCH_PREREQUISITES_PRESENT'
    assert not result['windows_native_verified'] and not result['live_enabled']
    assert not any(c['check'] in ('queue_clock','frontend_build') for c in result['checks'])
    assert before==sorted(str(p) for p in tmp_path.rglob('*'))
    (tmp_path/'examples/offline-research/license.txt').unlink()
    assert readiness.inspect_checkout(tmp_path,mode='offline-research')['status']=='BLOCKED'


@pytest.mark.parametrize('action',['start','backup','restore'])
def test_windows_workbench_guard_precedes_runtime_creation(tmp_path,action):
    root=tmp_path/'untouched'
    code="import runpy,sys,types;ns=runpy.run_path(%r);sys.argv=['manage.py',%r];ns['main'].__globals__['sys']=types.SimpleNamespace(platform='win32');ns['main']()" % (str(ROOT/'scripts/manage.py'),action)
    r=subprocess.run([sys.executable,'-c',code],env={**os.environ,'ASHARE_VAR_DIR':str(root)},capture_output=True,text=True,timeout=10)
    assert r.returncode!=0 and 'WINDOWS_WORKBENCH_NOT_VALIDATED' in r.stderr
    assert not root.exists()


def test_actual_offline_check_has_no_runtime_or_worker(tmp_path):
    r=subprocess.run([sys.executable,str(ROOT/'scripts/manage.py'),'check','--mode','offline-research'],
        cwd=tmp_path,env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'no-runtime')},capture_output=True,text=True,timeout=15)
    assert r.returncode==0,r.stdout+r.stderr
    assert 'OFFLINE_RESEARCH_PREREQUISITES_PRESENT' in r.stdout and 'frontend_build' not in r.stdout
    assert not (tmp_path/'no-runtime').exists()


def test_offline_mode_cannot_redirect_service_start(tmp_path):
    r=subprocess.run([sys.executable,str(ROOT/'scripts/manage.py'),'start','--mode','offline-research'],
        env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'no-runtime')},capture_output=True,text=True,timeout=10)
    assert r.returncode==2 and not (tmp_path/'no-runtime').exists()


def test_powershell_source_retains_pre_mutation_guards():
    # Static contract only; this is explicitly NOT PowerShell execution evidence.
    install=(ROOT/'scripts/install.ps1').read_text();start=(ROOT/'scripts/start.ps1').read_text()
    assert install.index("if ($Mode -eq 'Workbench')")<install.index('Set-Location')
    assert install.index("if (Test-Path -LiteralPath '.venv')")<install.index('py -3.12 -m venv')
    assert 'pnpm' not in install and 'scripts/install_locked_dependencies.py' in install
    assert start.index("if ($Mode -eq 'Workbench')")<start.index('Set-Location')
    assert start.index('GetUnresolvedProviderPathFromPSPath')<start.index('Set-Location')
    assert 'scripts/manage.py start' not in start


def test_offline_launcher_encoding_static_contract():
    # Windows PowerShell 5.1 reads BOM-less source using the ANSI code page.
    # Byte-level verification only; this does not execute PowerShell.
    raw=(ROOT/'scripts/start.ps1').read_bytes()
    assert raw.startswith(b'\xef\xbb\xbf')
    assert '完整工作台保持关闭' in raw.decode('utf-8-sig')


def test_offline_launcher_literal_path_static_contract():
    # Positional Set-Location uses wildcard semantics even for quoted strings.
    source=(ROOT/'scripts/start.ps1').read_text(encoding='utf-8-sig')
    assert "Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')" in source
    assert "Test-Path -LiteralPath '.venv\\Scripts\\python.exe'" in source
    assert source.rstrip().endswith('exit 0')
    assert 'Remove-Item' not in source and 'Set-ExecutionPolicy' not in source


def test_actual_python_cli_chinese_space_bracket_output(tmp_path):
    # Real Python entry on Linux, not a PowerShell or Windows filesystem test.
    directory=tmp_path/'中文 空格 [研究]';directory.mkdir()
    output=directory/'第一次 [报告].html'
    env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'no-runtime'),'PYTHONDONTWRITEBYTECODE':'1'}
    command=[sys.executable,str(ROOT/'scripts/offline-research.py'),'--example',
             '--format','html','--output',output.name,'--confirm-self-authored-research']
    result=subprocess.run(command,cwd=directory,env=env,capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stdout+result.stderr
    summary=json.loads(result.stdout.strip().splitlines()[-1])
    assert summary['sessions']==80 and summary['effective_forward_days']==0 and not summary['live_enabled']
    assert '自编合成' in output.read_text(encoding='utf-8')
    before=hashlib.sha256(output.read_bytes()).hexdigest()
    repeated=subprocess.run(command,cwd=directory,env=env,capture_output=True,text=True,timeout=20)
    assert repeated.returncode==2 and 'OUTPUT_EXISTS' in repeated.stdout
    assert hashlib.sha256(output.read_bytes()).hexdigest()==before
    assert not (tmp_path/'no-runtime').exists()


def test_installer_ignores_inherited_pip_sources_without_changing_parent(tmp_path):
    import importlib.util
    spec=importlib.util.spec_from_file_location('locked_install',ROOT/'scripts/install_locked_dependencies.py')
    helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
    config=tmp_path/'pip.conf';config.write_text('[global]\nextra-index-url = https://example.invalid/simple\nfind-links = /untrusted\n')
    original=dict(os.environ,PIP_EXTRA_INDEX_URL='https://example.invalid/simple',PIP_CONFIG_FILE=str(config),PIP_FIND_LINKS='/untrusted')
    isolated=helper.install_environment(original)
    assert original['PIP_CONFIG_FILE']==str(config) and original['PIP_EXTRA_INDEX_URL']
    assert {k:v for k,v in isolated.items() if k.upper().startswith('PIP_')}=={'PIP_CONFIG_FILE':os.devnull}
    code="from pip._internal.commands import create_command; import json; o,a=create_command('install').parse_args(['--index-url','https://pypi.org/simple']); print(json.dumps({'index':o.index_url,'extra':o.extra_index_urls,'links':o.find_links,'no_index':o.no_index}))"
    r=subprocess.run([sys.executable,'-c',code],env=isolated,capture_output=True,text=True,timeout=10)
    assert r.returncode==0,r.stderr
    assert json.loads(r.stdout)=={'index':'https://pypi.org/simple','extra':[],'links':[],'no_index':False}
