"""Independent metadata-only negative cases. All HTTP is synthetic MockTransport."""
from datetime import datetime
import httpx
import pytest
from apps.api import connectors as c,library_acquisition as acquisition
from apps.api.core import database
from tests.test_connectors import download_body,response_for,PUBLIC
from tests.test_cont23_acquisition import remote
from tests.test_document_jobs import write,claim

@pytest.mark.parametrize('setting',['true','1',' TRUE ','','maybe','false-ish'])
def test_metadata_env_closed_values_block_before_any_network(tmp_path,monkeypatch,setting):
    monkeypatch.setenv('ASHARE_CONNECTORS_REMOTE_ENABLED','true')
    monkeypatch.setenv('ASHARE_CONNECTORS_METADATA_ONLY',setting)
    config=c.ConnectorConfig.from_env();assert config.metadata_only
    def forbidden(*a,**kw):raise AssertionError('network/resolver must never run')
    with pytest.raises(c.ConnectorError) as exc:
        c.DocumentFetcher(config,transport=httpx.MockTransport(forbidden),resolver=forbidden).fetch(download_body(),tmp_path)
    assert exc.value.code=='METADATA_ONLY' and not list(tmp_path.iterdir())


def test_metadata_search_keeps_unknown_rights_and_untrusted_dates():
    payload={'message':{'total-results':1,'items':[{'DOI':'10.1234/INDEPENDENT','title':['<script>not trusted</script>'],'published':{'date-parts':[[1999,2]]},'abstract':'unverified words'}]}}
    result=c.search_records(c.SearchInput(source='crossref',query='synthetic'),c.ConnectorConfig(remote_enabled=True,metadata_only=True,min_intervals={}),transport=httpx.MockTransport(lambda req:response_for('crossref',payload)),resolver=PUBLIC,sleep=lambda _:None)
    assert result['status']=='COMPLETED' and result['evidence_mode']=='SYNTHETIC_FIXTURE'
    item=result['items'][0]
    assert item['published_at']==[[1999,2]] and item['license']=='UNKNOWN'
    assert item['rights']['save_metadata']=='ALLOW'
    assert all(item['rights'][key]=='UNKNOWN' for key in ('download','translate','redistribute','local_parse','third_party'))
    assert datetime.fromisoformat(item['source_record']['retrieved_at']).tzinfo is not None
    assert item['source_record']['request_evidence_id'] and item['source_record']['raw_sha256']
    assert not item['adopted']


def test_metadata_queue_refusal_creates_no_download_job(client,app,monkeypatch):
    monkeypatch.setenv('ASHARE_CONNECTORS_REMOTE_ENABLED','true');monkeypatch.setenv('ASHARE_CONNECTORS_METADATA_ONLY','true')
    _,version,_=remote(client);assert version.status_code==201
    with database(app.state.var_dir) as db:before=db.execute('SELECT count(*) FROM jobs').fetchone()[0]
    result=write(client,'/research-versions/'+version.json()['id']+'/downloads',{})
    assert result.status_code==409 and result.json()['error']['code']=='METADATA_ONLY'
    with database(app.state.var_dir) as db:assert db.execute('SELECT count(*) FROM jobs').fetchone()[0]==before


def test_previously_queued_download_still_blocked_at_execution(client,app,monkeypatch):
    monkeypatch.setenv('ASHARE_CONNECTORS_REMOTE_ENABLED','true');monkeypatch.setenv('ASHARE_CONNECTORS_METADATA_ONLY','false')
    _,version,_=remote(client);assert version.status_code==201
    queued=write(client,'/research-versions/'+version.json()['id']+'/downloads',{});assert queued.status_code==202
    job=claim(client)
    monkeypatch.setenv('ASHARE_CONNECTORS_METADATA_ONLY','true')
    def forbidden(*a,**kw):raise AssertionError('SafeHTTP constructed after read-only change')
    monkeypatch.setattr(c,'SafeHTTP',forbidden)
    with pytest.raises(c.ConnectorError) as exc:acquisition.execute_download(job['payload'],app.state.var_dir)
    assert exc.value.code=='METADATA_ONLY'


def test_metadata_blocks_before_staged_asset_lookup(tmp_path,monkeypatch):
    monkeypatch.setenv('ASHARE_CONNECTORS_REMOTE_ENABLED','true');monkeypatch.setenv('ASHARE_CONNECTORS_METADATA_ONLY','true')
    monkeypatch.setattr(acquisition.docs,'read_catalog',lambda *a,**kw:pytest.fail('staged/local lookup reached'))
    with pytest.raises(c.ConnectorError) as exc:acquisition.execute_download({'task_id':'synthetic'},tmp_path)
    assert exc.value.code=='METADATA_ONLY'


def test_received_time_captured_before_parse_shared_for_page(monkeypatch):
    captured='2026-11-06T01:02:03+00:00';after='2026-11-06T01:09:00+00:00'
    monkeypatch.setattr(c,'now',lambda:captured)
    parse=c.LiteratureProvider.parse_page
    def slow_parse(self,*args,**kwargs):
        monkeypatch.setattr(c,'now',lambda:after)
        return parse(self,*args,**kwargs)
    monkeypatch.setattr(c.LiteratureProvider,'parse_page',slow_parse)
    payload={'message':{'total-results':2,'items':[{'DOI':'10.1234/A','title':['A']},{'DOI':'10.1234/B','title':['B']}]}}
    result=c.search_records(c.SearchInput(source='crossref',query='synthetic'),c.ConnectorConfig(remote_enabled=True,metadata_only=True,min_intervals={}),transport=httpx.MockTransport(lambda req:response_for('crossref',payload)),resolver=PUBLIC,sleep=lambda _:None)
    assert len(result['items'])==2
    assert {item['source_record']['retrieved_at'] for item in result['items']}=={captured}
