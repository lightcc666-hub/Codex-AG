"""Bounded local evidence/experiment/review loop; no live retrieval claim."""
import json
import sqlite3
from uuid import uuid4
import pytest
from apps.api.core import database
from apps.api.library import CATALOG
from apps.api import library_lineage as lineage, document_jobs as docs
from tests.test_library_governance import (adoption_fixture, post, as_role, submit, decide, card_body)
from tests.test_cont23_acquisition import downloaded
from tests.test_document_jobs import write, claim as document_claim, complete as document_complete


def notice(client,app,fixture,kind='RETRACTION'):
    source,card,_,_,_=fixture
    as_role(client,app,'researcher')
    response=post(client,'/research-items/'+source['id']+'/source-changes',{
        'kind':kind,'affected_version_ids':[card['version_id']],
        'notice_url':'https://example.com/cont24-notice','evidence_summary':'Synthetic manual notice, not a verified remote retraction.',
        'expected_version':0})
    assert response.status_code==201,response.text
    return response.json()


def confirm(client,app,change):
    as_role(client,app,'owner')
    response=post(client,'/source-changes/'+change['id']+'/decisions',{
        'decision':'CONFIRM_REVIEW_REQUIRED','reason':'Independent role checked synthetic test notice; no live claim.','expected_version':0})
    assert response.status_code==201,response.text
    return response.json()


def link(client,app,fixture):
    source,card,_,_,manifest=fixture
    as_role(client,app,'researcher')
    response=post(client,'/research-items/'+source['id']+'/experiment-links',{
        'integration_card_id':card['id'],'comparison_id':manifest['id'],'track':'A_SHARE_TRANSFER','expected_version':0})
    assert response.status_code==201,response.text
    return response.json()


def test_actual_registered_config_adoption_and_confirmed_change_preserve_history(client,app,adoption_fixture):
    source,card,_,_,manifest=adoption_fixture
    relation=link(client,app,adoption_fixture)
    assert relation['registration_timing']=='RETROSPECTIVE_ANNOTATION'
    assert relation['comparison_manifest_sha256']==manifest['content_sha256']
    application=submit(client,app,adoption_fixture).json()
    assert decide(client,app,application['id']).status_code==201
    change=notice(client,app,adoption_fixture)
    # Unverified notice is not confirmed revocation and does not drive trading.
    lineage.require_comparison_source_eligible(app.state.var_dir,manifest['id'])
    before=client.get('/api/v1/research-adoptions/'+application['id']).json()
    assert before['effective_status']=='APPROVED_RESEARCH_ONLY'
    confirm(client,app,change)
    history=client.get('/api/v1/research-adoptions/'+application['id'])
    assert history.status_code==200,history.text
    history=history.json()
    assert history['decisions']==before['decisions']
    assert history['effective_status']=='SOURCE_REVIEW_REQUIRED'
    assert history['current_eligibility']['eligible'] is False
    config=client.get('/api/v1/research-adoptions/'+application['id']+'/experiment-config')
    assert config.status_code==200,config.text
    assert config.json()['comparison']['content_sha256']==manifest['content_sha256']
    assert config.json()['report']['id']==application['comparison_snapshot']['report_id']
    blocked=post(client,'/portfolio-comparisons/'+manifest['id']+'/reproduce',{})
    assert blocked.status_code==409 and blocked.json()['error']['code']=='LIBRARY_SOURCE_REVIEW_REQUIRED'
    impact=client.get('/api/v1/source-changes/'+change['id']+'/impact').json()
    assert card['id'] in impact['affected']['cards']
    assert application['id'] in impact['affected']['adoptions']
    assert manifest['id'] in impact['affected']['comparisons']
    assert relation['id'] in impact['affected']['experiment_links']
    assert impact['automatic_trading_action'] is False
    review=post(client,'/source-changes/'+change['id']+'/reviews',{
        'object_type':'COMPARISON','object_id':manifest['id'],'conclusion':'NO_BEHAVIOR_CHANGE',
        'reason':'Audit observation only; no eligibility restoration approved.','expected_version':1})
    assert review.status_code==201,review.text
    assert review.json()['restores_eligibility'] is False
    with pytest.raises(Exception,match='LIBRARY_SOURCE_REVIEW_REQUIRED'):
        lineage.require_comparison_source_eligible(app.state.var_dir,manifest['id'])


def test_confirmed_change_blocks_new_approval_but_allows_rejection(client,app,adoption_fixture):
    application=submit(client,app,adoption_fixture).json()
    change=notice(client,app,adoption_fixture,'CORRECTION')
    confirm(client,app,change)
    response=decide(client,app,application['id'])
    assert response.status_code==409 and response.json()['error']['code']=='LIBRARY_SOURCE_REVIEW_REQUIRED'
    assert decide(client,app,application['id'],decision='REJECT').status_code==201
    assert submit(client,app,adoption_fixture,expected_version=1).status_code==409


def test_notification_role_cas_and_immutability(client,app,adoption_fixture):
    change=notice(client,app,adoption_fixture)
    attempted=post(client,'/source-changes/'+change['id']+'/decisions',{'decision':'CONFIRM_REVIEW_REQUIRED',
        'reason':'Submitter cannot confirm','expected_version':0})
    assert attempted.status_code==403
    confirm(client,app,change)
    repeated=post(client,'/source-changes/'+change['id']+'/decisions',{'decision':'DISMISS','reason':'Cannot rewrite','expected_version':1})
    assert repeated.status_code==409
    with pytest.raises(sqlite3.IntegrityError,match='immutable'):
        with database(app.state.var_dir,CATALOG) as c:
            c.execute('DELETE FROM library_source_changes WHERE id=?',(change['id'],))


def test_parsed_remote_evidence_can_create_card_with_frozen_original_bytes(client,app,monkeypatch):
    item,version,asset,_,_=downloaded(client,monkeypatch)
    write(client,'/document-jobs/parse',{'version_id':version['id'],'asset_id':asset['id']})
    job=document_claim(client)
    parsed=docs.execute_parse(job['payload'],app.state.var_dir)
    document_complete(client,job,parsed)
    listing=client.get('/api/v1/research-versions/'+version['id']+'/parses')
    assert listing.status_code==200 and listing.json()['items'][0]['id']==parsed['id']
    evidence=write(client,'/research-items/'+item['id']+'/evidence',{'version_id':version['id'],
        'parse_id':parsed['id'],'anchor':parsed['segments'][0]['anchor'],'quote':parsed['segments'][0]['original'],
        'claim':'Synthetic parsed evidence, not method effectiveness.'}).json()
    as_role(client,app,'researcher')
    response=post(client,'/research-items/'+item['id']+'/integration-cards',card_body(version,evidence))
    assert response.status_code==201,response.text
    card=response.json()
    assert card['source_version_sha256']==asset['sha256']
    snapshot=card['evidence_snapshots'][0]
    assert snapshot['parse_id']==parsed['id'] and snapshot['source_asset_id']==asset['id']
    detail=client.get('/api/v1/research-items/'+item['id']).json()
    original=next(v for v in detail['versions'] if v['id']==version['id'])
    assert original['sha256'] is None  # Never rewrite remote metadata into invented manual original.
    with database(app.state.var_dir,CATALOG) as c:
        row=c.execute('SELECT data FROM evidence WHERE id=?',(evidence['id'],)).fetchone()
        changed=json.loads(row['data']);changed['parse_result_sha256']='forged'
        c.execute('UPDATE evidence SET data=? WHERE id=?',(json.dumps(changed),evidence['id']))
    assert client.get('/api/v1/research-items/'+item['id']+'/integration-cards').status_code==409


def test_experiment_link_rejects_unregistered_or_unrelated_identity(client,app,adoption_fixture):
    source,card,_,_,_=adoption_fixture
    response=post(client,'/research-items/'+source['id']+'/experiment-links',{
        'integration_card_id':card['id'],'comparison_id':'arbitrary-nonexistent-id','track':'A_SHARE_TRANSFER','expected_version':0})
    assert response.status_code in (404,409)
    assert post(client,'/research-items/'+source['id']+'/experiment-links',{
        'integration_card_id':card['id'],'comparison_id':'arbitrary','track':'ORIGINAL_REPRODUCTION','expected_version':0}).status_code==422


def test_configuration_environment_change_does_not_erase_historical_decision(client,app,adoption_fixture,monkeypatch):
    application=submit(client,app,adoption_fixture).json()
    assert decide(client,app,application['id']).status_code==201
    from apps.api import comparison_research
    monkeypatch.setattr(comparison_research,'code_identity',lambda:{'changed':'new-content'})
    response=client.get('/api/v1/research-adoptions/'+application['id'])
    assert response.status_code==200,response.text
    value=response.json()
    assert value['decisions'][0]['decision']=='APPROVE'
    assert value['current_eligibility']['eligible'] is False
    assert value['comparison_snapshot']['report_id']==application['comparison_snapshot']['report_id']


def test_before_run_link_executes_registered_config_without_inventing_preregistration(client,app):
    from tests.test_library_governance import evidence_fixture
    from tests.test_comparison_research import prepare_comparison, claim, complete
    from apps.api.comparison_research import _current, execute_comparison
    source,version,evidence=evidence_fixture(client)
    manifest,_,_=prepare_comparison(client,app)
    _,_,resolved=_current(app.state.var_dir,manifest['id'])
    as_role(client,app,'researcher')
    card=post(client,'/research-items/'+source['id']+'/integration-cards',card_body(version,evidence,resolved[-2]['id'])).json()
    body={'integration_card_id':card['id'],'comparison_id':manifest['id'],'track':'A_SHARE_TRANSFER','expected_version':0}
    response=post(client,'/research-items/'+source['id']+'/experiment-links',body)
    assert response.status_code==201,response.text
    relation=response.json()
    assert relation['registration_timing']=='BEFORE_COMPARISON_RUN'
    assert relation['method_selection_blind'] is False
    assert relation['original_reproduction_status']=='UNVERIFIED'
    repeated=post(client,'/research-items/'+source['id']+'/experiment-links',body)
    assert repeated.status_code==201 and repeated.json()['id']==relation['id']
    job=claim(client,app,manifest)
    result=execute_comparison(job['payload'],app.state.var_dir)
    assert complete(client,app,job,result).status_code==200
    as_role(client,app,'owner')
    graph=client.get('/api/v1/research-items/'+source['id']+'/lineage')
    assert graph.status_code==200,graph.text
    assert graph.json()['experiment_links'][0]['comparison_config']==manifest['content']['config']
    assert graph.json()['experiment_links'][0]['registration_timing']=='BEFORE_COMPARISON_RUN'


def test_change_cannot_target_foreign_version_or_unrelated_review(client,app,adoption_fixture):
    source,card,_,_,manifest=adoption_fixture
    response=post(client,'/research-items/'+source['id']+'/source-changes',{
        'kind':'RETRACTION','affected_version_ids':['missing-version'],
        'notice_url':'https://example.com/notice','evidence_summary':'Synthetic fixture','expected_version':0})
    assert response.status_code==404
    change=notice(client,app,adoption_fixture)
    confirm(client,app,change)
    response=post(client,'/source-changes/'+change['id']+'/reviews',{
        'object_type':'COMPARISON','object_id':'unrelated-id','conclusion':'NO_BEHAVIOR_CHANGE',
        'reason':'Cannot review something not linked','expected_version':1})
    assert response.status_code==409 and response.json()['error']['code']=='LIBRARY_UNRELATED_REVIEW'


def test_link_and_notice_write_roles_and_tamper_are_fail_closed(client,app,adoption_fixture):
    source,card,_,_,manifest=adoption_fixture
    for role in ('viewer','library_worker','research_worker','evaluator'):
        as_role(client,app,role)
        response=post(client,'/research-items/'+source['id']+'/experiment-links',{
            'integration_card_id':card['id'],'comparison_id':manifest['id'],'track':'A_SHARE_TRANSFER','expected_version':0})
        assert response.status_code==403
    link(client,app,adoption_fixture)
    change=notice(client,app,adoption_fixture)
    confirm(client,app,change)
    with database(app.state.var_dir,CATALOG) as c:
        c.execute('DROP TRIGGER library_source_changes_update')
        changed={**change,'kind':'CORRECTION'}
        c.execute('UPDATE library_source_changes SET data=? WHERE id=?',(json.dumps(changed),change['id']))
    response=client.get('/api/v1/source-changes/'+change['id']+'/impact')
    assert response.status_code==409 and response.json()['error']['code']=='LIBRARY_LINEAGE_INTEGRITY'
    with pytest.raises(Exception,match='LIBRARY_LINEAGE_INTEGRITY'):
        lineage.require_comparison_source_eligible(app.state.var_dir,manifest['id'])
