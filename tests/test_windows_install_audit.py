"""Installation command-contract tests; no pip install or Windows execution."""
import importlib.util
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace
import pytest
from packaging.requirements import Requirement

ROOT=Path(__file__).resolve().parents[1]


def module():
    spec=importlib.util.spec_from_file_location('install_audit',ROOT/'scripts/install_locked_dependencies.py')
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value


def test_real_pytest_metadata_requires_additional_windows_lock():
    windows=[Requirement(line) for line in metadata.requires('pytest')]
    required=[r.name.lower() for r in windows if r.marker and r.marker.evaluate({'sys_platform':'win32','extra':''})]
    assert 'colorama' in required
    assert 'colorama==' not in (ROOT/'requirements.lock').read_text().lower()
    assert (ROOT/'scripts/requirements-windows.lock').read_text().strip()=='colorama==0.4.6'


@pytest.mark.parametrize('platform', ['linux','win32'])
@pytest.mark.parametrize('codes,expected', [([0,0],0),([17],17),([0,23],23)])
def test_literal_paths_pinned_commands_and_failure_propagation(tmp_path,monkeypatch,platform,codes,expected):
    helper=module();root=tmp_path/'中文 空格 [研究]';(root/'scripts').mkdir(parents=True)
    (root/'.venv').mkdir();(root/'requirements.lock').write_text('fixture==1.0\n')
    (root/'scripts/requirements-windows.lock').write_text('colorama==0.4.6\n')
    marker=root/'用户报告.html';marker.write_text('KEEP');calls=[]
    monkeypatch.setattr(helper,'__file__',str(root/'scripts/install_locked_dependencies.py'))
    monkeypatch.setattr(helper,'sys',SimpleNamespace(prefix=str(root/'.venv'),platform=platform,executable=str(root/'.venv/Scripts/python.exe')))
    def execute(command,**kwargs):
        calls.append((command,kwargs));return SimpleNamespace(returncode=codes[len(calls)-1])
    monkeypatch.setattr(helper.subprocess,'run',execute)
    before={str(p):p.read_bytes() for p in root.rglob('*') if p.is_file()}
    assert helper.main()==expected
    assert len(calls)==len(codes)
    command,options=calls[0]
    assert '--only-binary=:all:' in command and '--no-deps' in command and command[command.index('--index-url')+1]=='https://pypi.org/simple'
    assert command[command.index('-r')+1]==str(root/'requirements.lock')
    assert (str(root/'scripts/requirements-windows.lock') in command)==(platform=='win32')
    assert options['cwd']==root
    if len(calls)==2:assert calls[1][0][-1]=='check'
    assert before=={str(p):p.read_bytes() for p in root.rglob('*') if p.is_file()}


@pytest.mark.parametrize('fault',['missing_windows_lock','bad_lock','duplicate','outside_venv'])
def test_invalid_environment_or_lock_never_invokes_installer(tmp_path,monkeypatch,fault):
    helper=module();(tmp_path/'scripts').mkdir();(tmp_path/'.venv').mkdir()
    (tmp_path/'requirements.lock').write_text('fixture==1.0\n')
    if fault!='missing_windows_lock':(tmp_path/'scripts/requirements-windows.lock').write_text('colorama==0.4.6\n')
    if fault=='bad_lock':(tmp_path/'requirements.lock').write_text('fixture>=1\n')
    if fault=='duplicate':(tmp_path/'scripts/requirements-windows.lock').write_text('Fixture==2\n')
    monkeypatch.setattr(helper,'__file__',str(tmp_path/'scripts/install_locked_dependencies.py'))
    monkeypatch.setattr(helper,'sys',SimpleNamespace(prefix=str(tmp_path/('outside' if fault=='outside_venv' else '.venv')),platform='win32',executable='not-executed'))
    monkeypatch.setattr(helper.subprocess,'run',lambda *a,**kw:pytest.fail('must not install'))
    with pytest.raises((SystemExit,OSError)):helper.main()


def test_powershell_literal_paths_utf8_bom_and_no_delete_contract():
    raw=(ROOT/'scripts/install.ps1').read_bytes()
    assert raw.startswith(b'\xef\xbb\xbf') # Windows PowerShell 5.1 source decoding
    source=raw.decode('utf-8-sig')
    assert "Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')" in source
    assert source.index("if (Test-Path -LiteralPath '.venv')") < source.index('py -3.12 -m venv')
    assert 'Remove-Item' not in source and 'Set-ExecutionPolicy' not in source
    assert source.rstrip().endswith('exit 0')


@pytest.mark.parametrize('content',['','# only comment\n','Fixture==2.0\n'])
def test_windows_readiness_rejects_empty_or_duplicate_supplement(tmp_path,monkeypatch,content):
    from test_windows_offline_entry import readiness
    monkeypatch.setattr(readiness.sys,'platform','win32')
    monkeypatch.setattr(readiness.sys,'prefix',str(tmp_path/'.venv'))
    (tmp_path/'scripts').mkdir();(tmp_path/'requirements.lock').write_text('fixture==1.0\n')
    (tmp_path/'scripts/requirements-windows.lock').write_text(content)
    monkeypatch.setattr(readiness.metadata,'version',lambda _: '1.0')
    result=readiness.inspect_checkout(tmp_path,mode='offline-research')
    check=next(c for c in result['checks'] if c['check']=='python_dependencies')
    assert check['status']=='BLOCKED' and check['detail']=='依赖锁缺失或格式不支持'
