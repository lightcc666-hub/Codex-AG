"""Independent E052 fault cases. Synthetic documents/providers only.

MemoryCheckpoints tests executor callback semantics, not disk durability; API
persistence and actual process boundaries are separately identified below.
"""
from copy import deepcopy
import errno
import json
import sqlite3
import os
from pathlib import Path
import subprocess
import sys

import httpx
import pytest

from apps.api import document_jobs as docs
from apps.api.core import database
from tests.test_document_jobs import source, write, claim, complete, parsed_source, provider, provider_payload


class MemoryCheckpoints:
    def __init__(self, rows=None, fail_after=None, fail_before=None):
        self.rows = deepcopy(rows or {})
        self.fail_after = fail_after
        self.fail_before = fail_before

    def load(self):
        return deepcopy(self.rows)

    def save(self, key, data):
        if key == self.fail_before:
            raise OSError(errno.ENOSPC, 'synthetic checkpoint disk full')
        if key in self.rows:
            assert self.rows[key] == data
        self.rows[key] = deepcopy(data)
        if key == self.fail_after:
            raise RuntimeError('synthetic execution interruption after saved checkpoint')


def queued_text(client):
    version=source(client,content='First original paragraph.\n\nFormula $x=-2$.\n\nLast original paragraph.')
    response=write(client,'/document-jobs/parse',{'version_id':version['id']})
    assert response.status_code==202,response.text
    return version,claim(client)


def test_qa_text_resume_uses_saved_segment_and_new_version_never_replaces_source(client,monkeypatch):
    version,job=queued_text(client)
    checkpoint=MemoryCheckpoints(fail_after='segment:1')
    with pytest.raises(RuntimeError):docs.execute_parse(job['payload'],client.app.state.var_dir,checkpoint=checkpoint)
    checkpoint.fail_after=None
    response=write(client,'/research-items/'+version['item_id']+'/versions',
                   {'version':'v2','content':'Entirely new source must not enter old job.','license':'CC-BY-4.0'})
    assert response.status_code==201,response.text
    original=docs._segment
    observed=[]
    def segment(text,page,index):
        observed.append(text)
        return original(text,page,index)
    monkeypatch.setattr(docs,'_segment',segment)
    result=docs.execute_parse(job['payload'],client.app.state.var_dir,checkpoint=checkpoint)
    assert result['version_id']==version['id'] and result['source_sha256']==version['sha256']
    assert [s['original'] for s in result['segments']]==['First original paragraph.','Formula $x=-2$.','Last original paragraph.']
    assert 'Entirely new source' not in json.dumps(result)
    assert result['segments'][1]['formula_uncertain'] is True
    complete(client,job,result)
    assert client.get('/api/v1/document-jobs/parses/'+result['id']).status_code==200


@pytest.mark.parametrize('field,value',[('sha256','0'*64),('original','changed'),('anchor','wrong-anchor'),('formula_uncertain',True),('quality_status','VERIFIED')])
def test_qa_saved_text_checkpoint_semantics_cannot_be_tampered(client,field,value):
    _,job=queued_text(client)
    checkpoint=MemoryCheckpoints(fail_after='segment:1')
    with pytest.raises(RuntimeError):docs.execute_parse(job['payload'],client.app.state.var_dir,checkpoint=checkpoint)
    checkpoint.fail_after=None
    checkpoint.rows['segment:1']['segment'][field]=value
    with pytest.raises(ValueError,match='DOCUMENT_CHECKPOINT_INTEGRITY'):
        docs.execute_parse(job['payload'],client.app.state.var_dir,checkpoint=checkpoint)


def queued_translation(client):
    version,parsed=parsed_source(client)
    assert write(client,'/budgets',{'category':'translation','limit':'1.00'},method='PUT').status_code==200
    assert write(client,'/document-jobs/translate',{'parse_id':parsed['id'],'max_cost':'0.20'}).status_code==202
    return version,claim(client)


def test_qa_paid_intent_must_persist_before_request(client,provider):
    _,job=queued_translation(client)
    checkpoint=MemoryCheckpoints(fail_before='translation:started')
    def unexpected(request):pytest.fail('paid request occurred before intent durability')
    with pytest.raises(OSError) as caught:
        docs.execute_translation(job['payload'],client.app.state.var_dir,checkpoint=checkpoint,transport=httpx.MockTransport(unexpected))
    assert caught.value.errno==errno.ENOSPC and checkpoint.rows=={}


def test_qa_response_not_persisted_never_repeats_paid_request_or_releases_budget(client,provider):
    _,job=queued_translation(client)
    checkpoint=MemoryCheckpoints(fail_before='translation:result')
    calls=[]
    def response(request):
        calls.append(request)
        return httpx.Response(200,json=provider_payload())
    with pytest.raises(OSError):
        docs.execute_translation(job['payload'],client.app.state.var_dir,checkpoint=checkpoint,transport=httpx.MockTransport(response))
    assert len(calls)==1 and set(checkpoint.rows)=={'translation:started'}
    checkpoint.fail_before=None
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as caught:
        docs.execute_translation(job['payload'],client.app.state.var_dir,checkpoint=checkpoint,transport=httpx.MockTransport(response))
    assert caught.value.detail['code']=='PAID_RETRY_BLOCKED' and len(calls)==1
    with database(client.app.state.var_dir) as db:
        row=db.execute("SELECT estimate_cents,actual_cents,status FROM budget_reservations WHERE category='translation'").fetchone()
        assert tuple(row)==(20,None,'RESERVED')


def test_qa_saved_translation_response_reused_once_with_original_unknown_bill(client,provider):
    version,job=queued_translation(client)
    checkpoint=MemoryCheckpoints()
    calls=[]
    def response(request):
        calls.append(request)
        return httpx.Response(200,json=provider_payload())
    first=docs.execute_translation(job['payload'],client.app.state.var_dir,checkpoint=checkpoint,transport=httpx.MockTransport(response))
    with database(client.app.state.var_dir) as db:
        db.execute('UPDATE jobs SET attempt=2 WHERE id=?',(job['id'],))
    second=docs.execute_translation(job['payload'],client.app.state.var_dir,checkpoint=checkpoint,transport=httpx.MockTransport(response))
    assert second==first and len(calls)==1
    assert second['version_id']==version['id'] and second['actual_cost'] is None
    assert second['cost_status']=='PENDING_PROVIDER_BILLING'


def checkpoint_body(job):
    return dict(worker_id='document-test-worker',attempt=job['attempt'],fence=job['fence'])


def checkpoint_read(client,job,**changes):
    return write(client,f"/internal/jobs/{job['id']}/document-checkpoints/read",{**checkpoint_body(job),**changes},role='research_worker')


def checkpoint_write(client,job,binding,key,data,**changes):
    return write(client,f"/internal/jobs/{job['id']}/document-checkpoints/write",
                 {**checkpoint_body(job),'binding_sha256':binding,'unit_key':key,'data':data,**changes},role='research_worker')


def initialized(client):
    version,job=queued_text(client)
    response=checkpoint_read(client,job)
    assert response.status_code==200,response.text
    return version,job,response.json()['binding_sha256']


def test_qa_api_persistent_prefix_idempotence_conflict_and_no_holes(client):
    _,job,binding=initialized(client)
    manifest={'source_type':'text/plain','segment_count':3}
    first=checkpoint_write(client,job,binding,'parse:manifest',manifest)
    assert first.status_code==200,first.text
    duplicate=checkpoint_write(client,job,binding,'parse:manifest',manifest)
    assert duplicate.status_code==200 and duplicate.json()['duplicate'] is True
    assert duplicate.json()['sha256']==first.json()['sha256']
    conflict=checkpoint_write(client,job,binding,'parse:manifest',{**manifest,'segment_count':2})
    assert conflict.status_code==409 and conflict.json()['error']['code']=='DOCUMENT_CHECKPOINT_CONFLICT'
    gap=checkpoint_write(client,job,binding,'segment:2',{'segment':docs._segment('second',1,1)})
    assert gap.status_code==409 and gap.json()['error']['code']=='DOCUMENT_CHECKPOINT_PREFIX'
    saved=checkpoint_write(client,job,binding,'segment:1',{'segment':docs._segments('First original paragraph.',1)[0]})
    assert saved.status_code==200,saved.text
    with database(client.app.state.var_dir,docs.CATALOG) as db:
        assert db.execute('SELECT COUNT(*) FROM document_checkpoints WHERE job_id=?',(job['id'],)).fetchone()[0]==2
    assert list(checkpoint_read(client,job).json()['entries'])==['parse:manifest','segment:1']


@pytest.mark.parametrize('mutation',['attempt','fence','worker','expired','cancelled','binding'])
def test_qa_api_checkpoint_rejects_old_or_cancelled_writer(client,mutation):
    _,job,binding=initialized(client)
    changes={}
    if mutation=='attempt':changes['attempt']=job['attempt']+1
    elif mutation=='fence':changes['fence']=job['fence']+1
    elif mutation=='worker':changes['worker_id']='unrelated-worker'
    elif mutation=='binding':binding='0'*64
    elif mutation=='cancelled':assert write(client,'/jobs/'+job['id']+'/cancel').status_code==200
    else:
        with database(client.app.state.var_dir) as db:db.execute('UPDATE jobs SET lease_until=0 WHERE id=?',(job['id'],))
    result=checkpoint_write(client,job,binding,'parse:manifest',{'source_type':'text/plain','segment_count':3},**changes)
    assert result.status_code==409,result.text
    with database(client.app.state.var_dir,docs.CATALOG) as db:
        assert db.execute('SELECT COUNT(*) FROM document_checkpoints WHERE job_id=?',(job['id'],)).fetchone()[0]==0


@pytest.mark.parametrize('role',['owner','viewer','researcher','evaluator','library_worker'])
def test_qa_checkpoint_internal_api_does_not_expand_roles(client,role):
    _,job=queued_text(client)
    result=write(client,f"/internal/jobs/{job['id']}/document-checkpoints/read",checkpoint_body(job),role=role)
    assert result.status_code==403,result.text


def test_qa_checkpoint_storage_full_rolls_back_unit_and_event(client,monkeypatch):
    from apps.api import jobs
    _,job,binding=initialized(client)
    previous=jobs.event
    def full(conn,jid,state,detail=None):
        if state=='DOCUMENT_CHECKPOINT_COMMITTED':raise sqlite3.OperationalError('database or disk is full')
        return previous(conn,jid,state,detail)
    monkeypatch.setattr(jobs,'event',full)
    result=checkpoint_write(client,job,binding,'parse:manifest',{'source_type':'text/plain','segment_count':3})
    assert result.status_code==507,result.text
    assert result.json()['error']['code']=='DOCUMENT_CHECKPOINT_STORAGE_FULL'
    with database(client.app.state.var_dir,docs.CATALOG) as db:
        assert db.execute('SELECT COUNT(*) FROM document_checkpoints WHERE job_id=?',(job['id'],)).fetchone()[0]==0
    with database(client.app.state.var_dir) as db:
        assert db.execute("SELECT COUNT(*) FROM job_events WHERE job_id=? AND event='DOCUMENT_CHECKPOINT_COMMITTED'",(job['id'],)).fetchone()[0]==0


def test_qa_corrupt_persisted_checkpoint_is_not_silently_recomputed(client):
    from apps.api import document_checkpoints as checkpoints
    _,job,binding=initialized(client)
    assert checkpoint_write(client,job,binding,'parse:manifest',{'source_type':'text/plain','segment_count':3}).status_code==200
    with database(client.app.state.var_dir,docs.CATALOG) as db:
        db.execute('DROP TRIGGER document_checkpoints_no_update')
        db.execute("UPDATE document_checkpoints SET sha256=? WHERE job_id=?",('0'*64,job['id']))
        checkpoints.apply_schema(db)
    result=checkpoint_read(client,job)
    assert result.status_code==409,result.text
    assert result.json()['error']['code']=='DOCUMENT_CHECKPOINT_INTEGRITY'
    with database(client.app.state.var_dir,docs.CATALOG) as db:
        assert db.execute('SELECT sha256 FROM document_checkpoints WHERE job_id=?',(job['id'],)).fetchone()[0]=='0'*64


def terminate_document(client,job,cancel=False):
    if cancel:assert write(client,'/jobs/'+job['id']+'/cancel').status_code==200
    result=write(client,'/internal/jobs/'+job['id']+'/complete',
                 {'worker_id':'document-test-worker','fence':job['fence'],'error':'synthetic stopped execution'},role='research_worker')
    assert result.status_code==200,result.text
    return result.json()


def resume_body(job):
    return {'expected_attempt':job['attempt'],'expected_fence':job['fence'],'reason':'Independent explicit recovery review'}


@pytest.mark.parametrize('cancel',[False,True])
def test_qa_owner_resume_keeps_job_prefix_and_attempt_history_fences_old_worker(client,cancel):
    _,job,binding=initialized(client)
    assert checkpoint_write(client,job,binding,'parse:manifest',{'source_type':'text/plain','segment_count':3}).status_code==200
    terminate_document(client,job,cancel)
    summary=client.get('/api/v1/jobs/'+job['id']+'/document-checkpoints').json()
    assert summary['unit_count']==1
    assert 'First original paragraph.' not in json.dumps(summary)
    resumed=write(client,'/jobs/'+job['id']+'/resume-document',resume_body(job))
    assert resumed.status_code==200,resumed.text
    assert resumed.json()['id']==job['id'] and resumed.json()['attempt']==job['attempt']
    assert resumed.json()['fence']==job['fence']+1
    stale=write(client,'/jobs/'+job['id']+'/resume-document',resume_body(job))
    assert stale.status_code==409 and stale.json()['error']['code']=='DOCUMENT_RESUME_STALE'
    next_job=claim(client)
    assert next_job['id']==job['id'] and next_job['attempt']==job['attempt']+1
    assert checkpoint_read(client,job).status_code==409
    recovered=checkpoint_read(client,next_job)
    assert recovered.status_code==200,recovered.text
    assert recovered.json()['binding_sha256']==binding
    assert list(recovered.json()['entries'])==['parse:manifest']


@pytest.mark.parametrize('role',['viewer','researcher','evaluator','library_worker','research_worker'])
def test_qa_resume_is_explicit_owner_action_only(client,role):
    _,job=queued_text(client)
    terminate_document(client,job)
    result=write(client,'/jobs/'+job['id']+'/resume-document',resume_body(job),role=role)
    assert result.status_code==403,result.text


def test_qa_resume_cannot_reset_exhausted_attempts(client):
    _,job=queued_text(client)
    terminate_document(client,job)
    with database(client.app.state.var_dir) as db:db.execute('UPDATE jobs SET attempt=3 WHERE id=?',(job['id'],))
    result=write(client,'/jobs/'+job['id']+'/resume-document',{**resume_body(job),'expected_attempt':3})
    assert result.status_code==409,result.text
    assert result.json()['error']['code']=='DOCUMENT_CHECKPOINT_ATTEMPTS_EXHAUSTED'
    assert client.get('/api/v1/jobs/'+job['id']).json()['attempt']==3


def test_qa_unknown_paid_outcome_cannot_resume_or_reset_reserved_money(client,provider):
    _,job=queued_translation(client)
    response=checkpoint_read(client,job)
    assert response.status_code==200,response.text
    binding=response.json()['binding_sha256']
    assert checkpoint_write(client,job,binding,'translation:started',{'started_at':'2026-10-13T00:00:00+00:00'}).status_code==200
    terminate_document(client,job)
    result=write(client,'/jobs/'+job['id']+'/resume-document',resume_body(job))
    assert result.status_code==409,result.text
    assert result.json()['error']['code']=='DOCUMENT_CHECKPOINT_PAID_RETRY_BLOCKED'
    with database(client.app.state.var_dir) as db:
        assert tuple(db.execute("SELECT estimate_cents,actual_cents,status FROM budget_reservations WHERE category='translation'").fetchone())==(20,None,'RESERVED')
        assert tuple(db.execute('SELECT attempt,status FROM jobs WHERE id=?',(job['id'],)).fetchone())==(1,'FAILED')


def test_qa_actual_process_exit_after_sqlite_prefix_preserves_bytes_on_new_lease(client,monkeypatch):
    from services.worker.document_checkpoints import DocumentCheckpoints
    _,job=queued_text(client)
    root=Path(__file__).resolve().parents[1]
    script='''import json,os,sys
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.document_jobs import execute_parse
from services.worker.document_checkpoints import DocumentCheckpoints
from tests.test_document_jobs import write
app=create_app(sys.argv[1]);job=json.loads(sys.argv[2])
with TestClient(app) as client:
    def post(path,body):
        response=write(client,path,body,role='research_worker')
        assert response.status_code==200,response.text
        value=response.json()
        if path.endswith('/write') and body['unit_key']=='segment:1':os._exit(82)
        return value
    checkpoint=DocumentCheckpoints(post,job,'document-test-worker',lambda:False)
    execute_parse(job['payload'],app.state.var_dir,checkpoint=checkpoint)
'''
    process=subprocess.run([sys.executable,'-c',script,str(client.app.state.var_dir),json.dumps(job)],
                           cwd=root,env={**os.environ,'PYTHONPATH':str(root)},capture_output=True,timeout=45)
    assert process.returncode==82,process.stderr.decode()
    with database(client.app.state.var_dir,docs.CATALOG) as db:
        before=[tuple(row) for row in db.execute('SELECT unit_key,payload,sha256 FROM document_checkpoints WHERE job_id=? ORDER BY unit_index',(job['id'],))]
    assert [row[0] for row in before]==['parse:manifest','segment:1']
    with database(client.app.state.var_dir) as db:db.execute('UPDATE jobs SET lease_until=0 WHERE id=?',(job['id'],))
    next_job=claim(client)
    assert next_job['id']==job['id'] and next_job['attempt']==2 and next_job['fence']>job['fence']
    def post(path,body):
        response=write(client,path,body,role='research_worker')
        assert response.status_code==200,response.text
        return response.json()
    observed=[]
    original=docs._segment
    def segment(text,page,index):
        # API validation also computes metadata; count only executor work.
        if sys._getframe(1).f_code.co_name=='_parse_incremental':observed.append(index)
        return original(text,page,index)
    monkeypatch.setattr(docs,'_segment',segment)
    checkpoint=DocumentCheckpoints(post,next_job,'document-test-worker',lambda:False)
    result=docs.execute_parse(next_job['payload'],client.app.state.var_dir,checkpoint=checkpoint)
    assert observed==[1,2], 'Previously committed first paragraph was recomputed'
    with database(client.app.state.var_dir,docs.CATALOG) as db:
        after=[tuple(row) for row in db.execute('SELECT unit_key,payload,sha256 FROM document_checkpoints WHERE job_id=? ORDER BY unit_index',(job['id'],))]
    assert after[:2]==before and len(after)==4
    complete(client,next_job,result)
    assert client.get('/api/v1/document-jobs/parses/'+result['id']).json()['publication_status']=='PUBLISHED'


def test_qa_two_database_candidate_migration_failure_preserves_old_facts_and_can_revalidate(tmp_path,monkeypatch):
    from scripts import application_releases as releases
    from apps.api import document_checkpoints as checkpoints,minute_schema
    for name,text in [('business.sqlite','original STOP and 20-cent reservation'),(docs.CATALOG,'original fixed paper v1')]:
        with sqlite3.connect(tmp_path/name) as db:
            db.execute('CREATE TABLE preserved(value TEXT)')
            db.execute('INSERT INTO preserved VALUES(?)',(text,))
    package={'manifest':{'migrations':[
        {'registered_id':'offline-minute-metadata-v1','database':'business.sqlite','from_version':0,'to_version':2,'reversible':True},
        {'registered_id':'offline-document-checkpoints-v1','database':docs.CATALOG,'from_version':0,'to_version':1,'reversible':True},
    ]}}
    original=checkpoints.apply_schema
    def fail_second(db):
        original(db)
        raise OSError(errno.ENOSPC,'synthetic second candidate database full')
    with monkeypatch.context() as patch:
        patch.setattr(checkpoints,'apply_schema',fail_second)
        with pytest.raises(OSError):releases._migration(package,tmp_path,{})
    with sqlite3.connect(tmp_path/'business.sqlite') as db:
        assert db.execute('PRAGMA user_version').fetchone()==(2,)
        assert db.execute('SELECT value FROM preserved').fetchone()==('original STOP and 20-cent reservation',)
        minute_schema.validate_schema(db)
    with sqlite3.connect(tmp_path/docs.CATALOG) as db:
        assert db.execute('PRAGMA user_version').fetchone()==(0,)
        assert db.execute('SELECT value FROM preserved').fetchone()==('original fixed paper v1',)
        assert db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'document_checkpoint%'").fetchall()==[]
    releases._migration(package,tmp_path,{})
    with sqlite3.connect(tmp_path/docs.CATALOG) as db:
        assert db.execute('PRAGMA user_version').fetchone()==(1,)
        checkpoints.validate_schema(db)
