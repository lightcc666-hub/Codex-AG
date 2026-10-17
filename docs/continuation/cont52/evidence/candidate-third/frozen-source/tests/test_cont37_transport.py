"""Content-free checkpoint transport and read-only diagnostic history goldens."""
import json
import sqlite3
import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from apps.api.document_diagnostics import DocumentDiagnostic, get_history
from services.worker.document_checkpoints import DocumentCheckpoints, CheckpointFailure

SECRET='secret-token-original-text'
JOB={'id':'job','attempt':1,'fence':1,'kind':'document_parse','payload':{}}


def rejected(status=507,body=None):
    request=httpx.Request('POST','https://invalid.example/'+SECRET,headers={'Authorization':SECRET})
    response=httpx.Response(status,request=request,json=body if body is not None else {'error':{'code':'DOCUMENT_CHECKPOINT_STORAGE_FULL','message':SECRET}})
    return httpx.HTTPStatusError(SECRET,request=request,response=response)


@pytest.mark.parametrize('status,body,code',[
    (507,{'error':{'code':'DOCUMENT_CHECKPOINT_STORAGE_FULL','message':SECRET}},'DOCUMENT_CHECKPOINT_STORAGE_FULL'),
    (503,{'detail':{'code':'DOCUMENT_CHECKPOINT_STORAGE_LOCKED','message':SECRET}},'DOCUMENT_CHECKPOINT_STORAGE_LOCKED'),
    (507,{'error':{'code':'DOCUMENT_CHECKPOINT_STORAGE_QUOTA'}},'DOCUMENT_CHECKPOINT_STORAGE_QUOTA'),
    (503,{'error':{'code':'DOCUMENT_CHECKPOINT_STORAGE_FULL'}},'CHECKPOINT_API_REJECTED'),
    (507,{'error':{'code':SECRET}},'CHECKPOINT_API_REJECTED'),
    (507,{'error':{'code':'DOCUMENT_CHECKPOINT_STORAGE_FULL','message':'x'*5000}},'CHECKPOINT_API_REJECTED'),
])
def test_known_status_code_pairs_only_and_never_response_text(status,body,code):
    calls=[]
    def post(path,payload):
        calls.append(path)
        raise rejected(status,body)
    cp=DocumentCheckpoints(post,JOB,'worker',lambda:False)
    with pytest.raises(CheckpointFailure) as err:cp.load()
    d=err.value.diagnostic.model_dump()
    assert d['stage']=='CHECKPOINT_READ' and d['unit_key'] is None and d['binding_sha256'] is None
    assert d['code']==code and d['outcome']=='UNKNOWN' and d['authority']=='WORKER_OBSERVATION'
    assert SECRET not in str(err.value)+json.dumps(d) and err.value.__context__ is None
    assert len(calls)==1


def test_committed_then_ack_lost_is_unknown_without_retry_and_keeps_binding():
    calls=[];persisted={}
    def post(path,payload):
        calls.append(path)
        if path.endswith('/read'):return {'binding_sha256':'a'*64,'entries':{}}
        persisted[payload['unit_key']]=payload['data']
        raise httpx.ReadTimeout(SECRET)
    cp=DocumentCheckpoints(post,JOB,'worker',lambda:False);assert cp.load()=={}
    with pytest.raises(CheckpointFailure) as err:cp.save('segment:1',{'original':SECRET})
    d=err.value.diagnostic.model_dump()
    assert d['unit_key']=='segment:1' and d['binding_sha256']=='a'*64 and d['code']=='CHECKPOINT_TRANSPORT_UNKNOWN'
    assert d['outcome']=='UNKNOWN' and persisted and len(calls)==2
    assert SECRET not in str(err.value)+json.dumps(d)


def test_non_transport_error_is_not_mislabeled_and_cancel_makes_no_call():
    def post(*args):raise ValueError('local parsing failure')
    cp=DocumentCheckpoints(post,JOB,'worker',lambda:False)
    with pytest.raises(ValueError,match='local parsing failure'):cp.load()
    cancelled=DocumentCheckpoints(lambda *_:pytest.fail('unexpected request'),JOB,'worker',lambda:True)
    with pytest.raises(RuntimeError,match='CANCELLED'):cancelled.load()


@pytest.mark.parametrize('changes',[{'unit_key':SECRET},{'binding_sha256':'a'*64},{'outcome':'NOT_COMMITTED'},
                                   {'authority':'VERIFIED'},{'version':True},{'message':SECRET},{'code':SECRET}])
def test_model_rejects_untrusted_or_false_certainty(changes):
    with pytest.raises(ValidationError):DocumentDiagnostic.model_validate({'stage':'CHECKPOINT_READ','code':'CHECKPOINT_TRANSPORT_UNKNOWN',**changes})


def history_db(tmp_path):
    path=tmp_path/'business.sqlite'
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE jobs(id TEXT,kind TEXT,attempt INTEGER,fence INTEGER)')
        c.execute("INSERT INTO jobs VALUES('job','document_parse',2,3)")
        c.execute('CREATE TABLE job_events(seq INTEGER PRIMARY KEY,job_id TEXT,at TEXT,event TEXT,detail TEXT)')
        for seq,attempt,fence in ((1,1,1),(3,2,3)):
            d=DocumentDiagnostic(stage='CHECKPOINT_WRITE',unit_key='segment:1',binding_sha256='a'*64,code='DOCUMENT_CHECKPOINT_STORAGE_FULL').model_dump()
            c.execute('INSERT INTO job_events VALUES(?,?,?,?,?)',(seq,'job','2026-10-14T00:00:00Z','DOCUMENT_STORAGE_DIAGNOSTIC',json.dumps({'attempt':attempt,'fence':fence,'diagnostic':d})))
        c.execute('INSERT INTO job_events VALUES(?,?,?,?,?)',(2,'job','2026-10-14T00:00:00Z','FAILED',json.dumps({'error':SECRET})))
    return path


def test_history_read_only_ordered_and_excludes_old_error(tmp_path):
    path=history_db(tmp_path);before=path.read_bytes()
    result=get_history(tmp_path,'job')
    assert [v['seq'] for v in result['items']]==[1,3]
    assert [v['attempt'] for v in result['items']]==[1,2]
    assert SECRET not in json.dumps(result) and path.read_bytes()==before
    with pytest.raises(HTTPException) as error:get_history(tmp_path,'missing')
    assert error.value.status_code==404


def test_history_rejects_bad_persisted_detail_without_leaking_it(tmp_path):
    path=history_db(tmp_path)
    with sqlite3.connect(path) as c:c.execute('UPDATE job_events SET detail=? WHERE seq=1',(json.dumps({'message':SECRET}),))
    with pytest.raises(HTTPException) as err:get_history(tmp_path,'job')
    assert err.value.status_code==409 and SECRET not in str(err.value.detail)


def test_worker_main_completes_with_safe_diagnostic_only(monkeypatch,tmp_path):
    from services.worker import main as worker
    from apps.api import document_jobs,release_runtime
    captured=[]
    def handler(request):
        body=json.loads(request.content)
        if request.url.path.endswith('/claim'):return httpx.Response(200,json={'job':JOB})
        if request.url.path.endswith('/read'):return httpx.Response(200,json={'binding_sha256':'a'*64,'entries':{}})
        if request.url.path.endswith('/write'):return httpx.Response(507,json={'error':{'code':'DOCUMENT_CHECKPOINT_STORAGE_FULL','message':SECRET}})
        if request.url.path.endswith('/complete'):
            captured.append(body);return httpx.Response(200,json={})
        pytest.fail('unexpected request')
    client=httpx.Client(transport=httpx.MockTransport(handler),base_url='http://test/api/v1')
    monkeypatch.setattr(worker.httpx,'Client',lambda **kwargs:client)
    monkeypatch.setattr(release_runtime,'open_runtime',lambda *args,**kwargs:None)
    def parse(payload,root,checkpoint):
        checkpoint.load();checkpoint.save('parse:manifest',{'secret':SECRET})
    monkeypatch.setattr(document_jobs,'execute_parse',parse)
    monkeypatch.setenv('ASHARE_VAR_DIR',str(tmp_path));monkeypatch.setenv('ASHARE_WORKER_TOKEN',SECRET)
    monkeypatch.setattr('sys.argv',['worker','--once'])
    worker.main();client.close()
    assert len(captured)==1 and 'result' not in captured[0]
    assert captured[0]['document_diagnostic']['code']=='DOCUMENT_CHECKPOINT_STORAGE_FULL'
    assert captured[0]['document_diagnostic']['outcome']=='UNKNOWN' and SECRET not in json.dumps(captured)


def test_malformed_success_binding_and_local_unit_never_reach_error_diagnostic():
    cp=DocumentCheckpoints(lambda *_:{'binding_sha256':SECRET,'entries':{}},JOB,'worker',lambda:False)
    with pytest.raises(RuntimeError) as error:cp.load()
    assert SECRET not in str(error.value) and cp.binding is None
    cp=DocumentCheckpoints(lambda *_:pytest.fail('invalid context must not be sent'),JOB,'worker',lambda:False)
    cp.binding='a'*64
    with pytest.raises(RuntimeError) as error:cp.save(SECRET,{})
    assert SECRET not in str(error.value)
