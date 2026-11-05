"""Deterministic race seams; all targets belong to the synthetic tmp directory."""
from pathlib import Path
import os
import pytest
from fastapi import HTTPException
from apps.api import raw_inputs as raw
from apps.api.core import digest

SUPPORTED=raw.anchored_io_available()

@pytest.mark.skipif(not SUPPORTED,reason='Requires POSIX directory-relative operations')
def test_target_swapped_to_symlink_at_open_does_not_follow(monkeypatch,tmp_path):
    root=tmp_path/'runtime';root.mkdir();content=b'synthetic original';sha=digest(content)
    raw.retain_bytes(root,sha,content)
    outside=tmp_path/'outside';outside.write_bytes(content)
    original=os.open;changed=[]
    def replace(path,flags,*args,**kwargs):
        if path==sha+'.bin' and not changed:
            changed.append(True);target=root/'raw_inputs'/(sha+'.bin');target.unlink();target.symlink_to(outside)
        return original(path,flags,*args,**kwargs)
    monkeypatch.setattr(raw,'anchored_io_available',lambda:True);monkeypatch.setattr(os,'open',replace)
    with pytest.raises(HTTPException):raw.read_blob(root,sha,len(content))
    assert changed and outside.read_bytes()==content


@pytest.mark.skipif(not SUPPORTED,reason='Requires POSIX directory-relative operations')
def test_directory_swap_at_publication_cannot_redirect_write(monkeypatch,tmp_path):
    root=tmp_path/'runtime';root.mkdir();outside=tmp_path/'outside';outside.mkdir()
    original=os.link;changed=[]
    def replace(src,dst,*args,**kwargs):
        if not changed:
            changed.append(True);folder=root/'raw_inputs';folder.rename(root/'pinned-original');folder.symlink_to(outside,target_is_directory=True)
        return original(src,dst,*args,**kwargs)
    monkeypatch.setattr(raw,'anchored_io_available',lambda:True);monkeypatch.setattr(os,'link',replace)
    with pytest.raises(HTTPException):raw.retain_bytes(root,digest(b'synthetic'),b'synthetic')
    assert changed and not list(outside.iterdir())
    assert not list((root/'pinned-original').glob('.raw-*'))


@pytest.mark.skipif(not SUPPORTED or not hasattr(os,'mkfifo'),reason='Requires POSIX FIFO')
def test_fifo_at_open_is_nonblocking_and_rejected(monkeypatch,tmp_path):
    root=tmp_path/'runtime';root.mkdir();content=b'synthetic';sha=digest(content);raw.retain_bytes(root,sha,content)
    original=os.open;changed=[]
    def replace(path,flags,*args,**kwargs):
        if path==sha+'.bin' and not changed:
            assert flags & os.O_NONBLOCK
            changed.append(True);target=root/'raw_inputs'/(sha+'.bin');target.unlink();os.mkfifo(target)
        return original(path,flags,*args,**kwargs)
    monkeypatch.setattr(raw,'anchored_io_available',lambda:True);monkeypatch.setattr(os,'open',replace)
    with pytest.raises(HTTPException):raw.read_blob(root,sha,len(content))
    assert changed


@pytest.mark.skipif(not SUPPORTED,reason='Requires anchored path')
def test_anchored_permission_error_never_downgrades(monkeypatch,tmp_path):
    tmp_path.joinpath('runtime').mkdir()
    monkeypatch.setattr(raw,'anchored_io_available',lambda:True)
    monkeypatch.setattr(os,'open',lambda *a,**k:(_ for _ in ()).throw(PermissionError('synthetic failure')))
    with pytest.raises(HTTPException) as e:raw.retain_bytes(tmp_path/'runtime',digest(b'x'),b'x')
    assert e.value.status_code==409
    assert not (tmp_path/'runtime/raw_inputs').exists()


def test_capability_missing_preserves_compatible_immutable_io(monkeypatch,tmp_path):
    monkeypatch.setattr(raw,'anchored_io_available',lambda:False)
    content=b'synthetic fallback';sha=digest(content)
    raw.retain_bytes(tmp_path,sha,content);raw.retain_bytes(tmp_path,sha,content)
    assert raw.read_blob(tmp_path,sha,len(content))==content
    (tmp_path/'raw_inputs'/(sha+'.bin')).write_bytes(b'bad')
    with pytest.raises(HTTPException):raw.retain_bytes(tmp_path,sha,content)
