"""Independent R41 goldens: synthetic quotations, not verified literature results."""
import copy
import json
from uuid import uuid4

import pytest
from apps.api.core import database
from apps.api.library import CATALOG, WEIGHTS
from tests.test_library import item, version

FIELDS = ('market','universe','delisted_samples','frequency','label','prediction_time',
          'adjustment','split','fees','slippage','capital_constraints','benchmark','data_period','out_of_sample')
VALUES = ('CN-A','fixed historical constituents','include delisted','DAILY','next-day return',
          'close t predicts t+1','point-in-time adjustment','train 2018; validation 2019; test 2020',
          '0.001 per traded notional','0.0005 per traded notional','cash only, no leverage','tradable equal weight',
          '2018-2020','2020 held out; disclosure is not independent verification')


def post(client,path,body,key=None):
    return client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':key or str(uuid4())})


def fixture(client):
    source=item(client,title='Independent R41 self-authored synthetic disclosure',external_id=None,
                source_url='https://example.com/r41/'+uuid4().hex,license='SELF-AUTHORED')
    content='Synthetic disclosure. '+ '; '.join(f'{k}: {v}' for k,v in zip(FIELDS,VALUES))+'. IC baseline 0.02 candidate 0.04; net return baseline 0.05 candidate 0.03. Parse success 0.90 to 0.95; seconds 10 to 6. No real paper or market claim.'
    original=version(client,source['id'],content=content,license='SELF-AUTHORED')
    e=post(client,f"/research-items/{source['id']}/evidence",{'version_id':original['id'],
        'anchor':original['segments'][0]['anchor'],'quote':original['segments'][0]['original'],
        'claim':'Synthetic disclosure only','claim_type':'AUTHOR_CLAIM'})
    assert e.status_code==201,e.text
    body={'version_id':original['id'],'expected_version':0,'predecessor_id':None,
          'purpose':'INVESTMENT_RESEARCH','fields':{k:{'status':'REPORTED','value':v,'missing_reason':None,
          'evidence_ids':[e.json()['id']],'authority':'SOURCE_REPORTED'} for k,v in zip(FIELDS,VALUES)},
          'reported_metrics':[],'observation':'Independent synthetic conditions review','reason':'Record fixed disclosed conditions'}
    return source,original,e.json(),body


def create(client,source,body):
    r=post(client,f"/research-items/{source['id']}/comparability-cards",body)
    assert r.status_code==201,r.text
    return r.json()


def cards(client,source):
    r=client.get(f"/api/v1/research-items/{source['id']}/comparability-cards")
    assert r.status_code==200,r.text
    return r.json()


def compare(client,a,b):
    r=client.get('/api/v1/research-comparability',params={'ids':a['id']+','+b['id']})
    assert r.status_code==200,r.text
    return r.json()


def metric(e,name,a,b):
    return {'metric':name,'baseline_value':a,'candidate_value':b,'unit':'ratio' if name!='PARSE_SECONDS' else 'seconds',
            'evaluation_window':'fixed synthetic 2020 window','definition':'same disclosed fixed measurement definition','evidence_ids':[e['id']]}


def test_history_head_cas_idempotency_and_legacy_first_review(client,app):
    source,original,e,body=fixture(client);path=f"/research-items/{source['id']}/comparability-cards";key=str(uuid4())
    first=post(client,path,body,key);assert first.status_code==201,first.text
    assert post(client,path,body,key).json()==first.json()
    assert post(client,path,{**body,'reason':'another meaning'},key).status_code==409
    a=first.json()
    with database(app.state.var_dir,CATALOG) as c: before=c.execute('SELECT data FROM review WHERE id=?',(a['id'],)).fetchone()[0]
    # An unrelated review kind must not take away legacy first-review allowance.
    old=post(client,f"/research-items/{source['id']}/reviews",{'decision':'NEEDS_EVIDENCE',
        'score_missing_reasons':{k:'Not assessed in synthetic comparison' for k in WEIGHTS}})
    assert old.status_code==201,old.text
    assert post(client,path,body).status_code==409
    assert post(client,path,{**body,'expected_version':1}).status_code in (409,422)
    b=create(client,source,{**body,'expected_version':1,'predecessor_id':a['id'],'reason':'Explicit revision'})
    assert b['predecessor_id']==a['id'] and b['sequence']==2
    assert cards(client,source)['head_version']==2
    with database(app.state.var_dir,CATALOG) as c: assert c.execute('SELECT data FROM review WHERE id=?',(a['id'],)).fetchone()[0]==before
    detail=client.get('/api/v1/research-items/'+source['id']).json()
    assert old.json()['id'] in [x['id'] for x in detail['reviews']]
    assert next(x for x in detail['reviews'] if x['id']==a['id'])['kind']=='COMPARABILITY_REVIEW'
    assert next(x for x in detail['reviews'] if x['id']==old.json()['id'])['scoring']==old.json()['scoring']


@pytest.mark.parametrize('missing',FIELDS)
def test_every_required_condition_must_be_explicit(client,missing):
    s,o,e,b=fixture(client);del b['fields'][missing]
    assert post(client,f"/research-items/{s['id']}/comparability-cards",b).status_code==422
    assert cards(client,s)['items']==[]


def test_unknown_fee_never_equals_reported_zero_or_all_unknown_match(client):
    s,o,e,b=fixture(client)
    b['fields']['fees']={'status':'UNKNOWN','value':None,'missing_reason':'Not reported','evidence_ids':[],'authority':'SOURCE_REPORTED'}
    a=create(client,s,b)
    zero=copy.deepcopy(b);zero.update(expected_version=1,predecessor_id=a['id']);zero['fields']['fees']={'status':'REPORTED','value':'0','missing_reason':None,'evidence_ids':[e['id']],'authority':'SOURCE_REPORTED'}
    z=create(client,s,zero);result=compare(client,a,z)
    assert result['ranking_allowed'] is False and result['conclusion']=='INCONCLUSIVE' and result['blockers']
    assert a['fields']['fees']['value'] is None and z['fields']['fees']['value']=='0'
    c=create(client,s,{**b,'expected_version':2,'predecessor_id':z['id']})
    assert compare(client,a,c)['blockers']


@pytest.mark.parametrize('change',[{'status':'UNKNOWN','value':'0','missing_reason':'absent'},
                                   {'status':'UNKNOWN','value':None,'missing_reason':''},
                                   {'status':'REPORTED','value':'0','evidence_ids':[]},
                                   {'status':'NOT_APPLICABLE','value':None,'missing_reason':'avoid investment fees'}])
def test_missingness_cannot_be_bypassed(client,change):
    s,o,e,b=fixture(client);b['fields']['fees'].update(change)
    assert post(client,f"/research-items/{s['id']}/comparability-cards",b).status_code==422


def test_cross_market_frequency_are_diagnostic_not_ranked(client):
    s,o,e,b=fixture(client);a=create(client,s,b)
    changed=copy.deepcopy(b);changed.update(expected_version=1,predecessor_id=a['id'])
    changed['fields']['market']['value']='US';changed['fields']['frequency']['value']='MINUTE'
    changed['reported_metrics']=[metric(e,'SHARPE','1.5','2.0')]
    z=create(client,s,changed);result=compare(client,a,z)
    assert result['ranking_allowed'] is False and result['conclusion']=='INCONCLUSIVE'
    text=json.dumps(result['blockers']).lower()
    assert 'market' in text and 'frequency' in text


def test_financial_negative_and_engineering_outcomes_use_distinct_tracks(client):
    s,o,e,b=fixture(client);b['reported_metrics']=[metric(e,'IC','0.02','0.04'),metric(e,'NET_RETURN','0.05','0.03')]
    financial=create(client,s,b)
    assert 'IC_UP_NET_NOT_IMPROVED' in json.dumps(financial)
    engineering=copy.deepcopy(b);engineering.update(expected_version=1,predecessor_id=financial['id'],purpose='ENGINEERING_TOOL')
    for k in ('market','universe','delisted_samples','label','prediction_time','adjustment','fees','slippage','capital_constraints','benchmark'):
        engineering['fields'][k]={'status':'NOT_APPLICABLE','value':None,'missing_reason':'Document parser has no investment outcome','evidence_ids':[],'authority':'REVIEWER_INTERPRETATION'}
    engineering['reported_metrics']=[metric(e,'PARSE_SUCCESS_RATE','0.90','0.95'),metric(e,'PARSE_SECONDS','10','6')]
    tool=create(client,s,engineering)
    assert tool['reported_metrics'][1]['candidate_value']=='6'
    result=compare(client,financial,tool)
    assert result['ranking_allowed'] is False
    invalid=copy.deepcopy(engineering);invalid.update(expected_version=2,predecessor_id=tool['id']);invalid['reported_metrics']=[metric(e,'NET_RETURN','0','1')]
    assert post(client,f"/research-items/{s['id']}/comparability-cards",invalid).status_code==422


@pytest.mark.parametrize('bad',['NaN','Infinity','-Infinity',True,1.0])
def test_metric_number_must_be_finite_decimal_text(client,bad):
    s,o,e,b=fixture(client);b['reported_metrics']=[metric(e,'IC','0.02',bad)]
    assert post(client,f"/research-items/{s['id']}/comparability-cards",b).status_code==422


def test_cross_version_evidence_and_head_are_not_interchangeable(client):
    s,o,e,b=fixture(client);a=create(client,s,b)
    other=version(client,s['id'],content='Different fixed original with no prior claim.',version='v2',license='SELF-AUTHORED')
    invalid={**b,'version_id':other['id'],'expected_version':1,'predecessor_id':a['id']}
    assert post(client,f"/research-items/{s['id']}/comparability-cards",invalid).status_code==409
    t,to,te,tb=fixture(client);tc=create(client,t,tb)
    assert post(client,f"/research-items/{s['id']}/comparability-cards",{**b,'expected_version':1,'predecessor_id':tc['id']}).status_code==409
    assert cards(client,s)['head_version']==1


def test_original_byte_corruption_preserves_card_but_blocks_new_use(client,app):
    s,o,e,b=fixture(client);a=create(client,s,b);second=create(client,s,{**b,'expected_version':1,'predecessor_id':a['id']})
    with database(app.state.var_dir,CATALOG) as c: before=c.execute('SELECT data FROM review WHERE id=?',(a['id'],)).fetchone()[0]
    path=app.state.var_dir/o['path'];path.chmod(0o600);path.write_bytes(path.read_bytes()+b' corrupted')
    history=cards(client,s);assert len(history['items'])==2
    result=compare(client,a,second)
    assert len(result['items'])==2 and result['blockers'] and 'NEEDS_REVIEW' in json.dumps(result)
    r=post(client,f"/research-items/{s['id']}/comparability-cards",{**b,'expected_version':2,'predecessor_id':second['id']})
    assert r.status_code in (409,422),r.text
    with database(app.state.var_dir,CATALOG) as c: assert c.execute('SELECT data FROM review WHERE id=?',(a['id'],)).fetchone()[0]==before


@pytest.mark.parametrize('role',['viewer','library_worker','research_worker','evaluator'])
def test_read_does_not_grant_write_or_actor_spoof(client,app,role):
    s,o,e,b=fixture(client);client.headers['Authorization']='Bearer '+app.state.tokens[role]
    assert post(client,f"/research-items/{s['id']}/comparability-cards",b).status_code==403


def test_retraction_invalidates_current_comparison_and_keeps_history(client,app):
    from tests.test_cont24_independent import notice,confirm
    s,o,e,b=fixture(client);a=create(client,s,b);second=create(client,s,{**b,'expected_version':1,'predecessor_id':a['id']})
    change=notice(client,app,s,o['id']);assert confirm(client,app,change).status_code==201
    result=compare(client,a,second)
    assert result['blockers'] and len(result['items'])==2
    impact=client.get('/api/v1/source-changes/'+change['id']+'/impact')
    assert impact.status_code==200,impact.text
    assert a['id'] in json.dumps(impact.json())
    r=post(client,f"/research-items/{s['id']}/comparability-cards",{**b,'expected_version':2,'predecessor_id':second['id']})
    assert r.status_code==409,r.text


def test_all_unknown_can_describe_missing_original_but_cannot_be_ranked(client,app):
    s,o,e,b=fixture(client)
    for condition in b['fields'].values():
        condition.update(status='UNKNOWN',value=None,missing_reason='Source inaccessible; no factual claim',evidence_ids=[])
    path=app.state.var_dir/o['path'];path.unlink()
    a=create(client,s,b);z=create(client,s,{**b,'expected_version':1,'predecessor_id':a['id']})
    assert a['source_version_sha256'] is None and a['current_eligibility']['eligible'] is False
    result=compare(client,a,z)
    assert len(result['comparison_fields'])==14
    assert all(v['status']=='UNKNOWN' for v in result['comparison_fields'])
    assert result['blockers'] and result['ranking_allowed'] is False


def test_disjoint_metric_windows_cannot_generate_joint_negative_claim(client):
    s,o,e,b=fixture(client)
    b['reported_metrics']=[metric(e,'IC','0.02','0.04'),metric(e,'NET_RETURN','0.05','0.03')]
    b['reported_metrics'][0]['evaluation_window']='2019 validation'
    b['reported_metrics'][1]['evaluation_window']='2020 out-of-sample test'
    a=create(client,s,b)
    assert 'IC_UP_NET_NOT_IMPROVED' not in a['source_reported_observations']
    assert len(a['reported_metrics'])==2


def test_translation_withdrawal_is_dynamic_and_does_not_erase_review(client,app):
    from tests.test_cont25_independent import create as edition_create,review as edition_review
    from tests.test_library_governance import as_role
    s,o,e,b=fixture(client)
    # Verbatim synthetic source used as a declared draft; no semantic translation claim.
    text=o['segments'][0]['original']
    ed=edition_create(client,app,o,segments=[{'source_segment_id':o['segments'][0]['anchor'],'translation':text}])
    accepted=edition_review(client,app,ed);assert accepted.status_code==201,accepted.text
    bound=post(client,f"/research-items/{s['id']}/evidence",{'version_id':o['id'],
        'anchor':o['segments'][0]['anchor'],'quote':text,'claim':'Synthetic translated evidence binding',
        'claim_type':'REVIEWER_INFERENCE','translation_edition_id':ed['id'],
        'translation_segment_id':ed['segments'][0]['source_segment_id'],'translated_quote':text})
    assert bound.status_code==201,bound.text
    for cell in b['fields'].values():cell['evidence_ids']=[bound.json()['id']]
    a=create(client,s,b)
    assert a['current_eligibility']['eligible'] is True
    withdrawn=post(client,f"/translation-editions/{ed['id']}/withdrawals",{'reason':'Synthetic withdrawal after fixed review','expected_version':1})
    assert withdrawn.status_code==201,withdrawn.text
    history=cards(client,s)['items'];assert len(history)==1
    assert history[0]['id']==a['id'] and history[0]['content_sha256']==a['content_sha256']
    assert history[0]['current_eligibility']['status']=='NEEDS_REVIEW'
    assert post(client,f"/research-items/{s['id']}/comparability-cards",{**b,'expected_version':1,'predecessor_id':a['id']}).status_code==409


def test_record_digest_corruption_is_not_hidden_as_source_unavailable(client,app):
    s,o,e,b=fixture(client);a=create(client,s,b)
    with database(app.state.var_dir,CATALOG) as c:
        row=json.loads(c.execute('SELECT data FROM review WHERE id=?',(a['id'],)).fetchone()[0])
        row['fields']['fees']['value']='0'
        c.execute('UPDATE review SET data=? WHERE id=?',(json.dumps(row),a['id']))
    r=client.get(f"/api/v1/research-items/{s['id']}/comparability-cards")
    assert r.status_code==409,r.text
    assert r.json()['error']['code']=='COMPARABILITY_INTEGRITY'


def test_append_event_failure_rolls_back_card_head_and_preserves_retry(client,app,monkeypatch):
    from apps.api import library_comparability as module
    import sqlite3
    s,o,e,b=fixture(client);original=module.event
    def fail_event(*args,**kwargs):raise sqlite3.OperationalError('injected review event failure, not actual SQLITE_FULL')
    monkeypatch.setattr(module,'event',fail_event)
    r=post(client,f"/research-items/{s['id']}/comparability-cards",b)
    assert r.status_code>=500,r.text
    assert cards(client,s)['items']==[] and cards(client,s)['head_version']==0
    monkeypatch.setattr(module,'event',original)
    assert create(client,s,b)['sequence']==1
