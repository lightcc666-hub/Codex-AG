"""Independent clock goldens; injected samples, real API/SQLite, no OS clock edits."""
from copy import deepcopy
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from apps.api import queue_clock as qc
from apps.api.main import create_app
from apps.api.core import database
from tests.test_document_jobs import source,write,claim

NS=1_000_000_000


@pytest.fixture
def clocked(tmp_path,monkeypatch):
    sample={'domain_sha256':'a'*64,'clock_kind':'CLOCK_BOOTTIME','wall_ns':1_800_000_000*NS,'mono_ns':100*NS,'sampling_span_ns':0}
    monkeypatch.setattr(qc,'sample',lambda:deepcopy(sample))
    app=create_app(tmp_path)
    with TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        yield client,sample


def queued(client):
    version=source(client,content='Independent immutable source.\n\nSecond paragraph.')
    response=write(client,'/document-jobs/parse',{'version_id':version['id']})
    assert response.status_code==202,response.text
    return claim(client)


def beat(client,job):
    return write(client,'/internal/jobs/'+job['id']+'/heartbeat',
                 {'worker_id':'document-test-worker','fence':job['fence']},role='research_worker')


def stored(client):
    # A new connection verifies durable state, not request-local memory.
    with sqlite3.connect(client.app.state.var_dir/'business.sqlite') as db:
        return json.loads(db.execute('SELECT payload FROM queue_clock_state WHERE id=1').fetchone()[0])


@pytest.mark.parametrize('jump',[3600,-60])
def test_qa_wall_jump_blocks_before_claim_can_requeue_or_change_attempt(clocked,jump):
    client,sample=clocked;job=queued(client)
    sample['mono_ns']+=NS;sample['wall_ns']+=jump*NS
    result=write(client,'/internal/jobs/claim',{'worker_id':'new-worker'},role='research_worker')
    assert result.status_code==409,result.text
    assert stored(client)['status']=='RECOVERY_REQUIRED'
    current=client.get('/api/v1/jobs/'+job['id']).json()
    assert (current['status'],current['attempt'],current['fence'])==('RUNNING',job['attempt'],job['fence'])
    assert write(client,'/jobs/'+job['id']+'/cancel').status_code==200


@pytest.mark.parametrize('delta',[-1,0,1])
def test_qa_fixed_drift_tolerance_boundary_is_explicit(clocked,delta):
    client,sample=clocked;job=queued(client)
    sample['mono_ns']+=NS;sample['wall_ns']+=NS+5*NS+delta
    result=beat(client,job)
    assert result.status_code==(409 if delta>0 else 200),result.text
    assert stored(client)['status']==('RECOVERY_REQUIRED' if delta>0 else 'HEALTHY')


def test_qa_small_step_drift_accumulates_against_fixed_anchor(clocked):
    client,sample=clocked;job=queued(client)
    for _ in range(5):
        sample['mono_ns']+=NS;sample['wall_ns']+=2*NS
        result=beat(client,job)
        assert result.status_code==200,result.text
    sample['mono_ns']+=NS;sample['wall_ns']+=2*NS
    result=beat(client,job)
    assert result.status_code==409 and stored(client)['status']=='RECOVERY_REQUIRED'


def test_qa_expired_monotonic_lease_cannot_renew_even_when_wall_is_before_deadline(clocked):
    client,sample=clocked;job=queued(client)
    # A small wall lag is tolerated, but cannot keep an expired mono lease alive.
    sample['mono_ns']+=45*NS;sample['wall_ns']+=41*NS
    result=beat(client,job)
    assert result.status_code==409 and result.json()['error']['code']=='STALE_LEASE'
    with database(client.app.state.var_dir) as db:
        proof=json.loads(db.execute('SELECT payload FROM queue_lease_proofs WHERE job_id=?',(job['id'],)).fetchone()[0])
    assert proof['deadline_ns']==145*NS


def test_qa_fault_inside_route_transaction_is_durable_after_rollback(clocked,monkeypatch):
    client,sample=clocked;job=queued(client)
    original=deepcopy(sample);calls=[]
    def sequence():
        calls.append(1)
        value=deepcopy(original)
        if len(calls)>1:value['wall_ns']+=60*NS
        return value
    monkeypatch.setattr(qc,'sample',sequence)
    result=beat(client,job)
    assert result.status_code==409,result.text
    state=stored(client)
    assert state['status']=='RECOVERY_REQUIRED' and state['fault']['reason']=='QUEUE_CLOCK_WALL_DRIFT'
    with database(client.app.state.var_dir) as db:
        events=[json.loads(row[0]) for row in db.execute('SELECT payload FROM queue_clock_events')]
        assert sum(e['action']=='CLOCK_BLOCKED' for e in events)==1
        assert db.execute('SELECT attempt,fence FROM jobs WHERE id=?',(job['id'],)).fetchone()[:]==(job['attempt'],job['fence'])


@pytest.mark.parametrize('mutation',['boot','mono_backwards','nan','span'])
def test_qa_time_domain_invalid_samples_stay_blocked_after_normal_sample_and_restart(clocked,mutation):
    client,sample=clocked;job=queued(client);good=deepcopy(sample)
    if mutation=='boot':sample['domain_sha256']='b'*64
    elif mutation=='mono_backwards':sample['mono_ns']-=1
    elif mutation=='nan':sample['wall_ns']=float('nan')
    else:sample['sampling_span_ns']=NS+1
    result=beat(client,job)
    assert result.status_code in (409,503),result.text
    before=stored(client)
    assert before['status']=='RECOVERY_REQUIRED'
    sample.clear();sample.update(good)
    assert beat(client,job).status_code in (409,503)
    restarted=create_app(client.app.state.var_dir)
    with TestClient(restarted) as other:
        status=other.get('/api/v1/queue-clock',headers={'Authorization':'Bearer '+restarted.state.tokens['owner']})
        assert status.json()['persisted_status']=='RECOVERY_REQUIRED'
    assert stored(client)==before


def blocked_recovery(clocked,monkeypatch):
    from scripts import queue_clock_recovery as recovery
    client,sample=clocked;job=queued(client)
    with database(client.app.state.var_dir) as db:
        db.execute("UPDATE runtime_controls SET stopped=1,reason='original protective STOP' WHERE id=1")
        db.execute("INSERT INTO budgets VALUES('qa-cost',100,0,20)")
        db.execute("INSERT INTO budget_reservations VALUES('qa-unknown','qa-cost',20,NULL,'RESERVED','synthetic')")
    sample['wall_ns']+=60*NS
    assert beat(client,job).status_code==409
    # Stop scanner is a declared double here: these tests cover approval/CAS,
    # not the separate actual OS process ownership evidence.
    monkeypatch.setattr(recovery.releases,'_offline',lambda path:None)
    return client,sample,job,recovery


def approval(preview):
    from scripts import queue_clock_recovery as recovery
    return dict(preview_id=preview['preview_id'],preview_sha256=preview['preview_sha256'],
                operation_id='qa-clock-recovery',actor='independent-local-operator',
                reason='Synthetic clock-domain recovery review',confirmation=recovery.CONFIRMATION)


def test_qa_clock_approval_invalidates_old_fence_once_preserving_stop_attempt_unknown_money(clocked,monkeypatch):
    client,sample,job,recovery=blocked_recovery(clocked,monkeypatch)
    root=client.app.state.var_dir
    with database(root) as db:
        before=tuple(db.execute("SELECT * FROM budgets WHERE category='qa-cost'").fetchone())
        stop=tuple(db.execute('SELECT * FROM runtime_controls').fetchone())
        proofs=[tuple(r) for r in db.execute('SELECT * FROM queue_lease_proofs')]
    preview=recovery.preview_recovery(root)
    result=recovery.approve_recovery(root,**approval(preview))
    assert result['clock_epoch']==preview['clock_epoch']+1
    assert result['automatic_resume'] is False and result['unknown_costs_settled'] is False
    assert recovery.approve_recovery(root,**approval(preview))==result
    with database(root) as db:
        assert tuple(db.execute("SELECT * FROM budgets WHERE category='qa-cost'").fetchone())==before
        assert tuple(db.execute('SELECT * FROM runtime_controls').fetchone())==stop
        assert [tuple(r) for r in db.execute('SELECT * FROM queue_lease_proofs')]==proofs
        assert tuple(db.execute("SELECT actual_cents,status FROM budget_reservations WHERE id='qa-unknown'").fetchone())==(None,'RESERVED')
        row=db.execute('SELECT status,attempt,fence FROM jobs WHERE id=?',(job['id'],)).fetchone()
        assert tuple(row)==('FAILED',job['attempt'],job['fence']+1)
    assert beat(client,job).status_code==409
    assert claim(client) is None


@pytest.mark.parametrize('change',['task','budget','stop','boot','wall_jump'])
def test_qa_clock_recovery_preview_cannot_approve_changed_facts(clocked,monkeypatch,change):
    client,sample,job,recovery=blocked_recovery(clocked,monkeypatch);root=client.app.state.var_dir
    preview=recovery.preview_recovery(root)
    if change=='boot':sample['domain_sha256']='c'*64
    elif change=='wall_jump':sample['wall_ns']+=6*NS
    else:
        with database(root) as db:
            if change=='task':db.execute('UPDATE jobs SET fence=fence+1 WHERE id=?',(job['id'],))
            elif change=='budget':db.execute("UPDATE budgets SET limit_cents=101 WHERE category='qa-cost'")
            else:db.execute("UPDATE runtime_controls SET reason='changed stop evidence' WHERE id=1")
    with pytest.raises(recovery.releases.ReleaseError) as caught:
        recovery.approve_recovery(root,**approval(preview))
    assert caught.value.code=='QUEUE_CLOCK_PREVIEW_STALE'
    assert stored(client)['status']=='RECOVERY_REQUIRED'


def test_qa_clock_recovery_rejects_live_or_unknown_process_even_if_clock_fixed(clocked,monkeypatch):
    client,sample,job,recovery=blocked_recovery(clocked,monkeypatch)
    def denied(path):raise recovery.releases.ReleaseError('PROCESS_OWNERSHIP_UNKNOWN','synthetic inaccessible worker')
    monkeypatch.setattr(recovery.releases,'_offline',denied)
    with pytest.raises(recovery.releases.ReleaseError) as caught:recovery.preview_recovery(client.app.state.var_dir)
    assert caught.value.code=='PROCESS_OWNERSHIP_UNKNOWN'
    assert stored(client)['status']=='RECOVERY_REQUIRED'


def test_qa_blocked_startup_skips_publication_recovery_and_scheduler(clocked,monkeypatch):
    from apps.api import main,shadow_runtime
    client,sample=clocked;job=queued(client)
    sample['wall_ns']+=60*NS
    assert beat(client,job).status_code==409
    calls=[]
    monkeypatch.setattr(main,'recover_publications',lambda *a:calls.append('publication'))
    monkeypatch.setattr(shadow_runtime,'start_scheduler',lambda *a:calls.append('scheduler'))
    restarted=create_app(client.app.state.var_dir)
    with TestClient(restarted):
        assert calls==[]
    assert stored(client)['status']=='RECOVERY_REQUIRED'


def test_qa_successful_idempotency_cache_cannot_bypass_clock_guard(clocked):
    client,sample=clocked;job=queued(client)
    path='/api/v1/internal/jobs/'+job['id']+'/heartbeat'
    headers={'Authorization':'Bearer '+client.app.state.tokens['research_worker'],'Idempotency-Key':'qa-repeated-heartbeat'}
    body={'worker_id':'document-test-worker','fence':job['fence']}
    assert client.post(path,json=body,headers=headers).status_code==200
    sample['wall_ns']+=60*NS
    result=client.post(path,json=body,headers=headers)
    assert result.status_code==409,result.text
    assert stored(client)['status']=='RECOVERY_REQUIRED'


def test_qa_publication_owner_is_unknown_on_clock_anomaly_not_orphan(clocked):
    client,sample=clocked;job=queued(client)
    assert qc.job_owner_state(client.app.state.var_dir,job['id'])=='ACTIVE'
    sample['wall_ns']+=3600*NS
    assert qc.job_owner_state(client.app.state.var_dir,job['id'])=='UNKNOWN'
    assert stored(client)['status']=='HEALTHY'  # Read-only ownership does not claim durable mutation.
    assert beat(client,job).status_code==409
    assert qc.job_owner_state(client.app.state.var_dir,job['id'])=='UNKNOWN'


from tests.test_document_jobs import provider,provider_payload


@pytest.mark.parametrize('saved_response',[False,True])
def test_qa_clock_recovery_distinguishes_saved_paid_response_from_unknown_intent(clocked,monkeypatch,provider,saved_response):
    import httpx
    from apps.api import document_jobs as docs
    from scripts import queue_clock_recovery as recovery
    from services.worker.document_checkpoints import DocumentCheckpoints
    from tests.test_cont32_independent import queued_translation,resume_body
    client,sample=clocked;version,job=queued_translation(client);root=client.app.state.var_dir
    def post(path,body):
        result=write(client,path,body,role='research_worker')
        assert result.status_code==200,result.text
        return result.json()
    cp=DocumentCheckpoints(post,job,'document-test-worker',lambda:False)
    calls=[]
    def response(request):
        calls.append(1)
        return httpx.Response(200,json=provider_payload())
    if saved_response:
        first=docs.execute_translation(job['payload'],root,checkpoint=cp,transport=httpx.MockTransport(response))
        assert len(calls)==1
    else:
        cp.load();cp.save('translation:started',{'started_at':'2026-10-14T00:00:00+00:00'})
    sample['wall_ns']+=60*NS
    assert beat(client,job).status_code==409
    monkeypatch.setattr(recovery.releases,'_offline',lambda path:None)
    recovery.approve_recovery(root,**approval(recovery.preview_recovery(root)))
    failed=client.get('/api/v1/jobs/'+job['id']).json()
    assert (failed['status'],failed['attempt'],failed['fence'])==('FAILED',1,job['fence']+1)
    with database(root) as db:
        before=tuple(db.execute("SELECT * FROM budgets WHERE category='translation'").fetchone())
    resumed=write(client,'/jobs/'+job['id']+'/resume-document',resume_body(failed))
    if saved_response:
        assert resumed.status_code==200,resumed.text
        second_job=claim(client)
        assert second_job['attempt']==2 and second_job['id']==job['id']
        new_cp=DocumentCheckpoints(post,second_job,'document-test-worker',lambda:False)
        def forbidden(request):pytest.fail('Recovered persisted response must not issue a second paid request')
        second=docs.execute_translation(second_job['payload'],root,checkpoint=new_cp,transport=httpx.MockTransport(forbidden))
        assert second==first and second['actual_cost'] is None
        assert second['version_id']==version['id'] and second['cost_status']=='PENDING_PROVIDER_BILLING'
    else:
        assert resumed.status_code==409,resumed.text
        assert resumed.json()['error']['code']=='DOCUMENT_CHECKPOINT_PAID_RETRY_BLOCKED'
        assert calls==[]
    with database(root) as db:
        assert tuple(db.execute("SELECT * FROM budgets WHERE category='translation'").fetchone())==before
        assert tuple(db.execute("SELECT estimate_cents,actual_cents,status FROM budget_reservations WHERE category='translation'").fetchone())==(20,None,'RESERVED')


@pytest.mark.parametrize('failure',['missing','time_denied','children_denied','offsets_denied','partial','bad_pid'])
def test_qa_proc_namespace_fallback_requires_positive_absence(monkeypatch,failure):
    import errno
    from pathlib import Path
    original_read=Path.read_text
    def link(path):
        if path=='/proc/self/ns/pid':return 'invalid' if failure=='bad_pid' else 'pid:[1234]'
        if path=='/proc/self/ns/time' and failure=='time_denied':raise PermissionError(errno.EACCES,'denied')
        if path=='/proc/self/ns/time_for_children':
            if failure=='children_denied':raise PermissionError(errno.EACCES,'denied')
            if failure=='partial':return 'time:[55]'
        raise FileNotFoundError(errno.ENOENT,'absent')
    def read(path,*a,**kw):
        if str(path)=='/proc/self/timens_offsets':
            if failure=='offsets_denied':raise PermissionError(errno.EACCES,'denied')
            raise FileNotFoundError(errno.ENOENT,'absent')
        return original_read(path,*a,**kw)
    monkeypatch.setattr(qc.os,'readlink',link)
    monkeypatch.setattr(Path,'read_text',read)
    if failure=='missing':
        assert qc._time_domain_identity()=={'scope':'NO_TIMENS_SURFACES_PID_DOMAIN','identity':'pid:[1234]'}
    else:
        with pytest.raises((OSError,ValueError)):qc._time_domain_identity()


@pytest.mark.parametrize('jump_only',[False,True])
def test_qa_api_owned_publication_can_finish_after_lease_but_not_after_clock_jump(clocked,monkeypatch,jump_only):
    from apps.api import jobs,document_jobs as docs
    client,sample=clocked;job=queued(client)
    result=docs.execute_parse(job['payload'],client.app.state.var_dir)
    publisher=jobs.publishers['document_parse']
    def delayed(*args,**kwargs):
        published=publisher(*args,**kwargs)
        # API already accepted a current worker fence and holds its write transaction.
        # A slow publish is legitimate; an inconsistent time domain is not.
        sample['wall_ns']+=60*NS
        if not jump_only:sample['mono_ns']+=60*NS
        return published
    monkeypatch.setitem(jobs.publishers,'document_parse',delayed)
    response=write(client,'/internal/jobs/'+job['id']+'/complete',
                   {'worker_id':'document-test-worker','fence':job['fence'],'result':result},role='research_worker')
    assert response.status_code==(409 if jump_only else 200),response.text
    visible=client.get('/api/v1/document-jobs/parses/'+result['id'])
    assert visible.status_code==(409 if jump_only else 200),visible.text
    current=client.get('/api/v1/jobs/'+job['id']).json()
    assert current['status']==('RUNNING' if jump_only else 'SUCCEEDED')
    assert stored(client)['status']==('RECOVERY_REQUIRED' if jump_only else 'HEALTHY')
