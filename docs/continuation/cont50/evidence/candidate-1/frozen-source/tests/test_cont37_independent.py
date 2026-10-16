"""Independent safe diagnostic persistence; synthetic errors, no live worker/services."""
import errno
import json
import sqlite3
import pytest
from fastapi import HTTPException
from apps.api.core import database
from apps.api import jobs,document_checkpoints
from tests.test_cont32_checkpoints import queued,manifest
from tests.test_document_jobs import write,claim


def diagnostic(**changes):
    return {'version':1,'stage':'CHECKPOINT_WRITE','unit_key':'segment:1',
            'code':'DOCUMENT_CHECKPOINT_STORAGE_FULL','binding_sha256':None,
            'outcome':'UNKNOWN','authority':'WORKER_OBSERVATION',**changes}
def complete(client,job,diag=None,**changes):
    return write(client,'/internal/jobs/'+job['id']+'/complete',
      {'worker_id':'document-test-worker','fence':job['fence'],'error':'Safe checkpoint observation',
       'document_diagnostic':diagnostic() if diag is None else diag,**changes},role='research_worker')
def history(client,job):
    r=client.get('/api/v1/jobs/'+job['id']+'/document-diagnostics');assert r.status_code==200,r.text
    return r.json()['items']
def stored(client,job):
    with database(client.app.state.var_dir) as c:
        return dict(c.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone()),[tuple(r) for r in c.execute('SELECT * FROM job_events WHERE job_id=? ORDER BY seq',(job['id'],))]


def test_independent_diagnostic_failed_completion_and_read_only_history(client,monkeypatch):
    job=queued(client);d=diagnostic(binding_sha256=manifest(client,job));r=complete(client,job,d)
    assert r.status_code==200 and r.json()['status']=='FAILED',r.text
    before=stored(client,job)
    monkeypatch.setattr(document_checkpoints,'inspect_checkpoints',lambda *a:pytest.fail('diagnostic GET must not read document checkpoints'))
    one=history(client,job);assert len(one)==1
    assert one[0]['attempt']==1 and one[0]['fence']==job['fence'] and one[0]['diagnostic']==d
    assert history(client,job)==one and stored(client,job)==before


@pytest.mark.parametrize('field,value',[('outcome','NOT_COMMITTED'),('authority','API_VERIFIED'),
 ('version',2),('code','FULL_SECRET_PASSPHRASE'),('unit_key','file:///private/secret'),
 ('binding_sha256','secret'),('response_body','SECRET_DOCUMENT_TEXT'),('headers',{'Authorization':'SECRET'})])
def test_independent_invalid_diagnostic_no_terminal_side_effect(client,field,value):
    job=queued(client);before=stored(client,job)
    r=complete(client,job,diagnostic(**{field:value}));assert r.status_code==422,r.text
    assert stored(client,job)==before and history(client,job)==[]


def test_independent_read_diagnostic_has_no_unit_key(client):
    job=queued(client);r=complete(client,job,diagnostic(stage='CHECKPOINT_READ'))
    assert r.status_code==422 and history(client,job)==[]
    r=complete(client,job,diagnostic(stage='CHECKPOINT_READ',unit_key=None));assert r.status_code==200,r.text


@pytest.mark.parametrize('changes',[{'error':None},{'error':'   '},{'result':{'unexpected':'success'}}])
def test_independent_invalid_diagnostic_completion_combination(client,changes):
    job=queued(client);before=stored(client,job);r=complete(client,job,**changes)
    assert r.status_code in (409,422),r.text
    assert stored(client,job)==before


def test_independent_stale_fence_does_not_append_observation(client):
    job=queued(client);before=stored(client,job);r=complete(client,job,fence=job['fence']+1)
    assert r.status_code==409 and stored(client,job)==before and history(client,job)==[]


def test_independent_cancel_terminal_keeps_unknown_observation(client):
    job=queued(client);assert write(client,'/jobs/'+job['id']+'/cancel').status_code==200
    r=complete(client,job);assert r.status_code==200 and r.json()['status']=='CANCELLED',r.text
    assert history(client,job)[0]['diagnostic']['outcome']=='UNKNOWN'
    assert client.get('/api/v1/jobs/'+job['id']).json()['cancel_requested']


def test_independent_event_failure_rolls_back_terminal_and_diagnostic(client,monkeypatch):
    job=queued(client);before=stored(client,job);original=jobs.event
    def fail_diagnostic(c,jid,name,*args,**kwargs):
        original(c,jid,name,*args,**kwargs)
        if name=='DOCUMENT_STORAGE_DIAGNOSTIC':raise sqlite3.OperationalError('independent injected event write refusal')
    monkeypatch.setattr(jobs,'event',fail_diagnostic)
    r=complete(client,job);assert r.status_code==503,r.text
    assert stored(client,job)==before and history(client,job)==[]


def test_independent_old_diagnostic_preserved_after_explicit_resume(client):
    job=queued(client);manifest(client,job);assert complete(client,job).status_code==200
    original=history(client,job)
    resumed=write(client,'/jobs/'+job['id']+'/resume-document',{'expected_attempt':job['attempt'],'expected_fence':job['fence'],'reason':'Operator has reviewed durable prefix and unknown outcome'})
    assert resumed.status_code==200,resumed.text
    new=claim(client);assert new['id']==job['id'] and new['attempt']==2
    assert complete(client,new,diagnostic(code='DOCUMENT_CHECKPOINT_STORAGE_READ_ONLY')).status_code==200
    all_items=history(client,job);assert len(all_items)==2 and all_items[0]==original[0]
    assert all_items[1]['attempt']==2 and all_items[1]['fence']>all_items[0]['fence']


@pytest.mark.parametrize('role',['owner','researcher','viewer','evaluator','library_worker'])
def test_independent_nonworker_cannot_complete_with_diagnostic(client,role):
    job=queued(client);r=write(client,'/internal/jobs/'+job['id']+'/complete',
       {'worker_id':'document-test-worker','fence':job['fence'],'error':'safe','document_diagnostic':diagnostic()},role=role)
    assert r.status_code==403 and history(client,job)==[]


@pytest.mark.parametrize('number,expected,http',[(sqlite3.SQLITE_FULL,'DOCUMENT_CHECKPOINT_STORAGE_FULL',507),
 (sqlite3.SQLITE_BUSY,'DOCUMENT_CHECKPOINT_STORAGE_LOCKED',503),(sqlite3.SQLITE_LOCKED,'DOCUMENT_CHECKPOINT_STORAGE_LOCKED',503),
 (sqlite3.SQLITE_READONLY|256,'DOCUMENT_CHECKPOINT_STORAGE_READ_ONLY',503),(sqlite3.SQLITE_IOERR,'DOCUMENT_CHECKPOINT_STORAGE_UNAVAILABLE',503)])
def test_independent_sqlite_native_code_classification_not_arbitrary_message(number,expected,http):
    # Synthetic native-code exception, not actual SQLite capacity exhaustion evidence.
    exc=sqlite3.OperationalError('SECRET response says full but is not classification authority');exc.sqlite_errorcode=number
    with pytest.raises(HTTPException) as raised:document_checkpoints._storage_error(exc)
    assert raised.value.status_code==http and raised.value.detail['code']==expected
    assert 'SECRET' not in str(raised.value.detail)


@pytest.mark.parametrize('number,expected,http',[(errno.ENOSPC,'DOCUMENT_CHECKPOINT_STORAGE_FULL',507),
 (errno.EDQUOT,'DOCUMENT_CHECKPOINT_STORAGE_QUOTA',507),(errno.EACCES,'DOCUMENT_CHECKPOINT_STORAGE_PERMISSION',503),
 (errno.EPERM,'DOCUMENT_CHECKPOINT_STORAGE_PERMISSION',503)])
def test_independent_oserror_storage_category(number,expected,http):
    with pytest.raises(HTTPException) as raised:document_checkpoints._storage_error(OSError(number,'SECRET filename and payload'))
    assert raised.value.status_code==http and raised.value.detail['code']==expected
    assert 'SECRET' not in str(raised.value.detail)


def test_independent_misleading_full_text_not_capacity_evidence():
    with pytest.raises(HTTPException) as raised:document_checkpoints._storage_error(sqlite3.OperationalError('provider says full of confidential text'))
    assert raised.value.status_code==503 and raised.value.detail['code']=='DOCUMENT_CHECKPOINT_STORAGE_UNAVAILABLE'


def test_independent_non_document_job_rejects_diagnostic(client):
    job=queued(client)
    with database(client.app.state.var_dir) as c:c.execute("UPDATE jobs SET kind='backtest' WHERE id=?",(job['id'],))
    before=stored(client,job)
    assert complete(client,job).status_code in (409,422)
    assert stored(client,job)==before
    assert client.get('/api/v1/jobs/'+job['id']+'/document-diagnostics').status_code==404


def test_independent_corrupt_stored_detail_never_returns_secret(client):
    job=queued(client);assert complete(client,job).status_code==200
    with database(client.app.state.var_dir) as c:
        c.execute("UPDATE job_events SET detail=? WHERE job_id=? AND event='DOCUMENT_STORAGE_DIAGNOSTIC'",
                  (json.dumps({'attempt':1,'fence':job['fence'],'diagnostic':diagnostic(),'original_text':'TOP_SECRET_SOURCE'}),job['id']))
    r=client.get('/api/v1/jobs/'+job['id']+'/document-diagnostics')
    assert r.status_code==409 and 'TOP_SECRET_SOURCE' not in r.text


@pytest.mark.parametrize('http,code,expected',[(507,'DOCUMENT_CHECKPOINT_STORAGE_FULL','DOCUMENT_CHECKPOINT_STORAGE_FULL'),
 (500,'DOCUMENT_CHECKPOINT_STORAGE_FULL','CHECKPOINT_API_REJECTED'),(507,'UNKNOWN_SECRET_CODE','CHECKPOINT_API_REJECTED')])
def test_independent_transport_never_leaks_unknown_body_and_does_not_retry(http,code,expected):
    import httpx
    from services.worker.document_checkpoints import DocumentCheckpoints,CheckpointFailure
    calls=[];request=httpx.Request('POST','https://secret-host.invalid/SECRET_PATH',headers={'Authorization':'SECRET_AUTH'})
    response=httpx.Response(http,json={'error':{'code':code,'message':'SECRET_ORIGINAL_TEXT'}},request=request)
    def send(*a,**k):
        calls.append(a);raise httpx.HTTPStatusError('SECRET_EXCEPTION',request=request,response=response)
    cp=DocumentCheckpoints(send,{'id':'docjob','attempt':1,'fence':1},'worker',lambda:False)
    with pytest.raises(CheckpointFailure) as caught:cp.load()
    d=caught.value.diagnostic.model_dump()
    assert len(calls)==1 and d['code']==expected and d['outcome']=='UNKNOWN'
    assert d['unit_key'] is None and d['binding_sha256'] is None
    assert 'SECRET' not in str(caught.value)+json.dumps(d) and caught.value.__context__ is None


def test_independent_transport_write_unknown_retains_unit_and_binding():
    import httpx
    from services.worker.document_checkpoints import DocumentCheckpoints,CheckpointFailure
    calls=[]
    def send(path,payload):
        calls.append((path,payload))
        if path.endswith('/read'):return {'binding_sha256':'a'*64,'entries':{}}
        raise httpx.ReadTimeout('SECRET original response lost',request=httpx.Request('POST','https://SECRET.invalid'))
    cp=DocumentCheckpoints(send,{'id':'docjob','attempt':1,'fence':1},'worker',lambda:False);cp.load()
    with pytest.raises(CheckpointFailure) as caught:cp.save('segment:1',{'text':'SECRET_SOURCE'})
    d=caught.value.diagnostic.model_dump()
    assert len(calls)==2 and d['code']=='CHECKPOINT_TRANSPORT_UNKNOWN' and d['outcome']=='UNKNOWN'
    assert d['unit_key']=='segment:1' and d['binding_sha256']=='a'*64
    assert 'SECRET' not in str(caught.value)+json.dumps(d) and caught.value.__context__ is None


def test_independent_translation_unit_cannot_poison_parse_history(client):
    job=queued(client);before=stored(client,job)
    r=complete(client,job,diagnostic(unit_key='translation:result'))
    assert r.status_code in (409,422) and stored(client,job)==before and history(client,job)==[]
