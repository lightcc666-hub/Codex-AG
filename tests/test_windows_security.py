from copy import deepcopy
import sys
import pytest
from apps.api.windows_security import inspect_path,path_chain,SecurityUnavailable

class Reader:
    def __init__(self):self.opened=[];self.closed=[];self.reads=0
    def drive_type(self,path):return 3
    def open(self,path):self.opened.append(str(path));return len(self.opened)
    def close(self,handle):self.closed.append(handle);return True
    def snapshot(self,handle):
        self.reads+=1
        return dict(attributes=0x10,links=1,identity=[1,0,handle],owner_present=True,dacl_present=True,dacl_nonnull=True,dacl_protected=True,ace_count=2)

@pytest.mark.parametrize('value',[r'\\server\share',r'\\?\C:\var','C:var',r'C:\var\..\data',r'C:\var\NUL.txt',r'C:\var\file:secret',r'C:\var\tail.',r'C:\var\tail ',r'C:\var\*'])
def test_unsupported_path_never_opens(value):
    reader=Reader();out=inspect_path(value,_reader=reader)
    assert out['status']=='BLOCKED' and reader.opened==[]


def test_readable_snapshot_never_authorizes():
    reader=Reader();out=inspect_path(r'C:\data\runtime',_reader=reader)
    assert len(reader.opened)==3 and reader.closed==[3,2,1]
    assert out['status']=='INCOMPLETE' and out['evidence_source']=='TEST_DOUBLE'
    assert not out['admission_allowed'] and not out['queue_usable'] and not out['windows_native_verified']

@pytest.mark.parametrize(('field','value','code'),[('attributes',0x410,'REPARSE_POINT_REJECTED'),('owner_present',False,'OWNER_MISSING'),('dacl_nonnull',False,'NULL_DACL_REJECTED'),('dacl_present',False,'NULL_DACL_REJECTED')])
def test_dangerous_ancestor_stops_before_child(field,value,code):
    reader=Reader();original=reader.snapshot
    reader.snapshot=lambda handle:{**original(handle),field:value}
    out=inspect_path(r'C:\data\runtime',_reader=reader)
    assert out['reason_code']=='WINDOWS_'+code and len(reader.opened)==1 and reader.closed==[1]


def test_remote_drive_denied_and_no_open():
    reader=Reader();reader.drive_type=lambda _:4
    assert inspect_path(r'C:\runtime',_reader=reader)['status']=='BLOCKED'
    assert reader.opened==[]


def test_changed_snapshot_and_read_failure_close_handles():
    reader=Reader();original=reader.snapshot
    def changed(handle):
        result=original(handle)
        if reader.reads>2:result['ace_count']=99
        return result
    reader.snapshot=changed
    assert inspect_path(r'C:\runtime',_reader=reader)['reason_code']=='WINDOWS_SECURITY_CHANGED'
    assert reader.closed==[2,1]
    reader=Reader()
    def fail(_):raise OSError('private machine details')
    reader.snapshot=fail
    result=inspect_path(r'C:\runtime',_reader=reader)
    assert result['reason_code']=='WINDOWS_SECURITY_IO_FAILED' and reader.closed==[1]
    assert 'private' not in str(result)


def test_native_not_claimed_on_linux():
    if sys.platform=='win32':pytest.skip('Linux platform guard test')
    assert inspect_path(r'C:\runtime')['reason_code']=='WINDOWS_NATIVE_PLATFORM_REQUIRED'

@pytest.mark.skipif(sys.platform!='win32',reason='Requires native Windows; Linux doubles are not native evidence')
def test_native_temp_directory_diagnostic_only(tmp_path):
    out=inspect_path(str(tmp_path))
    assert out['status'] in ('BLOCKED','INCOMPLETE') and not out['admission_allowed']
    if out['status']=='INCOMPLETE':assert out['components']


def test_preview_cli_security_request_never_authorizes(tmp_path):
    import json,os,subprocess
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    source=tmp_path/'source';source.mkdir();(source/'business.sqlite').write_bytes(b'synthetic')
    output=tmp_path/'report.json'
    result=subprocess.run([sys.executable,str(root/'scripts/preview-workbench-migration.py'),str(source),'--windows-security','--output',str(output)],cwd=root,env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'isolated-import')},capture_output=True,text=True,timeout=15)
    assert result.returncode==2,result.stderr
    report=json.loads(output.read_text())
    assert report['status']=='BLOCKED' and not report['migration_authorized']
    assert not report['windows_security']['admission_allowed']
    assert [p.name for p in source.iterdir()]==['business.sqlite']
