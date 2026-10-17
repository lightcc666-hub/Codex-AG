"""Author fault probes: synthetic text and transport, no human/model/live validation."""
import json
import sqlite3
from uuid import uuid4
import httpx
import pytest
from apps.api import library_translations as editions
from apps.api.core import database
from apps.api.artifact_publication import recover_publications
from tests.test_library import item, version
from tests.test_library_governance import as_role
from tests.test_document_jobs import provider, write, claim, complete, provider_payload
from apps.api import document_jobs as docs


def fixture(client,app):
    as_role(client,app,'researcher')
    entry=item(client,title='CONT25 self-authored synthetic text',source_url='https://example.com/cont25',external_id=None,license='SELF-AUTHORED')
    original=version(client,entry['id'],content='Returns are not 10% before costs.\n\nFormula $x=-2$.')
    body={'origin':'SYNTHETIC_FIXTURE','segments':[{'source_segment_id':original['segments'][0]['anchor'],'translation':'成本前收益不是10%。'}],
        'terminology_version':'fixture-v1','reason':'Synthetic software test','change_kind':'INITIAL','expected_version':0}
    return original,body


def post(client,path,body):
    return client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':str(uuid4())})


def create(client,original,body):
    response=post(client,f"/research-versions/{original['id']}/translation-editions",body)
    assert response.status_code==201,response.text
    return response.json()


def test_edition_body_is_published_file_and_tamper_is_rejected(client,app):
    original,body=fixture(client,app)
    key=str(uuid4());url=f"/api/v1/research-versions/{original['id']}/translation-editions"
    response=client.post(url,json=body,headers={'Idempotency-Key':key})
    assert response.status_code==201,response.text
    edition=response.json()
    assert client.post(url,json=body,headers={'Idempotency-Key':key}).json()==edition
    with database(app.state.var_dir,editions.CATALOG) as c:
        raw=c.execute('SELECT data FROM library_translation_editions WHERE id=?',(edition['id'],)).fetchone()[0]
        assert set(json.loads(raw))=={'id','scope_id','publication_ref'}
        assert '成本前' not in raw and 'segments' not in raw
        with pytest.raises(sqlite3.IntegrityError):
            c.execute('UPDATE library_translation_editions SET data=? WHERE id=?',(raw,edition['id']))
    path=app.state.var_dir/edition['publication_ref']['path']
    assert '成本前' in path.read_text()
    path.chmod(0o600);path.write_text('{}')
    assert client.get('/api/v1/translation-editions/'+edition['id']).status_code==409
    assert client.post(url,json=body,headers={'Idempotency-Key':key}).status_code==409


def test_rollback_orphan_and_pending_commit_are_not_readable(client,app,monkeypatch):
    original,body=fixture(client,app)
    payload={'id':'ted_rolled_back','scope_id':original['id'],'version_id':original['id']}
    with pytest.raises(RuntimeError):
        with database(app.state.var_dir,editions.CATALOG) as c:
            editions._store(c,editions.TABLES[0],payload)
            raise RuntimeError('forced rollback')
    assert client.get('/api/v1/translation-editions/ted_rolled_back').status_code==404
    real_bind=editions.bind_after_commit
    monkeypatch.setattr(editions,'bind_after_commit',lambda *args:None)
    # Direct internal staged record never becomes a readable committed edition.
    with database(app.state.var_dir,editions.CATALOG) as c:
        editions._store(c,editions.TABLES[0],{'id':'ted_pending','scope_id':original['id']})
    response=client.get('/api/v1/translation-editions/ted_pending')
    assert response.status_code==409 and response.json()['error']['code']=='ARTIFACT_NOT_PUBLISHED'
    monkeypatch.setattr(editions,'bind_after_commit',real_bind)


def test_crashed_publication_can_recover_without_inline_body(client,app,monkeypatch):
    original,body=fixture(client,app)
    monkeypatch.setattr(editions,'bind_after_commit',lambda *args:None)
    edition=create(client,original,body)
    assert client.get('/api/v1/translation-editions/'+edition['id']).status_code==409
    recover_publications(app.state.var_dir)
    response=client.get('/api/v1/translation-editions/'+edition['id'])
    assert response.status_code==200,response.text
    assert response.json()['content_sha256']==edition['content_sha256']


def test_wording_descendant_cannot_launder_later_semantic_error(client,app):
    original,body=fixture(client,app);a=create(client,original,body)
    as_role(client,app,'owner')
    assert post(client,f"/translation-editions/{a['id']}/reviews",{'decision':'ACCEPT','reason':'Role test','expected_version':0}).status_code==201
    as_role(client,app,'researcher')
    b=create(client,original,{**body,'parent_edition_id':a['id'],'change_kind':'WORDING_ONLY','expected_version':1})
    as_role(client,app,'owner')
    assert post(client,f"/translation-editions/{b['id']}/reviews",{'decision':'ACCEPT','reason':'Role test','expected_version':0}).status_code==201
    assert client.get('/api/v1/translation-editions/'+b['id']).json()['current_eligibility']['eligible']
    assert post(client,f"/translation-editions/{a['id']}/reviews",{'decision':'SEMANTIC_ERROR','reason':'Synthetic later discovery','expected_version':1}).status_code==201
    result=client.get('/api/v1/translation-editions/'+b['id']).json()
    assert not result['current_eligibility']['eligible']
    assert any(r['code']=='TRANSLATION_ANCESTOR_SEMANTIC_ERROR' for r in result['current_eligibility']['reasons'])


def test_published_fixture_machine_import_maps_id_to_anchor_and_keeps_parameters(client,app,provider,monkeypatch):
    original,body=fixture(client,app)
    original_segments=docs._segments
    def distinct_ids(*args,**kwargs):
        return [{**s,'id':'synthetic-id:'+s['id']} for s in original_segments(*args,**kwargs)]
    monkeypatch.setattr(docs,'_segments',distinct_ids)
    response=write(client,'/document-jobs/parse',{'version_id':original['id']})
    assert response.status_code==202,response.text
    job=claim(client);parsed=docs.execute_parse(job['payload'],app.state.var_dir);complete(client,job,parsed)
    assert parsed['segments'][0]['id']!=parsed['segments'][0]['anchor']
    assert write(client,'/budgets',{'category':'translation','limit':'1.00'},method='PUT').status_code==200
    response=write(client,'/document-jobs/translate',{'parse_id':parsed['id'],'max_cost':'0.20','max_output_tokens':512})
    assert response.status_code==202,response.text
    job=claim(client)
    machine=docs.execute_translation(job['payload'],app.state.var_dir,transport=httpx.MockTransport(lambda request:httpx.Response(200,json=provider_payload())))
    complete(client,job,machine)
    as_role(client,app,'researcher')
    response=post(client,f"/research-versions/{original['id']}/translation-editions/from-machine",{'translation_id':machine['id'],'reason':'Synthetic transport provenance probe','expected_version':0})
    assert response.status_code==201,response.text
    edition=response.json()
    assert edition['origin']=='SYNTHETIC_FIXTURE'
    assert edition['provenance']['parameters']=={'temperature':0,'max_output_tokens':512}
    assert edition['segments'][0]['source_segment_id']==parsed['segments'][0]['anchor']
    assert edition['provenance']['cost'] is None and not edition['current_eligibility']['eligible']
