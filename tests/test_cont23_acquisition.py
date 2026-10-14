from tests.queue_clock_fixtures import expire_lease
"""Synthetic HTTP transport; real bounded parsers. No live provider verification."""
import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from apps.api import connectors, library_acquisition as acquisition, document_jobs as docs
from apps.api.core import database
from apps.api.library import CATALOG, WEIGHTS
from tests.test_document_jobs import write, claim, complete, pdf_bytes, upload_pdf, source

COMMIT = 'a'*40
BASE = 'https://raw.githubusercontent.com/example/cont23/'+COMMIT+'/'
FETCHER = connectors.DocumentFetcher
MIT = Path('docs/continuation/cont23/inputs/qlib-LICENSE').read_bytes()


def remote(client, **overrides):
    item = write(client,'/research-items/imports',{'title':'CONT23 self-authored synthetic fixture',
        'kind':'repository','source_url':'https://github.com/example/cont23','external_id':'github:424242','license':'MIT'}).json()
    body = {'version':COMMIT,'source':'github','url':BASE+'README.md','asset_kind':'MARKDOWN',
            'license':'MIT','license_url':BASE+'LICENSE','rights_basis':'Synthetic fixture; MIT text replay, no live verification.'}
    body.update(overrides)
    response = write(client,'/research-items/'+item['id']+'/acquisition-versions',body)
    return item,response,body


def transport(monkeypatch, content=b'# Synthetic method\n\nNo performance claim.', handler=None):
    real = FETCHER
    calls=[]
    def handle(request):
        calls.append(request)
        if handler:
            return handler(request)
        return httpx.Response(200,content=MIT if request.url.path.endswith('/LICENSE') else content,
                              headers={'content-type':'text/plain'})
    monkeypatch.setenv('ASHARE_CONNECTORS_REMOTE_ENABLED','true')
    monkeypatch.setattr(connectors,'DocumentFetcher', lambda: real(connectors.ConnectorConfig(remote_enabled=True),
        transport=httpx.MockTransport(handle),resolver=lambda _:['93.184.216.34']))
    return calls


def downloaded(client, monkeypatch):
    calls=transport(monkeypatch)
    item,response,_=remote(client)
    assert response.status_code==201,response.text
    version=response.json()
    queued=write(client,'/research-versions/'+version['id']+'/downloads',{})
    assert queued.status_code==202,queued.text
    job=claim(client)
    result=acquisition.execute_download(job['payload'],client.app.state.var_dir)
    complete(client,job,result)
    assets=client.get('/api/v1/research-versions/'+version['id']+'/assets').json()['items']
    assert len(assets)==1
    return item,version,assets[0],queued.json(),calls


def test_markdown_download_parse_evidence_and_manual_chinese_review(client,monkeypatch):
    item,version,asset,queued,calls=downloaded(client,monkeypatch)
    assert asset['file_version']==COMMIT and asset['license_snapshot']['license']=='MIT'
    assert asset['evidence_mode']=='SYNTHETIC_FIXTURE' and len(calls)==2
    assert asset['resume_supported'] is False
    assert write(client,'/document-jobs/parse',{'version_id':version['id'],'asset_id':asset['id']}).status_code==202
    job=claim(client)
    parsed=docs.execute_parse(job['payload'],client.app.state.var_dir)
    complete(client,job,parsed)
    evidence=write(client,'/research-items/'+item['id']+'/evidence',{'version_id':version['id'],
        'parse_id':parsed['id'],'anchor':parsed['segments'][1]['anchor'],'quote':'No performance claim.',
        'claim':'人工中文评审：原文未主张策略盈利。','claim_type':'LIMITATION'})
    assert evidence.status_code==201,evidence.text
    assert evidence.json()['source_sha256']==asset['sha256']
    review=write(client,'/research-items/'+item['id']+'/reviews',{'decision':'NEEDS_EVIDENCE',
        'evidence':[evidence.json()['id']],'notes':'人工中文评审；未调用AI，未验证策略盈利。',
        'score_missing_reasons':{k:'仅核验原文引文，尚未执行本维度研究评分。' for k in WEIGHTS}})
    assert review.status_code==201,review.text
    repeated=write(client,'/research-versions/'+version['id']+'/downloads',{}).json()
    assert repeated['job_id']==queued['job_id'] and len(calls)==2


def test_disabled_and_license_unknown_do_not_download(client,monkeypatch):
    monkeypatch.delenv('ASHARE_CONNECTORS_REMOTE_ENABLED',raising=False)
    _,response,_=remote(client)
    assert response.status_code==201
    blocked=write(client,'/research-versions/'+response.json()['id']+'/downloads',{})
    assert blocked.status_code==409 and blocked.json()['error']['code']=='REMOTE_DISABLED'
    _,bad,_=remote(client,version='b'*40,license='UNKNOWN')
    assert bad.status_code==409


def test_remote_version_cannot_be_replaced_with_manual_text(client):
    item,response,_=remote(client)
    assert response.status_code==201
    replaced=write(client,'/research-items/'+item['id']+'/versions',{'version':COMMIT,'license':'MIT','content':'replacement'})
    assert replaced.status_code==409 and replaced.json()['error']['code']=='IMMUTABLE_VERSION'


def test_source_record_changed_before_execution_rejects(client,monkeypatch):
    calls=transport(monkeypatch)
    _,response,_=remote(client)
    version=response.json()
    write(client,'/research-versions/'+version['id']+'/downloads',{})
    job=claim(client)
    with database(client.app.state.var_dir,CATALOG) as conn:
        conn.execute("UPDATE source_record SET data='{}' WHERE id=?",(version['acquisition']['source_record_id'],))
    with pytest.raises(Exception,match='SOURCE_RECORD_CHANGED'):
        acquisition.execute_download(job['payload'],client.app.state.var_dir)
    assert calls==[]


def test_failed_transport_explicit_retry_preserves_failed_job(client,monkeypatch):
    transport(monkeypatch,handler=lambda _:httpx.Response(500))
    _,response,_=remote(client)
    version=response.json()
    first=write(client,'/research-versions/'+version['id']+'/downloads',{}).json()
    job=claim(client)
    with pytest.raises(connectors.ConnectorError):
        acquisition.execute_download(job['payload'],client.app.state.var_dir)
    failed=write(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'document-test-worker',
        'fence':job['fence'],'error':'Synthetic transport failed; no asset published.'},role='research_worker')
    assert failed.status_code==200
    assert client.get('/api/v1/research-versions/'+version['id']+'/assets').json()['items']==[]
    calls=transport(monkeypatch)
    retry=write(client,'/research-versions/'+version['id']+'/downloads',{}).json()
    assert retry['job_id']!=first['job_id']
    job=claim(client)
    complete(client,job,acquisition.execute_download(job['payload'],client.app.state.var_dir))
    assert len(calls)==2
    assert client.get('/api/v1/jobs/'+first['job_id']).json()['status']=='FAILED'
    assert len(client.get('/api/v1/research-versions/'+version['id']+'/assets').json()['items'])==1


def test_result_tamper_rejected_without_asset_visibility(client,monkeypatch):
    transport(monkeypatch)
    _,response,_=remote(client)
    version=response.json()
    write(client,'/research-versions/'+version['id']+'/downloads',{})
    job=claim(client)
    result=acquisition.execute_download(job['payload'],client.app.state.var_dir)
    result['download']['file_version']='main'
    with pytest.raises(ValueError,match='DOWNLOAD_TASK_BINDING'):
        acquisition.publish_download(job['payload'],result,client.app.state.var_dir)
    assert client.get('/api/v1/research-versions/'+version['id']+'/assets').json()['items']==[]


@pytest.mark.parametrize('bad',[b'\xff',b'<html>Login</html>',b'{"error":"not found"}',b'["error"]',b'\x00text'])
def test_markdown_bad_content_never_publishes(tmp_path,bad):
    with pytest.raises(connectors.ConnectorError):
        connectors.validate_markdown_bytes(bad,'text/plain')


def test_real_source_readme_badge_is_valid_markdown_without_live_claim():
    content=Path('docs/continuation/cont23/inputs/qlib-README.md').read_bytes()
    assert connectors.validate_markdown_bytes(content,'text/plain')
    assert connectors.validate_mit_license(MIT,{'content-type':'text/plain'})


def test_changed_mit_terms_not_accepted():
    with pytest.raises(connectors.ConnectorError,match='许可'):
        connectors.validate_mit_license(MIT.replace(b'without restriction',b'without restriction except commercial use'),{'content-type':'text/plain'})


def test_magic_only_pdf_cannot_be_uploaded(client):
    version=source(client)
    response=upload_pdf(client,version['id'],b'%PDF-1.7\nnon-pdf-content\n%%EOF')
    assert response.status_code==422
    assert response.json()['error']['code']=='PDF_NOT_READABLE'


def test_same_remote_definition_is_idempotent_after_new_source_record(client):
    item,response,body=remote(client)
    assert response.status_code==201
    first=response.json()
    item,second,_=remote(client)
    assert second.status_code==201
    assert second.json()['id']==first['id']
    assert second.json()['acquisition']['source_record_id']==first['acquisition']['source_record_id']


def test_pdf_acquisition_has_full_explicit_provenance(client,monkeypatch):
    monkeypatch.setenv('ASHARE_CONNECTORS_REMOTE_ENABLED','true')
    item=write(client,'/research-items/imports',{'title':'Synthetic PDF fixture','kind':'paper',
        'source_url':'https://arxiv.org/abs/2401.12345v1','external_id':'arxiv:2401.12345v1','license':'CC-BY-4.0'}).json()
    response=write(client,'/research-items/'+item['id']+'/acquisition-versions',{'version':'fixed-fixture-v2',
        'source':'arxiv','url':'https://arxiv.org/pdf/2401.12345v1','asset_kind':'PDF','license':'CC-BY-4.0',
        'rights_basis':'Synthetic self-authored PDF; registered URL not contacted.'})
    assert response.status_code==201,response.text
    version=response.json()
    payload=pdf_bytes('Synthetic PDF acquisition test only.')
    monkeypatch.setattr(connectors,'DocumentFetcher',lambda:FETCHER(connectors.ConnectorConfig(remote_enabled=True),
        transport=httpx.MockTransport(lambda _:httpx.Response(200,content=payload,headers={'content-type':'application/pdf','content-length':str(len(payload))})),
        resolver=lambda _:['93.184.216.34']))
    write(client,'/research-versions/'+version['id']+'/downloads',{})
    job=claim(client)
    result=acquisition.execute_download(job['payload'],client.app.state.var_dir)
    complete(client,job,result)
    asset=client.get('/api/v1/research-versions/'+version['id']+'/assets').json()['items'][0]
    for key in ('original_url','final_url','mime_type','declared_length','size_bytes','sha256','fetched_at','source_record_id','license_snapshot','file_version','fetcher_version'):
        assert key in asset
    assert int(asset['declared_length'])==asset['size_bytes']==len(payload)
    assert asset['license_snapshot']['verification']=='USER_ASSERTION_UNVERIFIED'
    assert asset['verification']['status']=='READABLE_PDF'


def test_permission_and_injected_completion_fields_fail(client,monkeypatch):
    transport(monkeypatch)
    item,response,body=remote(client)
    version=response.json()
    for role in ('viewer','library_worker'):
        assert write(client,'/research-items/'+item['id']+'/acquisition-versions',body,role=role).status_code==403
        assert write(client,'/research-versions/'+version['id']+'/downloads',{},role=role).status_code==403
    assert write(client,'/research-versions/'+version['id']+'/downloads',{'status':'SUCCEEDED'}).status_code==422


def test_pending_download_not_parseable_and_old_fence_cannot_publish(client,monkeypatch):
    transport(monkeypatch)
    _,response,_=remote(client)
    version=response.json()
    write(client,'/research-versions/'+version['id']+'/downloads',{})
    job=claim(client)
    result=acquisition.execute_download(job['payload'],client.app.state.var_dir)
    stale=write(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'document-test-worker',
        'fence':job['fence']-1,'result':result},role='research_worker')
    assert stale.status_code==409
    assert client.get('/api/v1/research-versions/'+version['id']+'/assets').json()['items']==[]
    complete(client,job,result)
    assert len(client.get('/api/v1/research-versions/'+version['id']+'/assets').json()['items'])==1


def test_partial_stream_leaves_no_published_or_temp_pdf(tmp_path):
    class Broken(httpx.SyncByteStream):
        def __iter__(self):
            yield b'%PDF-1.7\n'
            raise httpx.ReadError('synthetic interrupted response')
    fetch=FETCHER(connectors.ConnectorConfig(remote_enabled=True),
        transport=httpx.MockTransport(lambda _:httpx.Response(200,stream=Broken(),headers={'content-type':'application/pdf'})),
        resolver=lambda _:['93.184.216.34'])
    request=connectors.DownloadInput(source='arxiv',url='https://arxiv.org/pdf/2401.12345v1',
        source_record_id='synthetic-source',license='CC-BY-4.0',rights={'download':'ALLOW'},rights_basis='Synthetic fixture.')
    with pytest.raises(connectors.ConnectorError):
        fetch.fetch(request,tmp_path)
    assert not list(tmp_path.rglob('*.pdf'))
    assert not list(tmp_path.rglob('*.tmp'))


def test_readback_rejects_changed_download_bytes(client,monkeypatch):
    _,version,asset,_,_=downloaded(client,monkeypatch)
    path=client.app.state.var_dir/asset['path']
    path.chmod(0o644)
    path.write_text('# changed')
    response=client.get('/api/v1/research-versions/'+version['id']+'/assets')
    assert response.status_code==409 and response.json()['error']['code']=='ASSET_INTEGRITY'


def test_staged_asset_restart_reclaims_without_repeat_network(client,monkeypatch):
    calls=transport(monkeypatch)
    _,response,_=remote(client)
    version=response.json()
    write(client,'/research-versions/'+version['id']+'/downloads',{})
    job=claim(client)
    result=acquisition.execute_download(job['payload'],client.app.state.var_dir)
    acquisition.publish_download(job['payload'],result,client.app.state.var_dir)
    assert client.get('/api/v1/research-versions/'+version['id']+'/assets').json()['items']==[]
    with database(client.app.state.var_dir) as conn:
        expire_lease(conn,job['id'])
    reclaimed=claim(client)
    assert reclaimed['id']==job['id'] and reclaimed['fence']>job['fence']
    replay=acquisition.execute_download(reclaimed['payload'],client.app.state.var_dir)
    assert replay==result and len(calls)==2
    complete(client,reclaimed,replay)
    assert len(client.get('/api/v1/research-versions/'+version['id']+'/assets').json()['items'])==1


def test_remote_recipe_cannot_receive_manual_pdf(client):
    _,response,_=remote(client)
    assert upload_pdf(client,response.json()['id'],pdf_bytes()).status_code==409


def legacy_asset(client):
    version=source(client)
    content=pdf_bytes('Legacy readable original.')
    uploaded=upload_pdf(client,version['id'],content).json()
    legacy={key:value for key,value in uploaded.items() if key not in acquisition.LEGACY_PROVENANCE_FIELDS}
    legacy['status']='MAGIC_VALIDATED'
    original=json.dumps(legacy,ensure_ascii=False)
    with database(client.app.state.var_dir,CATALOG) as conn:
        conn.execute('UPDATE document_asset SET data=? WHERE id=?',(original,legacy['id']))
    return version,legacy,original,content


def test_legacy_explicit_revalidation_preserves_history_and_duplicate_receipt(client):
    version,asset,original,content=legacy_asset(client)
    before=client.get('/api/v1/research-versions/'+version['id']+'/assets').json()['items'][0]
    assert before['status']=='LEGACY_UNVERIFIED' and before['original_url'] is None
    assert upload_pdf(client,version['id'],content).json()['status']=='LEGACY_UNVERIFIED'
    write(client,'/document-jobs/parse',{'version_id':version['id'],'asset_id':asset['id']})
    job=claim(client)
    parsed=docs.execute_parse(job['payload'],client.app.state.var_dir)
    complete(client,job,parsed)
    response=write(client,'/document-assets/'+asset['id']+'/revalidate',{'parse_id':parsed['id']})
    assert response.status_code==200,response.text
    validated=response.json()
    assert validated['status']=='READABILITY_REVALIDATED'
    assert validated['attestation']['source_sha256']==asset['sha256']
    assert validated['provenance_coverage']['historical_facts_backfilled'] is False
    assert validated['original_url'] is None and validated['declared_length'] is None
    duplicate=upload_pdf(client,version['id'],content).json()
    assert duplicate['attestation']==validated['attestation']
    assert duplicate['status']=='READABILITY_REVALIDATED'
    with database(client.app.state.var_dir,CATALOG) as conn:
        assert conn.execute('SELECT data FROM document_asset WHERE id=?',(asset['id'],)).fetchone()['data']==original
    assert (client.app.state.var_dir/asset['path']).read_bytes()==content


def test_legacy_revalidation_rejects_unbound_parse_and_protects_attestation(client):
    version,asset,original,_=legacy_asset(client)
    write(client,'/document-jobs/parse',{'version_id':version['id']})
    job=claim(client)
    parsed=docs.execute_parse(job['payload'],client.app.state.var_dir)
    complete(client,job,parsed)
    invalid=write(client,'/document-assets/'+asset['id']+'/revalidate',{'parse_id':parsed['id']})
    assert invalid.status_code==409 and invalid.json()['error']['code']=='ASSET_ATTESTATION_BINDING'
    assert write(client,'/document-assets/'+asset['id']+'/revalidate',{'parse_id':parsed['id']},role='viewer').status_code==403
    write(client,'/document-jobs/parse',{'version_id':version['id'],'asset_id':asset['id']})
    job=claim(client)
    parsed=docs.execute_parse(job['payload'],client.app.state.var_dir)
    complete(client,job,parsed)
    assert write(client,'/document-assets/'+asset['id']+'/revalidate',{'parse_id':parsed['id']}).status_code==200
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError,match='immutable'):
        with database(client.app.state.var_dir,CATALOG) as conn:
            conn.execute('DELETE FROM document_asset_attestation WHERE asset_id=?',(asset['id'],))
    changed=json.loads(original)
    changed['created_at']='changed historical fact'
    with database(client.app.state.var_dir,CATALOG) as conn:
        conn.execute('UPDATE document_asset SET data=? WHERE id=?',(json.dumps(changed),asset['id']))
    assert client.get('/api/v1/research-versions/'+version['id']+'/assets').status_code==409
