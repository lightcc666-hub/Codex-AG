"""Real fixed-model comparison manifest, worker publication and immutable replay."""
import copy
import pytest
from test_portfolio_actions_api import versioned_target
from test_portfolio_research import ok,post
from test_portfolio_exits import policies
from apps.api.comparison_research import execute_comparison

def prepare_comparison(client,app):
    response,data,dates,*_=versioned_target(client,app)
    assert response.status_code==201,response.text
    body={'name':'Declared synthetic controls','hypothesis':'Fixed exits compared without hindsight selection','target_id':response.json()['id'],'end_date':dates[70],
          'primary_metric':'TOTAL_RETURN_DIFFERENCE_VS_TRADABLE_EQUAL_WEIGHT','method_known_at':'2024-01-01T00:00:00+08:00','historical_claim':'POST_HOC_TRANSFER',
          'exit_policies':policies(),'uncertainty':{'method':'PAIRED_CIRCULAR_MOVING_BLOCK','block_length':2,'repetitions':50,'seed':7,'confidence':'0.95','minimum_sessions':20}}
    return ok(client,'/portfolio-comparisons',body),body,data

def claim(client,app,manifest,kind='runs'):
    queued=ok(client,'/portfolio-comparisons/'+manifest['id']+'/'+kind,{})
    job=ok(client,'/internal/jobs/claim',{'worker_id':'comparison-runner'},app,'research_worker')['job']
    assert queued['id']==job['id']
    return job

def complete(client,app,job,result):
    return post(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'comparison-runner','fence':job['fence'],'result':result},app,'research_worker')

def test_actual_five_arm_worker_replay_bundle_and_database_restore(client,app,tmp_path):
    from apps.api.platform import create_backup,restore_backup
    from apps.api.portfolio_research import read_object
    manifest,body,_=prepare_comparison(client,app)
    assert manifest['content']['method_timing']['blind_test'] is False
    job=claim(client,app,manifest);result=execute_comparison(job['payload'],app.state.var_dir)
    assert len(result['arms'])==5 and all(a['status']=='COMPLETED' for a in result['arms'])
    assert result['comparison']['decision']=='INCONCLUSIVE'
    assert all(x['status']=='INSUFFICIENT_SAMPLE' for x in result['comparison']['uncertainty'])
    assert result['arms'][-1]['report']['fills']==[]
    done=complete(client,app,job,result);assert done.status_code==200,done.text
    assert done.json()['status']=='SUCCEEDED'
    replay=claim(client,app,manifest,'reproduce');repeated=execute_comparison(replay['payload'],app.state.var_dir)
    assert repeated['reproducibility']['status']=='EXACT_SAME_ENVIRONMENT'
    assert repeated['economic_sha256']==result['economic_sha256']
    done=complete(client,app,replay,repeated);assert done.status_code==200,done.text
    bundle=client.get('/api/v1/portfolio-comparisons/'+manifest['id']+'/bundle').json()
    assert bundle['report']['content']==repeated and len(bundle['attempts'])==2
    assert bundle['manifest']['content']==manifest['content'] and not bundle['raw_data_exported']
    backup=create_backup(app.state.var_dir);restored=tmp_path/'restore';restore_backup(app.state.var_dir/'backups'/backup['id'],restored)
    assert read_object(restored,bundle['report']['id'])['content']==repeated
    from apps.api.comparison_research import _history
    assert len(_history(restored,manifest['id'])[0])==2

@pytest.mark.parametrize('tamper',['drop_arm','fake_return','fake_hash'])
def test_publisher_rejects_self_reported_or_survivor_only_results(client,app,tamper):
    from apps.api.core import digest
    manifest,_,_=prepare_comparison(client,app);job=claim(client,app,manifest)
    result=execute_comparison(job['payload'],app.state.var_dir)
    if tamper=='drop_arm':result['arms'].pop()
    elif tamper=='fake_return':result['arms'][0]['metrics']['total_return']='42'
    else:result['economic_sha256']='0'*64
    if tamper!='fake_hash':result['economic_sha256']=digest({'arms':result['arms'],'comparison':result['comparison']})
    response=complete(client,app,job,result)
    assert response.status_code==409 and 'COMPARISON_RESULT_MISMATCH' in response.text
    assert client.get('/api/v1/portfolio-comparisons/'+manifest['id']+'/report').status_code==409


def test_withdrawal_blocks_publication_without_erasing_attempt(client,app):
    manifest,_,data=prepare_comparison(client,app);job=claim(client,app,manifest)
    result=execute_comparison(job['payload'],app.state.var_dir)
    ok(client,'/data/snapshots/'+data['id']+'/withdraw',{'expected_sha256':data['sha256'],'reason':'synthetic comparison withdrawal race'})
    response=complete(client,app,job,result)
    assert response.status_code==200,response.text
    assert response.json()['status']=='FAILED'
    detail=client.get('/api/v1/portfolio-comparisons/'+manifest['id']).json()
    assert detail['reassessment']['current_eligibility']=='BLOCKED'
    assert len(detail['attempts'])==1 and detail['attempts'][0]['status']=='FAILED'
    assert post(client,'/portfolio-comparisons/'+manifest['id']+'/runs',{}).status_code==409


def test_registration_never_declares_blind_and_same_window_attempts_remain_visible(client,app):
    manifest,body,_=prepare_comparison(client,app);job=claim(client,app,manifest)
    body['exit_policies'][0]['max_holding_sessions']=3
    changed=ok(client,'/portfolio-comparisons',body)
    assert changed['id']!=manifest['id']
    detail=client.get('/api/v1/portfolio-comparisons/'+changed['id']).json()
    assert manifest['id'] in detail['scope_attempts']['overlapping_registered_comparisons']
    assert detail['scope_attempts']['registered_attempts_in_overlapping_windows']==1
    body['historical_claim']='BLIND_TEST'
    assert post(client,'/portfolio-comparisons',body).status_code==422
    assert post(client,'/benchmark-total-return-versions',{},app,'researcher').status_code==403
    assert post(client,'/portfolio-comparisons',{},app,'viewer').status_code==403


def test_changed_fee_is_new_manifest_and_new_economic_result(client,app):
    from apps.api.portfolio_research import read_object
    manifest,body,_=prepare_comparison(client,app)
    original=execute_comparison(claim(client,app,manifest)['payload'],app.state.var_dir)
    target=read_object(app.state.var_dir,body['target_id'],'target')['content']
    inputs=target['inputs'];rules=copy.deepcopy(read_object(app.state.var_dir,inputs['rules_id'],'rules')['content'])
    rules['version']+=1
    for rule in rules['rules']:rule['commission_rate_buy']='0.003'
    changed_rules=ok(client,'/portfolio-rules',rules)
    targetbody={key:inputs[key] for key in ('prediction_batch_id','policy_id','account_snapshot_id','rules_id','action_version_id','flow_version_id')}
    targetbody['rules_id']=changed_rules['id']
    changed_target=ok(client,'/portfolios/targets',targetbody)
    body['target_id']=changed_target['id'];changed=ok(client,'/portfolio-comparisons',body)
    assert changed['content_sha256']!=manifest['content_sha256']
    result=execute_comparison(claim(client,app,changed)['payload'],app.state.var_dir)
    assert result['economic_sha256']!=original['economic_sha256']
    assert result['arms'][0]['metrics']['fees_cny']!=original['arms'][0]['metrics']['fees_cny']
    assert changed['content']['common_conditions']['rules_id']==changed_rules['id']
