"""Fixed public responses, real selection/import/review; zero external requests."""
from dataclasses import replace
from datetime import datetime
import pytest
import httpx
from apps.api import connectors
from apps.api.library import WEIGHTS
from tests import test_cont24_retrieval as retrieval
from tests.test_connectors import CONFIG,PUBLIC,download_body,response_for
from tests.test_cont23_acquisition import remote


def test_metadata_only_search_import_preserves_provenance_then_manual_review(client,app,monkeypatch):
    config=replace(CONFIG,metadata_only=True)
    monkeypatch.setattr(retrieval,'CONFIG',config)
    page=retrieval.published(client,app,monkeypatch,source='arxiv')
    record=page['items'][0]['record']
    assert record['abstract']=='Synthetic fixture'
    assert record['published_at']=='2024-01-01T00:00:00Z'
    assert datetime.fromisoformat(record['source_record']['retrieved_at']).tzinfo is not None
    assert record['license']=='UNKNOWN' and record['rights']['download']=='UNKNOWN'
    assert page['result']['evidence_mode']=='SYNTHETIC_FIXTURE'
    result=retrieval.select(client,page)
    assert result.status_code==200,result.text
    identifier=result.json()['items'][0]['item_id']
    detail=client.get('/api/v1/research-items/'+identifier).json()
    stored=detail['source_records'][0]['connector_record']
    assert stored==record
    assert detail['abstract']==record['abstract']
    assert not detail['reviews']
    review=retrieval.post(client,f'/research-items/{identifier}/reviews',{'decision':'NEEDS_EVIDENCE',
        'notes':'Synthetic abstract only, request original method evidence',
        'score_missing_reasons':{k:'abstract insufficient for assessment' for k in WEIGHTS}})
    assert review.status_code==201,review.text
    assert review.json()['decision']=='NEEDS_EVIDENCE'
    assert client.get('/api/v1/connectors/capabilities').json()['metadata_only'] is True
    assert not list(app.state.var_dir.rglob('*.pdf'))


def test_read_only_config_blocks_download_before_io_and_queue(client,app,tmp_path,monkeypatch):
    monkeypatch.setenv('ASHARE_CONNECTORS_REMOTE_ENABLED','true')
    monkeypatch.setenv('ASHARE_CONNECTORS_METADATA_ONLY','true')
    calls=[]
    fetcher=connectors.DocumentFetcher(transport=httpx.MockTransport(lambda r:calls.append(r)),resolver=lambda h:pytest.fail('DNS forbidden'))
    with pytest.raises(connectors.ConnectorError,match='仅允许元数据') as exc:
        fetcher.fetch(download_body(),tmp_path/'not-created')
    assert exc.value.code=='METADATA_ONLY' and not calls and not (tmp_path/'not-created').exists()
    _,version,_=remote(client)
    assert version.status_code==201,version.text
    response=retrieval.post(client,f"/research-versions/{version.json()['id']}/downloads",{})
    assert response.status_code==409 and 'METADATA_ONLY' in response.text


@pytest.mark.parametrize('value',['true','1','', 'tru', 'unknown'])
def test_metadata_only_typo_never_silently_enables_download(monkeypatch,value):
    monkeypatch.setenv('ASHARE_CONNECTORS_REMOTE_ENABLED','true')
    monkeypatch.setenv('ASHARE_CONNECTORS_METADATA_ONLY',value)
    with pytest.raises(connectors.ConnectorError):
        connectors.ConnectorConfig.from_env().require_download_enabled()


def test_metadata_only_does_not_enable_remote(monkeypatch):
    monkeypatch.delenv('ASHARE_CONNECTORS_REMOTE_ENABLED',raising=False)
    monkeypatch.setenv('ASHARE_CONNECTORS_METADATA_ONLY','true')
    with pytest.raises(connectors.ConnectorError) as exc:
        connectors.LiteratureProvider('arxiv').validate_config()
    assert exc.value.code=='REMOTE_DISABLED'
