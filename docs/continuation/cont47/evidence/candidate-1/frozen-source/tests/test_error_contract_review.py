"""Independent E014 probes; injected secrets are synthetic sentinel strings."""
import contextlib
import re
import sqlite3
import uuid
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, field_validator
from apps.api.main import create_app
from apps.api.core import database

SECRET='SYNTHETIC_SECRET_NO_REAL_CREDENTIAL'
PATH='/private/synthetic/host/business.sqlite'
RAW='Authorization: Bearer '+SECRET

class Input(BaseModel):
    count:int

class UnsafeValidatorInput(BaseModel):
    text:str
    @field_validator('text')
    @classmethod
    def reject(cls,value):
        raise ValueError(PATH+' '+RAW)

@pytest.fixture
def error_app(tmp_path):
    app=create_app(tmp_path/'error-contract')
    # Production SPA fallback is last; append probes before it by removing only that fixture fallback.
    app.router.routes=[route for route in app.router.routes if getattr(route,'path',None)!='/{path:path}']
    @app.get('/api/v1/probe/status/{status}')
    def status_error(status:int):
        raise HTTPException(status,{'code':'PROBE_REJECTED','message':'请求未完成，请核对输入后继续','task_id':'job_probe'},headers={'Retry-After':'7'} if status in (429,503) else None)
    @app.get('/api/v1/probe/unsafe-detail')
    def unsafe_detail():
        raise HTTPException(503,{'code':'DEPENDENCY_UNAVAILABLE','message':PATH+' '+RAW,'details':[{'field':'token','message':RAW}],'raw_auth':RAW})
    @app.get('/api/v1/probe/unexpected')
    def unexpected():raise RuntimeError(PATH+' '+RAW)
    @app.get('/api/v1/probe/storage')
    def storage():raise sqlite3.OperationalError(PATH+' '+RAW)
    @app.post('/api/v1/probe/input')
    def input_route(body:Input):return body.model_dump()
    @app.post('/api/v1/probe/unsafe-validator')
    def unsafe_validator(body:UnsafeValidatorInput):return body.model_dump()
    @app.post('/api/v1/probe/commit-then-error')
    def commit_then_error():
        with database(app.state.var_dir) as c:
            c.execute('INSERT INTO research_proposals VALUES(?,?,?,?,?,?)',('proposal_once','synthetic committed effect','exit','0','DRAFT','2026-01-01T00:00:00+00:00'))
        raise RuntimeError(PATH+' '+RAW)
    return app

@pytest.fixture
def error_client(error_app):
    with TestClient(error_app,raise_server_exceptions=False) as client:
        client.headers['Authorization']='Bearer '+error_app.state.tokens['owner']
        yield client

def envelope(response,status,retryable=None):
    assert response.status_code==status,response.text
    assert response.headers.get('content-type','').startswith('application/json'),response.text
    body=response.json();error=body['error']
    assert isinstance(error['code'],str) and error['code']
    assert isinstance(error['message'],str) and re.search('[\u4e00-\u9fff]',error['message'])
    assert type(error['retryable']) is bool
    if retryable is not None:assert error['retryable'] is retryable
    assert isinstance(body['request_id'],str) and body['request_id']
    assert response.headers.get('x-request-id')==body['request_id']==error['request_id']
    assert isinstance(error['resource_scope'],str) and error['resource_scope']
    assert isinstance(error['next_action'],str) and re.search('[\u4e00-\u9fff]',error['next_action'])
    for marker in (SECRET,PATH,RAW,'Traceback','OperationalError','RuntimeError'):
        assert marker not in response.text
    return body

def write(client,path,body=None,key=None,**kwargs):
    return client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':key or str(uuid.uuid4())},**kwargs)

@pytest.mark.parametrize('status',[400,401,403,404,409,422,429,503])
def test_handler_statuses_have_safe_consistent_contract(error_client,status):
    body=envelope(error_client.get('/api/v1/probe/status/'+str(status)),status)
    assert body['error'].get('task_id')=='job_probe'
    if status in (429,503):
        assert body['error']['retry_after_seconds']==7
        assert error_client.get('/api/v1/probe/status/'+str(status)).headers.get('retry-after')=='7'

@pytest.mark.parametrize('case',['unauthenticated','forbidden','missing_key','not_found','method_not_allowed'])
def test_real_security_and_router_failures_use_same_contract(error_client,error_app,case):
    if case=='unauthenticated':
        error_client.headers.pop('Authorization');response=error_client.get('/api/v1/settings');expected=401
    elif case=='forbidden':
        error_client.headers['Authorization']='Bearer '+error_app.state.tokens['viewer'];response=write(error_client,'/probe/input',{'count':1});expected=403
    elif case=='missing_key':response=error_client.post('/api/v1/probe/input',json={'count':1});expected=400
    elif case=='not_found':response=error_client.get('/api/v1/nonexistent-resource');expected=404
    else:response=error_client.put('/api/v1/probe/input',json={'count':1},headers={'Idempotency-Key':str(uuid.uuid4())});expected=405
    envelope(response,expected,False)

def test_malformed_json_is_format400_and_safe(error_client):
    response=error_client.post('/api/v1/probe/input',content='{"count":',headers={'Idempotency-Key':str(uuid.uuid4()),'Content-Type':'application/json'})
    envelope(response,400,False)

def test_business_validation422_has_safe_field_details(error_client):
    body=envelope(write(error_client,'/probe/input',{'count':'not-an-integer'}),422,False)
    assert body['error']['details'] and any('count' in str(v.get('field','')) for v in body['error']['details'])

@pytest.mark.parametrize('route,method,status',[('/probe/unsafe-detail','get',503),('/probe/unexpected','get',500),('/probe/storage','get',503),('/probe/unsafe-validator','post',422)])
def test_exception_content_never_exposes_paths_keys_or_raw_headers(error_client,route,method,status):
    response=error_client.get('/api/v1'+route) if method=='get' else write(error_client,route,{'text':'synthetic'})
    envelope(response,status)

def test_middleware_sqlite_fault_has_safe503_contract(error_client,monkeypatch):
    from apps.api import security
    @contextlib.contextmanager
    def unavailable(*args,**kwargs):
        raise sqlite3.OperationalError(PATH+' '+RAW)
        yield
    monkeypatch.setattr(security,'database',unavailable)
    envelope(write(error_client,'/probe/input',{'count':1}),503)

def test_replayed_validation_error_has_current_consistent_request_id(error_client):
    key=str(uuid.uuid4())
    first=envelope(write(error_client,'/probe/input',{'count':'bad'},key),422,False)
    second_response=write(error_client,'/probe/input',{'count':'bad'},key)
    second=envelope(second_response,422,False)
    assert second_response.headers.get('x-idempotent-replay')=='true'
    assert first['request_id']!=second['request_id']

def test_unknown_mutation_outcome_remains_pending_and_never_replays_effect(error_client,error_app):
    key=str(uuid.uuid4())
    envelope(write(error_client,'/probe/commit-then-error',{},key),500,False)
    second=envelope(write(error_client,'/probe/commit-then-error',{},key),409,False)
    assert second['error']['code']=='REQUEST_OUTCOME_UNKNOWN'
    with database(error_app.state.var_dir) as c:
        assert c.execute("SELECT COUNT(*) FROM research_proposals WHERE id='proposal_once'").fetchone()[0]==1
        assert c.execute('SELECT status FROM api_idempotency').fetchone()[0]==0


def test_middleware_unexpected_exception_is_safe_and_does_not_execute_handler(error_client,error_app,monkeypatch):
    from apps.api import security
    @contextlib.contextmanager
    def unavailable(*args,**kwargs):
        raise RuntimeError(PATH+' '+RAW)
        yield
    monkeypatch.setattr(security,'database',unavailable)
    envelope(write(error_client,'/probe/commit-then-error',{}),500,False)
    with database(error_app.state.var_dir) as c:
        assert c.execute("SELECT COUNT(*) FROM research_proposals WHERE id='proposal_once'").fetchone()[0]==0


def test_host_rejection_uses_safe_contract(error_client):
    envelope(error_client.get('/api/v1/settings',headers={'Host':'synthetic-attacker.invalid'}),400,False)


def test_error_headers_do_not_forward_arbitrary_secret_headers(error_app):
    @error_app.get('/api/v1/probe/raw-headers')
    def raw_headers():
        raise HTTPException(429,{'code':'RATE_LIMITED','message':'额度暂不可用'},headers={'Retry-After':'9','Authorization':RAW,'X-Provider-Auth':SECRET})
    with TestClient(error_app,raise_server_exceptions=False) as client:
        client.headers['Authorization']='Bearer '+error_app.state.tokens['owner']
        response=client.get('/api/v1/probe/raw-headers')
        body=envelope(response,429,True)
        assert response.headers.get('retry-after')=='9' and body['error']['retry_after_seconds']==9
        assert 'authorization' not in response.headers and 'x-provider-auth' not in response.headers
        assert SECRET not in str(response.headers)


@pytest.mark.parametrize('detail',[
    '读取失败：/private/synthetic/host/business.sqlite请联系管理员',
    '读取失败/private/synthetic/host/business.sqlite请联系管理员',
    '读取失败/private.sqlite请联系管理员',
    '读取失败：C:\\private\\synthetic\\database.sqlite请联系管理员',
    '供应商返回Authorization:Bearer '+SECRET,
    '错误api_key='+SECRET,
])
@pytest.mark.parametrize('status',[422,503])
def test_chinese_adjacent_path_and_credential_messages_are_sanitized(error_app,detail,status):
    @error_app.get('/api/v1/probe/adjacent-secret')
    def injected():raise HTTPException(status,{'code':'DEPENDENCY_UNAVAILABLE','message':detail})
    with TestClient(error_app,raise_server_exceptions=False) as client:
        client.headers['Authorization']='Bearer '+error_app.state.tokens['owner']
        response=client.get('/api/v1/probe/adjacent-secret')
        envelope(response,status)
        assert 'private' not in response.text and 'database.sqlite' not in response.text


@pytest.mark.parametrize('field',['code','task_id','run_id','detail_code','detail_field'])
def test_known_access_token_is_never_echoed_in_structured_error_fields(error_app,field):
    error_app.state.tokens['owner']=SECRET
    detail={'code':'VALIDATION_ERROR','message':'输入不符合要求'}
    if field=='detail_code':detail['details']=[{'field':'count','message':'数量不符合约束','code':SECRET}]
    elif field=='detail_field':detail['details']=[{'field':SECRET,'message':'字段不符合约束'}]
    else:detail[field]=SECRET
    @error_app.get('/api/v1/probe/secret-identifier')
    def injected():raise HTTPException(422,detail)
    with TestClient(error_app,raise_server_exceptions=False) as client:
        client.headers['Authorization']='Bearer '+SECRET
        envelope(client.get('/api/v1/probe/secret-identifier'),422,False)
