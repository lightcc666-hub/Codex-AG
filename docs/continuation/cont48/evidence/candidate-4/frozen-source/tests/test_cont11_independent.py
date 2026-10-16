"""Independent precomputed golden quantities/cents and portfolio safety probes."""
import copy
import json
import uuid
from decimal import Decimal
from pathlib import Path
import pytest
from fastapi import HTTPException
from apps.api import portfolio_engine as engine


def fixture(prices=(10,20,30),cash='10000.00',days=None):
    from tests.test_reference_data import reference_payload
    days=days or ['2025-01-06','2025-01-07','2025-01-08','2025-01-09']
    symbols=['SH.600000','SH.600001','SZ.000001'][:len(prices)]
    rows=[{'symbol':s,'instrument_id':'ins_'+s.replace('.','_'),'date':d,'open':str(p),'high':str(p),'low':str(p),'close':str(p),'volume':100000,'trade_status':'TRADING','available_at':d+'T15:05:00+08:00','limit_up_price':str(p*2),'limit_down_price':str(p/2),'company_action':'NONE'} for d in days for s,p in zip(symbols,prices)]
    reference=reference_payload({'rows':rows})
    decision=days[0]+'T15:30:00+08:00'
    policy={'id':'independent-policy','version':1,'strategy_version':'independent-strategy-v1','top_n':len(prices),'max_weight':'1','cash_buffer':'0','max_participation':'1','slippage_bps':'0','valid_until':days[-1]+'T16:00:00+08:00','session_close_time':'15:00','data_cutoff_time':'15:30'}
    policy['allowed_symbols']=symbols
    account={'id':'independent-account','version':1,'as_of':decision,'cash_cny':cash,'frozen_cash_cny':'0.00','lots':[]}
    batch={'batch_id':'independent-fixed-prediction','synthetic':True,'decision_time':decision,'rows':[{'symbol':s,'score':1} for s in symbols]}
    rule={'rule_id':'independent-rule','symbols':symbols,'board':'MAINBOARD','effective_from':'2024-01-01','effective_to':'2026-01-01','available_at':'2024-01-01T00:00:00+08:00','tplus_sessions':1,'buy_lot_size':100,'sell_lot_size':100,'allow_odd_lot_full_exit':True,'tick_size':'0.01','commission_rate_buy':'0.0003','commission_rate_sell':'0.0003','min_commission_cny_buy':'5.00','min_commission_cny_sell':'5.00','stamp_rate_buy':'0','stamp_rate_sell':'0.0005','transfer_rate_buy':'0','transfer_rate_sell':'0','account_agreement':'Synthetic independent arithmetic fixture, not verified exchange rules'}
    rules={'id':'independent-rules','version':1,'provenance':'SYNTHETIC_ASSUMPTION','rules':[rule]}
    return batch,policy,account,rows,reference,rules


def test_three_security_equal_weight_has_precomputed_lots_fees_cash_and_nav():
    args=fixture();target=engine.build_target(*args)
    assert [p['target_quantity'] for p in target['positions']]==[300,100,100]
    assert target['estimated_fees_cny']=='15.00' and target['unallocated_cash']=='1985.00'
    report=engine.simulate_target(target,args[3],args[4],args[5],'2025-01-07')
    assert report['nav'][-1]['cash_cny']=='1985.00' and report['nav'][-1]['nav_cny']=='9985.00'
    assert report['metrics']['total_fees_cny']=='15.00'
    assert sum(e['cash_delta_cents'] for e in report['ledger'])==198500
    shuffled=copy.deepcopy(args);shuffled[0]['rows'].reverse()
    other=engine.build_target(*shuffled)
    assert other['positions']==target['positions'] and other['weights']==target['weights']


def test_partial_fills_charge_one_logical_order_minimum_not_three():
    args=fixture((10,),cash='10005.00');rows=args[3]
    for r,q in zip(rows[1:],[300,400,300]):r['volume']=q
    target=engine.build_target(*args);assert target['orders'][0]['quantity']==1000
    report=engine.simulate_target(target,rows,args[4],args[5],'2025-01-09')
    assert [f['quantity'] for f in report['fills']]==[300,400,300]
    assert [f['fee_components']['commission'] for f in report['fills']]==['5.00','0.00','0.00']
    assert [n['cash_cny'] for n in report['nav']]==['7000.00','3000.00','0.00']
    assert report['metrics']['final_nav_cny']=='10000.00' and report['metrics']['total_fees_cny']=='5.00'


def test_cash_equal_to_one_lot_without_fee_cannot_become_negative():
    args=fixture((10,),cash='1000.00');target=engine.build_target(*args)
    assert target['orders']==[] and target['unallocated_cash']=='1000.00'
    report=engine.simulate_target(target,args[3],args[4],args[5],'2025-01-07')
    assert report['fills']==[] and report['metrics']['final_nav_cny']=='1000.00'


def test_locked_holding_makes_concentration_infeasible_instead_of_fake_sale():
    args=fixture((10,),cash='4000.00');args[1]['max_weight']='0.5';args[2]['lots']=[{'lot_id':'locked','symbol':'SH.600000','quantity':600,'sellable_quantity':0,'frozen_quantity':0,'acquired_date':'2025-01-06','reference_cost_cny':'6000.00'}]
    with pytest.raises(HTTPException) as error:engine.build_target(*args)
    assert error.value.detail['code']=='LOCKED_CONCENTRATION_INFEASIBLE'


@pytest.mark.parametrize('problem',['late_price','nan_score','missing_rule','company_action','cashflow'])
def test_untrustworthy_input_never_produces_target(problem):
    args=fixture((10,))
    if problem=='late_price':args[3][0]['available_at']='2025-01-07T15:30:00+08:00'
    if problem=='nan_score':args[0]['rows'][0]['score']=float('nan')
    if problem=='missing_rule':args[5]['rules'][0]['symbols']=['SH.600999']
    if problem=='company_action':args[3][1]['company_action']='DIVIDEND'
    if problem=='cashflow':args[2]['cashflows']=[{'amount':'1000.00'}]
    with pytest.raises((HTTPException,ValueError)):engine.build_target(*args)


def test_sell_commission_and_sell_only_tax_have_exact_cash_result():
    args=fixture((11,20),cash='0.00',days=['2025-01-03','2025-01-06','2025-01-07'])
    decision='2025-01-06T15:30:00+08:00';args[0]['decision_time']=decision;args[2]['as_of']=decision;args[1]['cash_buffer']='0.99';args[1]['top_n']=1;args[0]['rows'][1]['score']=2
    args[2]['lots']=[{'lot_id':'previous-buy','symbol':'SH.600000','quantity':1000,'sellable_quantity':1000,'frozen_quantity':0,'acquired_date':'2025-01-03','reference_cost_cny':'10005.00'}]
    target=engine.build_target(*args);assert target['orders'][0]['side']=='SELL' and target['orders'][0]['quantity']==1000
    report=engine.simulate_target(target,args[3],args[4],args[5],'2025-01-07')
    assert report['fills'][0]['fee_components']=={'commission':'5.00','stamp':'5.50','transfer':'0.00'}
    assert report['nav'][-1]['cash_cny']=='10989.50' and report['metrics']['net_pnl_cny']=='-10.50'
    assert report['metrics']['total_fees_cny']=='10.50'


def test_declared_holiday_does_not_advance_tplus_one_on_calendar_midnight():
    args=fixture((10,),cash='0.00',days=['2025-01-24','2025-01-28'])
    for item in args[4]['calendar']:
        if item['date']=='2025-01-27':item['is_open']=False;item['reason']='Independent declared synthetic holiday'
    args[2]['lots']=[{'lot_id':'friday-new','symbol':'SH.600000','quantity':100,'sellable_quantity':0,'frozen_quantity':0,'acquired_date':'2025-01-24','reference_cost_cny':'1000.00'}]
    target=engine.build_target(*args)
    monday=engine.simulate_target(target,args[3],args[4],args[5],'2025-01-27');assert monday['nav']==[] and monday['fills']==[]
    tuesday=engine.simulate_target(target,args[3],args[4],args[5],'2025-01-28')
    assert [x['date'] for x in tuesday['nav']]==['2025-01-28']
    assert tuesday['nav'][0]['positions'][0]['sellable_qty']==100 and not tuesday['fills']


def test_execution_price_rise_rechecks_cash_and_leaves_unfilled_shares():
    args=fixture((10,),cash='10005.00')
    for row in args[3][1:]:row.update(open='11',high='11',low='11',close='11')
    target=engine.build_target(*args);assert target['orders'][0]['quantity']==1000
    report=engine.simulate_target(target,args[3],args[4],args[5],'2025-01-07')
    assert report['fills'][0]['quantity']==900 and report['fills'][0]['price_cny']=='11.00'
    assert report['nav'][0]['cash_cny']=='100.00' and report['orders'][0]['remaining_quantity']==100


def test_frozen_cash_is_still_nav_and_never_funded_twice():
    args=fixture((10,),cash='10005.00');args[2]['frozen_cash_cny']='5000.00'
    target=engine.build_target(*args);assert target['initial_nav_cny']=='10005.00'
    report=engine.simulate_target(target,args[3],args[4],args[5],'2025-01-07')
    assert report['fills'][0]['quantity']==500 and report['nav'][0]['cash_cny']=='5000.00'
    assert report['nav'][0]['nav_cny']=='10000.00'


def test_worker_cannot_forge_cash_and_withdrawal_between_compute_publish_fails(client,app):
    from tests.test_portfolio_research import prepare,claim_run,post,ok
    from apps.api.portfolio_research import execute_portfolio
    target,dataset,dates,_=prepare(client,app);job=claim_run(client,app,target,dates)
    result=execute_portfolio(job['payload'],app.state.var_dir);bad=copy.deepcopy(result);bad['report']['nav'][-1]['cash_cny']='999999999.00'
    rejected=post(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':bad},app,'research_worker')
    assert rejected.status_code==409 and 'PORTFOLIO_RESULT_MISMATCH' in rejected.text
    withdrawn=ok(client,'/data/snapshots/'+dataset['id']+'/withdraw',{'expected_sha256':dataset['sha256'],'reason':'Independent compute-publication race'})
    assert target['id'] in withdrawn['impact_at_withdrawal']['portfolio_target_ids']
    finished=ok(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':result},app,'research_worker')
    assert finished['status']=='FAILED'
    assert client.get('/api/v1/portfolios/targets/'+target['id']+'/report').status_code==409


def test_bound_report_backup_replays_exact_cents_and_rejects_artifact_tamper(client,app,tmp_path):
    from tests.test_portfolio_research import prepare,claim_run,ok
    from apps.api.portfolio_research import execute_portfolio,read_object
    from apps.api.platform import create_backup,restore_backup
    target,_,dates,_=prepare(client,app);job=claim_run(client,app,target,dates);result=execute_portfolio(job['payload'],app.state.var_dir)
    finished=ok(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':result},app,'research_worker');assert finished['status']=='SUCCEEDED'
    response=client.get('/api/v1/portfolios/targets/'+target['id']+'/report');assert response.status_code==200,response.text
    saved=response.json();events=result['report']['ledger'];nav=result['report']['nav'][-1]
    assert sum(e['cash_delta_cents'] for e in events)==int(Decimal(nav['cash_cny'])*100)
    backup=create_backup(app.state.var_dir);restored=tmp_path/'restored';restore_backup(Path(app.state.var_dir)/'backups'/backup['id'],restored)
    assert read_object(restored,saved['id'])['content']==saved['content']
    path=restored/saved['publication_ref']['path'];path.write_bytes(path.read_bytes()+b'CORRUPT')
    with pytest.raises(HTTPException):read_object(restored,saved['id'])


@pytest.mark.parametrize('role',['researcher','research_worker','viewer'])
def test_target_publication_is_not_a_frontend_permission_convention(client,app,role):
    from tests.test_portfolio_research import prepare,post
    target,_,dates,body=prepare(client,app)
    for path,payload in [('/portfolios/targets',body),('/portfolios/targets/'+target['id']+'/runs',{'end_date':dates[70]})]:
        result=post(client,path,payload,app,role)
        expected=(201 if path=='/portfolios/targets' else 202) if role=='researcher' else 403
        assert result.status_code==expected,result.text


def test_tax_rule_switch_changes_only_new_fills_without_recharging_commission():
    args=fixture((10,1000),cash='0.00',days=['2025-01-03','2025-01-06','2025-01-07','2025-01-08','2025-01-09'])
    args[0]['decision_time']=args[2]['as_of']='2025-01-06T15:30:00+08:00'
    args[0]['rows'][1]['score']=2;args[1].update(cash_buffer='0.99',top_n=1)
    args[2]['lots']=[{'lot_id':'sell-partials','symbol':'SH.600000','quantity':300,'sellable_quantity':300,'frozen_quantity':0,'acquired_date':'2025-01-03','reference_cost_cny':'3000.00'}]
    for row in args[3]:
        if row['symbol']=='SH.600000' and row['date']>='2025-01-07':row['volume']=100
    older=args[5]['rules'][0];newer=copy.deepcopy(older);older['effective_to']='2025-01-08';newer.update(rule_id='new-sell-tax',effective_from='2025-01-08',stamp_rate_sell='0.001');args[5]['rules'].append(newer)
    target=engine.build_target(*args);report=engine.simulate_target(target,args[3],args[4],args[5],'2025-01-09')
    assert [x['quantity'] for x in report['fills']]==[100,100,100]
    assert [x['fee_components']['commission'] for x in report['fills']]==['5.00','0.00','0.00']
    assert [x['fee_components']['stamp'] for x in report['fills']]==['0.50','1.00','1.00']
    assert report['nav'][-1]['cash_cny']=='2992.50' and report['metrics']['total_fees_cny']=='7.50'


def test_blocked_loss_exit_keeps_position_and_marks_loss_in_nav():
    args=fixture((10,1000),cash='0.00',days=['2025-01-03','2025-01-06','2025-01-07'])
    args[0]['decision_time']=args[2]['as_of']='2025-01-06T15:30:00+08:00';args[0]['rows'][1]['score']=2;args[1].update(cash_buffer='0.99',top_n=1)
    args[2]['lots']=[{'lot_id':'losing-held','symbol':'SH.600000','quantity':300,'sellable_quantity':300,'frozen_quantity':0,'acquired_date':'2025-01-03','reference_cost_cny':'3000.00'}]
    nextrow=next(r for r in args[3] if r['symbol']=='SH.600000' and r['date']=='2025-01-07');nextrow.update(open='9',high='9',low='9',close='9',limit_down_price='9')
    target=engine.build_target(*args);report=engine.simulate_target(target,args[3],args[4],args[5],'2025-01-07')
    assert not report['fills'] and report['orders'][0]['blocks'][0]['reason_code']=='LIMIT_DOWN_SELL_BLOCKED'
    assert report['nav'][0]['positions'][0]['total_qty']==300
    assert report['metrics']['final_nav_cny']=='2700.00' and report['metrics']['net_pnl_cny']=='-300.00'
    assert Decimal(report['metrics']['max_drawdown'])==Decimal('.1')


def test_fee_recheck_must_not_claim_exact_cap_target_is_feasible_after_costs():
    args=fixture((10,10),cash='10010.00');args[1]['max_weight']='0.5'
    # 500+500 shares and 10 fees -> NAV10000, exactly 50% remains valid.
    good=engine.build_target(*args);assert [p['target_quantity'] for p in good['positions']]==[500,500]
    args[2]['cash_cny']='10005.00'
    # Insufficient funding reduces one buy; first 500/after-cost9995 exceeds50%.
    with pytest.raises(HTTPException) as error:engine.build_target(*args)
    assert error.value.detail['code']=='AFTER_COST_CONCENTRATION_INFEASIBLE'


@pytest.mark.parametrize("missing", ["predictions", "permitted", "price"])
def test_q22_explicit_empty_inputs_cannot_randomly_select_stocks(missing):
    args = fixture((10,))
    expected = {"predictions": "PREDICTIONS_MISSING", "permitted": "ALL_CANDIDATES_FILTERED", "price": "REFERENCE_PRICE_MISSING"}
    if missing == "predictions":
        args[0]["rows"] = []
    elif missing == "permitted":
        args[1]["allowed_symbols"] = ["SH.600999"]
    else:
        args[3][:] = [row for row in args[3] if row["date"] != "2025-01-06"]
    with pytest.raises(HTTPException) as error:
        engine.build_target(*args)
    assert error.value.detail["code"] == expected[missing]


def test_q22_fixed_input_repeats_entire_immutable_target():
    args = fixture()
    first = engine.build_target(*args)
    assert engine.build_target(*copy.deepcopy(args)) == first
    assert all(Decimal(weight) >= 0 for weight in first["weights"].values())
    assert sum(Decimal(weight) for weight in first["weights"].values()) <= 1
    assert first["constraints"]["risk_estimate"] == "NOT_USED_EQUAL_WEIGHT"
    assert "INTEGER_LOT_ROUNDING" in first["reason_codes"]
    assert "UNALLOCATED_CASH_RETAINED" in first["reason_codes"]
