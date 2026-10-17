"""Combined ordinary report registration, monthly observation and reconstruction."""
from copy import deepcopy
from test_cont42_report_governance import prepared,POLICY
from test_portfolio_research import ok,post
from apps.api.research_report_replay import replay_report_bundle
from apps.api.research_report_governance import identity

def test_combined_monthly_report_reference_cost_views_review_and_reconstruction(client,app):
    plan,_,binding,body=prepared(client,app)
    policy=ok(client,'/research-report-policies',{**POLICY,'benchmark_mode':'EQUAL_WEIGHT','fee_basis':'BEFORE_FEES_DIAGNOSTIC'})
    ok(client,'/walk-forward-plans/'+plan['id']+'/report-policy',{'policy_id':policy['id'],'expected_head_sha256':binding['head_sha256'],'reason':'Monthly diagnostics with official after-cost retained'})
    body={**body,'period':'MONTHLY'};preview=ok(client,'/research-reports/preview',body)
    item=ok(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']});c=item['content'];a=c['analysis']
    assert c['official_evaluation_fee_basis']=='AFTER_COST' and c['selected_return_view']['fee_basis']=='BEFORE_FEES_DIAGNOSTIC'
    assert c['total_return']==a['return_views']['after_cost']['total_return']
    assert c['selected_return_view']['total_return']==a['return_views']['before_fees_diagnostic']['total_return']
    assert a['benchmark']['qualification_status']=='SYNTHETIC_ENGINEERING_ONLY' and a['benchmark']['promotion_eligible'] is False
    assert a['positions']['summary']['open_cycle_count']>=0 and a['daily_operations']['account_snapshot']['nav_cny']
    path='/research-reports/'+item['id']+'/monthly-reviews'
    review=ok(client,path,{'expected_head_sha256':None,'assessment':'NEEDS_INVESTIGATION','findings':'Observed partial exits and unknown authority','next_actions':'Review evidence before any separate future decision','reason':'Independent monthly observation'})
    assert review['promotion_authorized'] is False and len(review['items'])==1
    assert post(client,path,{'expected_head_sha256':None,'assessment':'OBSERVATION_ONLY','findings':'Retain evidence','next_actions':'Do not execute','reason':'Stale reader'}).status_code==409
    assert client.get('/api/v1/research-reports/'+item['id']).json()['content']==c
    env=client.get('/api/v1/research-reports/'+item['id']+'/bundle').json();f=env['bundle']['training_envelope']['bundle']
    result=replay_report_bundle(env,expected_sha256=env['bundle_sha256'],current_identity={'report':identity(),'training':f['code_identity']},current_environment=f['environment'])
    assert result['status']=='EXACT',result
    assert result['checks']['analysis']['status']=='MATCH' and result['whole_experiment_reconstructed'] is False

def test_reference_registration_cannot_self_certify_authority(client):
    body={'label':'Unverified reference','source':'Manual licensed-status unknown source','synthetic':False,'return_kind':'PRICE_RETURN','observations':[{'date':'2026-01-05','daily_return':'0.01','available_at':'2026-01-05T15:00:00+08:00'}]}
    result=ok(client,'/research-report-benchmarks',body)
    assert result['content']['qualification_status']=='UNKNOWN' and result['content']['authority_verified'] is False
    assert post(client,'/research-report-benchmarks',{**body,'authority_verified':True}).status_code==422
    assert post(client,'/research-report-benchmarks',{**body,'observations':body['observations']*2}).status_code==422
