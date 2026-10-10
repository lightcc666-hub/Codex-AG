"""Real licensed document, explicitly replayed HTTP transport; no live-download claim."""
from pathlib import Path
import json, hashlib, tempfile, os, contextlib
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api import connectors, library_acquisition as acquisition, document_jobs as docs, library
from test_document_jobs import write, claim, complete

ROOT=Path(__file__).resolve().parents[4]
INPUT=Path(__file__).parent
OUT=INPUT.parent/'evidence'/'round-2'
OUT.mkdir(parents=True,exist_ok=True)
commit=json.loads((INPUT/'connector-provenance.json').read_text())['commit']
base=f'https://raw.githubusercontent.com/microsoft/qlib/{commit}/'
original=(INPUT/'qlib-README.md').read_bytes()
license_bytes=(INPUT/'qlib-LICENSE').read_bytes()
assert hashlib.sha1(b'blob '+str(len(original)).encode()+b'\0'+original).hexdigest()=='a6963f6e40bd9ebee7dd2b5c88df94fe73a67dd4'
requests=[]
def replay(request):
    # SafeHTTP pins a checked IP while retaining the logical Host header.
    assert request.headers['host']=='raw.githubusercontent.com'
    url='https://'+request.headers['host']+request.url.raw_path.decode();requests.append(url)
    if url==base+'README.md':content=original
    elif url==base+'LICENSE':content=license_bytes
    else:raise AssertionError('Undeclared replay URL')
    return httpx.Response(200,content=content,headers={'content-type':'text/plain','content-length':str(len(content))})
def ok(response,status):
    assert response.status_code==status,response.text
    return response.json()
config=connectors.ConnectorConfig(remote_enabled=True,keys={})
Fetcher=connectors.DocumentFetcher
prepared=os.environ.get('ASHARE_ACQUISITION_REPLAY_VAR')
if prepared:Path(prepared).mkdir(parents=True,exist_ok=False)
with (contextlib.nullcontext(prepared) if prepared else tempfile.TemporaryDirectory(prefix='cont23-public-material-')) as runtime:
 with TestClient(create_app(runtime)) as client:
    item=ok(write(client,'/research-items/imports',{'title':'Qlib 固定提交官方文档（真实授权连接器获取）','kind':'repository','source_url':'https://github.com/microsoft/qlib','external_id':'github:287463830','license':'MIT'}),201)
    version=ok(write(client,f"/research-items/{item['id']}/acquisition-versions",{'version':commit,'source':'github','url':base+'README.md','asset_kind':'MARKDOWN','license':'MIT','rights_basis':'同固定提交 MIT LICENSE；仅本仓库文档，不扩展至链接论文/数据。真实连接器取材，本次下载 HTTP 明确为重放。','license_url':base+'LICENSE'}),201)
    with patch.object(connectors.ConnectorConfig,'from_env',return_value=config),patch.object(connectors,'DocumentFetcher',side_effect=lambda:Fetcher(config,transport=httpx.MockTransport(replay),resolver=lambda _:['93.184.216.34'])):
        queued=ok(write(client,f"/research-versions/{version['id']}/downloads"),202)
        job=claim(client);result=acquisition.execute_download(job['payload'],runtime)
        assert result['download']['evidence_mode']=='SYNTHETIC_FIXTURE'
        complete(client,job,result)
    headers={'Authorization':'Bearer '+client.app.state.tokens['owner']}
    assets=ok(client.get(f"/api/v1/research-versions/{version['id']}/assets",headers=headers),200)['items']
    assert len(assets)==1 and assets[0]['sha256']==hashlib.sha256(original).hexdigest()
    ok(write(client,'/document-jobs/parse',{'version_id':version['id'],'asset_id':assets[0]['id']}),202)
    job=claim(client);parsed=docs.execute_parse(job['payload'],runtime);complete(client,job,parsed)
    assert parsed['segments'] and parsed['source_type']=='text/markdown'
    segment=next(s for s in parsed['segments'] if 'Qlib' in s['original'] and 'AI-oriented' in s['original'])
    evidence=ok(write(client,f"/research-items/{item['id']}/evidence",{'version_id':version['id'],'parse_id':parsed['id'],'anchor':segment['anchor'],'quote':segment['original'],'claim':'该版本官方文档将 Qlib 描述为面向 AI 的量化投资平台。此项为文档定位说明，不是策略有效性证据。','claim_type':'AUTHOR_CLAIM','limitations':'中文说明由本次开发助手拟写，未经过独立真人语义审校；没有调用外部翻译服务或执行第三方代码。'}),201)
    review=ok(write(client,f"/research-items/{item['id']}/reviews",{'decision':'NEEDS_EVIDENCE','evidence':[evidence['id']],'notes':'已核对固定版本文档来源与解析锚点；尚未复现文档所述研究或取得真实行情。暂缓采用。','score_missing_reasons':{k:'未开展对应独立实验或人工审校，保留未知' for k in library.WEIGHTS}}),201)
    report={'status':'PASS','material':'REAL_PUBLIC_MIT_DOCUMENT','transport':'SYNTHETIC_HTTP_REPLAY_OF_CONNECTOR_ACQUIRED_BYTES','product_live_download_verified':False,'direct_executor_blocker':'network proxy HTTP 403','commit':commit,'source_sha256':assets[0]['sha256'],'source_bytes':len(original),'license_sha256':hashlib.sha256(license_bytes).hexdigest(),'replayed_requests':requests,'parser_status':parsed['status'],'segments':len(parsed['segments']),'evidence_source_sha256':evidence['source_sha256'],'evidence_anchor':evidence['anchor'],'review_decision':review.get('decision'),'external_model_calls':0,'third_party_code_executed':False,'human_translation_review':False,'flows':['explicit source metadata import','fixed commit+MIT recipe','replayed download with real file validation and fenced publication','actual local parser','published parse bound Chinese evidence','NEEDS_EVIDENCE review with unknown scores'],'limitations':['Not product live network success or automatic search','Not full Chinese translation or paper reproduction','Not investment effectiveness or live authorization']}
    (OUT/'public-document-replay-summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    if prepared:
        Path('/tmp/cont23-prepared-material.json').write_text(json.dumps({'runtime':runtime,'item_id':item['id'],'version_id':version['id'],'asset_id':assets[0]['id'],'sha256':assets[0]['sha256'],'transport':'SYNTHETIC_HTTP_REPLAY_REAL_PUBLIC_DOCUMENT'}))
    print(json.dumps(report,ensure_ascii=False,indent=2))
