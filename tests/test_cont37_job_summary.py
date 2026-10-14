"""Independent opt-in queue projection; complete explicit details remain available."""
import json
import pytest
from apps.api import jobs,response_payloads
from apps.api.core import database


@pytest.fixture
def stored_job(client):
    payload={'task_id':'fixed-input','nested':{'preserve':'input details'}}
    result={'diagnostic':'full evidence stays retrievable','large':'A'*1048576,'last':'TAIL_MUST_NOT_TRUNCATE'}
    with database(client.app.state.var_dir) as c:
        c.execute('INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,attempt,fence,worker,lease_until,cancel_requested,result,error) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  ('summary-golden','document_parse',json.dumps(payload),'FAILED','2026-10-01T00:00:00+00:00','2026-10-01T01:00:00+00:00',2,7,'prior-worker',123456.0,1,json.dumps(result),'SAFE_RETAINED_FAILURE_DETAIL'))
        jobs.event(c,'summary-golden','FAILED',{'fence':7,'reason':'preserve history'})
    return payload,result


def snapshot(client):
    with database(client.app.state.var_dir) as c:
        return [tuple(r) for r in c.execute('SELECT * FROM jobs ORDER BY id')],[tuple(r) for r in c.execute('SELECT * FROM job_events ORDER BY seq')]


def test_summary_does_not_decode_or_hydrate_artifact_and_preserves_action_metadata(client,stored_job,monkeypatch):
    # A deliberately unreadable artifact result must not poison metadata listing.
    with database(client.app.state.var_dir) as c:
        c.execute('UPDATE jobs SET result=? WHERE id=?',(json.dumps({'artifact_encoding':'UNREADABLE_TEST_REFERENCE','publication_ref':{'secret':'not needed'}}),'summary-golden'))
    before=snapshot(client)
    monkeypatch.setattr(jobs,'decode',lambda *a,**k:pytest.fail('summary must not decode full job'))
    monkeypatch.setattr(response_payloads,'read_payload',lambda *a,**k:pytest.fail('summary must not read payload artifacts'))
    r=client.get('/api/v1/jobs?summary=true');assert r.status_code==200,r.text
    assert r.json()['projection']=='summary';row=r.json()['items'][0]
    assert set(row)=={'id','kind','status','created_at','updated_at','attempt','fence','worker','lease_until','cancel_requested','error'}
    assert row['id']=='summary-golden' and row['status']=='FAILED' and row['attempt']==2 and row['fence']==7
    assert row['error']=='SAFE_RETAINED_FAILURE_DETAIL' and row['worker']=='prior-worker'
    assert row['lease_until']==123456.0 and row['cancel_requested'] is True
    assert snapshot(client)==before


def test_default_and_explicit_detail_retain_complete_original_result(client,stored_job):
    payload,result=stored_job;before=snapshot(client)
    for path in ['/api/v1/jobs','/api/v1/jobs?summary=false','/api/v1/jobs/summary-golden']:
        r=client.get(path);assert r.status_code==200,r.text
        row=r.json()['items'][0] if 'items' in r.json() else r.json()
        assert row['payload']==payload and row['result']==result
        assert len(row['result']['large'])==1048576 and row['result']['last']=='TAIL_MUST_NOT_TRUNCATE'
    assert snapshot(client)==before


@pytest.mark.parametrize('role',['owner','researcher','viewer','evaluator','research_worker','library_worker'])
def test_opt_in_projection_does_not_expand_read_permissions(client,stored_job,role):
    headers={'Authorization':'Bearer '+client.app.state.tokens[role]}
    base=client.get('/api/v1/jobs',headers=headers)
    summary=client.get('/api/v1/jobs?summary=true',headers=headers)
    assert summary.status_code==base.status_code
    assert summary.status_code in (200,403)


def test_unauthenticated_summary_is_not_public(client,stored_job):
    r=client.get('/api/v1/jobs?summary=true',headers={'Authorization':'Bearer invalid'})
    assert r.status_code==401 and 'SAFE_RETAINED_FAILURE_DETAIL' not in r.text


def test_summary_keeps_200_newest_descending_timestamp_and_id(client,stored_job):
    with database(client.app.state.var_dir) as c:
        for i in range(205):
            c.execute('INSERT INTO jobs(id,kind,payload,status,created_at,updated_at) VALUES(?,?,?,?,?,?)',
                      (f'tie-{i:03d}','document_parse','{}','QUEUED','2026-10-02T00:00:00+00:00','2026-10-02T00:00:00+00:00'))
    before=snapshot(client);r=client.get('/api/v1/jobs?summary=true');assert r.status_code==200
    assert [row['id'] for row in r.json()['items']]==[f'tie-{i:03d}' for i in range(204,4,-1)]
    assert snapshot(client)==before
