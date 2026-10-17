"""CONT24 independent flow goldens. Synthetic HTTP is not human or live-source acceptance."""
import json
import pytest
from apps.api.core import database
from apps.api.library import CATALOG
from tests.test_cont24_retrieval import published,post,select


def repo(identifier,name):
    return {'id':identifier,'full_name':name,'default_branch':'main','license':{'spdx_id':'MIT'}}


def repos(*items,total=None):
    return {'total_count':len(items) if total is None else total,'incomplete_results':False,'items':list(items)}


def test_independent_only_explicit_selection_imports_and_three_distinct_keys_do_not_duplicate(client,app,monkeypatch):
    result=published(client,app,monkeypatch,payload=repos(repo(110,'golden/first'),repo(220,'golden/second')))
    selected=result['items'][1]['record_id']
    path='/connectors/searches/'+result['search_id']+'/imports'
    ids=[]
    for _ in range(3):
        response=post(client,path,{'record_ids':[selected],'result_sha256':result['result_sha256']})
        assert response.status_code==200,response.text
        ids.append(response.json()['items'][0]['item_id'])
    assert len(set(ids))==1
    with database(app.state.var_dir,CATALOG) as conn:
        assert conn.execute('SELECT count(*) FROM research_item').fetchone()[0]==1
        assert conn.execute('SELECT count(*) FROM source_record').fetchone()[0]==1
        assert conn.execute('SELECT count(*) FROM research_version').fetchone()[0]==1
    imported=client.get('/api/v1/connectors/searches/'+result['search_id']+'/selection').json()
    assert imported['items'][0]['imported'] is None
    assert imported['items'][1]['imported']['item_id']==ids[0]


def test_independent_identifiers_pointing_to_two_existing_works_never_merge_and_keep_conflict(client,app,monkeypatch):
    for external,url,title in [('doi:10.1234/FIXTURE','https://doi.org/10.1234/FIXTURE','DOI work'),
                               ('arxiv:2401.12345v1','https://arxiv.org/abs/2401.12345v1','Other arxiv work')]:
        r=post(client,'/research-items/imports',{'external_id':external,'source_url':url,'title':title,'license':'UNKNOWN'})
        assert r.status_code==201,r.text
    result=published(client,app,monkeypatch,source='arxiv')
    response=select(client,result);assert response.status_code==200,response.text
    assert response.json()['items'][0]['status']=='CONFLICT_REVIEW'
    with database(app.state.var_dir,CATALOG) as conn:
        assert conn.execute('SELECT count(*) FROM research_item').fetchone()[0]==2
        assert conn.execute('SELECT count(*) FROM source_record').fetchone()[0]==2
    saved=client.get('/api/v1/connectors/searches/'+result['search_id']+'/selection').json()
    assert saved['items'][0]['imported'] is not None,'Identity conflict must remain visible after refresh, not only in transient response'
    assert saved['items'][0]['imported']['status']=='CONFLICT_REVIEW'


@pytest.mark.parametrize('status',['RUNNING','QUEUED','CANCELLED'])
def test_independent_nonterminal_or_cancelled_job_cannot_supply_selected_metadata(client,app,monkeypatch,status):
    result=published(client,app,monkeypatch)
    with database(app.state.var_dir) as conn:
        conn.execute('UPDATE jobs SET status=? WHERE id=?',(status,result['job_id']))
    response=select(client,result)
    assert response.status_code==409,response.text
    assert client.get('/api/v1/research-items').json()['items']==[]


def test_independent_same_title_different_stable_ids_stay_separate(client,app,monkeypatch):
    result=published(client,app,monkeypatch,payload=repos(repo(301,'same/title'),repo(302,'same/title')))
    response=select(client,result);assert response.status_code==200,response.text
    assert len({row['item_id'] for row in response.json()['items']})==2
    with database(app.state.var_dir,CATALOG) as conn:
        assert conn.execute('SELECT count(*) FROM research_item').fetchone()[0]==2


def test_independent_continuation_cannot_change_query_or_cursor(client,app,monkeypatch):
    result=published(client,app,monkeypatch,payload=repos(repo(410,'page/first'),total=2),max_results=1)
    path='/connectors/searches/'+result['search_id']+'/continue'
    assert post(client,path,{'query':'replacement'}).status_code==422
    assert post(client,path,{'cursor':'fabricated'}).status_code==422
    first=post(client,path,{});second=post(client,path,{})
    assert first.status_code==second.status_code==202
    assert first.json()['job_id']==second.json()['job_id']
    actual=first.json()['payload']['request']
    assert actual['query']==result['request']['query'] and actual['max_results']==1
    assert actual['cursor']==result['result']['next_cursor']


from tests.test_library_governance import adoption_fixture,as_role,submit,decide


def notice(client,app,source,version_id,*,role='researcher',expected_version=0):
    as_role(client,app,role)
    response=post(client,f"/research-items/{source['id']}/source-changes",{
        'kind':'RETRACTION','affected_version_ids':[version_id],
        'notice_url':'https://example.com/independent-synthetic-notice',
        'evidence_summary':'Synthetic role-workflow test; not a verified real-world retraction',
        'expected_version':expected_version})
    assert response.status_code==201,response.text
    return response.json()


def confirm(client,app,change):
    as_role(client,app,'owner')
    return post(client,f"/source-changes/{change['id']}/decisions",{
        'decision':'CONFIRM_REVIEW_REQUIRED','reason':'Synthetic separate-role confirmation only',
        'expected_version':0})


def test_independent_unverified_notice_then_confirm_preserves_approval_and_blocks_new_run(client,app,adoption_fixture):
    source,card,_,_,manifest=adoption_fixture
    application=submit(client,app,adoption_fixture);assert application.status_code==201,application.text
    approved=decide(client,app,application.json()['id']);assert approved.status_code==201,approved.text
    path='/api/v1/research-adoptions/'+application.json()['id']
    before=client.get(path).json();assert before['effective_status']=='APPROVED_RESEARCH_ONLY'
    change=notice(client,app,source,card['version_id'])
    unconfirmed=client.get(path).json()
    assert unconfirmed['effective_status']=='APPROVED_RESEARCH_ONLY'
    assert unconfirmed['decisions']==before['decisions']
    decision=confirm(client,app,change);assert decision.status_code==201,decision.text
    after=client.get(path);assert after.status_code==200,after.text
    assert after.json()['decisions']==before['decisions']
    assert after.json()['current_eligibility']['eligible'] is False
    assert after.json()['effective_status']!='APPROVED_RESEARCH_ONLY'
    history=client.get(path+'/experiment-config');assert history.status_code==200,history.text
    assert history.json()['comparison']['id']==manifest['id']
    assert history.json()['report']['id']==before['comparison_snapshot']['report_id']
    as_role(client,app,'researcher')
    blocked=post(client,f"/portfolio-comparisons/{manifest['id']}/runs",{})
    assert blocked.status_code==409 and 'LIBRARY_SOURCE_REVIEW_REQUIRED' in blocked.text,blocked.text
    as_role(client,app,'owner')
    review=post(client,f"/source-changes/{change['id']}/reviews",{
        'object_type':'ADOPTION','object_id':application.json()['id'],
        'conclusion':'NO_BEHAVIOR_CHANGE','reason':'Comment alone cannot restore revoked eligibility','expected_version':1})
    assert review.status_code==201 and review.json()['restores_eligibility'] is False,review.text
    assert client.get(path).json()['current_eligibility']['eligible'] is False


def test_independent_notice_self_confirmation_denied_and_unaffected_version_stays_eligible(client,app,adoption_fixture):
    from tests.test_library import version
    source,card,_,_,_=adoption_fixture
    as_role(client,app,'owner')
    second=version(client,source['id'],version='v2',content='Distinct synthetic unaffected method version.')
    change=notice(client,app,source,second['id'],role='owner')
    rejected=confirm(client,app,change)
    assert rejected.status_code==409 and 'LIBRARY_SELF_APPROVAL' in rejected.text,rejected.text
    # A different research-role notice may be confirmed, but targets only v2.
    separate=notice(client,app,source,second['id'],expected_version=1)
    assert confirm(client,app,separate).status_code==201
    submitted=submit(client,app,adoption_fixture);assert submitted.status_code==201,submitted.text
    assert decide(client,app,submitted.json()['id']).status_code==201
    status=client.get('/api/v1/research-adoptions/'+submitted.json()['id']).json()
    assert status['current_eligibility']['eligible'] is True
    assert status['effective_status']=='APPROVED_RESEARCH_ONLY'


def test_independent_actual_config_link_is_retrospective_and_retained(client,app,adoption_fixture):
    source,card,_,_,manifest=adoption_fixture
    as_role(client,app,'researcher')
    path=f"/research-items/{source['id']}/experiment-links"
    body={'integration_card_id':card['id'],'comparison_id':manifest['id'],'track':'A_SHARE_TRANSFER','expected_version':0}
    linked=post(client,path,body);assert linked.status_code==201,linked.text
    obj=linked.json()
    assert obj['registration_timing']=='RETROSPECTIVE_ANNOTATION' and obj['method_selection_blind'] is False
    assert obj['original_reproduction_status']=='UNVERIFIED'
    assert obj['comparison_manifest_sha256']==manifest['content_sha256']
    assert obj['comparison_config']==manifest['content']['config']
    replay=post(client,path,body);assert replay.status_code==201 and replay.json()['id']==obj['id']
    shown=client.get(f"/api/v1/research-items/{source['id']}/lineage").json()
    assert len(shown['experiment_links'])==1
    assert shown['experiment_links'][0]['comparison_config']==obj['comparison_config']


def test_independent_confirmation_between_calculation_and_publication_rejects_new_report(client,app,adoption_fixture):
    from tests.test_comparison_research import claim,complete
    from apps.api.comparison_research import execute_comparison
    source,card,_,_,manifest=adoption_fixture
    submitted=submit(client,app,adoption_fixture);assert submitted.status_code==201,submitted.text
    before=client.get(f"/api/v1/portfolio-comparisons/{manifest['id']}/report").json()
    as_role(client,app,'owner')
    job=claim(client,app,manifest,'reproduce')
    result=execute_comparison(job['payload'],app.state.var_dir)
    change=notice(client,app,source,card['version_id'])
    assert confirm(client,app,change).status_code==201
    rejected=complete(client,app,job,result)
    assert rejected.status_code==409 and 'LIBRARY_SOURCE_REVIEW_REQUIRED' in rejected.text,rejected.text
    after=client.get(f"/api/v1/portfolio-comparisons/{manifest['id']}/report").json()
    assert after['id']==before['id'] and after['content_sha256']==before['content_sha256']


def test_independent_published_pdf_parse_evidence_card_binds_actual_asset_not_version_text(client,app):
    import base64
    from tests.test_document_jobs import source,pdf_bytes
    from tests.test_cont23_independent import claim_download,finish_download
    from tests.test_library_governance import card_body
    from apps.api import document_jobs
    original=source(client,content='Different manual version text; not the PDF assertion.')
    imported=post(client,f"/research-versions/{original['id']}/assets/pdf",{
        'content_base64':base64.b64encode(pdf_bytes('Independent PDF evidence is not evidence of profit.')).decode()})
    assert imported.status_code==201,imported.text
    asset=imported.json()
    queued=post(client,'/document-jobs/parse',{'version_id':original['id'],'asset_id':asset['id']})
    assert queued.status_code==202,queued.text
    job=claim_download(client);parsed=document_jobs.execute_parse(job['payload'],app.state.var_dir)
    assert finish_download(client,job,parsed).status_code==200
    segment=parsed['segments'][0]
    evidence=post(client,f"/research-items/{original['item_id']}/evidence",{
        'version_id':original['id'],'parse_id':parsed['id'],'anchor':segment['anchor'],
        'quote':segment['original'],'claim':'Bound PDF observation, not a profit conclusion','claim_type':'AUTHOR_CLAIM'})
    assert evidence.status_code==201,evidence.text
    as_role(client,app,'researcher')
    card=post(client,f"/research-items/{original['item_id']}/integration-cards",card_body(original,evidence.json()))
    assert card.status_code==201,card.text
    snapshot=card.json()['evidence_snapshots'][0]
    assert snapshot['source_sha256']==asset['sha256']!=original['sha256']
    assert snapshot['parse_result_sha256']==parsed['result_sha256'] and snapshot['source_asset_id']==asset['id']


@pytest.mark.parametrize('role',['viewer','library_worker','research_worker','evaluator'])
def test_independent_lineage_mutation_roles_rejected_before_lookup(client,app,role):
    as_role(client,app,role)
    for path,body in [('/research-items/missing/experiment-links',{
        'integration_card_id':'card','comparison_id':'cmp','track':'A_SHARE_TRANSFER','expected_version':0}),
        ('/source-changes/missing/decisions',{'decision':'CONFIRM_REVIEW_REQUIRED','reason':'denied','expected_version':0})]:
        result=post(client,path,body)
        assert result.status_code==403,result.text
