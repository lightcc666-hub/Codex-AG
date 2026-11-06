"""Independent Win32 interface doubles; no Windows native acceptance or service starts."""
import ctypes as C
import pytest
from apps.api.windows_security import NativeReader, FileInfo, AclSize, SecurityUnavailable, inspect_path


def native_double(*, acl_count=1, security_error=False, invalid_acl=False, changed=False):
    r=NativeReader.__new__(NativeReader);r.freed=[];r.info_calls=0
    def info(handle,output):
        r.info_calls+=1
        value=C.cast(output,C.POINTER(FileInfo)).contents
        value.attributes=0x10;value.links=1;value.volume=3;value.index_low=7+(changed and r.info_calls>1)
        return 1
    def security(handle,kind,flags,owner,group,dacl,sacl,sd):
        assert kind==1 and flags==5 and group is None and sacl is None
        for ptr,val in ((owner,111),(dacl,222),(sd,333)):C.cast(ptr,C.POINTER(C.c_void_p))[0]=val
        return 5 if security_error else 0
    def control(sd,ctl,rev):
        C.cast(ctl,C.POINTER(C.c_uint16))[0]=0x1004
        C.cast(rev,C.POINTER(C.c_uint32))[0]=1
        return 1
    def acl_info(acl,size,length,kind):
        assert length==C.sizeof(AclSize) and kind==2
        C.cast(size,C.POINTER(AclSize)).contents.count=acl_count
        return 1
    r.info=info;r.security=security;r.control=control;r.valid=lambda _:1
    r.valid_acl=lambda _:not invalid_acl;r.acl_info=acl_info;r.free=lambda p:r.freed.append(p.value)
    return r


def test_native_reader_metadata_uses_sd_lifetime_and_no_raw_identity():
    r=native_double();out=r.snapshot(9)
    assert r.freed==[333] and out['ace_count']==1 and out['dacl_protected'] is True
    assert 'sid' not in str(out).lower() and out['identity']==[3,0,7]

@pytest.mark.parametrize('kwargs,code',[
    ({'security_error':True},'WINDOWS_SECURITY_READ_FAILED'),
    ({'invalid_acl':True},'WINDOWS_ACL_STRUCTURE_INVALID'),
    ({'changed':True},'WINDOWS_FILE_ID_CHANGED')])
def test_native_error_paths_always_free_descriptor(kwargs,code):
    r=native_double(**kwargs)
    with pytest.raises(SecurityUnavailable,match=code):r.snapshot(9)
    assert r.freed==[333]


def test_open_requests_metadata_only_existing_noninherited_handle():
    r=NativeReader.__new__(NativeReader);calls=[]
    r.create=lambda *args:(calls.append(args) or 9)
    assert r.open(r'C:\runtime')==9
    assert calls[0][1:]==(0x20080,7,None,3,0x02200000,None)


def path_reader(ace_count=1):
    r=native_double(acl_count=ace_count);r.opened=[];r.closed=[]
    r.drive_type=lambda _:3
    def open_(path):r.opened.append(str(path));return len(r.opened)
    r.open=open_;r.close=lambda h:(r.closed.append(h) or True)
    return r


def test_empty_dacl_distinct_from_null_and_refuses_child_open():
    r=path_reader(0);out=inspect_path(r'C:\runtime',_reader=r)
    assert out['status']=='BLOCKED' and out['reason_code']=='WINDOWS_EMPTY_DACL_REJECTED'
    assert r.closed==[1] and len(r.opened)==1
    assert not out['admission_allowed']


def test_close_failure_blocks_and_attempts_remaining_cleanup():
    r=path_reader();r.close=lambda h:(r.closed.append(h) or h!=2)
    out=inspect_path(r'C:\runtime',_reader=r)
    assert r.closed==[2,1] and out['reason_code']=='WINDOWS_HANDLE_CLOSE_FAILED'
    assert out['admission_allowed'] is False and out['windows_native_verified'] is False

@pytest.mark.parametrize('name',['COM¹','COM².txt','COM³','LPT¹.log','LPT²','LPT³'])
def test_documented_superscript_device_names_never_open(name):
    r=path_reader();out=inspect_path('C:\\runtime\\'+name,_reader=r)
    assert out['status']=='BLOCKED' and out['reason_code']=='WINDOWS_PATH_UNSUPPORTED'
    assert r.opened==[]
