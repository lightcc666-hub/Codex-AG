"""Read-only Win32 security evidence, NEVER a positive workbench admission."""
import ctypes as C
from pathlib import PureWindowsPath
import re
import sys


class SecurityUnavailable(RuntimeError):pass


class FileInfo(C.Structure):
    _fields_=[('attributes',C.c_uint32),('creation',C.c_uint32*2),('access',C.c_uint32*2),
              ('write',C.c_uint32*2),('volume',C.c_uint32),('size_high',C.c_uint32),
              ('size_low',C.c_uint32),('links',C.c_uint32),('index_high',C.c_uint32),('index_low',C.c_uint32)]


def path_chain(value):
    # No UNC/device namespace, alternate streams, relative path or ambiguous names.
    if not isinstance(value,str) or not re.match(r'^[A-Za-z]:[\\/]',value):raise SecurityUnavailable('WINDOWS_LOCAL_ABSOLUTE_PATH_REQUIRED')
    if any(ord(c)<32 for c in value) or ':' in value[2:]:raise SecurityUnavailable('WINDOWS_PATH_UNSUPPORTED')
    parts=re.split(r'[\\/]',value[3:])
    if any(p in ('.','..') or p.endswith((' ','.')) or any(c in p for c in '*?"<>|') or
           re.fullmatch(r'(?i)(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?',p) for p in parts if p):
        raise SecurityUnavailable('WINDOWS_PATH_UNSUPPORTED')
    path=PureWindowsPath(value)
    if len(path.parts)>64:raise SecurityUnavailable('WINDOWS_PATH_BUDGET_EXCEEDED')
    return list(reversed(path.parents))+[path]


def _bind(dll,name,args,result):
    fn=getattr(dll,name);fn.argtypes=args;fn.restype=result;return fn


class AclSize(C.Structure):
    _fields_=[('count',C.c_uint32),('used',C.c_uint32),('free',C.c_uint32)]


class NativeReader:
    def __init__(self):
        if sys.platform!='win32':raise SecurityUnavailable('WINDOWS_NATIVE_PLATFORM_REQUIRED')
        k=C.WinDLL('kernel32',use_last_error=True);a=C.WinDLL('advapi32',use_last_error=True)
        ptr=C.c_void_p;u=C.c_uint32;pp=C.POINTER(ptr)
        self.create=_bind(k,'CreateFileW',[C.c_wchar_p,u,u,ptr,u,u,ptr],ptr)
        self.drive_type=_bind(k,'GetDriveTypeW',[C.c_wchar_p],u)
        self.acl_info=_bind(a,'GetAclInformation',[ptr,ptr,u,C.c_int],C.c_int)
        self.valid_acl=_bind(a,'IsValidAcl',[ptr],C.c_int)
        self.close=_bind(k,'CloseHandle',[ptr],C.c_int)
        self.info=_bind(k,'GetFileInformationByHandle',[ptr,C.POINTER(FileInfo)],C.c_int)
        self.security=_bind(a,'GetSecurityInfo',[ptr,C.c_int,u,pp,pp,pp,pp,pp],u)
        self.control=_bind(a,'GetSecurityDescriptorControl',[ptr,C.POINTER(C.c_uint16),C.POINTER(u)],C.c_int)
        self.valid=_bind(a,'IsValidSecurityDescriptor',[ptr],C.c_int)
        self.free=_bind(k,'LocalFree',[ptr],ptr)

    def open(self,path):
        # Read metadata only; never create; no WRITE_DAC/WRITE_OWNER/privilege changes.
        handle=self.create(str(path),0x20000|0x80,1|2|4,None,3,0x00200000|0x02000000,None)
        if handle in (None,C.c_void_p(-1).value):raise SecurityUnavailable('WINDOWS_SECURITY_OPEN_FAILED')
        return handle

    def snapshot(self,handle):
        before=FileInfo();after=FileInfo()
        if not self.info(handle,C.byref(before)):raise SecurityUnavailable('WINDOWS_FILE_ID_UNAVAILABLE')
        owner=C.c_void_p();dacl=C.c_void_p();sd=C.c_void_p()
        try:
            if self.security(handle,1,1|4,C.byref(owner),None,C.byref(dacl),None,C.byref(sd))!=0:
                raise SecurityUnavailable('WINDOWS_SECURITY_READ_FAILED')
            control=C.c_uint16();revision=C.c_uint32()
            if not sd.value or not self.valid(sd) or not self.control(sd,C.byref(control),C.byref(revision)):
                raise SecurityUnavailable('WINDOWS_SECURITY_DESCRIPTOR_INVALID')
            size=AclSize()
            if dacl.value and (not self.valid_acl(dacl) or not self.acl_info(dacl,C.byref(size),C.sizeof(size),2)):
                raise SecurityUnavailable('WINDOWS_ACL_STRUCTURE_INVALID')
            if not self.info(handle,C.byref(after)):raise SecurityUnavailable('WINDOWS_FILE_ID_UNAVAILABLE')
            def identity(i):return (i.volume,i.index_high,i.index_low,i.attributes,i.links)
            if identity(before)!=identity(after):raise SecurityUnavailable('WINDOWS_FILE_ID_CHANGED')
            return dict(attributes=after.attributes,links=after.links,identity=list(identity(after)[:3]),
                        ace_count=size.count if dacl.value else None,owner_present=bool(owner.value),dacl_present=bool(control.value&4),
                        dacl_nonnull=bool(dacl.value),dacl_protected=bool(control.value&0x1000))
        finally:
            if sd.value:self.free(sd)


def inspect_path(value, *, _reader=None):
    """Evidence only; injectable reader is for tests, cannot enable runtime."""
    result={'schema_version':'windows-security-evidence-v1','read_only':True,
            'admission_allowed':False,'queue_usable':False,'boot_domain_status':'UNVERIFIED',
            'acl_effective_access':'NOT_EVALUATED','windows_native_verified':False,
            'evidence_source':'TEST_DOUBLE' if _reader is not None else 'NATIVE_ATTEMPT', 'components':[]}
    handles=[]
    try:
        paths=path_chain(value);reader=_reader if _reader is not None else NativeReader()
        if reader.drive_type(str(paths[0]))!=3:raise SecurityUnavailable('WINDOWS_FIXED_LOCAL_VOLUME_REQUIRED')
        for path in paths:
            handle=reader.open(path);handles.append(handle);item=reader.snapshot(handle)
            # Deliberately do not emit SID strings, raw ACLs or credential content.
            result['components'].append(item)
            if item['attributes']&0x400:raise SecurityUnavailable('WINDOWS_REPARSE_POINT_REJECTED')
            if item['links']!=1 and not item['attributes']&0x10:raise SecurityUnavailable('WINDOWS_HARDLINK_REJECTED')
            if not item['owner_present']:raise SecurityUnavailable('WINDOWS_OWNER_MISSING')
            if not item['dacl_present'] or not item['dacl_nonnull']:raise SecurityUnavailable('WINDOWS_NULL_DACL_REJECTED')
            if item['ace_count']==0:raise SecurityUnavailable('WINDOWS_EMPTY_DACL_REJECTED')
        for handle,prior in zip(handles,result['components']):
            if reader.snapshot(handle)!=prior:raise SecurityUnavailable('WINDOWS_SECURITY_CHANGED')
        result.update(status='INCOMPLETE',reason_code='WINDOWS_EFFECTIVE_ACL_AND_BOOT_DOMAIN_UNVERIFIED')
    except (SecurityUnavailable,OSError) as exc:
        result.update(status='BLOCKED',reason_code=str(exc) if isinstance(exc,SecurityUnavailable) else 'WINDOWS_SECURITY_IO_FAILED')
    finally:
        for handle in reversed(handles):
            if not reader.close(handle):
                result.update(status='BLOCKED',reason_code='WINDOWS_HANDLE_CLOSE_FAILED')
    return result
