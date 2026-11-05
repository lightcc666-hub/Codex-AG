import sys,os
sys.path.insert(0,'/workspace/Codex-AG-action-pit')
import pytest
from fastapi import HTTPException
from apps.api import raw_inputs as raw
from apps.api.core import digest
@pytest.fixture
def setup(tmp_path):
 assert raw.anchored_io_available()
 root=tmp_path/'root';root.mkdir();outside=tmp_path/'outside';outside.mkdir()
 return root,outside,b'independent synthetic raw'

def test_roundtrip_idempotent(setup):
 root,outside,b=setup;k=digest(b);raw.retain_bytes(root,k,b);raw.retain_bytes(root,k,b)
 assert raw.read_blob(root,k,100)==b
 assert [p.name for p in (root/'raw_inputs').iterdir()]==[k+'.bin']

def test_directory_swap_during_read_rejected(setup,monkeypatch):
 root,outside,b=setup;k=digest(b);raw.retain_bytes(root,k,b);real=os.open;swapped=False
 monkeypatch.setattr(raw,'anchored_io_available',lambda:True)
 def opening(path,*a,**kw):
  nonlocal swapped
  if path==k+'.bin' and not swapped:
   swapped=True;(root/'raw_inputs').rename(root/'moved');(root/'raw_inputs').symlink_to(outside,target_is_directory=True)
  return real(path,*a,**kw)
 monkeypatch.setattr(os,'open',opening)
 with pytest.raises(HTTPException):raw.read_blob(root,k,100)
 assert list(outside.iterdir())==[]

def test_target_symlink_at_open_rejected(setup,monkeypatch):
 root,outside,b=setup;k=digest(b);raw.retain_bytes(root,k,b);real=os.open
 target=outside/'target';target.write_bytes(b)
 monkeypatch.setattr(raw,'anchored_io_available',lambda:True)
 def opening(path,*a,**kw):
  if path==k+'.bin':
   p=root/'raw_inputs'/path;p.unlink();p.symlink_to(target)
  return real(path,*a,**kw)
 monkeypatch.setattr(os,'open',opening)
 with pytest.raises(HTTPException):raw.read_blob(root,k,100)
 assert target.read_bytes()==b

def test_directory_swap_at_link_never_writes_external(setup,monkeypatch):
 root,outside,b=setup;k=digest(b);real=os.link
 monkeypatch.setattr(raw,'anchored_io_available',lambda:True)
 def linking(*a,**kw):
  (root/'raw_inputs').rename(root/'moved');(root/'raw_inputs').symlink_to(outside,target_is_directory=True)
  return real(*a,**kw)
 monkeypatch.setattr(os,'link',linking)
 with pytest.raises(HTTPException):raw.retain_bytes(root,k,b)
 assert list(outside.iterdir())==[]
 assert not list((root/'moved').glob('.raw-*'))

def test_fifo_rejected_without_blocking(setup):
 root,outside,b=setup;k=digest(b);(root/'raw_inputs').mkdir();os.mkfifo(root/'raw_inputs'/(k+'.bin'))
 with pytest.raises(HTTPException):raw.read_blob(root,k,100)

def test_posix_io_failure_never_falls_back(setup,monkeypatch):
 root,outside,b=setup;monkeypatch.setattr(raw,'anchored_io_available',lambda:True)
 monkeypatch.setattr(raw,'raw_folder',lambda *_:pytest.fail('unsafe fallback after runtime error'))
 def denied(*a,**kw):raise PermissionError('synthetic denied')
 monkeypatch.setattr(os,'open',denied)
 with pytest.raises(HTTPException) as e:raw.retain_bytes(root,digest(b),b)
 assert e.value.status_code==409

def test_missing_capabilities_compatibility_roundtrip(setup,monkeypatch):
 root,outside,b=setup;monkeypatch.setattr(raw,'anchored_io_available',lambda:False)
 raw.retain_bytes(root,digest(b),b);raw.retain_bytes(root,digest(b),b)
 assert raw.read_blob(root,digest(b),100)==b
