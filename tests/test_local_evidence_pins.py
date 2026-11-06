import os
import pytest
from apps.api.workbench_writer import RuntimeWriter
from scripts.local_evidence_pins import EvidenceChanged
from scripts.windows_worker_service import WorkerServiceCandidate
from test_windows_job_supervisor import JobDouble

@pytest.mark.parametrize('attack',['rewrite','replace','delete','hardlink','directory'])
def test_service_detects_evidence_changed_and_does_not_publish_exit(tmp_path,attack):
    with RuntimeWriter(tmp_path):
        api=JobDouble();s=WorkerServiceCandidate(tmp_path,_api=api)
        s.start('a'*32,r'C:\python.exe',r'C:\trusted',{})
        p=s.directory/'service-intent.json'
        if attack=='rewrite':p.write_bytes(b'{}')
        elif attack=='replace':
            content=p.read_bytes();p.unlink();p.write_bytes(content)
        elif attack=='delete':p.unlink()
        elif attack=='hardlink':os.link(p,s.directory/'alias')
        else:
            s.directory.rename(tmp_path/'old-evidence');s.directory.mkdir()
        api.exit=0;api.active=0
        with pytest.raises((EvidenceChanged,OSError)):s.poll()
        assert s.journal.sequence==2 and api.closed
        s.close()


def test_prior_receipt_mutation_rejected_before_next_write(tmp_path):
    from scripts.windows_job_supervisor import CandidateJournal,JobSupervisorCandidate
    with RuntimeWriter(tmp_path):
        j=CandidateJournal(tmp_path/'receipts');s=JobSupervisorCandidate(persist=j.append,_api=JobDouble())
        j.append(s.receipt('INTENT'))
        p=next(j.directory.glob('*.json'));p.write_bytes(b'{}')
        with pytest.raises(EvidenceChanged):j.append(s.receipt('BOUND_SUSPENDED'))
        assert j.sequence==1 and len(list(j.directory.glob('*.json')))==1
        j.pins.close()
