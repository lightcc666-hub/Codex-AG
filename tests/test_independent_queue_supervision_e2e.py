"""Independent trusted-adapter boundaries; no HTTP, services or native Windows."""
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from apps.api import core,jobs,queue_clock as qc,artifact_publication as ap
from scripts.persistent_supervision import candidate_queue_call as call
from scripts.windows_job_supervisor import SupervisorBlocked
from test_queue_session import bound

@pytest.fixture
def fixture(tmp_path,monkeypatch):
    with bound(tmp_path) as (root,services):
        ap.init_artifacts(root)
        with qc.candidate_session(services):qc.init_db(root)
        monkeypatch.setitem(jobs.handlers,'independent_synthetic',lambda *_:None)
        yield root,services

@pytest.mark.parametrize('operation,args',[
    ('recover_epoch',{}),
    ('claim',{'body':{'worker_id':'w'},'runtime':'other'}),
    ('get',{'job_id':'j','request':object()}),
    ('heartbeat',{'job_id':'j','body':{},'sampled':{}}),
])
def test_operation_and_scope_injection_rejected(fixture,operation,args):
    root,services=fixture
    with pytest.raises(SupervisorBlocked,match='OPERATION_INVALID'):call(services,operation,**args)
    with core.database(root) as c:assert c.execute('SELECT count(*) FROM jobs').fetchone()[0]==0


def test_invalid_body_never_claims_and_context_resets(fixture):
    root,services=fixture
    call(services,'submit',kind='independent_synthetic',payload={})
    with pytest.raises(ValidationError):call(services,'claim',body={'worker_id':''})
    assert qc._candidate.get() is None
    with core.database(root) as c:
        row=c.execute('SELECT * FROM jobs').fetchone()
        assert row['status']=='QUEUED' and row['fence']==0


def test_wrong_worker_or_fence_cannot_publish(fixture):
    root,services=fixture
    call(services,'submit',kind='independent_synthetic',payload={})
    claimed=call(services,'claim',body={'worker_id':'w'})['job']
    for worker,fence in [('other',claimed['fence']),('w',claimed['fence']+1)]:
        with pytest.raises(HTTPException) as error:
            call(services,'complete',job_id=claimed['id'],body={'worker_id':worker,'fence':fence,'result':{'synthetic':True}})
        assert error.value.status_code==409
    current=call(services,'get',job_id=claimed['id'])
    assert current['status']=='RUNNING' and current['result'] is None


def test_cancelled_completion_does_not_publish_success(fixture):
    root,services=fixture
    call(services,'submit',kind='independent_synthetic',payload={})
    claimed=call(services,'claim',body={'worker_id':'w'})['job']
    call(services,'cancel',job_id=claimed['id'])
    result=call(services,'complete',job_id=claimed['id'],body={'worker_id':'w','fence':claimed['fence'],'result':{'synthetic':True}})
    assert result['status']=='CANCELLED' and result['result'] is None


def test_publisher_failure_rolls_back_and_does_not_reset_fence(fixture,monkeypatch):
    root,services=fixture
    call(services,'submit',kind='independent_synthetic',payload={})
    claimed=call(services,'claim',body={'worker_id':'w'})['job']
    monkeypatch.setitem(jobs.publishers,'independent_synthetic',lambda *_:(_ for _ in ()).throw(OSError('synthetic publication failure')))
    with pytest.raises(OSError,match='publication failure'):
        call(services,'complete',job_id=claimed['id'],body={'worker_id':'w','fence':claimed['fence'],'result':{'synthetic':True}})
    assert qc._candidate.get() is None
    current=call(services,'get',job_id=claimed['id'])
    assert current['status']=='RUNNING' and current['result'] is None
    assert (current['attempt'],current['fence'])==(claimed['attempt'],claimed['fence'])


def test_closed_service_blocks_read_and_cancel(fixture):
    root,services=fixture
    job=call(services,'submit',kind='independent_synthetic',payload={})
    services[1].close()
    for operation in ('get','cancel'):
        with pytest.raises(qc.ClockFault):call(services,operation,job_id=job['id'])
    with core.database(root) as c:assert c.execute('SELECT status FROM jobs').fetchone()[0]=='QUEUED'
