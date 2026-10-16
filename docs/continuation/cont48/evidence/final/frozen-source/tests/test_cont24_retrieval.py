"""Published source selection contracts; synthetic HTTP, actual queue/publication/catalogue."""
import uuid,json
import httpx,pytest
from apps.api import connectors
from apps.api.core import digest,database
from apps.api.library import CATALOG
from tests.test_connectors import CONFIG,PUBLIC,response_for,atom

def post(client,path,body):return client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())})

def published(client,app,monkeypatch,source='github',payload=None,**fields):
    monkeypatch.setattr(connectors.ConnectorConfig,'from_env',classmethod(lambda cls:CONFIG))
    body={'source':source,'query':'bounded CONT24 fixture',**fields}
    response=post(client,'/connectors/search',body);assert response.status_code==202,response.text
    submission=response.json();prior=client.headers['Authorization'];client.headers['Authorization']='Bearer '+app.state.tokens['research_worker']
    claimed=post(client,'/internal/jobs/claim',{'worker_id':'cont24-fixture'}).json()['job'];assert claimed['id']==submission['job_id']
    request=connectors.SearchInput.model_validate(claimed['payload']['request'])
    result=connectors.search_records(request,CONFIG,transport=httpx.MockTransport(lambda r:response_for(source,payload)),resolver=PUBLIC,sleep=lambda _:None)
    result.update(search_id=submission['search_id'],request_hash=digest(request.model_dump()))
    response=post(client,'/internal/jobs/'+claimed['id']+'/complete',{'worker_id':'cont24-fixture','fence':claimed['fence'],'result':result})
    assert response.status_code==200,response.text
    client.headers['Authorization']=prior
    selection=client.get('/api/v1/connectors/searches/'+submission['search_id']+'/selection')
    assert selection.status_code==200,selection.text
    return selection.json()

def select(client,value):
    return post(client,'/connectors/searches/'+value['search_id']+'/imports',{'record_ids':[x['record_id'] for x in value['items']],'result_sha256':value['result_sha256']})

def test_retained_blocked_sources_no_false_success(client):
    response=post(client,'/retrieval-runs',{'source_ids':['arxiv','github'],'query':'factor'})
    assert response.status_code==202,response.text
    run=response.json();assert run['status']=='BLOCKED'
    assert all(x['job_id'] is None and x['error']['code']=='REMOTE_DISABLED' for x in run['searches'])
    assert client.get('/api/v1/retrieval-runs/'+run['id']).json()['searches']==run['searches']

@pytest.mark.parametrize('role',['viewer','library_worker','research_worker','evaluator'])
def test_selection_write_forbidden_roles(client,app,role):
    client.headers['Authorization']='Bearer '+app.state.tokens[role]
    for path,body in [('/retrieval-runs',{'source_ids':['github'],'query':'q'}),('/connectors/searches/missing/imports',{'record_ids':['x'],'result_sha256':'a'*64}),('/connectors/searches/missing/continue',{})]:
        assert post(client,path,body).status_code==403

def test_selected_import_replays_without_more_source_rows(client,app,monkeypatch):
    value=published(client,app,monkeypatch)
    for i in range(3):
        result=select(client,value);assert result.status_code==200,result.text
        row=result.json()['items'][0]
        assert row['status']==('IMPORTED' if i==0 else 'DUPLICATE')
    detail=client.get('/api/v1/research-items/'+row['item_id']).json()
    assert len(detail['source_records'])==1
    assert detail['source_records'][0]['connector_provenance']['record_sha256']==value['items'][0]['record_id']
    assert detail['source_records'][0]['connector_provenance']['evidence_mode']=='SYNTHETIC_FIXTURE'

def test_cross_search_same_source_bytes_reuses_source_record(client,app,monkeypatch):
    first=select(client,published(client,app,monkeypatch)).json()['items'][0]
    second=select(client,published(client,app,monkeypatch)).json()['items'][0]
    assert first['item_id']==second['item_id'] and first['source_record_id']==second['source_record_id']

def test_doi_cross_source_and_arxiv_versions_retained(client,app,monkeypatch):
    first=select(client,published(client,app,monkeypatch,'arxiv',atom(1,('2401.12345v1',)))).json()['items'][0]
    second=select(client,published(client,app,monkeypatch,'arxiv',atom(1,('2401.12345v2',)))).json()['items'][0]
    third=select(client,published(client,app,monkeypatch,'crossref')).json()['items'][0]
    assert first['item_id']==second['item_id']==third['item_id']
    assert first['version_id']!=second['version_id']
    d=client.get('/api/v1/research-items/'+first['item_id']).json()
    assert {v['version'] for v in d['versions']}=={'v1','v2'} and len(d['source_records'])==3

def test_renamed_repo_is_conflict_same_numeric_identity(client,app,monkeypatch):
    first=select(client,published(client,app,monkeypatch)).json()['items'][0]
    payload={'total_count':1,'incomplete_results':False,'items':[{'id':42,'full_name':'renamed/research','description':'Synthetic','default_branch':'main'}]}
    second=select(client,published(client,app,monkeypatch,payload=payload)).json()['items'][0]
    assert first['item_id']==second['item_id'] and second['status']=='CONFLICT_REVIEW'
    assert first['source_record_id']!=second['source_record_id']

def test_partial_terminal_search_import_and_server_cursor(client,app,monkeypatch):
    payload={'total_count':2,'incomplete_results':False,'items':[{'id':42,'full_name':'example/research','default_branch':'main'}]}
    value=published(client,app,monkeypatch,payload=payload,max_results=1)
    assert value['job_status']=='FAILED' and value['result']['status']=='PARTIAL'
    assert select(client,value).status_code==200
    first=post(client,'/connectors/searches/'+value['search_id']+'/continue',{});assert first.status_code==202,first.text
    second=post(client,'/connectors/searches/'+value['search_id']+'/continue',{})
    assert first.json()['job_id']==second.json()['job_id']
    request=first.json()['payload']['request'];assert request['cursor']==value['result']['next_cursor'] and request['max_results']==1

def test_client_cannot_replace_server_result_or_snapshot(client,app,monkeypatch):
    value=published(client,app,monkeypatch);path='/connectors/searches/'+value['search_id']+'/imports'
    body={'record_ids':[value['items'][0]['record_id']],'result_sha256':value['result_sha256']}
    assert post(client,path,{**body,'title':'override'}).status_code==422
    assert post(client,path,{**body,'result_sha256':'0'*64}).status_code==409
    assert post(client,path,{**body,'record_ids':['invented']}).status_code==409
    with database(app.state.var_dir) as c:
        modified={**value['result'],'query':'changed'}
        c.execute('UPDATE connector_search_results SET result=? WHERE id=?',(json.dumps(modified),value['search_id']))
    assert post(client,path,body).status_code==409
    assert client.get('/api/v1/research-items').json()['items']==[]

def test_publisher_without_job_cannot_be_imported(client,app):
    request=connectors.SearchInput(source='github',query='q').model_dump()
    payload={'search_id':'orphan','request':request,'config_version':connectors.VERSION}
    result={'search_id':'orphan','request_hash':digest(request),'source':'github','status':'COMPLETED','items':[]}
    connectors.publish_search(payload,result,app.state.var_dir)
    assert client.get('/api/v1/connectors/searches/orphan/selection').status_code==409

@pytest.mark.parametrize('body',[{'source_ids':['github'],'query':'  '},{'source_ids':['github'],'query':'q','max_requests':11},{'source_ids':['missing'],'query':'q'},{'source_ids':['github','github'],'query':'q'}])
def test_bad_retrieval_input_is_422_without_jobs(client,body):
    assert post(client,'/retrieval-runs',body).status_code==422
    assert client.get('/api/v1/jobs').json()['items']==[]

@pytest.mark.parametrize('source',connectors.SOURCES)
def test_all_existing_normalized_adapter_shapes_import_as_metadata(client,app,monkeypatch,source):
    value=published(client,app,monkeypatch,source)
    response=select(client,value);assert response.status_code==200,response.text
    assert response.json()['items'][0]['item_id']


def test_selected_batch_invalid_normalized_metadata_is_422_and_atomic(client,app,monkeypatch):
    payload={'total_count':2,'incomplete_results':False,'items':[
        {'id':601,'full_name':'valid/first','default_branch':'main'},
        {'id':602,'full_name':'x'*1200,'default_branch':'main'}]}
    value=published(client,app,monkeypatch,payload=payload)
    response=select(client,value)
    assert response.status_code==422,response.text
    assert response.json()['error']['code']=='NORMALIZED_METADATA_INVALID'
    assert client.get('/api/v1/connectors/searches/'+value['search_id']+'/selection').json()['imports']==[]
    with database(app.state.var_dir,CATALOG) as c:
        for table in ('research_item','source_record','research_version','external_identifier','library_imported_source_records','library_search_imports'):
            assert c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0
    current=client.get('/api/v1/connectors/searches/'+value['search_id']+'/selection').json()
    assert current['result_sha256']==value['result_sha256']
    assert current['items'][1]['record']['title']=='x'*1200
