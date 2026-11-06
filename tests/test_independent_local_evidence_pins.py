"""Independent retained-fd evidence checks; local synthetic files only."""
import os
from pathlib import Path
import pytest
from apps.api.workbench_writer import RuntimeWriter
from scripts.local_evidence_pins import LocalEvidencePins,EvidenceChanged

@pytest.fixture
def pinned(tmp_path):
    owner=RuntimeWriter(tmp_path);directory=tmp_path/'evidence';directory.mkdir()
    path=directory/'receipt.json';path.write_bytes(b'{"value":1}')
    pins=LocalEvidencePins(directory);pins.bind(path.name,path.read_bytes())
    yield tmp_path,owner,pins,path
    pins.close();owner.close()


def test_same_size_in_place_mutation_with_restored_mtime_rejected(pinned):
    _,_,pins,path=pinned;before=path.stat();path.write_bytes(b'{"value":2}')
    os.utime(path,ns=(before.st_atime_ns,before.st_mtime_ns))
    with pytest.raises(EvidenceChanged,match='CONTENT_CHANGED'):pins.check()


def test_identical_bytes_new_inode_rejected(pinned):
    _,_,pins,path=pinned;data=path.read_bytes();path.rename(path.with_name('old'))
    path.write_bytes(data)
    with pytest.raises(EvidenceChanged,match='FILE_CHANGED'):pins.check()


def test_directory_replacement_even_same_receipt_bytes_rejected(pinned):
    root,_,pins,path=pinned;content=path.read_bytes();pins.directory.rename(root/'retained')
    pins.directory.mkdir();path.write_bytes(content)
    with pytest.raises(EvidenceChanged,match='DIRECTORY_CHANGED'):pins.check()


def test_owner_reacquisition_never_adopts_existing_pins(pinned):
    root,owner,pins,_=pinned;owner.close()
    with RuntimeWriter(root):
        with pytest.raises(EvidenceChanged,match='OWNER_CHANGED'):pins.check()


def test_close_is_idempotent_and_releases_every_fd(pinned):
    _,_,pins,_=pinned;fds=[pins.fd,*[item[0] for item in pins.files.values()]]
    assert all(not os.get_inheritable(fd) for fd in fds)
    pins.close();pins.close()
    for fd in fds:
        with pytest.raises(OSError):os.fstat(fd)
    with pytest.raises(EvidenceChanged,match='SESSION_UNAVAILABLE'):pins.check()


def test_failed_digest_bind_closes_new_fd_and_keeps_prior_evidence(pinned,monkeypatch):
    _,_,pins,path=pinned;other=path.with_name('other.json');other.write_bytes(b'actual')
    opened=[];original=os.open
    def capture(*args,**kwargs):
        fd=original(*args,**kwargs);opened.append(fd);return fd
    monkeypatch.setattr(os,'open',capture)
    with pytest.raises(EvidenceChanged,match='CONTENT_CHANGED'):pins.bind(other.name,b'wrong')
    assert len(opened)==1 and list(pins.files)==[path.name]
    with pytest.raises(OSError):os.fstat(opened[0])
    pins.check()


def test_file_bound_is_preserved_after_detection_not_rebased(pinned):
    _,_,pins,path=pinned;original=pins.files[path.name];path.write_bytes(b'broken')
    for _ in range(2):
        with pytest.raises(EvidenceChanged):pins.check()
        assert pins.files[path.name]==original


def test_four_file_bound_prevents_unbounded_descriptors(pinned):
    _,_,pins,path=pinned
    for index in range(3):
        p=path.with_name(str(index)+'.json');p.write_bytes(b'synthetic');pins.bind(p.name,b'synthetic')
    fifth=path.with_name('fifth.json');fifth.write_bytes(b'synthetic')
    with pytest.raises(EvidenceChanged,match='BINDING_INVALID'):pins.bind(fifth.name,b'synthetic')
    assert len(pins.files)==4


def test_partial_close_retry_does_not_close_reused_successful_fd(pinned,monkeypatch):
    _,_,pins,path=pinned;other=path.with_name('other.json');other.write_bytes(b'two');pins.bind(other.name,b'two')
    first=pins.files[path.name][0];second=pins.files[other.name][0];real_close=os.close;failed=[]
    def close(fd):
        if fd==second and not failed:failed.append(fd);raise OSError('synthetic close failure')
        real_close(fd)
    monkeypatch.setattr(os,'close',close)
    with pytest.raises(OSError):pins.close()
    assert path.name not in pins.files and other.name in pins.files
    replacement=os.open(path,os.O_RDONLY)
    try:
        assert replacement==first
        pins.close()
        assert os.fstat(replacement).st_size==path.stat().st_size
    finally:real_close(replacement)


def test_worker_poll_after_receipt_tamper_cleans_job_never_publishes_empty(tmp_path):
    from scripts.windows_worker_service import WorkerServiceCandidate
    from test_windows_job_supervisor import JobDouble
    with RuntimeWriter(tmp_path):
        api=JobDouble();service=WorkerServiceCandidate(tmp_path,_api=api)
        service.start('a'*32,r'C:\trusted\python.exe',r'C:\trusted',{})
        try:
            receipt=service.directory/'service-intent.json';receipt.write_bytes(b'changed')
            api.active=0;api.exit=0
            with pytest.raises(EvidenceChanged):service.poll()
            assert service.journal.sequence==2
            assert {'terminate_root','terminate_job'}<=set(api.calls)
            assert set(api.closed)=={10,20,30}
        finally:service.close()
