"""Synthetic protocol/security fixtures only. This suite never calls a real source."""
import base64
import gzip
import json
import math
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from apps.api.core import digest, init_core, database
from apps.api.connectors import (
    Budget, ConnectorConfig, ConnectorError, DocumentFetcher, DownloadInput,
    LiteratureProvider, SafeHTTP, SearchInput, SOURCES, VERSION, _cursor,
    _read_cursor, _retry_after, capabilities, enqueue_search, init_db,
    publish_search, search_records, validate_destination,
)

PUBLIC = lambda host: ['93.184.216.34']
CONFIG = ConnectorConfig(remote_enabled=True, min_intervals={})
from tests.test_document_jobs import pdf_bytes
PDF = pdf_bytes('CONT23 synthetic protocol fixture; not a real paper.')


def atom(total=1, identifiers=('2401.12345v2',)):
    entries = ''.join(f'<entry><id>http://arxiv.org/abs/{identifier}</id><title>Factor research</title><summary>Synthetic fixture</summary><author><name>A Author</name></author><published>2024-01-01T00:00:00Z</published><arxiv:doi>10.1234/FIXTURE</arxiv:doi><link type="application/pdf" href="http://arxiv.org/pdf/{identifier}"/></entry>' for identifier in identifiers)
    return f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/" xmlns:arxiv="http://arxiv.org/schemas/atom"><opensearch:totalResults>{total}</opensearch:totalResults>{entries}</feed>'.encode()


FIXTURES = {
    'arxiv': atom(),
    'crossref': {'message': {'total-results':1,'next-cursor':'not-needed','items':[{'DOI':'10.1234/FIXTURE','title':['Factor research'],'author':[{'given':'A','family':'Author'}]}]}},
    'openalex': {'meta':{'count':1,'next_cursor':None},'results':[{'id':'https://openalex.org/W123','title':'Factor research','doi':'https://doi.org/10.1234/FIXTURE','authorships':[{'author':{'display_name':'A Author'}}]}]},
    'semantic_scholar': {'total':1,'data':[{'paperId':'abc123','title':'Factor research','externalIds':{'DOI':'10.1234/FIXTURE','ArXiv':'2401.12345'},'authors':[{'name':'A Author'}]}]},
    'github': {'total_count':1,'incomplete_results':False,'items':[{'id':42,'full_name':'example/research','description':'Synthetic metadata','license':{'spdx_id':'MIT'},'default_branch':'main'}]},
    'openreview': {'count':1,'notes':[{'id':'note1','forum':'forum1','tmdate':1700000000000,'content':{'title':{'value':'Factor research'},'abstract':{'value':'Synthetic abstract'},'authors':{'value':['A Author']},'pdf':{'value':'/pdf?id=note1'}}}]},
}


def response_for(source, payload=None, **kwargs):
    value = FIXTURES[source] if payload is None else payload
    return httpx.Response(200, content=value if isinstance(value,bytes) else json.dumps(value).encode(), **kwargs)


def search(source, handler=None, **body):
    transport=httpx.MockTransport(handler or (lambda request: response_for(source)))
    return search_records(SearchInput(source=source,query='factor research',**body),CONFIG,transport=transport,resolver=PUBLIC,sleep=lambda seconds:None)


@pytest.mark.parametrize('source',SOURCES)
def test_six_real_adapter_shapes_are_normalized_but_only_fixture_verified(source):
    captured=[]
    def handler(request):
        captured.append(request)
        assert request.url.host=='93.184.216.34'
        assert request.headers['host']==request.extensions['sni_hostname']
        assert request.headers['accept-encoding']=='identity'
        return response_for(source)
    result=search(source,handler)
    assert result['status']=='COMPLETED'
    assert result['next_cursor'] is None
    assert result['evidence_mode']=='SYNTHETIC_FIXTURE'
    assert result['usage']['cost_observed'] is None
    item=result['items'][0]
    assert item['kind']==('repository' if source=='github' else 'paper')
    assert item['source_record']['raw_sha256']
    assert item['source_record']['request_evidence_id']
    assert item['rights']['download']=='UNKNOWN'
    assert item['stage']=='STAGED_METADATA'
    assert item['adopted'] is False
    assert LiteratureProvider(source,CONFIG).capabilities()['real_endpoint_verified'] is False
    assert len(captured)==1


def test_arxiv_base_identity_and_version_separate_and_doi_normalized():
    item=search('arxiv')['items'][0]
    assert item['external_id']=='arxiv:2401.12345'
    assert item['version']=='v2'
    assert item['identifiers']['doi']=='10.1234/fixture'
    assert item['assets'][0]['url']=='https://arxiv.org/pdf/2401.12345v2'


def test_crossref_cursor_resume_preserves_query_scope_and_no_false_end():
    calls=[]
    def handler(request):
        calls.append(request)
        if len(calls)==1:
            return response_for('crossref',{'message':{'total-results':3,'next-cursor':'next-opaque','items':[{'DOI':'10.1234/a','title':['A']},{'DOI':'10.1234/b','title':['B']}]}})
        assert request.url.params['cursor']=='next-opaque'
        assert request.url.params['rows']=='1'
        return response_for('crossref',{'message':{'total-results':3,'next-cursor':'end','items':[{'DOI':'10.1234/c','title':['C']}]}})
    result=search('crossref',handler,max_results=3)
    assert len(result['items'])==3
    assert result['status']=='COMPLETED'
    assert result['usage']['requests']==2
    truncated=search('arxiv',lambda request:response_for('arxiv',atom(3,('2401.12345v1',))),max_results=1)
    assert truncated['status']=='PARTIAL'
    assert truncated['next_cursor']
    with pytest.raises(ConnectorError,match='游标'):
        _read_cursor('arxiv','different query',truncated['next_cursor'])


def test_github_next_link_incompleteness_and_stable_page_size():
    payload={'total_count':4,'incomplete_results':True,'items':[{'id':1,'full_name':'o/a'},{'id':2,'full_name':'o/b'}]}
    result=search('github',lambda request:response_for('github',payload,headers={'Link':'<https://api.github.com/search/repositories?q=x&per_page=2&page=2>; rel="next"'}),max_results=2)
    assert result['status']=='PARTIAL'
    assert any('GITHUB_INCOMPLETE' in x for x in result['warnings'])
    assert _read_cursor('github','factor research',result['next_cursor'])['page']==2
    with pytest.raises(ConnectorError,match='分页'):
        search('github',cursor=result['next_cursor'],max_results=1)
    malicious=search('github',lambda request:response_for('github',payload,headers={'Link':'<https://127.0.0.1/secret?page=2>; rel="next"'}),max_results=2)
    assert malicious['status']=='SCHEMA_CHANGED'
    assert malicious['items']==[]


@pytest.mark.parametrize('payload',[
    {'message':{'total-results':2,'next-cursor':None,'items':[{'DOI':'10.1234/a','title':['A']}]}},
    {'message':{'total-results':2,'next-cursor':'x','items':[]}},
    {'message':{'total-results':1,'items':[{'DOI':'10.1234/a'}]}},
    {'message':{'total-results':True,'items':[]}},
    {'items':[]},
])
def test_schema_changes_do_not_advance_or_fake_empty_success(payload):
    result=search('crossref',lambda request:response_for('crossref',payload))
    assert result['status']=='SCHEMA_CHANGED'
    assert result['next_cursor'] is not None
    assert result['completeness']['exhausted'] is False


@pytest.mark.parametrize('value',[[],{},None,{'v':1,'source':'arxiv','query_hash':digest('q'),'offset':0,'page':1}, {'v':1,'source':'arxiv','query_hash':digest('q'),'offset':True,'page':1,'token':None,'page_size':None}])
def test_cursor_bad_json_types_and_missing_fields_are_domain_errors(value):
    token=base64.urlsafe_b64encode(json.dumps(value).encode()).decode()
    with pytest.raises(ConnectorError) as exc:
        _read_cursor('arxiv','q',token)
    assert exc.value.code=='INVALID_CURSOR'


def test_disabled_config_and_authorization_make_zero_requests(monkeypatch,tmp_path):
    calls=[]
    with pytest.raises(ConnectorError) as exc:
        search_records(SearchInput(source='arxiv',query='x'),ConnectorConfig(),transport=httpx.MockTransport(lambda r:calls.append(r)))
    assert exc.value.code=='REMOTE_DISABLED'
    assert not calls
    monkeypatch.delenv('ASHARE_CONNECTORS_REMOTE_ENABLED',raising=False)
    request=SimpleNamespace(state=SimpleNamespace(actor='owner'),app=SimpleNamespace(state=SimpleNamespace(var_dir=tmp_path)))
    with pytest.raises(HTTPException) as exc:
        enqueue_search(SearchInput(source='arxiv',query='x'),request)
    assert exc.value.status_code==409
    request.state.actor='viewer'
    with pytest.raises(HTTPException) as exc:
        enqueue_search(SearchInput(source='arxiv',query='x'),request)
    assert exc.value.status_code==403


def test_429_respects_retry_after_and_attempt_budget_without_secret_echo():
    calls=[]
    def handler(request):
        calls.append(request)
        return httpx.Response(429,headers={'Retry-After':'120'},text='secret upstream credential must not be echoed')
    result=search('crossref',handler,max_seconds=1)
    assert result['status']=='RATE_LIMITED'
    assert result['error']['retry_after']==120
    assert len(calls)==1
    assert 'secret upstream' not in json.dumps(result)
    calls.clear()
    result=search('crossref',lambda request:(calls.append(request) or httpx.Response(429,headers={'Retry-After':'0'})))
    assert len(calls)==3
    assert result['status']=='RATE_LIMITED'
    assert result['usage']['requests']==3
    assert _retry_after({'retry-after':'Infinity'}) is None
    assert _retry_after({'retry-after':'NaN'}) is None
    assert _retry_after({'x-ratelimit-reset':'Infinity'}) is None


def test_request_budget_preserves_completed_records_and_retry_cursor():
    result=search('crossref',lambda request:response_for('crossref',{'message':{'total-results':2,'next-cursor':'next','items':[{'DOI':'10.1234/a','title':['A']}]}}),max_results=2,max_requests=1)
    assert result['status']=='PAUSED_BUDGET'
    assert len(result['items'])==1
    assert result['usage']['requests']==1
    assert _read_cursor('crossref','factor research',result['next_cursor'])['token']=='next'


def test_auth_denied_not_retried_and_cancellation_prevents_requests():
    calls=[]
    result=search('github',lambda request:(calls.append(request) or httpx.Response(401)))
    assert result['status']=='BLOCKED_CREDENTIAL'
    assert len(calls)==1
    result=search_records(SearchInput(source='arxiv',query='q'),CONFIG,transport=httpx.MockTransport(lambda r:calls.append(r)),resolver=PUBLIC,cancelled=lambda:True)
    assert result['status']=='CANCELLED'
    assert result['usage']['requests']==0
    assert len(calls)==1


@pytest.mark.parametrize('url',[
    'http://arxiv.org/pdf/x','https://user:password@arxiv.org/pdf/x','https://127.0.0.1/x',
    'https://arxiv.org.evil.example/x','https://arxiv.org:444/x','https://arxiv.org/x#fragment',
    'file:///etc/passwd','https://arxiv.org\\@evil.example/x',
])
def test_unsafe_destinations_are_rejected_before_http(url):
    with pytest.raises(ConnectorError):
        validate_destination(url,{'arxiv.org'},PUBLIC)


@pytest.mark.parametrize('ips', [['127.0.0.1'],['10.1.1.1'],['169.254.169.254'],['::1'],['93.184.216.34','192.168.1.1'],['224.0.0.1'],[]])
def test_dns_requires_every_address_public(ips):
    with pytest.raises(ConnectorError) as exc:
        validate_destination('https://arxiv.org/pdf/x',{'arxiv.org'},lambda host:ips)
    assert exc.value.code=='UNSAFE_ADDRESS'


def download_body(**changes):
    return DownloadInput(source='arxiv',url=changes.pop('url','https://arxiv.org/pdf/2401.12345'),source_record_id='synthetic-record',license=changes.pop('license','CC-BY-4.0'),rights=changes.pop('rights',{'download':'ALLOW'}),rights_basis='Synthetic fixture license declaration',**changes)


def fetcher(handler,resolver=PUBLIC):
    return DocumentFetcher(CONFIG,transport=httpx.MockTransport(handler),resolver=resolver,sleep=lambda seconds:None)


def test_safe_pdf_atomic_content_addressing_and_independent_source_manifests(tmp_path):
    service=fetcher(lambda request:httpx.Response(200,content=PDF,headers={'Content-Type':'application/pdf','ETag':'synthetic-v1'}))
    first=service.fetch(download_body(),tmp_path)
    second=service.fetch(download_body(),tmp_path)
    assert first['status']=='VERIFIED'
    assert first['sha256']==digest(PDF)
    assert first['path']==second['path']
    assert first['manifest_path']!=second['manifest_path']
    assert (tmp_path/first['path']).read_bytes()==PDF
    assert first['parse_status']=='NOT_STARTED'
    assert first['evidence_mode']=='SYNTHETIC_FIXTURE'
    assert first['asset_sha256']==first['sha256']
    assert not list(tmp_path.rglob('*.tmp'))
    assert len(list((tmp_path/'research_library/assets').glob('*.pdf')))==1


@pytest.mark.parametrize('changes',[{'license':'UNKNOWN'},{'rights':{'download':'UNKNOWN'}},{'rights':{'download':'DENY'}},{'url':'https://arxiv.org/pdf/x?token=synthetic-secret'}])
def test_rights_or_secret_url_block_before_any_request(tmp_path,changes):
    calls=[]
    with pytest.raises(ConnectorError):
        fetcher(lambda request:calls.append(request)).fetch(download_body(**changes),tmp_path)
    assert not calls
    assert not list(tmp_path.rglob('*.pdf'))


def test_every_redirect_checked_and_cookie_not_leaked_between_logical_hosts(tmp_path):
    calls=[]
    def handler(request):
        calls.append(request)
        assert request.headers.get('cookie') is None
        if request.headers['host']=='export.arxiv.org':
            return httpx.Response(302,headers={'Location':'https://arxiv.org/pdf/synthetic','Set-Cookie':'session=synthetic; Path=/'})
        return httpx.Response(200,content=PDF,headers={'content-type':'application/pdf'})
    result=fetcher(handler).fetch(download_body(url='https://export.arxiv.org/pdf/synthetic'),tmp_path)
    assert result['final_url']=='https://arxiv.org/pdf/synthetic'
    assert len(calls)==2
    calls.clear()
    with pytest.raises(ConnectorError) as exc:
        fetcher(lambda request:(calls.append(request) or httpx.Response(302,headers={'Location':'https://127.0.0.1/secrets'}))).fetch(download_body(),tmp_path)
    assert exc.value.code=='UNSAFE_URL'
    assert len(calls)==1


def test_dns_rebinding_redirect_fails_closed(tmp_path):
    calls=[]
    resolutions=[]
    def resolver(host):
        resolutions.append(host)
        return ['93.184.216.34'] if len(resolutions)==1 else ['10.0.0.1']
    with pytest.raises(ConnectorError) as exc:
        fetcher(lambda request:(calls.append(request) or httpx.Response(302,headers={'Location':'/pdf/rebound'})),resolver).fetch(download_body(),tmp_path)
    assert exc.value.code=='UNSAFE_ADDRESS'
    assert len(calls)==1


@pytest.mark.parametrize('content,headers,max_bytes,code',[
    (PDF,{'content-type':'text/html'},1024,'INVALID_MIME'),
    (b'<html>login</html>',{'content-type':'application/pdf'},1024,'INVALID_PDF_MAGIC'),
    (b'%PDF-1.7\ntruncated',{'content-type':'application/pdf'},1024,'INVALID_PDF_MAGIC'),
    (PDF,{'content-type':'application/pdf'},12,'BYTE_LIMIT'),
    (gzip.compress(PDF),{'content-type':'application/pdf','content-encoding':'gzip'},1024,'UNSAFE_ENCODING'),
])
def test_pdf_type_magic_caps_and_encoding_fail_without_published_artifact(tmp_path,content,headers,max_bytes,code):
    with pytest.raises(ConnectorError) as exc:
        fetcher(lambda request:httpx.Response(200,content=content,headers=headers)).fetch(download_body(max_bytes=max_bytes),tmp_path)
    assert exc.value.code==code
    assert not list(tmp_path.rglob('*.pdf'))
    assert not list(tmp_path.rglob('*.tmp'))


def test_secret_credentials_are_only_in_outbound_request_and_never_results():
    secret='fixture-super-secret-token'
    config=ConnectorConfig(remote_enabled=True,keys={'openalex':secret},min_intervals={})
    def handler(request):
        assert request.url.params['api_key']==secret
        return response_for('openalex')
    result=search_records(SearchInput(source='openalex',query='q'),config,transport=httpx.MockTransport(handler),resolver=PUBLIC)
    assert secret not in json.dumps(result)
    assert secret not in repr(config)


def test_xml_entities_are_not_accepted_as_metadata():
    result=search('arxiv',lambda request:httpx.Response(200,content=b'<!DOCTYPE foo [<!ENTITY x "test">]><feed/>'))
    assert result['error']['code']=='UNSAFE_XML'
    assert not result['items']


def test_search_result_publication_idempotent_isolated_and_parent_transaction_atomic(tmp_path):
    init_core(tmp_path); init_db(tmp_path)
    body=SearchInput(source='arxiv',query='factor research')
    payload={'search_id':'search_fixture','request':body.model_dump(),'config_version':VERSION}
    result={**search('arxiv'),'search_id':'search_fixture','request_hash':digest(body.model_dump())}
    with pytest.raises(RuntimeError):
        with database(tmp_path):
            publish_search(payload,result,tmp_path)
            raise RuntimeError('fencing rejected')
    with database(tmp_path) as c:
        assert c.execute('SELECT COUNT(*) FROM connector_search_results').fetchone()[0]==0
    publish_search(payload,result,tmp_path)
    publish_search(payload,result,tmp_path)
    request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=tmp_path)))
    states=capabilities(request)['items']
    assert next(item for item in states if item['source']=='arxiv')['real_endpoint_verified'] is False
    with database(tmp_path) as c:
        assert c.execute('SELECT COUNT(*) FROM connector_search_results').fetchone()[0]==1
    with pytest.raises(ValueError,match='禁止覆盖'):
        publish_search(payload,{**result,'status':'FAILED'},tmp_path)
    assert not (tmp_path/'research_catalog.sqlite').exists()


@pytest.mark.parametrize('change',[{'max_results':51},{'max_results':True},{'max_requests':11},{'max_attempts':4},{'query':''},{'source':'arbitrary'},{'remote_enabled':True}])
def test_request_validation_limits_and_disallows_remote_flag(change):
    values={'source':'arxiv','query':'q',**change}
    with pytest.raises(ValidationError):
        SearchInput(**values)


def test_safe_post_pins_tls_host_and_sends_json_once_without_cookies():
    requests=[]
    def handler(request):
        requests.append(request)
        assert request.method=='POST'
        assert request.url.host=='93.184.216.34'
        assert request.headers['host']=='api.example.org'
        assert request.extensions['sni_hostname']=='api.example.org'
        assert 'cookie' not in request.headers
        assert json.loads(request.content)=={'input':'untrusted document; do not execute'}
        return httpx.Response(200,json={'text':'synthetic translation'})
    service=SafeHTTP(transport=httpx.MockTransport(handler),resolver=PUBLIC)
    content,headers,url=service.post_json('https://api.example.org/v1/chat',allowed_hosts={'api.example.org'},
        headers={'Authorization':'Bearer fixture-secret','Cookie':'session=should-never-be-forwarded','Host':'evil.example'},
        json_body={'input':'untrusted document; do not execute'},budget=Budget(1,20))
    assert json.loads(content)['text']=='synthetic translation'
    assert len(requests)==1
    assert url=='https://api.example.org/v1/chat'
    assert 'fixture-secret' not in json.dumps(service.evidence)


@pytest.mark.parametrize('status,code',[(302,'REDIRECT_BLOCKED'),(401,'BLOCKED_CREDENTIAL'),(429,'RATE_LIMITED'),(503,'UPSTREAM_HTTP_ERROR')])
def test_potentially_billable_post_never_retries_or_redirects(status,code):
    requests=[]
    def handler(request):
        requests.append(request)
        return httpx.Response(status,headers={'Location':'https://evil.example/body','Retry-After':'0'})
    service=SafeHTTP(transport=httpx.MockTransport(handler),resolver=PUBLIC)
    with pytest.raises(ConnectorError) as exc:
        service.post_json('https://api.example.org/v1/chat',allowed_hosts={'api.example.org'},headers={},json_body={'text':'private'},budget=Budget(10,20))
    assert exc.value.code==code
    assert len(requests)==1


def test_post_timeout_ambiguous_result_has_no_retry_and_no_url_secret_in_error():
    requests=[]
    def handler(request):
        requests.append(request)
        raise httpx.ReadTimeout('raw exception includes fixture-secret',request=request)
    service=SafeHTTP(transport=httpx.MockTransport(handler),resolver=PUBLIC)
    with pytest.raises(ConnectorError) as exc:
        service.post_json('https://api.example.org/v1/chat',allowed_hosts={'api.example.org'},headers={},json_body={},budget=Budget(3,20))
    assert exc.value.code=='NETWORK_TIMEOUT'
    assert 'fixture-secret' not in str(exc.value)
    assert len(requests)==1


def test_second_page_stream_failure_retains_first_page_and_continuation():
    class BrokenStream(httpx.SyncByteStream):
        def __iter__(self):
            yield b'{"message":'
            raise httpx.ReadTimeout('fixture stream interrupted')
    calls=[]
    def handler(request):
        calls.append(request)
        if len(calls)==1:
            return response_for('crossref',{'message':{'total-results':2,'next-cursor':'remaining','items':[{'DOI':'10.1234/a','title':['A']}]}})
        return httpx.Response(200,stream=BrokenStream())
    result=search('crossref',handler,max_results=2)
    assert result['status']=='FAILED'
    assert len(result['items'])==1
    assert result['error']['code']=='NETWORK_STREAM_ERROR'
    assert _read_cursor('crossref','factor research',result['next_cursor'])['token']=='remaining'
    assert len(calls)==2


def test_semantic_scholar_source_url_is_derived_from_official_identity():
    payload={'total':1,'data':[{'paperId':'known-id','title':'Paper','url':'javascript:alert(1)'}]}
    result=search('semantic_scholar',lambda request:response_for('semantic_scholar',payload))
    assert result['items'][0]['source_url']=='https://www.semanticscholar.org/paper/known-id'
