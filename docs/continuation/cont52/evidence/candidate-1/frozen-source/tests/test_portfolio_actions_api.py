"""Versioned corporate-action/flow contracts through immutable API and worker gates."""
import copy
from decimal import Decimal
import pytest
from test_portfolio_research import prepare,ok,post,claim_run


def versioned_target(client,app,*,change_actions=None,change_flows=None):
    legacy,dataset,dates,body=prepare(client,app)
    from apps.api.reference_data import get_reference
    reference=get_reference(app.state.var_dir,legacy['content']['inputs']['reference_id'])
    security=reference['instruments'][0]
    symbol=security['exchange']+'.'+security['local_code']
    action={'action_id':'api-dividend','instrument_id':security['instrument_id'],'symbol':symbol,
            'action_type':'CASH_DIVIDEND','announcement_time':dates[0]+'T09:00:00+08:00',
            'available_at':dates[0]+'T09:00:00+08:00','record_date':dates[67],
            'ex_date':dates[68],'pay_date':dates[69],'cash_per_share':'0.50','share_ratio':'0',
            'currency':'CNY','source_version':'api-synthetic-v1','withholding_rate':'0','rounding':'HALF_UP_CENTS'}
    actions={'id':'api-actions','version':1,'source_version':'api-synthetic-v1','synthetic':True,
             'available_at':dates[0]+'T09:00:00+08:00',
             'coverage':[{'symbol':s,'coverage_start':dates[0],'coverage_end':dates[-1],'status':'COMPLETE'} for s in dataset['symbols']],
             'actions':[action]}
    flows={'id':'api-flows','version':1,'synthetic':True,'coverage_start':dates[0],
           'coverage_end':dates[-1],'completeness':'COMPLETE','valuation_policy':'EXACT_SESSION_CLOSE',
           'flows':[{'flow_id':'deposit-fixture','business_time':dates[68]+'T16:00:00+08:00',
                     'available_at':dates[0]+'T09:00:00+08:00','amount_cny':'1000.00','source':'explicit simulated fixture; no transfer'},
                    {'flow_id':'withdraw-fixture','business_time':dates[69]+'T16:00:00+08:00',
                     'available_at':dates[0]+'T09:00:00+08:00','amount_cny':'-500.00','source':'explicit simulated fixture; no transfer'}]}
    if change_actions:change_actions(actions)
    if change_flows:change_flows(flows)
    av=ok(client,'/portfolio-actions',actions);fv=ok(client,'/portfolio-flows',flows)
    body.update(action_version_id=av['id'],flow_version_id=fv['id'])
    return post(client,'/portfolios/targets',body),dataset,dates,body,av,fv,legacy


def test_new_action_cashflow_chain_evaluation_publisher_and_backup_restore(client,app,tmp_path):
    from apps.api.portfolio_research import execute_portfolio,read_object
    from apps.api.platform import create_backup,restore_backup
    response,_,dates,body,av,fv,legacy=versioned_target(client,app)
    assert response.status_code==201,response.text
    target=response.json();assert target['id']!=legacy['id']
    assert ok(client,'/portfolios/targets',body)['id']==target['id']
    assert ok(client,'/portfolio-actions',av['content'])['id']==av['id']
    job=claim_run(client,app,target,dates);result=execute_portfolio(job['payload'],app.state.var_dir)
    evaluation=result['report']['evaluation'];assert evaluation['status']=='EXACT'
    assert evaluation['net_external_flow_cny']=='500.00'
    assert evaluation['baselines']['market_total_return']['status']=='MISSING'
    assert result['report']['metrics']['total_return']==evaluation['total_return']
    assert Decimal(evaluation['cashflow_adjusted_pnl_cny'])==Decimal(evaluation['final_nav_cny'])-Decimal(evaluation['initial_nav_cny'])-500
    assert any(e.get('action_id')=='api-dividend' for e in result['report']['ledger'])
    assert sum(e['cash_delta_cents'] for e in result['report']['ledger'])==int(Decimal(result['report']['nav'][-1]['cash_cny'])*100)
    forged=copy.deepcopy(result);forged['report']['evaluation']['total_return']='42'
    r=post(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':forged},app,'research_worker')
    assert r.status_code==409 and 'PORTFOLIO_RESULT_MISMATCH' in r.text
    assert client.get('/api/v1/portfolios/targets/'+target['id']+'/report').status_code==409
    completed=ok(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':result},app,'research_worker')
    assert completed['status']=='SUCCEEDED'
    report=client.get('/api/v1/portfolios/targets/'+target['id']+'/report').json()
    assert report['content']==result
    backup=create_backup(app.state.var_dir);restored=tmp_path/'action-restore';restore_backup(app.state.var_dir/'backups'/backup['id'],restored)
    assert read_object(restored,av['id'])['content']==av['content']
    assert read_object(restored,fv['id'])['content']==fv['content']
    assert read_object(restored,report['id'])['content']==result


@pytest.mark.parametrize('change,code',[
    (lambda a:a['coverage'][0].update(status='UNKNOWN'),'ACTION_COVERAGE_UNKNOWN'),
    (lambda a:a['actions'][0].update(action_type='RIGHTS'),'ACTION_UNSUPPORTED'),
])
def test_unknown_or_unsupported_actions_block_before_target_publication(client,app,change,code):
    response,*_=versioned_target(client,app,change_actions=change)
    assert response.status_code==422 and code in response.text


def test_unknown_flow_completeness_is_explicit_approximation_and_not_strict(client,app):
    from apps.api.portfolio_research import execute_portfolio
    response,_,dates,*_=versioned_target(client,app,change_flows=lambda f:f.update(completeness='UNKNOWN',valuation_policy='APPROXIMATE_PREVIOUS_CLOSE'))
    assert response.status_code==201,response.text
    job=claim_run(client,app,response.json(),dates);result=execute_portfolio(job['payload'],app.state.var_dir)
    assert result['report']['evaluation']['status']=='APPROXIMATE'
    assert not result['report']['strict_valuation_eligible']
    assert not result['report']['evaluation']['strict_drawdown_eligible']


def test_action_flow_inputs_require_a_pair_and_are_owner_only(client,app):
    _,_,_,body,av,_,_=versioned_target(client,app)
    body.pop('flow_version_id')
    assert post(client,'/portfolios/targets',body).status_code==422
    for path in ['/portfolio-actions','/portfolio-flows']:
        assert post(client,path,{},app,'researcher').status_code==403
    assert client.get('/api/v1/portfolio-actions/'+av['id']).status_code==200
