"""Prepare licensed real README + synthetic search/HTTP + actual local comparison.
No remote request, external model, third-party code execution or market claim.
"""
import contextlib,json,os,hashlib
from pathlib import Path
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api import connectors,document_jobs as docs,library_acquisition as acquisition
from apps.api.core import digest
from apps.api.comparison_research import execute_comparison,_current
from tests.test_comparison_research import prepare_comparison,claim as comparison_claim,complete as comparison_complete
from tests.test_document_jobs import write,claim,complete
ROOT=Path(__file__).resolve().parents[4]
INPUT=ROOT/'docs/continuation/cont23/inputs'
runtime=Path(os.environ['ASHARE_CONT24_PREPARE_VAR']);runtime.mkdir(parents=True,exist_ok=False)
output=Path(os.environ.get('ASHARE_CONT24_PREPARE_IDS','/tmp/cont24-prepared.json'))
commit=json.loads((INPUT/'connector-provenance.json').read_text())['commit'];base=f'https://raw.githubusercontent.com/microsoft/qlib/{commit}/'
original=(INPUT/'qlib-README.md').read_bytes();license_bytes=(INPUT/'qlib-LICENSE').read_bytes()
assert hashlib.sha256(original).hexdigest()=='e9f7cc8eeb60e3fe3784ec496e350ecb584157c3240cda0651c20acb26fd9037'
config=connectors.ConnectorConfig(remote_enabled=True,keys={},min_intervals={})
def ok(response,status):
 assert response.status_code==status,response.text
 return response.json()
def metadata_page(client,index,cursor=None,previous_search_id=None):
 # Metadata below is an explicit engineered fixture with the public document's real repository identity.
 body=connectors.SearchInput(source='github',query='qlib CONT24 replay',max_results=1,cursor=cursor)
 queued=ok(write(client,'/connectors/searches/'+previous_search_id+'/continue',{}) if previous_search_id else write(client,'/connectors/search',body.model_dump()),202);job=claim(client)
 payload={'total_count':2,'incomplete_results':False,'items':[{'id':287463830,'full_name':'microsoft/qlib','description':'CONT24 synthetic search response; real README bytes separately verified','license':{'spdx_id':'MIT'},'default_branch':'main'}]}
 result=connectors.search_records(body,config,transport=httpx.MockTransport(lambda r:httpx.Response(200,json=payload)),resolver=lambda _:['93.184.216.34'])
 result.update(search_id=queued['search_id'],request_hash=digest(body.model_dump()))
 complete(client,job,result)
 return queued['search_id'],result
Fetcher=connectors.DocumentFetcher
requests=[]
def document_replay(request):
 url='https://'+request.headers['host']+request.url.raw_path.decode();requests.append(url)
 assert request.headers['host']=='raw.githubusercontent.com'
 content=original if url==base+'README.md' else license_bytes if url==base+'LICENSE' else None
 assert content is not None
 return httpx.Response(200,content=content,headers={'content-type':'text/plain','content-length':str(len(content))})
app=create_app(runtime)
with TestClient(app) as client:
 client.headers['Authorization']='Bearer '+app.state.tokens['owner']
 with patch.object(connectors.ConnectorConfig,'from_env',return_value=config):
  search_id,result=metadata_page(client,1)
  second_search_id,second=metadata_page(client,2,result['next_cursor'],search_id)
 selection=ok(client.get('/api/v1/connectors/searches/'+search_id+'/selection'),200)
 imported=ok(write(client,'/connectors/searches/'+search_id+'/imports',{'record_ids':[selection['items'][0]['record_id']],'result_sha256':selection['result_sha256']}),200)['items'][0]
 item_id=imported['item_id']
 version=ok(write(client,f'/research-items/{item_id}/acquisition-versions',{'version':commit,'source':'github','url':base+'README.md','asset_kind':'MARKDOWN','license':'MIT','rights_basis':'固定提交MIT LICENSE涵盖该README；传输为夹具重放，其他链接资产权利未确认。','license_url':base+'LICENSE'}),201)
 with patch.object(connectors.ConnectorConfig,'from_env',return_value=config),patch.object(connectors,'DocumentFetcher',side_effect=lambda:Fetcher(config,transport=httpx.MockTransport(document_replay),resolver=lambda _:['93.184.216.34'])):
  ok(write(client,f"/research-versions/{version['id']}/downloads"),202);job=claim(client);complete(client,job,acquisition.execute_download(job['payload'],runtime))
 assets=ok(client.get(f"/api/v1/research-versions/{version['id']}/assets"),200)['items'];assert len(assets)==1
 ok(write(client,'/document-jobs/parse',{'version_id':version['id'],'asset_id':assets[0]['id']}),202);job=claim(client);parsed=docs.execute_parse(job['payload'],runtime);complete(client,job,parsed)
 manifest,_,_=prepare_comparison(client,app);job=comparison_claim(client,app,manifest);comp=execute_comparison(job['payload'],runtime);ok(comparison_complete(client,app,job,comp),200)
 _,_,resolved=_current(runtime,manifest['id'])
 values={'runtime':str(runtime),'search_id':search_id,'second_search_id':second_search_id,'item_id':item_id,'version_id':version['id'],'asset_id':assets[0]['id'],'parse_id':parsed['id'],'source_sha256':assets[0]['sha256'],'segments':len(parsed['segments']),'comparison_id':manifest['id'],'policy_id':resolved[0]['inputs']['policy_id'],'model_id':resolved[-2]['id'],'strategy_version':resolved[0]['target']['policy']['strategy_version'],'comparison_decision':comp['comparison']['decision'],'material':'REAL_PUBLIC_MIT_DOCUMENT','search_and_download_transport':'SYNTHETIC_FIXTURE','market_data':'SYNTHETIC_FIXTURE','live_source_verified':False,'human_semantic_review':False,'third_party_code_executed':False,'external_model_calls':0,'limits':['Qlib README does not prove local portfolio method profitability','Search metadata is engineered fixture, not an actual GitHub search','UI approval tests exercise roles, not two real people']}
 output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(values,ensure_ascii=False,indent=2)+'\n');print(json.dumps(values,ensure_ascii=False))
