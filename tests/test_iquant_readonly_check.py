"""No Windows/SDK access. Native functions/paths are explicit test doubles."""
import ctypes
from datetime import datetime,timezone
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

SOURCE=Path(__file__).resolve().parents[1]/'scripts/iquant_readonly_check.py'
spec=importlib.util.spec_from_file_location('iquant_local_only',SOURCE);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class Function:
    def __init__(self,fn):self.fn=fn
    def __call__(self,*args):return self.fn(*args)

@pytest.fixture
def native(monkeypatch):
    calls=[];state={'drive':3,'size':ctypes.sizeof(m.FixedVersion),'signature':0xFEEF04BD,'changed':False,'reparse':False,'pointer_bad':False};count=[0]
    def info():return SimpleNamespace(st_mode=0o100600,st_file_attributes=1024 if state['reparse'] else 0,st_dev=1,st_ino=2,st_size=1024,st_mtime_ns=10)
    class FakePath:
        parents=[]
        def lstat(self):calls.append('lstat');return info()
        def stat(self):
            calls.append('stat');count[0]+=1;v=info()
            if count[0]>1 and state['changed']:v.st_mtime_ns+=1
            return v
    def read(path,handle,size,buffer):
        calls.append('version_read');v=m.FixedVersion();v.signature=state['signature'];v.file_ms=(3<<16)|13;v.file_ls=7;v.product_ms=(3<<16)|13;v.product_ls=0
        ctypes.memmove(buffer,ctypes.byref(v),ctypes.sizeof(v));return 1
    def query(buffer,key,out,length):
        calls.append('version_query');ctypes.cast(out,ctypes.POINTER(ctypes.c_void_p))[0]=ctypes.addressof(buffer)+(1000 if state['pointer_bad'] else 0)
        ctypes.cast(length,ctypes.POINTER(ctypes.c_uint32))[0]=ctypes.sizeof(m.FixedVersion);return 1
    kernel=SimpleNamespace(GetDriveTypeW=Function(lambda path:state['drive']))
    version=SimpleNamespace(GetFileVersionInfoSizeW=Function(lambda *args:state['size']),GetFileVersionInfoW=Function(read),VerQueryValueW=Function(query))
    def dll(name,**kw):
        calls.append(('dll',name,kw));assert name in ('kernel32.dll','version.dll') and kw['winmode']==0x800
        return kernel if name=='kernel32.dll' else version
    monkeypatch.setattr(m.sys,'platform','win32');monkeypatch.setattr(m.ctypes,'WinDLL',dll,raising=False);monkeypatch.setattr(m,'Path',lambda _:FakePath())
    return calls,state


def test_fake_native_metadata_only_and_manual_label_never_authorizes(native):
    calls,_=native;v=m.inspect('C:\\中文 空格\\iQuant.exe',login_observed=True,account_label='simulation_visible',samples=['600000.SH=20260105'])
    assert v['client_metadata']['file_version']=='3.13.0.7'
    assert v['client_metadata']['product_version']=='3.13.0.0'
    assert not v['simulation_identity_verified'] and not v['api_permission_verified'] and not v['provider_connected']
    assert v['provider_method_calls']==v['order_calls']==v['cancel_calls']==v['account_queries']==v['effective_day_increment']==0
    assert v['observations'][0]['provider_received_at'] is None and v['observations'][0]['provider_available_at'] is None
    text=m.summary(v);assert '中文 空格' not in text and 'C:' not in text
    assert not v['client_metadata']['software_vendor_verified'] and not v['client_metadata']['running_client_verified']

@pytest.mark.parametrize('label',['unknown','simulation_visible'])
def test_both_unknown_and_simulation_labels_remain_blocked(native,label):
    value=m.inspect('C:\\App\\iquant.exe',login_observed=True,account_label=label)
    assert value['market_api_status']=='BLOCKED_MARKET_COMPATIBILITY_AND_PERMISSION_UNVERIFIED'
    assert value['market_requires_broker_simulation_identity'] is False
    assert value['local_paper_requires_broker_execution_account'] is False
    assert not value['market_data_permission_verified']
    assert value['account_query_status']=='BLOCKED_ACCOUNT_IDENTITY_AND_READ_PERMISSION_UNVERIFIED'
    assert not value['account_read_permission_verified']
    assert value['simulation_order_status']=='BLOCKED_SIMULATION_ORDER_ADAPTER_NOT_IMPLEMENTED'
    assert not value['simulation_order_permission_verified']
    assert value['local_paper_status']=='BLOCKED_REAL_DATA_ADMISSION_NOT_IMPLEMENTED'
    assert value['provider_method_calls']==value['account_queries']==value['order_calls']==value['cancel_calls']==0
    assert '不要求券商执行账户' in m.summary(value)


def test_live_label_and_no_login_do_not_touch_files_or_provider(native):
    calls,_=native;v=m.inspect('C:\\App\\iquant.exe',login_observed=True,account_label='live_visible');assert v['status']=='REAL_ACCOUNT_CONTEXT_REFUSED' and calls==[]
    with pytest.raises(m.Refused,match='LOGIN_OBSERVATION_REQUIRED'):m.inspect('C:\\App\\iquant.exe')
    assert calls==[]

@pytest.mark.parametrize('path',[r'\\server\share\a.exe',r'\\?\C:\a.exe',r'\\.\C:\a.exe','https://site/a.exe',r'C:a.exe',r'C:\a.exe:secret',r'C:\a\..\b.exe',r'C:\a.lnk',r'C:\CON.exe',None])
def test_unsafe_or_not_local_paths_block_before_native_lookup(native,path):
    calls,_=native
    with pytest.raises(m.Refused,match='LOCAL_EXE_PATH_REQUIRED'):m.local_file_metadata(path)
    assert calls==[]

@pytest.mark.parametrize('field,value,code',[('drive',4,'LOCAL_FIXED_DRIVE'),('reparse',True,'REPARSE_PATH'),('size',0,'VERSION_RESOURCE_MISSING'),('size',m.MAX_VERSION+1,'VERSION_RESOURCE_MISSING'),('signature',0,'INVALID_VERSION'),('pointer_bad',True,'VERSION_RESOURCE_POINTER'),('changed',True,'FILE_CHANGED')])
def test_native_failure_paths_are_closed(native,field,value,code):
    calls,state=native;state[field]=value
    with pytest.raises(m.Refused,match=code):m.local_file_metadata(r'C:\App\iquant.exe')
    assert not any(isinstance(x,tuple) and x[1] not in ('kernel32.dll','version.dll') for x in calls)


def test_fake_provider_object_never_inspected_or_called():
    class Trap:
        calls=[]
        def __getattribute__(self,key):
            Trap.calls.append(key);raise AssertionError('must not query any provider attribute')
    out=m.provider_gate(Trap());assert not out['simulation_identity_verified'] and Trap.calls==[]
    assert not out['market_requires_broker_simulation_identity']
    assert not out['local_paper_requires_broker_execution_account']
    assert not any(out[field] for field in ('market_data_permission_verified','account_read_permission_verified',
                                           'simulation_order_permission_verified','provider_connected','live_enabled'))

@pytest.mark.parametrize('values',[['600000.SH=20260230'],['600000.SH=2026-01-01T15:00:00'],['600000.SH=secret-token'],['600000.SH=20260105']*2,['00700.HK=20260105'],['600000.SH=20260105']*3])
def test_samples_unknown_formats_or_scope_refused(values):
    with pytest.raises(m.Refused):m.observed_samples(values,datetime(2026,1,6,tzinfo=timezone.utc))


def test_manual_time_offset_stale_and_future_are_not_receipts():
    now=datetime(2026,1,6,tzinfo=timezone.utc)
    value=m.observed_samples(['600000.SH=2026-01-05T15:00:00+08:00','000001.SZ=2026-01-07T15:00:00+08:00'],now)
    assert value[0]['seconds_from_local_clock']==61200 and value[1]['time_status']=='FUTURE_RELATIVE_TO_LOCAL_CLOCK'
    assert all(v['provider_received_at'] is None and v['provider_available_at'] is None for v in value)


def test_argument_error_does_not_echo_secrets(capsys):
    assert m.main(['--token','private-secret-example'])==2
    text=capsys.readouterr().out;assert 'private-secret-example' not in text and '--token' not in text
    assert json.loads(text)['code']=='INPUT_ARGUMENTS_INVALID'


def test_platform_refusal_without_sdk_or_output_files(tmp_path):
    if sys.platform=='win32':pytest.skip('Linux refusal regression only')
    before=set(tmp_path.iterdir());result=subprocess.run([sys.executable,'-I','-B',str(SOURCE),'--client-exe',r'C:\App\iquant.exe','--login-observed'],cwd=tmp_path,capture_output=True,text=True,timeout=5)
    assert result.returncode==2 and json.loads(result.stdout)['code']=='WINDOWS_NATIVE_REQUIRED'
    assert set(tmp_path.iterdir())==before


def test_import_does_not_initialize_app_or_network(tmp_path):
    script="import runpy,sys,socket;socket.socket=lambda *a,**k:(_ for _ in ()).throw(RuntimeError('network forbidden'));runpy.run_path(sys.argv[1],run_name='read_only_test');assert not any(x.startswith(('apps.api','xtquant','gm.api')) for x in sys.modules)"
    result=subprocess.run([sys.executable,'-I','-B','-c',script,str(SOURCE)],cwd=tmp_path,capture_output=True,text=True,timeout=5)
    assert result.returncode==0,result.stderr
    assert list(tmp_path.iterdir())==[]


def test_windows_launcher_has_no_policy_changes_or_sdk_calls():
    body=(SOURCE.parent/'check-iquant-local.cmd').read_text()
    assert '-I -B "scripts\\iquant_readonly_check.py" --gui' in body
    for forbidden in ('ExecutionPolicy','pip install','Start-Process','curl','schtasks','runas','del '):assert forbidden.lower() not in body.lower()
    import ast
    imports=[n.names[0].name for n in ast.walk(ast.parse(SOURCE.read_text())) if isinstance(n,ast.Import)]
    assert not set(imports)&{'socket','subprocess','requests','xtquant','gm','winreg'}


def test_unexpected_native_error_sanitized_without_path_or_token(native,monkeypatch,capsys):
    def failure(_):raise RuntimeError('C:\\private\\path secret-token')
    monkeypatch.setattr(m,'local_file_metadata',failure)
    assert m.main(['--client-exe',r'C:\App\iquant.exe','--login-observed'])==2
    text=capsys.readouterr().out
    assert 'private' not in text and 'secret-token' not in text and json.loads(text)['code']=='LOCAL_CHECK_FAILED'


def test_file_dialog_failure_cancel_and_retry_never_expose_exception(capsys):
    messages=[];selected=[]
    def failed():raise RuntimeError('C:\\private\\user secret-token')
    on_error=lambda:m.gui_callback_error(messages.append)
    assert m.choose_executable(failed,selected.append,on_error) is False
    assert len(messages)==1 and 'secret-token' not in messages[0] and 'private' not in messages[0]
    assert not selected
    assert m.choose_executable(lambda:'',selected.append,on_error) is False and not selected
    assert m.choose_executable(lambda:r'C:\软件 空格\iQuant.exe',selected.append,on_error) is True
    assert selected==[r'C:\软件 空格\iQuant.exe'] and capsys.readouterr().out==''


def test_tk_error_display_itself_fails_without_traceback(capsys):
    def failed(_):raise RuntimeError('private-token C:\\private')
    m.gui_callback_error(failed)
    assert capsys.readouterr().out=='LOCAL_CHECK_FAILED\n'
    assert 'root.report_callback_exception=lambda *_:gui_callback_error' in SOURCE.read_text()
