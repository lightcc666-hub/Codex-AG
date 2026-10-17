"""Independent accounting invariants derived before CONT12 implementation."""
import copy
from decimal import Decimal
import pytest
from fastapi import HTTPException
from apps.api.portfolio_evaluation import evaluate_portfolio
from tests.test_portfolio_actions import setup, execute
from tests.test_portfolio_evaluation import five_days


def test_share_receivable_revalues_until_credit_without_duplicating_shares():
    args, actions, flows = setup()
    for row in args[3]:
        if row['date'] >= '2025-01-08':
            row.update(open='9.00', high='10.00', low='8.00', close='9.00', limit_up_price='11.00', limit_down_price='7.00')
    _, report = execute(args, actions, flows)
    nav = {p['date']: p for p in report['nav']}
    assert nav['2025-01-07']['nav_cny'] == '12000.00'
    # 1000 credited + 250 receivable, both marked9, plus paid cash2000.
    assert nav['2025-01-08']['nav_cny'] == '13250.00'
    assert nav['2025-01-09']['nav_cny'] == '13250.00'
    assert nav['2025-01-08']['receivable_shares'] == {'SH.600000': 250}
    assert nav['2025-01-09']['positions'][0]['total_qty'] == 1250
    result = evaluate_portfolio(report, flow_version=flows)
    assert result['status'] == 'EXACT'
    assert abs(Decimal(result['total_return']) - (Decimal(13250)/Decimal(12005)-1)) < Decimal('1e-25')


def test_dividend_tax_reduces_receivable_once_not_again_at_payment():
    args, actions, flows = setup()
    actions['actions'][0]['withholding_rate'] = '0.10'
    _, report = execute(args, actions, flows)
    nav = {p['date']: p for p in report['nav']}
    assert nav['2025-01-06']['receivable_cash_cny'] == '1800.00'
    assert nav['2025-01-06']['nav_cny'] == '11800.00'
    assert nav['2025-01-08']['cash_cny'] == '1800.00'
    assert nav['2025-01-08']['receivable_cash_cny'] == '0.00'
    assert nav['2025-01-09']['nav_cny'] == '11800.00'


def test_declared_cashflow_clock_cannot_be_changed_without_invalidating_evaluation():
    report, flows = five_days()
    # Keep amount/date/id unchanged: a date-only dictionary comparison misses this.
    flows['flows'][0]['business_time'] = '2024-01-04T12:00:00+08:00'
    with pytest.raises(HTTPException):
        evaluate_portfolio(report, flow_version=flows)


def test_initial_checkpoint_must_not_silently_include_postdecision_session_events():
    report, flows = five_days()
    # Move initial timestamp forward beyond its declared session date.
    report['valuation_checkpoints'][0]['as_of'] = '2024-01-04T16:00:00+08:00'
    with pytest.raises(HTTPException):
        evaluate_portfolio(report, flow_version=flows)


def test_explicit_approximation_contract_cannot_be_upgraded_to_exact_from_current_marks():
    report, flows = five_days()
    flows['valuation_policy'] = 'APPROXIMATE_PREVIOUS_CLOSE'
    result = evaluate_portfolio(report, flow_version=flows)
    assert result['status'] != 'EXACT'
    assert not result['strict_drawdown_eligible']


def test_independent_five_day_golden_ignores_uploaded_performance_and_keeps_missing_benchmark():
    report, flows = five_days()
    report['metrics'] = {'total_return':'999','max_drawdown':'0','annualized_return':'999'}
    result = evaluate_portfolio(report, flow_version=flows)
    assert Decimal(result['total_return']) == Decimal('.1286')
    assert Decimal(result['max_drawdown']) == Decimal('.1')
    assert result['cashflow_adjusted_pnl_cny'] == '1220.00'
    assert result['baselines']['cash']['final_nav_cny'] == '13600.00'
    assert result['baselines']['market_total_return']['status'] == 'MISSING'
    assert result['information_ratio'] is None and result['annualized_return'] is None


@pytest.mark.parametrize("problem", ["unknown_coverage", "wrong_marker_type", "fractional_grant", "cashflow_frozen", "intraday_flow"])
def test_explicit_action_and_flow_contract_rejects_unsupported_facts(problem):
    args, actions, flows = setup()
    if problem == "unknown_coverage":
        actions["coverage"][0]["status"] = "UNKNOWN"
    elif problem == "wrong_marker_type":
        next(r for r in args[3] if r["date"] == "2025-01-06")["company_action"] = "SPLIT"
    elif problem == "fractional_grant":
        actions["actions"][1]["share_ratio"] = "0.0001"
    else:
        args[2]["frozen_cash_cny"] = "12005.00"
        flows["flows"] = [{"flow_id":"flow-negative","business_time":"2025-01-07T16:00:00+08:00","available_at":"2025-01-07T12:00:00+08:00","amount_cny":"-1.00","source":"independent synthetic"}]
        if problem == "intraday_flow":
            flows["flows"][0]["business_time"] = "2025-01-07T12:00:00+08:00"
    with pytest.raises(HTTPException):
        execute(args, actions, flows)


def test_duplicate_company_action_is_not_two_entitlements():
    from pydantic import ValidationError
    args, actions, flows = setup()
    actions["actions"].append(copy.deepcopy(actions["actions"][0]))
    with pytest.raises((HTTPException, ValidationError)):
        execute(args, actions, flows)


def test_missing_cashflow_record_does_not_turn_contribution_into_profit():
    report, flows = five_days()
    flows["flows"] = []
    with pytest.raises(HTTPException):
        evaluate_portfolio(report, flow_version=flows)


def cash_withdrawal_report(*, capital=1000000, proceeds=1000000, withdrawal=1000000):
    day = '2025-01-07'; stamp = day+'T16:00:00+08:00'
    events = [{'event_id':'initial','event_type':'INITIAL_POSITION','cash_delta_cents':0,'quantity_delta':1000,'symbol':'SH.600000'},
              {'event_id':'sale','event_type':'SIMULATED_FILL','cash_delta_cents':proceeds,'quantity_delta':-1000,'symbol':'SH.600000'},
              {'event_id':'out','event_type':'EXTERNAL_FLOW','flow_id':'out','cash_delta_cents':-withdrawal,'quantity_delta':0,'external_flow_cents':-withdrawal}]
    def point(kind, count, cash, qty, mark, date=day):
        return {'checkpoint_type':kind,'date':date,'as_of':date+'T16:00:00+08:00','ledger_event_count':count,'cash_cents':cash,'positions':[{'symbol':'SH.600000','quantity':qty,'mark_cents':mark}], 'receivable_cash_cents':0,'receivable_shares':{},'nav_cents':cash+qty*mark,'valuation_status':'CURRENT','flow_id':'out' if kind=='FLOW_POST' else None,'external_flow_cents':-withdrawal if kind=='FLOW_POST' else 0}
    points = [point('INITIAL',1,0,1000,capital//1000,'2025-01-06'),point('SESSION_PRE_FLOW',2,proceeds,0,proceeds//1000),point('FLOW_POST',3,proceeds-withdrawal,0,proceeds//1000),point('SESSION_END',3,proceeds-withdrawal,0,proceeds//1000)]
    flows = {'completeness':'COMPLETE','valuation_policy':'EXACT_SESSION_CLOSE','flows':[{'flow_id':'out','business_time':stamp,'amount_cny':str(Decimal(-withdrawal)/100)}]}
    return {'ledger':events,'valuation_checkpoints':points},flows


def test_full_redemption_does_not_reset_unit_nav_or_emit_infinite_strict_return():
    report, flows = cash_withdrawal_report()
    result = evaluate_portfolio(report, flow_version=flows)
    assert result['status'] == 'UNAVAILABLE'
    assert result['total_return'] is None and result['max_drawdown'] is None
    assert not result['strict_drawdown_eligible']
    assert result['final_nav_cny'] == '0.00'


def test_profitable_account_can_fund_withdrawal_that_cash_baseline_cannot():
    report, flows = cash_withdrawal_report(proceeds=2000000,withdrawal=1500000)
    result = evaluate_portfolio(report, flow_version=flows)
    assert result['status'] == 'EXACT' and Decimal(result['total_return']) == 1
    assert result['final_nav_cny'] == '5000.00'
    assert result['baselines']['cash']['status'] == 'UNAVAILABLE'
    assert result['baselines']['cash']['final_nav_cny'] is None
    assert not result['baselines']['cash']['comparison_eligible']


def test_two_explicit_targets_buy_dividend_grant_then_partial_sell_match_precomputed_final_assets():
    from datetime import date, timedelta
    from tests.test_portfolio_engine import fixture
    from apps.api.portfolio_engine import build_target, simulate_target
    original_args, actions, flows = setup()
    original_target, first = execute(original_args, actions, flows)
    before = copy.deepcopy(first)
    end = first['nav'][-1]
    assert end['cash_cny'] == '2000.00' and end['positions'][0]['total_qty'] == 1250
    assert end['positions'][0]['sellable_qty'] == 1250
    symbols = ['SH.600000', 'SH.600036']
    args = list(fixture('2000.00', symbols, ['8.00', '1000.00']))
    args[0]['decision_time'] = '2025-01-13T16:00:00+08:00'
    args[1]['valid_until'] = '2025-01-15T16:00:00+08:00'
    args[2].update(as_of=args[0]['decision_time'], lots=[{'lot_id':'settled-prior-report-lot','symbol':symbols[0], 'quantity':1250, 'sellable_quantity':1250, 'frozen_quantity':0, 'acquired_date':'2025-01-09','reference_cost_cny':'12005.00'}])
    args[4]['coverage_end'] = '2025-01-15'
    args[5]['rules'][0]['effective_to'] = '2025-01-16'
    for offset in range(7):
        d = date(2025,1,9)+timedelta(days=offset); day=d.isoformat()
        for exchange in ['SH','SZ']:
            args[4]['calendar'].append({'exchange':exchange,'date':day,'is_open':d.weekday()<5,'available_at':'2025-01-01T00:00:00+08:00','reason':'explicit synthetic'})
        if d.weekday()<5:
            for symbol, price in zip(symbols, ['8.00','1000.00']):
                args[3].append({'symbol':symbol,'date':day,'open':price,'close':price,'high':price,'low':price,'volume':100000,'available_at':day+'T15:05:00+08:00','trade_status':'TRADING','company_action':'NONE','limit_up_price':str(Decimal(price)*2),'limit_down_price':str(Decimal(price)/2)})
    # A second registered target from the settled account; no mutation/re-execution of the first.
    av={'id':'post-settlement-coverage','version':1,'source_version':'independent-post-settlement','synthetic':True,'available_at':'2025-01-01T00:00:00+08:00','coverage':[{'symbol':s,'coverage_start':'2025-01-13','coverage_end':'2025-01-15','status':'COMPLETE'} for s in symbols],'actions':[]}
    fv={'id':'post-settlement-flows','version':1,'synthetic':True,'coverage_start':'2025-01-13','coverage_end':'2025-01-15','completeness':'COMPLETE','valuation_policy':'EXACT_SESSION_CLOSE','flows':[]}
    target=build_target(*args,action_version=av,flow_version=fv)
    final=simulate_target(target,args[3],args[4],args[5],'2025-01-14',action_version=av,flow_version=fv)
    assert [(f['side'],f['quantity']) for f in final['fills']] == [('SELL',500)]
    assert final['fills'][0]['fee_cny'] == '7.00'
    assert final['nav'][-1]['cash_cny'] == '5993.00'
    assert final['nav'][-1]['positions'][0]['total_qty'] == 750
    assert final['nav'][-1]['nav_cny'] == '11993.00'
    assert Decimal(first['metrics']['total_fees_cny'])+Decimal(final['metrics']['total_fees_cny']) == 12
    assert first == before and target['portfolio_id'] != original_target['portfolio_id']
