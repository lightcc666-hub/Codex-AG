"""Real published comparison -> version-bound research use, not market admission."""
import copy
import json
import sqlite3
from uuid import uuid4

import pytest
from fastapi import HTTPException
from apps.api.core import database, digest
from apps.api.library import WEIGHTS, CATALOG, score_review
from apps.api.comparison_research import _current, execute_comparison
from tests.test_library import item, version
from tests.test_comparison_research import prepare_comparison, claim, complete


def post(client, path, data, *, key=None):
    return client.post('/api/v1'+path, json=data, headers={'Idempotency-Key':key or str(uuid4())})


def evidence_fixture(client):
    source=item(client,title='CONT22 synthetic self-authored method fixture',source_url='https://example.com/cont22-method',external_id=None,license='SELF-AUTHORED')
    original=version(client,source['id'],content='Self-authored synthetic fixture: costs must be measured; no real paper reproduction claim.')
    segment=original['segments'][0]
    response=post(client,f"/research-items/{source['id']}/evidence",{'version_id':original['id'],'anchor':segment['anchor'],'quote':segment['original'],'claim':'Documented assumption','claim_type':'AUTHOR_CLAIM'})
    assert response.status_code==201,response.text
    return source,original,response.json()


def card_body(original,evidence,implementation=None):
    return {'version_id':original['id'],'target_module':'MODEL','implementation_ref':implementation,
            'input_data':'licensed daily OHLCV','availability_constraints':'available_at <= frozen decision time',
            'output_type':'dated security prediction scores','difference_from_current':'bounded ridge adaptation only',
            'extra_dependencies':'existing locked numpy','compute_cost':'recorded local bounded fit',
            'expected_effect':'test predictive ranking, no profit promise','failure_conditions':'nonexact evaluation or insufficient sample',
            'rollback_target':'registered prior model','original_method':'original quoted cost assumption',
            'adaptation_hypotheses':'local ridge implementation is adaptation, not claimed original reproduction',
            'evidence_ids':[evidence['id']],'expected_version':0}


@pytest.fixture
def adoption_fixture(client,app):
    source,original,evidence=evidence_fixture(client)
    manifest,_,data=prepare_comparison(client,app)
    job=claim(client,app,manifest)
    result=execute_comparison(job['payload'],app.state.var_dir)
    response=complete(client,app,job,result)
    assert response.status_code==200,response.text
    _,_,resolved=_current(app.state.var_dir,manifest['id'])
    cb=card_body(original,evidence,resolved[-2]['id'])
    as_role(client,app,'researcher')
    created=post(client,f"/research-items/{source['id']}/integration-cards",cb)
    assert created.status_code==201,created.text
    body={'integration_card_id':created.json()['id'],'comparison_id':manifest['id'],
          'strategy_version':resolved[0]['target']['policy']['strategy_version'],'requested_scope':'RESEARCH',
          'evidence_level':source['evidence_level'],'result_status':'RESEARCH_ONLY','resource_cost':'actual bounded local run; zero paid calls',
          'compatibility':'current locked Linux environment only','risks':'synthetic/post-hoc; no profitability proof',
          'rollback_target':'prior registered model','expected_version':0}
    return source,created.json(),body,data,manifest


def as_role(client,app,role):
    client.headers['Authorization']='Bearer '+app.state.tokens[role]


def submit(client,app,fixture,role='researcher',**changes):
    source,_,body,_,_=fixture
    as_role(client,app,role)
    return post(client,f"/research-items/{source['id']}/adoptions",{**body,**changes})


def decide(client,app,identifier,decision='APPROVE',**changes):
    as_role(client,app,'owner')
    return post(client,f'/research-adoptions/{identifier}/decisions',
                {'decision':decision,'reason':'reviewed fixed synthetic evidence, research use only','expected_version':0,**changes})


def test_unknown_scoring_reasons_fixed_weight_interval_and_legacy_not_fabricated(client):
    source=item(client)
    missing={k:'not measured in this experiment' for k in WEIGHTS if k!='relevance'}
    response=post(client,f"/research-items/{source['id']}/reviews",{'decision':'NEEDS_EVIDENCE','scores':{'relevance':0},
                 'score_evidence':{'relevance':'quoted method addresses another market'},'score_missing_reasons':missing})
    assert response.status_code==201,response.text
    score=response.json()['scoring']
    assert score['scores']['relevance']==0 and score['scores']['method'] is None
    assert score['p_min']==0 and score['p_max']==80 and score['coverage']==.2
    assert score['missing_reasons']==missing
    old=score_review({}, {}, {})
    assert old['missing_reasons']=={} and old['missing_reason_status']=='LEGACY_UNRECORDED'


@pytest.mark.parametrize('scores', [{'relevance':True},{'relevance':'3'},{'relevance':-1},{'relevance':6}])
def test_new_http_rejects_invalid_score_types_and_range(client,scores):
    source=item(client)
    response=post(client,f"/research-items/{source['id']}/reviews",{'decision':'NEEDS_EVIDENCE','scores':scores,
        'score_evidence':{'relevance':'document'},'score_missing_reasons':{k:'not evaluated' for k in WEIGHTS}})
    assert response.status_code==422,response.text


@pytest.mark.parametrize('number',[True,float('nan'),float('inf'),float('-inf')])
def test_scoring_helper_also_rejects_nonfinite_or_bool(number):
    with pytest.raises(HTTPException):score_review({'relevance':number},{'relevance':'document'}, {})


def test_new_unknown_without_reason_and_zero_without_evidence_rejected(client):
    source=item(client)
    for body in ({'decision':'NEEDS_EVIDENCE'}, {'decision':'NEEDS_EVIDENCE','scores':{'relevance':0},'score_missing_reasons':{k:'not evaluated' for k in WEIGHTS}}):
        assert post(client,f"/research-items/{source['id']}/reviews",body).status_code==422


def test_cards_versioned_cas_idempotent_and_keep_original_adaptation_separate(client):
    source,original,evidence=evidence_fixture(client)
    body=card_body(original,evidence);path=f"/research-items/{source['id']}/integration-cards";key=str(uuid4())
    first=post(client,path,body,key=key);assert first.status_code==201,first.text
    assert post(client,path,body,key=key).json()==first.json()
    assert post(client,path,{**body,'input_data':'changed'},key=key).status_code==409
    assert post(client,path,body).status_code==409
    nextcard=post(client,path,{**body,'expected_version':1,'adaptation_hypotheses':'new bounded hypothesis'})
    assert nextcard.status_code==201,nextcard.text
    values=client.get('/api/v1'+path).json()
    assert len(values['items'])==2 and values['version']==2
    assert values['items'][0]['adaptation_hypotheses']==body['adaptation_hypotheses']


def test_cross_version_evidence_cannot_be_reused_on_new_card(client):
    source,original,evidence=evidence_fixture(client)
    new=version(client,source['id'],version='v2',content='different text')
    assert post(client,f"/research-items/{source['id']}/integration-cards",card_body(new,evidence)).status_code==409


def test_actual_comparison_role_separated_approval_does_not_change_actual_decision(client,app,adoption_fixture):
    response=submit(client,app,adoption_fixture);assert response.status_code==201,response.text
    value=response.json()
    assert value['comparison_snapshot']['actual_decision']=='INCONCLUSIVE'
    assert value['comparison_snapshot']['historical_claim']=='POST_HOC_TRANSFER'
    assert value['comparison_snapshot']['market']=='CN_A_SYNTHETIC'
    approved=decide(client,app,value['id']);assert approved.status_code==201,approved.text
    actual=client.get('/api/v1/research-adoptions/'+value['id']).json()
    assert actual['effective_status']=='APPROVED_RESEARCH_ONLY'
    assert actual['live_permission'] is False and actual['shadow_permission'] is False
    assert len(actual['decisions'])==1
    assert decide(client,app,value['id'],expected_version=1).status_code==409


def test_owner_self_approval_forbidden_but_rejection_persists(client,app,adoption_fixture):
    created=submit(client,app,adoption_fixture,role='owner');assert created.status_code==201,created.text
    identifier=created.json()['id']
    assert decide(client,app,identifier).status_code==409
    assert decide(client,app,identifier,decision='REJECT').status_code==201
    assert client.get('/api/v1/research-adoptions/'+identifier).json()['effective_status']=='REJECTED'


@pytest.mark.parametrize('scope',['SHADOW','LIVE'])
def test_requested_trading_scopes_persist_blocked_and_never_approved(client,app,adoption_fixture,scope):
    response=submit(client,app,adoption_fixture,requested_scope=scope);assert response.status_code==201,response.text
    assert response.json()['status']=='BLOCKED'
    assert decide(client,app,response.json()['id']).status_code==409
    assert decide(client,app,response.json()['id'],decision='REJECT').status_code==201


def test_wrong_strategy_evidence_level_and_missing_comparison_rejected(client,app,adoption_fixture):
    for changes in ({'strategy_version':'unrelated'}, {'evidence_level':'E5'}, {'comparison_id':'absent'}):
        response=submit(client,app,adoption_fixture,**changes)
        assert response.status_code in (404,409),response.text


def test_changed_source_after_request_blocks_approval(client,app,adoption_fixture):
    response=submit(client,app,adoption_fixture);assert response.status_code==201,response.text
    data=adoption_fixture[3]
    as_role(client,app,'owner')
    withdrawal=post(client,'/data/snapshots/'+data['id']+'/withdraw',{'expected_sha256':data['sha256'],'reason':'source revoked'})
    assert withdrawal.status_code==201,withdrawal.text
    assert decide(client,app,response.json()['id']).status_code==409


def test_governance_row_immutable_and_hash_tamper_detected(client,app):
    source,original,evidence=evidence_fixture(client)
    card=post(client,f"/research-items/{source['id']}/integration-cards",card_body(original,evidence)).json()
    with pytest.raises(sqlite3.IntegrityError):
        with database(app.state.var_dir,CATALOG) as c:c.execute('DELETE FROM library_integration_cards WHERE id=?',(card['id'],))
    with database(app.state.var_dir,CATALOG) as c:
        c.execute('DROP TRIGGER library_integration_cards_update')
        card['original_method']='forged text'
        c.execute('UPDATE library_integration_cards SET data=? WHERE id=?',(json.dumps(card),card['id']))
    assert client.get(f"/api/v1/research-items/{source['id']}/integration-cards").status_code==409


def test_owner_card_cannot_be_laundered_through_researcher_submission(client,app,adoption_fixture):
    source,card,body,_,_=adoption_fixture
    as_role(client,app,'owner')
    data={k:card[k] for k in ('version_id','target_module','implementation_ref','input_data','availability_constraints',
          'output_type','difference_from_current','extra_dependencies','compute_cost','expected_effect','failure_conditions',
          'rollback_target','original_method','adaptation_hypotheses','evidence_ids')}
    created=post(client,f"/research-items/{source['id']}/integration-cards",{**data,'expected_version':1})
    assert created.status_code==201,created.text
    response=submit(client,app,adoption_fixture,integration_card_id=created.json()['id'])
    assert response.status_code==201,response.text
    approval=decide(client,app,response.json()['id'])
    assert approval.status_code==409 and approval.json()['error']['code']=='LIBRARY_SELF_APPROVAL'


def test_rejected_source_blocks_approval_but_preserves_history_and_rejection(client,app,adoption_fixture):
    source=adoption_fixture[0]
    request=submit(client,app,adoption_fixture).json()
    as_role(client,app,'owner')
    review=post(client,f"/research-items/{source['id']}/reviews",{'decision':'REJECT','notes':'unsuitable method',
        'score_missing_reasons':{k:'this is a textual rejection, no dimension scored' for k in WEIGHTS}})
    assert review.status_code==201,review.text
    approval=decide(client,app,request['id'])
    assert approval.status_code==409 and approval.json()['error']['code']=='LIBRARY_SOURCE_REJECTED'
    assert client.get('/api/v1/research-adoptions/'+request['id']).status_code==200
    assert decide(client,app,request['id'],decision='REJECT').status_code==201


@pytest.mark.parametrize('target,implementation,expected', [('MODEL','unrelated-model',409),('RETRIEVER',None,201)])
def test_unrelated_or_unsupported_implementation_never_formal_adoption(client,app,adoption_fixture,target,implementation,expected):
    source,card,_,_,_=adoption_fixture
    as_role(client,app,'researcher')
    from apps.api.library_governance import IntegrationCard
    data={k:card[k] for k in IntegrationCard.model_fields if k in card}
    data.update(expected_version=1,target_module=target,implementation_ref=implementation)
    created=post(client,f"/research-items/{source['id']}/integration-cards",data)
    assert created.status_code==201,created.text
    response=submit(client,app,adoption_fixture,integration_card_id=created.json()['id'])
    assert response.status_code==expected,response.text
    if expected==201:
        assert response.json()['status']=='BLOCKED'
        assert 'ENGINEERING_COMPARISON_ENTITY_UNAVAILABLE' in response.json()['blocked_reasons']
        assert decide(client,app,response.json()['id']).status_code==409


def test_request_and_decision_idempotency_and_cas(client,app,adoption_fixture):
    source,_,body,_,_=adoption_fixture
    as_role(client,app,'researcher')
    key=str(uuid4());path=f"/research-items/{source['id']}/adoptions"
    first=post(client,path,body,key=key)
    assert first.status_code==201,first.text
    assert post(client,path,body,key=key).json()==first.json()
    assert post(client,path,body).status_code==409
    as_role(client,app,'owner')
    decision={'decision':'APPROVE','reason':'bounded use only','expected_version':0}
    key=str(uuid4());path='/research-adoptions/'+first.json()['id']+'/decisions'
    first=post(client,path,decision,key=key)
    assert first.status_code==201,first.text
    assert post(client,path,decision,key=key).json()==first.json()
    assert post(client,path,{**decision,'reason':'changed'},key=key).status_code==409


def test_rejection_after_approval_invalidates_current_use_without_erasing_decision(client,app,adoption_fixture):
    response=submit(client,app,adoption_fixture)
    assert response.status_code==201,response.text
    identifier=response.json()['id']
    approval=decide(client,app,identifier)
    assert approval.status_code==201,approval.text
    original=approval.json()
    source=adoption_fixture[0]
    rejected=post(client,f"/research-items/{source['id']}/reviews",{'decision':'REJECT','notes':'subsequent evidence contradicts original method',
        'score_missing_reasons':{k:'textual rejection only, not dimension scoring' for k in WEIGHTS}})
    assert rejected.status_code==201,rejected.text
    result=client.get('/api/v1/research-adoptions/'+identifier)
    assert result.status_code==200,result.text
    assert result.json()['effective_status']=='SOURCE_REJECTED_REVIEW_REQUIRED'
    assert result.json()['decisions']==[original]
