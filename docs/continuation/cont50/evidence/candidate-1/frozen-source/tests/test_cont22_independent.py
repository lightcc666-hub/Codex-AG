"""CONT22 independent, preregistered clause goldens; no paid or external services."""
import pytest
from apps.api.library import score_review

DIMENSIONS = ('relevance','method','data','reproducibility','complementarity','integration','risk')
GATES = {k: True for k in ('identity','rights','data','isolation','evaluation')}

@pytest.mark.parametrize('scores,lower,upper,coverage', [
    ({}, 0, 100, 0),
    ({k: 0 for k in DIMENSIONS}, 0, 0, 1),
    ({'relevance':5,'method':0,'data':3}, 29, 74, .55),
    ({k: 4 for k in DIMENSIONS}, 80, 80, 1),
])
def test_independent_prd_score_goldens(scores, lower, upper, coverage):
    result = score_review(scores, {k:'Independent fixed evidence' for k in scores}, GATES)
    assert result['p_min'] == lower
    assert result['p_max'] == upper
    assert result['coverage'] == coverage
    for key in DIMENSIONS:
        assert result['scores'][key] == scores.get(key)
    assert result['automatic_adoption'] is False
    if coverage < 1:
        assert result['classification'] != 'SHORTLIST_ELIGIBLE_DRAFT'


def test_independent_eighty_points_cannot_override_rights_gate():
    scores = {k:4 for k in DIMENSIONS}
    result = score_review(scores, {k:'Independent fixed evidence' for k in scores}, {**GATES,'rights':False})
    assert (result['p_min'], result['p_max']) == (80,80)
    assert result['classification'] == 'BLOCKED_GATES'
    assert result['automatic_adoption'] is False


@pytest.mark.parametrize('role', ['owner','researcher','viewer','library_worker','research_worker','evaluator'])
def test_independent_governance_role_fencing(role):
    from apps.api.security import permitted
    assert permitted(role,'POST','/research-adoptions/request-1/decisions') is (role=='owner')
    for path in ('/research-items/item-1/integration-cards','/research-items/item-1/adoptions'):
        assert permitted(role,'POST',path) is (role in ('owner','researcher'))
        assert permitted(role,'GET',path) is (role in ('owner','researcher','viewer'))
    assert permitted(role,'GET','/research-adoptions/request-1') is (role in ('owner','researcher','viewer'))

# Fixture creates and publishes a real local comparison. It does not supply expected decisions.
from tests.test_library_governance import adoption_fixture, evidence_fixture, card_body, as_role, post, submit, decide
from apps.api.core import database
from apps.api.library import CATALOG


def test_independent_http_partial_known_scores_preserve_null_and_exact_interval(client):
    source,_,_=evidence_fixture(client)
    missing={k:'This dimension was not evaluated' for k in DIMENSIONS if k not in ('relevance','method','data')}
    response=post(client,f"/research-items/{source['id']}/reviews",{
        'decision':'NEEDS_EVIDENCE','scores':{'relevance':5,'method':0,'data':3},
        'score_evidence':{'relevance':'Matches question','method':'Contradicted claim','data':'Partial coverage'},
        'score_missing_reasons':missing,'gates':GATES})
    assert response.status_code==201,response.text
    value=response.json()['scoring']
    assert (value['p_min'],value['p_max'],value['coverage'])==(29,74,.55)
    assert value['scores']['method']==0 and value['scores']['risk'] is None
    assert value['missing_reasons']==missing and value['classification']=='NEEDS_EVIDENCE'


@pytest.mark.parametrize('role',['viewer','library_worker','research_worker','evaluator','researcher'])
def test_independent_http_decision_role_denied_before_object_lookup(client,app,role):
    as_role(client,app,role)
    response=post(client,'/research-adoptions/nonexistent/decisions',{'decision':'APPROVE','reason':'unauthorized','expected_version':0})
    assert response.status_code==403,response.text


def test_independent_owner_card_cannot_be_laundered_through_researcher(client,app,adoption_fixture):
    source,card,body,_,_=adoption_fixture
    as_role(client,app,'owner')
    fields=('version_id','target_module','implementation_ref','input_data','availability_constraints','output_type',
            'difference_from_current','extra_dependencies','compute_cost','expected_effect','failure_conditions',
            'rollback_target','original_method','adaptation_hypotheses','evidence_ids')
    created=post(client,f"/research-items/{source['id']}/integration-cards",{**{k:card[k] for k in fields},'expected_version':1})
    assert created.status_code==201,created.text
    as_role(client,app,'researcher')
    application=post(client,f"/research-items/{source['id']}/adoptions",{**body,'integration_card_id':created.json()['id']})
    assert application.status_code==201,application.text
    rejected=decide(client,app,application.json()['id'])
    assert rejected.status_code==409 and 'LIBRARY_SELF_APPROVAL' in rejected.text
    current=client.get('/api/v1/research-adoptions/'+application.json()['id']).json()
    assert current['decisions']==[] and current['current_version']==0


def test_independent_unrelated_model_cannot_use_real_comparison(client,app,adoption_fixture):
    source,card,body,_,_=adoption_fixture
    fields=('version_id','target_module','input_data','availability_constraints','output_type','difference_from_current',
            'extra_dependencies','compute_cost','expected_effect','failure_conditions','rollback_target','original_method',
            'adaptation_hypotheses','evidence_ids')
    as_role(client,app,'researcher')
    created=post(client,f"/research-items/{source['id']}/integration-cards",{
        **{k:card[k] for k in fields},'implementation_ref':'different-model-not-evaluated','expected_version':1})
    assert created.status_code==201,created.text
    response=post(client,f"/research-items/{source['id']}/adoptions",{**body,'integration_card_id':created.json()['id']})
    assert response.status_code==409 and 'LIBRARY_IMPLEMENTATION_MISMATCH' in response.text
    assert client.get(f"/api/v1/research-items/{source['id']}/adoptions").json()=={'items':[],'version':0}


def test_independent_rejected_material_cannot_be_approved_but_rejection_readable(client,app,adoption_fixture):
    source,_,_,_,_=adoption_fixture
    application=submit(client,app,adoption_fixture);assert application.status_code==201,application.text
    as_role(client,app,'owner')
    response=post(client,f"/research-items/{source['id']}/reviews",{'decision':'REJECT',
        'notes':'Independent review found unsupported method','score_missing_reasons':{k:'Not scored after rejection' for k in DIMENSIONS}})
    assert response.status_code==201,response.text
    blocked=decide(client,app,application.json()['id'])
    assert blocked.status_code==409 and 'LIBRARY_SOURCE_REJECTED' in blocked.text
    assert decide(client,app,application.json()['id'],decision='REJECT').status_code==201
    value=client.get('/api/v1/research-adoptions/'+application.json()['id']).json()
    assert value['effective_status']=='REJECTED' and len(value['decisions'])==1


def test_independent_evidence_edit_after_request_blocks_and_rolls_back_decision(client,app,adoption_fixture):
    import json
    application=submit(client,app,adoption_fixture);assert application.status_code==201,application.text
    card=adoption_fixture[1]
    with database(app.state.var_dir,CATALOG) as conn:
        evidence=json.loads(conn.execute('SELECT data FROM evidence WHERE id=?',(card['evidence_ids'][0],)).fetchone()[0])
        evidence['claim']='Changed claim after application'
        conn.execute('UPDATE evidence SET data=? WHERE id=?',(json.dumps(evidence),evidence['id']))
    response=decide(client,app,application.json()['id'])
    assert response.status_code==409 and 'LIBRARY_FROZEN_EVIDENCE_CHANGED' in response.text
    with database(app.state.var_dir,CATALOG) as conn:
        assert conn.execute('SELECT COUNT(*) FROM library_adoption_decisions').fetchone()[0]==0


def test_independent_approval_idempotency_cas_and_actual_scope_preserved(client,app,adoption_fixture):
    application=submit(client,app,adoption_fixture);assert application.status_code==201,application.text
    identifier=application.json()['id'];as_role(client,app,'owner')
    path=f'/research-adoptions/{identifier}/decisions'
    body={'decision':'APPROVE','reason':'Bounded model research only','expected_version':0}
    response=post(client,path,body,key='independent-approval')
    assert response.status_code==201,response.text
    assert post(client,path,body,key='independent-approval').json()==response.json()
    assert post(client,path,{**body,'decision':'REJECT'},key='independent-approval').status_code==409
    assert post(client,path,{**body,'decision':'REJECT'}).status_code==409
    current=client.get('/api/v1/research-adoptions/'+identifier).json()
    assert len(current['decisions'])==1 and current['current_version']==1
    assert current['comparison_snapshot']['actual_decision']=='INCONCLUSIVE'
    assert current['comparison_snapshot']['market']=='CN_A_SYNTHETIC'
    assert current['comparison_snapshot']['historical_claim']=='POST_HOC_TRANSFER'
    assert current['live_permission'] is False and current['shadow_permission'] is False
    assert current['independence_scope']=='ROLE_SEPARATION_NOT_PROOF_OF_DISTINCT_HUMANS'


def test_independent_concurrent_card_versions_have_exactly_one_winner(client):
    from concurrent.futures import ThreadPoolExecutor
    source,original,evidence=evidence_fixture(client)
    body=card_body(original,evidence)
    path=f"/research-items/{source['id']}/integration-cards"
    with ThreadPoolExecutor(max_workers=2) as executor:
        results=list(executor.map(lambda _:post(client,path,body),range(2)))
    assert sorted(r.status_code for r in results)==[201,409]
    current=client.get('/api/v1'+path).json()
    assert len(current['items'])==1 and current['version']==1


def test_independent_actual_report_bytes_tamper_cannot_publish_approval(client,app,adoption_fixture):
    import json
    from pathlib import Path
    from apps.api.artifact_publication import verify_publication
    application=submit(client,app,adoption_fixture);assert application.status_code==201,application.text
    report_id=application.json()['comparison_snapshot']['report_id']
    with database(app.state.var_dir) as conn:
        stored=json.loads(conn.execute('SELECT data FROM portfolio_objects WHERE id=?',(report_id,)).fetchone()[0])
    artifact=verify_publication(app.state.var_dir,stored['publication_ref'])
    path=Path(app.state.var_dir)/artifact['path'];original=path.read_bytes()
    try:
        path.write_bytes(original+b' ')
        response=decide(client,app,application.json()['id'])
        assert response.status_code==409,response.text
        with database(app.state.var_dir,CATALOG) as conn:
            assert conn.execute('SELECT COUNT(*) FROM library_adoption_decisions').fetchone()[0]==0
    finally:path.write_bytes(original)


def test_independent_engineering_card_not_approved_using_investment_comparison(client,app,adoption_fixture):
    source,card,body,_,_=adoption_fixture
    fields=('version_id','input_data','availability_constraints','output_type','difference_from_current',
            'extra_dependencies','compute_cost','expected_effect','failure_conditions','rollback_target','original_method',
            'adaptation_hypotheses','evidence_ids')
    as_role(client,app,'researcher')
    created=post(client,f"/research-items/{source['id']}/integration-cards",{
        **{k:card[k] for k in fields},'target_module':'RETRIEVER','implementation_ref':None,'expected_version':1})
    assert created.status_code==201,created.text
    application=post(client,f"/research-items/{source['id']}/adoptions",{**body,'integration_card_id':created.json()['id']})
    assert application.status_code==201,application.text
    assert application.json()['status']=='BLOCKED'
    assert 'ENGINEERING_COMPARISON_ENTITY_UNAVAILABLE' in application.json()['blocked_reasons']
    assert decide(client,app,application.json()['id']).status_code==409


def test_independent_persisted_legacy_review_read_does_not_invent_missing_reasons(client,app):
    import json
    source,_,_=evidence_fixture(client)
    value={'id':'legacy-independent-review','item_id':source['id'],'created_at':'2025-01-01T00:00:00Z',
        'decision':'NEEDS_EVIDENCE','actor':'owner','scores':{'relevance':0},
        'scoring':{'scores':{k:0 if k=='relevance' else None for k in DIMENSIONS},
                   'p_min':0,'p_max':80,'coverage':.2,'classification':'NEEDS_EVIDENCE'},
        'score_evidence':{'relevance':'Explicit historical zero evidence'}}
    raw=json.dumps(value)
    with database(app.state.var_dir,CATALOG) as conn:
        conn.execute('INSERT INTO review VALUES(?,?,?,?)',(value['id'],source['id'],value['created_at'],raw))
    read=client.get('/api/v1/research-items/'+source['id'])
    assert read.status_code==200,read.text
    actual=next(r for r in read.json()['reviews'] if r['id']==value['id'])
    assert actual==value
    assert actual['scoring']['scores']['method'] is None
    assert 'score_missing_reasons' not in actual and 'missing_reasons' not in actual['scoring']
    with database(app.state.var_dir,CATALOG) as conn:
        assert conn.execute('SELECT data FROM review WHERE id=?',(value['id'],)).fetchone()[0]==raw


def test_independent_later_source_rejection_changes_current_eligibility_not_past_decision(client,app,adoption_fixture):
    source,_,_,_,_=adoption_fixture
    application=submit(client,app,adoption_fixture);assert application.status_code==201,application.text
    approved=decide(client,app,application.json()['id']);assert approved.status_code==201,approved.text
    before=client.get('/api/v1/research-adoptions/'+application.json()['id']).json()
    rejected=post(client,f"/research-items/{source['id']}/reviews",{'decision':'REJECT',
        'notes':'Later independent rejection of candidate method','score_missing_reasons':{k:'No scores in rejection review' for k in DIMENSIONS}})
    assert rejected.status_code==201,rejected.text
    after=client.get('/api/v1/research-adoptions/'+application.json()['id']).json()
    assert after['effective_status']=='SOURCE_REJECTED_REVIEW_REQUIRED'
    assert after['decisions']==before['decisions']
    assert after['decisions'][0]['decision']=='APPROVE'
    assert after['content_sha256']==before['content_sha256']
    assert after['current_version']==before['current_version']==1
    assert after['live_permission'] is False and after['shadow_permission'] is False
