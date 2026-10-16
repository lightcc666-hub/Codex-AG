"""Independent CONT25 edition goldens. Role actions are not human semantic verification."""
from uuid import uuid4
import pytest
from tests.test_library import item,version
from tests.test_library_governance import as_role


def post(client,path,body,*,key=None):
    return client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':key or str(uuid4())})


def original(client):
    source=item(client,source_url='https://example.com/independent-cont25',external_id=None,license='SELF-AUTHORED')
    text=version(client,source['id'],content='The return is not 10% before costs.\n\nThe sample contains 20 observations.')
    return source,text


def body(text,**changes):
    return {'origin':'ASSISTANT_DRAFT','segments':[{'source_segment_id':text['segments'][0]['anchor'],
        'translation':'扣除成本前，收益不是10%。'}],'terminology_version':'independent-v1','reason':'Assistant draft, no human semantic goldens',
        'change_kind':'INITIAL','expected_version':0,**changes}


def create(client,app,text,**changes):
    as_role(client,app,'researcher')
    response=post(client,f"/research-versions/{text['id']}/translation-editions",body(text,**changes))
    assert response.status_code==201,response.text
    return response.json()


def review(client,app,edition,role='owner',decision='ACCEPT',expected_version=0):
    as_role(client,app,role)
    return post(client,f"/translation-editions/{edition['id']}/reviews",{
        'decision':decision,'reason':'Synthetic role attestation, not human verification','expected_version':expected_version})


def test_independent_partial_coverage_origin_and_self_review_are_truthful(client,app):
    _,text=original(client);edition=create(client,app,text)
    assert edition['coverage']['source_segments']==2 and edition['coverage']['translated_segments']==1
    assert edition['coverage']['fraction']==0.5
    assert edition['segments'][1]['translation'] is None and edition['segments'][1]['status']=='UNTRANSLATED'
    assert edition['provenance']['verification']=='USER_DECLARED'
    assert edition['provenance']['provider'] is None and edition['provenance']['model'] is None
    own=review(client,app,edition,role='researcher');assert own.status_code==201,own.text
    value=client.get('/api/v1/translation-editions/'+edition['id']).json()
    assert own.json()['independence']=='SELF_REVIEW' and value['current_eligibility']['eligible'] is False
    accepted=review(client,app,edition,expected_version=1);assert accepted.status_code==201,accepted.text
    value=client.get('/api/v1/translation-editions/'+edition['id']).json()
    assert value['current_eligibility']['eligible'] is True
    assert value['human_semantic_goldens_verified'] is False and value['official_translation'] is False


@pytest.mark.parametrize('extra',[{'origin':'MACHINE_PUBLISHED'},{'provider':'claimed-real-model'},{'human_semantic_goldens_verified':True}])
def test_independent_forged_machine_or_human_provenance_rejected(client,app,extra):
    _,text=original(client);as_role(client,app,'researcher')
    path=f"/research-versions/{text['id']}/translation-editions"
    response=post(client,path,body(text,**extra));assert response.status_code==422,response.text
    assert client.get('/api/v1'+path).json()['items']==[]


def test_independent_nonexistent_machine_artifact_cannot_create_edition(client,app):
    _,text=original(client);as_role(client,app,'researcher')
    response=post(client,f"/research-versions/{text['id']}/translation-editions/from-machine",{
        'translation_id':'fabricated-machine-record','reason':'cannot manufacture provenance','expected_version':0})
    assert response.status_code in (404,409),response.text
    assert client.get(f"/api/v1/research-versions/{text['id']}/translation-editions").json()['items']==[]


def test_independent_qa_error_cannot_become_eligible_by_role_accept(client,app):
    _,text=original(client)
    bad=create(client,app,text,segments=[{'source_segment_id':text['segments'][0]['anchor'],'translation':'收益为99%。'}])
    assert bad['status']=='QA_FAILED'
    response=review(client,app,bad)
    assert response.status_code in (201,409),response.text
    result=client.get('/api/v1/translation-editions/'+bad['id']).json()
    assert result['current_eligibility']['eligible'] is False
    assert any(r['code']=='TRANSLATION_QA_FAILED' for r in result['current_eligibility']['reasons'])


def test_independent_wording_revision_preserves_old_edition_and_stale_cas_rejects(client,app):
    _,text=original(client);a=create(client,app,text)
    assert review(client,app,a).status_code==201
    as_role(client,app,'researcher')
    path=f"/research-versions/{text['id']}/translation-editions"
    payload=body(text,parent_edition_id=a['id'],change_kind='WORDING_ONLY',expected_version=1,
                 segments=[{'source_segment_id':text['segments'][0]['anchor'],'translation':'在成本前，收益不是10%。'}])
    key=str(uuid4());first=post(client,path,payload,key=key);assert first.status_code==201,first.text
    assert post(client,path,payload,key=key).json()==first.json()
    assert post(client,path,{**payload,'reason':'different'},key=key).status_code==409
    assert post(client,path,payload).status_code==409
    old=client.get('/api/v1/translation-editions/'+a['id']).json()
    assert old['content_sha256']==a['content_sha256'] and old['segments']==a['segments']
    assert old['current_eligibility']['eligible'] is True
    assert client.get(f"/api/v1/research-items/{text['item_id']}").status_code==200


def test_independent_semantic_error_cannot_be_laundered_by_later_accept_or_wording(client,app):
    _,text=original(client);a=create(client,app,text)
    assert review(client,app,a).status_code==201
    assert review(client,app,a,decision='SEMANTIC_ERROR',expected_version=1).status_code==201
    later=review(client,app,a,expected_version=2);assert later.status_code in (201,409),later.text
    value=client.get('/api/v1/translation-editions/'+a['id']).json()
    assert value['current_eligibility']['eligible'] is False
    as_role(client,app,'researcher')
    response=post(client,f"/research-versions/{text['id']}/translation-editions",body(text,
        parent_edition_id=a['id'],change_kind='WORDING_ONLY',expected_version=1))
    assert response.status_code==409,response.text


@pytest.mark.parametrize('role',['viewer','library_worker','research_worker','evaluator'])
def test_independent_translation_writes_reject_unprivileged_roles(client,app,role):
    as_role(client,app,role)
    response=post(client,'/translation-editions/missing/withdrawals',{'reason':'not permitted','expected_version':0})
    assert response.status_code==403,response.text


from tests.test_library_governance import adoption_fixture,card_body,decide


@pytest.fixture
def translated_adoption(client,app,adoption_fixture):
    source,oldcard,adoption_body,_,manifest=adoption_fixture
    detail=client.get('/api/v1/research-items/'+source['id']).json()
    text=next(v for v in detail['versions'] if v['id']==oldcard['version_id'])
    chinese='自编合成夹具：成本必须衡量；没有真实论文复现主张。'
    a=create(client,app,text,segments=[{'source_segment_id':text['segments'][0]['anchor'],'translation':chinese}])
    assert review(client,app,a).status_code==201
    as_role(client,app,'researcher')
    e=post(client,f"/research-items/{source['id']}/evidence",{'version_id':text['id'],
        'anchor':text['segments'][0]['anchor'],'quote':text['segments'][0]['original'],
        'claim':'Independent edition-bound draft','claim_type':'REVIEWER_INFERENCE',
        'translation_edition_id':a['id'],'translation_segment_id':a['segments'][0]['source_segment_id'],'translated_quote':chinese})
    assert e.status_code==201,e.text
    evidence=e.json()
    dimensions=('relevance','method','data','reproducibility','complementarity','integration','risk')
    scored=post(client,f"/research-items/{source['id']}/reviews",{'decision':'NEEDS_EVIDENCE','evidence':[evidence['id']],
        'scores':{'relevance':3},'score_evidence':{'relevance':'Specific referenced translated evidence'},
        'score_missing_reasons':{k:'Not evaluated by synthetic test' for k in dimensions if k!='relevance'}})
    assert scored.status_code==201,scored.text
    cb=card_body(text,evidence,oldcard['implementation_ref']);cb['expected_version']=1
    card=post(client,f"/research-items/{source['id']}/integration-cards",cb);assert card.status_code==201,card.text
    application=post(client,f"/research-items/{source['id']}/adoptions",{**adoption_body,'integration_card_id':card.json()['id']})
    assert application.status_code==201,application.text
    assert decide(client,app,application.json()['id']).status_code==201
    return {'source':source,'text':text,'edition':a,'evidence':evidence,'score':scored.json(),
            'card':card.json(),'adoption':application.json(),'manifest':manifest}


def test_independent_wording_then_withdrawal_impacts_frozen_score_candidate_and_report(client,app,translated_adoption):
    f=translated_adoption;a=f['edition'];text=f['text'];identifier=f['manifest']['id']
    path='/api/v1/portfolio-comparisons/'+identifier+'/report'
    before=client.get(path).json()
    as_role(client,app,'researcher')
    revised=post(client,f"/research-versions/{text['id']}/translation-editions",body(text,
        parent_edition_id=a['id'],change_kind='WORDING_ONLY',expected_version=1,
        segments=[{'source_segment_id':a['segments'][0]['source_segment_id'],
                   'translation':'这是自编合成夹具：需要衡量成本；没有真实论文复现主张。'}]))
    assert revised.status_code==201,revised.text
    current=client.get('/api/v1/research-adoptions/'+f['adoption']['id']).json()
    assert current['effective_status']=='APPROVED_RESEARCH_ONLY'
    assert f['evidence']['translation_snapshot']['edition_id']==a['id']
    withdrawn=post(client,f"/translation-editions/{a['id']}/withdrawals",{'reason':'Independent semantic withdrawal','expected_version':1})
    assert withdrawn.status_code==201,withdrawn.text
    impact=client.get(f"/api/v1/translation-editions/{a['id']}/impact").json()
    for key,obj in [('evidence','evidence'),('reviews','score'),('cards','card'),('adoptions','adoption'),('comparisons','manifest')]:
        assert f[obj]['id'] in impact['affected'][key]
    after=client.get(path);assert after.status_code==200,after.text
    assert after.json()['content']==before['content'] and after.json()['content_sha256']==before['content_sha256']
    assert after.json()['translation_review']['current_eligibility']['eligible'] is False
    assert after.json()['translation_review']['corrections']
    assert post(client,f"/portfolio-comparisons/{identifier}/reproduce",{}).status_code==409
    shown=client.get('/api/v1/research-items/'+f['source']['id']).json()
    score=next(r for r in shown['reviews'] if r['id']==f['score']['id'])
    assert score['current_eligibility']['eligible'] is False
    evidence=next(e for e in shown['evidence'] if e['id']==f['evidence']['id'])
    assert evidence['current_eligibility']['eligible'] is False


def test_independent_withdrawal_after_comparison_computation_blocks_publication_keeps_report(client,app,translated_adoption):
    from tests.test_comparison_research import claim,complete
    from apps.api.comparison_research import execute_comparison
    f=translated_adoption;as_role(client,app,'owner')
    path='/api/v1/portfolio-comparisons/'+f['manifest']['id']+'/report';before=client.get(path).json()
    job=claim(client,app,f['manifest'],'reproduce');result=execute_comparison(job['payload'],app.state.var_dir)
    response=post(client,f"/translation-editions/{f['edition']['id']}/withdrawals",{
        'reason':'Withdraw exactly between compute and publication','expected_version':1})
    assert response.status_code==201,response.text
    rejected=complete(client,app,job,result)
    assert rejected.status_code==409 and 'TRANSLATION_REVIEW_REQUIRED' in rejected.text,rejected.text
    after=client.get(path).json();assert after['id']==before['id'] and after['content']==before['content']
    assert after['translation_review']['corrections']


def test_independent_edition_catalog_commit_failure_publishes_nothing_and_retry_is_single(client,app,monkeypatch):
    import sqlite3
    from apps.api import core,artifact_publication as ap
    from apps.api.library import CATALOG
    _,text=original(client);as_role(client,app,'researcher')
    real=core.connect
    class FailedCommit:
        def __init__(self,connection):self.connection=connection
        def __getattr__(self,name):return getattr(self.connection,name)
        def commit(self):raise sqlite3.OperationalError('independent catalog commit failure')
    monkeypatch.setattr(core,'connect',lambda path:FailedCommit(real(path)) if path.name==CATALOG else real(path))
    path=f"/research-versions/{text['id']}/translation-editions"
    response=post(client,path,body(text));assert response.status_code>=500,response.text
    monkeypatch.setattr(core,'connect',real)
    ap.recover_publications(app.state.var_dir)
    shown=client.get('/api/v1'+path);assert shown.status_code==200,shown.text
    assert shown.json()['items']==[] and shown.json()['version']==0
    retried=post(client,path,body(text));assert retried.status_code==201,retried.text
    current=client.get('/api/v1'+path).json()
    assert len(current['items'])==1 and current['version']==1


def test_independent_edition_postcommit_publication_failure_hides_and_recovers_exact_text(client,app,monkeypatch):
    import json
    from apps.api import artifact_publication as ap,core
    from apps.api.library import CATALOG
    _,text=original(client);as_role(client,app,'researcher')
    original_publish=ap._publish_committed
    def unavailable(*args,**kwargs):raise OSError('independent edition publication failure')
    monkeypatch.setattr(ap,'_publish_committed',unavailable)
    path=f"/research-versions/{text['id']}/translation-editions"
    response=post(client,path,body(text));assert response.status_code>=500,response.text
    with core.database(app.state.var_dir,CATALOG) as conn:
        rows=conn.execute('SELECT data FROM library_translation_editions').fetchall()
        assert len(rows)==1
        pending=json.loads(rows[0][0])
        assert pending.get('publication_intent') and 'segments' not in pending
    blocked=client.get('/api/v1'+path)
    assert blocked.status_code==409 or blocked.status_code==200 and blocked.json()['items']==[],blocked.text
    monkeypatch.setattr(ap,'_publish_committed',original_publish)
    recovered=ap.recover_publications(app.state.var_dir)
    assert pending['publication_intent'] in recovered['published'],recovered
    visible=client.get('/api/v1'+path);assert visible.status_code==200,visible.text
    assert len(visible.json()['items'])==1 and visible.json()['version']==1
    assert visible.json()['items'][0]['segments'][0]['translation']==body(text)['segments'][0]['translation']


def test_independent_translation_artifact_tamper_is_rejected_not_reinterpreted_as_review(client,app):
    from pathlib import Path
    from apps.api import artifact_publication as ap
    _,text=original(client);a=create(client,app,text)
    manifest=ap.verify_publication(app.state.var_dir,a['publication_ref'])
    payload=Path(app.state.var_dir)/manifest['path'];payload.chmod(0o644)
    payload.write_bytes(payload.read_bytes()+b' ')
    readback=client.get('/api/v1/translation-editions/'+a['id'])
    assert readback.status_code==409,readback.text
    accepted=review(client,app,a)
    assert accepted.status_code==409,accepted.text


def test_independent_later_parent_semantic_error_invalidates_existing_wording_child_until_explicit_correction(client,app):
    _,text=original(client);a=create(client,app,text)
    assert review(client,app,a).status_code==201
    b=create(client,app,text,parent_edition_id=a['id'],change_kind='WORDING_ONLY',expected_version=1,
        segments=[{'source_segment_id':text['segments'][0]['anchor'],'translation':'在成本前，收益不是10%。'}])
    assert review(client,app,b).status_code==201
    for e in (a,b):
        assert client.get('/api/v1/translation-editions/'+e['id']).json()['current_eligibility']['eligible'] is True
    assert review(client,app,a,decision='SEMANTIC_ERROR',expected_version=1).status_code==201
    invalid=client.get('/api/v1/translation-editions/'+b['id']).json()
    assert invalid['current_eligibility']['eligible'] is False
    assert invalid['segments']==b['segments'] and invalid['content_sha256']==b['content_sha256']
    c=create(client,app,text,parent_edition_id=b['id'],change_kind='SEMANTIC_CORRECTION',expected_version=2,
        segments=[{'source_segment_id':text['segments'][0]['anchor'],'translation':'扣除成本前，收益不是10%。'}])
    assert c['current_eligibility']['eligible'] is False
    assert review(client,app,c).status_code==201
    assert client.get('/api/v1/translation-editions/'+c['id']).json()['current_eligibility']['eligible'] is True
    assert client.get('/api/v1/translation-editions/'+b['id']).json()['current_eligibility']['eligible'] is False


from tests.test_document_jobs import provider


def test_independent_published_fixture_machine_bridge_keeps_parse_anchors_task_parameters_and_truthful_origin(client,app,provider):
    import httpx
    from tests.test_document_jobs import parsed_source,write,claim,complete,provider_payload,docs
    source_version,parsed=parsed_source(client)
    assert write(client,'/budgets',{'category':'translation','limit':'1.00'},method='PUT').status_code==200
    queued=write(client,'/document-jobs/translate',{'parse_id':parsed['id'],'max_cost':'0.20','max_output_tokens':1024})
    assert queued.status_code==202,queued.text
    job=claim(client)
    result=docs.execute_translation(job['payload'],app.state.var_dir,
        transport=httpx.MockTransport(lambda request:httpx.Response(200,json=provider_payload())))
    complete(client,job,result)
    as_role(client,app,'researcher')
    response=post(client,f"/research-versions/{source_version['id']}/translation-editions/from-machine",{
        'translation_id':result['id'],'reason':'Published worker fixture, no external model call','expected_version':0})
    assert response.status_code==201,response.text
    edition=response.json()
    assert edition['origin']=='SYNTHETIC_FIXTURE'
    assert edition['provenance']['transport_scope']=='SYNTHETIC_FIXTURE'
    assert edition['provenance']['parameters']=={'temperature':0,'max_output_tokens':1024}
    assert edition['provenance']['model']=='fixture-model-v1'
    assert edition['provenance']['cost'] is None and edition['human_semantic_goldens_verified'] is False
    assert [s['source_segment_id'] for s in edition['segments']]==[s['anchor'] for s in parsed['segments']]
    assert [s['translation'] for s in edition['segments']]==[s['translation'] for s in result['segments']]
    _,different=original(client)
    cross=post(client,f"/research-versions/{different['id']}/translation-editions/from-machine",{
        'translation_id':result['id'],'reason':'Cross-version rejection','expected_version':0})
    assert cross.status_code==409,cross.text


def test_independent_confirmed_source_retraction_blocks_edition_and_report_consistently_without_rewriting(client,app,translated_adoption):
    from tests.test_cont24_independent import notice,confirm
    f=translated_adoption;a=f['edition'];path='/api/v1/translation-editions/'+a['id']
    reportpath='/api/v1/portfolio-comparisons/'+f['manifest']['id']+'/report'
    before=client.get(reportpath).json()
    change=notice(client,app,f['source'],a['version_id'])
    assert client.get(path).json()['current_eligibility']['eligible'] is True
    assert client.get(reportpath).json()['translation_review']['current_eligibility']['eligible'] is True
    assert confirm(client,app,change).status_code==201
    edition=client.get(path);assert edition.status_code==200,edition.text
    assert edition.json()['current_eligibility']['eligible'] is False
    assert edition.json()['content_sha256']==a['content_sha256']
    after=client.get(reportpath).json()
    assert after['content']==before['content'] and after['content_sha256']==before['content_sha256']
    assert after['translation_review']['current_eligibility']['eligible'] is False
    assert post(client,f"/portfolio-comparisons/{f['manifest']['id']}/reproduce",{}).status_code==409
    impact=client.get('/api/v1/source-changes/'+change['id']+'/impact').json()
    assert a['id'] in impact['affected']['translation_editions']


def test_independent_withdrawal_is_exact_edition_not_whole_source_or_wording_family(client,app):
    _,text=original(client);a=create(client,app,text)
    assert review(client,app,a).status_code==201
    b=create(client,app,text,parent_edition_id=a['id'],change_kind='WORDING_ONLY',expected_version=1,
        segments=[{'source_segment_id':text['segments'][0]['anchor'],'translation':'在成本前，收益不是10%。'}])
    assert review(client,app,b).status_code==201
    withdrawn=post(client,f"/translation-editions/{a['id']}/withdrawals",{'reason':'Withdraw this edition only, no semantic-error claim','expected_version':1})
    assert withdrawn.status_code==201,withdrawn.text
    assert client.get('/api/v1/translation-editions/'+a['id']).json()['current_eligibility']['eligible'] is False
    current=client.get('/api/v1/translation-editions/'+b['id']).json()
    assert current['current_eligibility']['eligible'] is True
    assert current['content_sha256']==b['content_sha256']
