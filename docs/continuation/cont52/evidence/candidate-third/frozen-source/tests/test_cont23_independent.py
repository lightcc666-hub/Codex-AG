from tests.queue_clock_fixtures import expire_lease
"""CONT23 preregistered independent acquisition goldens; transport fixtures are synthetic."""
import httpx
import pytest
from apps.api.connectors import ConnectorConfig, ConnectorError, DocumentFetcher, DownloadInput


def download_request(**changes):
    body={'source':'arxiv','url':'https://arxiv.org/pdf/2401.12345v1',
          'source_record_id':'independent-source-record','license':'CC-BY-4.0',
          'rights':{'download':'ALLOW'},'rights_basis':'Synthetic explicit per-asset license evidence'}
    return DownloadInput(**{**body,**changes})


def fetcher(handler, *, resolver=lambda host:['93.184.216.34']):
    return DocumentFetcher(ConnectorConfig(remote_enabled=True,min_intervals={}),
        transport=httpx.MockTransport(handler),resolver=resolver,sleep=lambda _:None)


def assert_no_asset_files(folder):
    assert not list(folder.rglob('*.pdf'))
    assert not list(folder.rglob('*.tmp'))
    assert not list(folder.rglob('download_manifests/*.json'))


@pytest.mark.parametrize('right',['DENY','UNKNOWN'])
def test_independent_denied_or_unknown_download_right_makes_zero_calls(tmp_path,right):
    calls=[]
    with pytest.raises(ConnectorError):
        fetcher(lambda r:calls.append(r)).fetch(download_request(rights={'download':right}),tmp_path)
    assert calls==[]
    assert_no_asset_files(tmp_path)


def test_independent_mixed_public_private_dns_is_rejected_before_network(tmp_path):
    calls=[]
    with pytest.raises(ConnectorError):
        fetcher(lambda r:calls.append(r),resolver=lambda host:['93.184.216.34','127.0.0.1']).fetch(download_request(),tmp_path)
    assert calls==[]
    assert_no_asset_files(tmp_path)


def test_independent_redirect_to_metadata_address_never_reaches_second_host(tmp_path):
    calls=[]
    def handler(request):
        calls.append(request)
        return httpx.Response(302,headers={'Location':'https://169.254.169.254/latest/meta-data/'})
    with pytest.raises(ConnectorError):fetcher(handler).fetch(download_request(),tmp_path)
    assert len(calls)==1
    assert calls[0].headers['host']=='arxiv.org'
    assert_no_asset_files(tmp_path)


@pytest.mark.parametrize('declared',[4,100])
def test_independent_declared_length_mismatch_is_not_published(tmp_path,declared):
    with pytest.raises(ConnectorError):
        fetcher(lambda r:httpx.Response(200,content=b'%PDF-1.7\n%%EOF',headers={
            'Content-Type':'application/pdf','Content-Length':str(declared)})).fetch(download_request(),tmp_path)
    assert_no_asset_files(tmp_path)


def test_independent_200_login_html_is_not_pdf(tmp_path):
    with pytest.raises(ConnectorError):
        fetcher(lambda r:httpx.Response(200,content=b'<html>Please log in</html>',headers={
            'Content-Type':'text/html'})).fetch(download_request(),tmp_path)
    assert_no_asset_files(tmp_path)


def test_independent_magic_and_eof_without_readable_pdf_structure_is_rejected(tmp_path):
    content=b'%PDF-1.7\nthis is not a PDF object graph\n%%EOF\n'
    with pytest.raises(ConnectorError) as error:
        fetcher(lambda r:httpx.Response(200,content=content,headers={'Content-Type':'application/pdf'})).fetch(download_request(file_version='v1'),tmp_path)
    assert error.value.code=='PDF_NOT_READABLE'
    assert_no_asset_files(tmp_path)


def test_independent_readable_pdf_manifest_matches_bytes_and_is_not_parsed_success(tmp_path):
    import hashlib
    from tests.test_document_jobs import pdf_bytes
    content=pdf_bytes('Independent return is not 12 percent.',pages=2)
    result=fetcher(lambda r:httpx.Response(200,content=content,headers={
        'Content-Type':'application/pdf','ETag':'"independent-v1"'})).fetch(download_request(file_version='v1'),tmp_path)
    assert result['sha256']==hashlib.sha256(content).hexdigest()
    assert (tmp_path/result['path']).read_bytes()==content
    assert result['size_bytes']==len(content) and int(result['declared_length'])==len(content)
    assert result['file_version']=='v1' and result['source_record_id']=='independent-source-record'
    assert result['original_url']==result['final_url']=='https://arxiv.org/pdf/2401.12345v1'
    assert result['license']=='CC-BY-4.0' and result['rights']['download']=='ALLOW'
    assert result['rights_basis'] and result['fetcher_version'] and result['fetched_at']
    assert result['verification']['page_count']==2
    assert result['parse_status']=='NOT_STARTED' and result['evidence_mode']=='SYNTHETIC_FIXTURE'
    assert result['resume_supported'] is False and result['incomplete_policy']=='DISCARD_AND_REFETCH'
    assert not list(tmp_path.rglob('*.tmp'))


from uuid import uuid4
from apps.api import connectors
from apps.api.core import database
from apps.api.library import CATALOG


def api_post(client,path,body=None,role='owner',key=None):
    return client.post('/api/v1'+path,json=body or {},headers={
        'Authorization':'Bearer '+client.app.state.tokens[role],'Idempotency-Key':key or str(uuid4())})


def make_remote_version(client):
    source=api_post(client,'/research-items/imports',{'title':'Synthetic independent acquisition',
        'source_url':'https://arxiv.org/abs/2401.12345v1','external_id':'doi:10.1234/independent-acquisition',
        'license':'CC-BY-4.0'});assert source.status_code==201,source.text
    created=api_post(client,f"/research-items/{source.json()['id']}/acquisition-versions",{
        'version':'independent-file-v1','source':'arxiv','url':'https://arxiv.org/pdf/2401.12345v1',
        'asset_kind':'PDF','license':'CC-BY-4.0','rights_basis':'Synthetic explicit file license evidence'})
    assert created.status_code==201,created.text
    return source.json(),created.json()


@pytest.fixture
def mocked_pdf_transport(monkeypatch):
    from tests.test_document_jobs import pdf_bytes
    content=pdf_bytes('Independent parsed original is not 12 percent.')
    calls=[]
    original=connectors.DocumentFetcher.__init__
    def init(self,config=None,**options):
        def handler(request):
            calls.append(request)
            return httpx.Response(200,content=content,headers={'Content-Type':'application/pdf'})
        original(self,ConnectorConfig(remote_enabled=True,min_intervals={}),
                 transport=httpx.MockTransport(handler),resolver=lambda h:['93.184.216.34'],sleep=lambda _:None)
    monkeypatch.setattr(connectors.DocumentFetcher,'__init__',init)
    monkeypatch.setenv('ASHARE_CONNECTORS_REMOTE_ENABLED','true')
    return content,calls


def claim_download(client):
    response=api_post(client,'/internal/jobs/claim',{'worker_id':'independent-acquisition-worker'},role='research_worker')
    assert response.status_code==200,response.text
    return response.json()['job']


def finish_download(client,job,result):
    return api_post(client,'/internal/jobs/'+job['id']+'/complete',{
        'worker_id':'independent-acquisition-worker','fence':job['fence'],'result':result},role='research_worker')


def test_independent_download_publication_parse_and_three_replays_are_one_asset(client,app,mocked_pdf_transport):
    from apps.api import library_acquisition as acquisition,document_jobs
    _,version=make_remote_version(client)
    path=f"/research-versions/{version['id']}/downloads"
    queued=api_post(client,path,key='three-equal-requests');assert queued.status_code==202,queued.text
    for _ in range(2):assert api_post(client,path,key='three-equal-requests').json()==queued.json()
    assert client.get(f"/api/v1/research-versions/{version['id']}/assets").json()['items']==[]
    job=claim_download(client);result=acquisition.execute_download(job['payload'],app.state.var_dir)
    assert client.get(f"/api/v1/research-versions/{version['id']}/assets").json()['items']==[]
    done=finish_download(client,job,result);assert done.status_code==200 and done.json()['status']=='SUCCEEDED',done.text
    assets=client.get(f"/api/v1/research-versions/{version['id']}/assets").json()['items']
    assert len(assets)==1
    assert assets[0]['file_version']=='independent-file-v1' and assets[0]['source_record_id']==version['acquisition']['source_record_id']
    assert assets[0]['evidence_mode']=='SYNTHETIC_FIXTURE'
    again=api_post(client,path);assert again.status_code==202 and again.json()['job_id']==queued.json()['job_id']
    assert len(mocked_pdf_transport[1])==1
    parsed=api_post(client,'/document-jobs/parse',{'version_id':version['id'],'asset_id':assets[0]['id']})
    assert parsed.status_code==202,parsed.text
    parse_job=claim_download(client)
    parsed_result=document_jobs.execute_parse(parse_job['payload'],app.state.var_dir)
    assert 'Independent parsed original is not 12 percent.' in ' '.join(s['original'] for s in parsed_result['segments'])
    completed=finish_download(client,parse_job,parsed_result)
    assert completed.status_code==200 and completed.json()['status']=='SUCCEEDED',completed.text


@pytest.mark.parametrize('role',['viewer','library_worker','research_worker','evaluator'])
def test_independent_download_write_roles_denied_before_lookup(client,role):
    response=api_post(client,'/research-versions/missing/downloads',role=role)
    assert response.status_code==403,response.text


def test_independent_source_changed_after_queue_prevents_network(client,app,mocked_pdf_transport):
    import json
    from fastapi import HTTPException
    from apps.api import library_acquisition as acquisition
    _,version=make_remote_version(client)
    response=api_post(client,f"/research-versions/{version['id']}/downloads");assert response.status_code==202,response.text
    job=claim_download(client)
    with database(app.state.var_dir,CATALOG) as conn:
        identifier=version['acquisition']['source_record_id']
        source=json.loads(conn.execute('SELECT data FROM source_record WHERE id=?',(identifier,)).fetchone()[0]);source['source_url']='https://arxiv.org/abs/unrelated'
        conn.execute('UPDATE source_record SET data=? WHERE id=?',(json.dumps(source),identifier))
    with pytest.raises(HTTPException) as error:acquisition.execute_download(job['payload'],app.state.var_dir)
    assert error.value.detail['code']=='SOURCE_RECORD_CHANGED'
    assert mocked_pdf_transport[1]==[]


def test_independent_manual_pdf_requires_readability_and_honest_unknown_network_metadata(client):
    import base64
    from tests.test_document_jobs import source,pdf_bytes
    version=source(client)
    path=f"/research-versions/{version['id']}/assets/pdf"
    bad=api_post(client,path,{'content_base64':base64.b64encode(b'%PDF-1.7\nnot objects\n%%EOF').decode()})
    assert bad.status_code==422 and bad.json()['error']['code']=='PDF_NOT_READABLE',bad.text
    good=api_post(client,path,{'content_base64':base64.b64encode(pdf_bytes()).decode()})
    assert good.status_code==201,good.text
    asset=good.json()
    assert asset['status']=='VERIFIED_READABLE' and asset['verification']['page_count']==1
    assert asset['evidence_mode']=='USER_PROVIDED_BYTES' and asset['source_identity_verified'] is False
    assert all(asset[key] is None for key in ('original_url','final_url','declared_length'))
    assert asset['source_record_id'] and asset['source_record_sha256'] and asset['file_version']=='v1'


def test_independent_failed_attempt_retained_and_clean_retry_publishes_once(client,app,mocked_pdf_transport):
    from apps.api import library_acquisition as acquisition
    _,version=make_remote_version(client)
    path=f"/research-versions/{version['id']}/downloads"
    assert api_post(client,path).status_code==202
    old=claim_download(client)
    failed=api_post(client,'/internal/jobs/'+old['id']+'/complete',{
        'worker_id':'independent-acquisition-worker','fence':old['fence'],'error':'Synthetic interrupted HTTP stream'},role='research_worker')
    assert failed.status_code==200 and failed.json()['status']=='FAILED',failed.text
    fresh=api_post(client,path);assert fresh.status_code==202,fresh.text
    assert fresh.json()['job_id']!=old['id']
    job=claim_download(client)
    done=finish_download(client,job,acquisition.execute_download(job['payload'],app.state.var_dir))
    assert done.status_code==200 and done.json()['status']=='SUCCEEDED',done.text
    with database(app.state.var_dir) as conn:
        assert conn.execute('SELECT status FROM jobs WHERE id=?',(old['id'],)).fetchone()[0]=='FAILED'
    assert len(client.get(f"/api/v1/research-versions/{version['id']}/assets").json()['items'])==1


def test_independent_stale_worker_cannot_publish_after_reclaim(client,app,mocked_pdf_transport):
    from apps.api import library_acquisition as acquisition
    _,version=make_remote_version(client)
    assert api_post(client,f"/research-versions/{version['id']}/downloads").status_code==202
    old=claim_download(client);result=acquisition.execute_download(old['payload'],app.state.var_dir)
    with database(app.state.var_dir) as conn:
        expire_lease(conn,old['id'])
    current=claim_download(client)
    assert current['id']==old['id'] and current['fence']>old['fence']
    rejected=finish_download(client,old,result)
    assert rejected.status_code==409 and rejected.json()['error']['code']=='STALE_LEASE'
    assert client.get(f"/api/v1/research-versions/{version['id']}/assets").json()['items']==[]
    done=finish_download(client,current,result)
    assert done.status_code==200 and done.json()['status']=='SUCCEEDED',done.text


def test_independent_publication_business_failure_keeps_asset_hidden_then_recovers(client,app,mocked_pdf_transport,monkeypatch):
    from apps.api import library_acquisition as acquisition,response_payloads
    _,version=make_remote_version(client)
    assert api_post(client,f"/research-versions/{version['id']}/downloads").status_code==202
    job=claim_download(client);result=acquisition.execute_download(job['payload'],app.state.var_dir)
    original=response_payloads.stage_payload
    def fail_after_domain_stage(*args,**kwargs):
        raise RuntimeError('independent injected result publication failure')
    monkeypatch.setattr(response_payloads,'stage_payload',fail_after_domain_stage)
    failed=finish_download(client,job,result)
    assert failed.status_code==500,failed.text
    with database(app.state.var_dir) as conn:
        assert conn.execute('SELECT status FROM jobs WHERE id=?',(job['id'],)).fetchone()[0]=='RUNNING'
    assert client.get(f"/api/v1/research-versions/{version['id']}/assets").json()['items']==[]
    monkeypatch.setattr(response_payloads,'stage_payload',original)
    recovered=acquisition.execute_download(job['payload'],app.state.var_dir)
    assert recovered['download']['sha256']==result['download']['sha256']
    assert len(mocked_pdf_transport[1])==1
    done=finish_download(client,job,recovered)
    assert done.status_code==200 and done.json()['status']=='SUCCEEDED',done.text
    assert len(client.get(f"/api/v1/research-versions/{version['id']}/assets").json()['items'])==1


@pytest.mark.parametrize('invalid_body',[None,b'\xff\xfe',b'\x00invalid',b'<html>sign in</html>'])
def test_independent_fixed_commit_markdown_actual_material_with_synthetic_transport(tmp_path,invalid_body):
    import hashlib
    from pathlib import Path
    inputs=Path(__file__).resolve().parents[1]/'docs/continuation/cont23/inputs'
    license_bytes=(inputs/'qlib-LICENSE').read_bytes()
    original=(inputs/'qlib-README.md').read_bytes()
    commit='54355232463878d2eebb91fe0ee5fa7fa1f5976c'
    prefix=f'https://raw.githubusercontent.com/microsoft/qlib/{commit}/'
    body=download_request(source='github',url=prefix+'README.md',asset_kind='MARKDOWN',
        file_version=commit,license='MIT',license_url=prefix+'LICENSE')
    calls=[]
    def transport(request):
        calls.append(request)
        return httpx.Response(200,content=license_bytes if request.url.path.endswith('/LICENSE') else
                              (original if invalid_body is None else invalid_body),headers={'Content-Type':'text/plain'})
    if invalid_body is not None:
        with pytest.raises(ConnectorError):fetcher(transport).fetch(body,tmp_path)
        assert not list(tmp_path.rglob('*.md')) and not list(tmp_path.rglob('*.tmp'))
    else:
        asset=fetcher(transport).fetch(body,tmp_path)
        assert asset['sha256']==hashlib.sha256(original).hexdigest()
        assert asset['license_snapshot']['sha256']==hashlib.sha256(license_bytes).hexdigest()
        assert asset['file_version']==commit and asset['final_url']==prefix+'README.md'
        assert asset['evidence_mode']=='SYNTHETIC_FIXTURE'
        assert (tmp_path/asset['path']).read_bytes()==original
    assert len(calls)==2


def legacy_asset_fixture(client,app):
    """Inject a documented pre-v23 catalog shape; bytes are a real local PDF."""
    import base64,json
    from tests.test_document_jobs import source,pdf_bytes
    version=source(client)
    content=pdf_bytes('Legacy source is not independently licensed.')
    created=api_post(client,f"/research-versions/{version['id']}/assets/pdf",{
        'content_base64':base64.b64encode(content).decode()})
    assert created.status_code==201,created.text
    current=created.json()
    historical={key:current[key] for key in ('id','version_id','sha256','path','content_type',
        'size_bytes','rights','license','created_at','actor')}
    historical.update(source='authorized_manual_bytes',status='MAGIC_VALIDATED')
    serialized=json.dumps(historical,ensure_ascii=False)
    with database(app.state.var_dir,CATALOG) as conn:
        conn.execute('UPDATE document_asset SET data=? WHERE id=?',(serialized,current['id']))
    return version,historical,serialized,content


def publish_legacy_parse(client,app,version,asset):
    from apps.api import document_jobs
    queued=api_post(client,'/document-jobs/parse',{'version_id':version['id'],'asset_id':asset['id']})
    assert queued.status_code==202,queued.text
    job=claim_download(client)
    result=document_jobs.execute_parse(job['payload'],app.state.var_dir)
    done=finish_download(client,job,result)
    assert done.status_code==200 and done.json()['status']=='SUCCEEDED',done.text
    return result


def test_independent_legacy_revalidation_preserves_history_and_duplicate_projection(client,app):
    import base64
    from pathlib import Path
    version,asset,historical,content=legacy_asset_fixture(client,app)
    path=f"/api/v1/research-versions/{version['id']}/assets"
    before=client.get(path).json()['items'][0]
    assert before['status']=='LEGACY_UNVERIFIED'
    parsed=publish_legacy_parse(client,app,version,asset)
    response=api_post(client,f"/document-assets/{asset['id']}/revalidate",{'parse_id':parsed['id']})
    assert response.status_code in (200,201),response.text
    after=client.get(path).json()['items'][0]
    assert after['status']=='READABILITY_REVALIDATED'
    assert after['provenance_coverage']['status']=='LEGACY_INCOMPLETE'
    assert after['provenance_coverage']['historical_facts_backfilled'] is False
    assert after['attestation']['scope']=='READABILITY_ONLY'
    assert after['attestation']['source_sha256']==asset['sha256']
    assert after['attestation']['parse_result_sha256']==parsed['result_sha256']
    assert all(after[key] is None for key in ('original_url','final_url','declared_length'))
    duplicate=api_post(client,f"/research-versions/{version['id']}/assets/pdf",{
        'content_base64':base64.b64encode(content).decode()})
    assert duplicate.status_code==201,duplicate.text
    assert duplicate.json()['id']==asset['id'] and duplicate.json()['status']=='READABILITY_REVALIDATED'
    with database(app.state.var_dir,CATALOG) as conn:
        assert conn.execute('SELECT data FROM document_asset WHERE id=?',(asset['id'],)).fetchone()[0]==historical
    assert (Path(app.state.var_dir)/asset['path']).read_bytes()==content


def test_independent_legacy_revalidation_rejects_wrong_source_and_unprivileged_role(client,app):
    from tests.test_document_jobs import source
    from apps.api import document_jobs
    version,asset,historical,_=legacy_asset_fixture(client,app)
    # Published text-only parse of the same version is not this PDF asset's evidence.
    queued=api_post(client,'/document-jobs/parse',{'version_id':version['id']})
    assert queued.status_code==202,queued.text
    job=claim_download(client);parsed=document_jobs.execute_parse(job['payload'],app.state.var_dir)
    done=finish_download(client,job,parsed);assert done.status_code==200,done.text
    path=f"/document-assets/{asset['id']}/revalidate"
    wrong=api_post(client,path,{'parse_id':parsed['id']})
    assert wrong.status_code==409,wrong.text
    denied=api_post(client,path,{'parse_id':parsed['id']},role='research_worker')
    assert denied.status_code==403,denied.text
    assert client.get(f"/api/v1/research-versions/{version['id']}/assets").json()['items'][0]['status']=='LEGACY_UNVERIFIED'
    with database(app.state.var_dir,CATALOG) as conn:
        assert conn.execute('SELECT data FROM document_asset WHERE id=?',(asset['id'],)).fetchone()[0]==historical
