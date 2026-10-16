"""Pre-registered cash/share golden, independently constructed from integer events."""
from copy import deepcopy
from decimal import Decimal as D
import pytest
from fastapi import HTTPException


def cash_dividend_golden(*, withholding=0):
    symbol='SH.600000'; cash=1000000; qty=0; receivable=0
    ledger=[]; points=[]; fills=[]
    def event(kind, day, *, cash_delta=0, quantity=0, receivable_delta=0, **extra):
        nonlocal cash,qty,receivable
        cash+=cash_delta;qty+=quantity;receivable+=receivable_delta
        row=dict(event_id=f'e{len(ledger)}',event_type=kind,date=day,symbol=symbol,
            cash_delta_cents=cash_delta,quantity_delta=quantity,receivable_cash_delta_cents=receivable_delta,
            fee_components_cents={},**extra)
        ledger.append(row);return row
    # Initial event must establish the starting cash, rather than increment it twice.
    cash=0;event('INITIAL_CASH','2024-01-01',cash_delta=1000000)
    def point(kind,day,mark,flow=False):
        points.append(dict(checkpoint_type=kind,date=day,as_of=day+'T16:00:00+08:00',
            ledger_event_count=len(ledger),cash_cents=cash,receivable_cash_cents=receivable,
            positions=[dict(symbol=symbol,quantity=qty,mark_cents=mark)],receivable_shares={},
            nav_cents=cash+qty*mark+receivable,valuation_status='CURRENT',
            flow_id='deposit' if flow else None,external_flow_cents=100000 if flow else 0))
    def fill(day,side,quantity,price,fee):
        sign=1 if side=='BUY' else -1; order=side.lower()
        e=event('SIMULATED_FILL',day,cash_delta=-sign*quantity*price-fee,quantity=sign*quantity,order_id=order)
        e['fee_components_cents']={'commission':fee}
        fills.append(dict(fill_id='f'+str(len(fills)),ledger_event_id=e['event_id'],date=day,symbol=symbol,
            order_id=order,side=side,quantity=quantity,price_cny=str(D(price)/100),
            notional_cny=str(D(price*quantity)/100),fee_cny=str(D(fee)/100),fee_components={'commission':str(D(fee)/100)}))
    point('INITIAL','2024-01-01',1000)
    fill('2024-01-02','BUY',100,1000,200)
    event('ACTION_RECORD','2024-01-02',action_id='div',source_event_key='div:RECORD',entitlement_quantity=100)
    point('SESSION_PRE_FLOW','2024-01-02',1000);point('SESSION_END','2024-01-02',1000)
    event('ACTION_EX_CASH','2024-01-03',receivable_delta=5000-withholding,action_id='div',source_event_key='div:EX',gross_dividend_cents=5000,withholding_cents=withholding)
    point('SESSION_PRE_FLOW','2024-01-03',1100)
    event('EXTERNAL_FLOW','2024-01-03',cash_delta=100000,flow_id='deposit',external_flow_cents=100000)
    point('FLOW_POST','2024-01-03',1100,True);point('SESSION_END','2024-01-03',1100)
    event('ACTION_PAY','2024-01-04',cash_delta=5000-withholding,receivable_delta=-(5000-withholding),action_id='div',source_event_key='div:PAY')
    fill('2024-01-04','SELL',40,1200,300)
    point('SESSION_PRE_FLOW','2024-01-04',1200);point('SESSION_END','2024-01-04',1200)
    report={'action_coverage':'COMPLETE','ledger':ledger,'valuation_checkpoints':points,'fills':fills}
    flows={'completeness':'COMPLETE','valuation_policy':'EXACT_SESSION_CLOSE','flows':[{'flow_id':'deposit','business_time':'2024-01-03T16:00:00+08:00','amount_cny':'1000.00'}]}
    return report,flows


def evaluate(report,flows):
    from apps.api.ledger_attribution import evaluate_ledger_attribution
    return evaluate_ledger_attribution(report,flow_version=flows)


@pytest.mark.parametrize('tax',[0,1000])
def test_explicit_price_dividend_payment_external_flow_bridge(tax):
    report,flows=cash_dividend_golden(withholding=tax);before=deepcopy(report)
    result=evaluate(report,flows); t=result['totals']; c=t['components_cny']
    assert result['status']=='EXACT'
    assert D(t['nav_change_cny'])==D(1245)-D(tax)/100
    assert D(t['net_external_flow_cny'])==1000
    assert {k:D(v) for k,v in c.items()}==dict(security_price_pnl=D(200),corporate_action_income=D(50),
        corporate_share_value=D(0),transaction_fees=D(-5),dividend_withholding=-D(tax)/100)
    assert D(t['reconciliation_residual_cny'])==0
    days={v['date']:v for v in result['daily']}
    assert D(days['2024-01-03']['components_cny']['security_price_pnl'])==100
    assert D(days['2024-01-04']['components_cny']['security_price_pnl'])==100
    assert D(days['2024-01-04']['components_cny']['corporate_action_income'])==0
    assert report==before


@pytest.mark.parametrize('case',['nav_cent','cash_cent','receivable_cent','duplicate_fill','orphan_fill','fee_component','fill_quantity','fill_side','tail_event','wrong_pay_action'])
def test_forged_legs_do_not_reconcile_by_inventing_price(case):
    report,flows=cash_dividend_golden()
    if case=='nav_cent':report['valuation_checkpoints'][-1]['nav_cents']+=1
    if case=='cash_cent':report['valuation_checkpoints'][-1]['cash_cents']+=1
    if case=='receivable_cent':report['valuation_checkpoints'][-1]['receivable_cash_cents']+=1
    if case=='duplicate_fill':report['fills'].append(deepcopy(report['fills'][0]))
    if case=='orphan_fill':report['fills'][0]['ledger_event_id']='missing'
    if case=='fee_component':report['fills'][0]['fee_components']={'tax':'2.00'}
    if case=='fill_quantity':report['fills'][0]['quantity']=99
    if case=='fill_side':report['fills'][0]['side']='SELL'
    if case=='tail_event':report['ledger'].append(dict(event_id='tail',event_type='UNKNOWN',cash_delta_cents=0,quantity_delta=0))
    if case=='wrong_pay_action':next(v for v in report['ledger'] if v['event_type']=='ACTION_PAY')['action_id']='other'
    with pytest.raises(HTTPException) as exc:evaluate(report,flows)
    assert exc.value.status_code==422
    assert exc.value.detail['code'] in {'ATTRIBUTION_LEDGER_INVALID','EVALUATION_LEDGER_INVALID'}


@pytest.mark.parametrize('case',['stale','unknown_flows','unknown_event'])
def test_unknown_is_not_exact_zero_price(case):
    report,flows=cash_dividend_golden()
    if case=='stale':report['valuation_checkpoints'][-1]['valuation_status']='STALE'
    if case=='unknown_flows':flows['completeness']='UNKNOWN'
    if case=='unknown_event':
        report['ledger'].append(dict(event_id='unknown',event_type='UNSUPPORTED_ZERO_EVENT',date='2024-01-04',cash_delta_cents=0,quantity_delta=0))
        report['valuation_checkpoints'][-1]['ledger_event_count']+=1
    result=evaluate(report,flows)
    assert result['status']=='UNKNOWN' and result['reasons']
    assert any(v is None for v in result['totals']['components_cny'].values())


def share_entitlement_golden():
    """100 owned ->100 owned+100 receivable ->200 owned; mark10 ->5 ->6."""
    s='SH.600000'
    events=[dict(event_id='cash',event_type='INITIAL_CASH',date='2024-01-01',cash_delta_cents=900000,quantity_delta=0),
            dict(event_id='shares',event_type='INITIAL_POSITION',date='2024-01-01',symbol=s,cash_delta_cents=0,quantity_delta=100)]
    points=[]
    def cp(kind,day,qty,rec,mark):
        points.append(dict(checkpoint_type=kind,date=day,as_of=day+'T16:00:00+08:00',ledger_event_count=len(events),
            cash_cents=900000,receivable_cash_cents=0,positions=[dict(symbol=s,quantity=qty,mark_cents=mark)],
            receivable_shares={s:rec} if rec else {},nav_cents=900000+(qty+rec)*mark,valuation_status='CURRENT',flow_id=None,external_flow_cents=0))
    cp('INITIAL','2024-01-01',100,0,1000)
    # Real engine records initial-date entitlements AFTER INITIAL checkpoint.
    events.append(dict(event_id='record',event_type='ACTION_RECORD',date='2024-01-01',symbol=s,cash_delta_cents=0,quantity_delta=0,action_id='bonus',source_event_key='bonus:RECORD',entitlement_quantity=100))
    events.append(dict(event_id='ex',event_type='ACTION_EX_SHARES',date='2024-01-02',symbol=s,cash_delta_cents=0,quantity_delta=0,receivable_share_delta={s:100},action_id='bonus',source_event_key='bonus:EX'))
    cp('SESSION_PRE_FLOW','2024-01-02',100,100,500);cp('SESSION_END','2024-01-02',100,100,500)
    events.append(dict(event_id='credit',event_type='ACTION_SHARE_CREDIT',date='2024-01-03',symbol=s,cash_delta_cents=0,quantity_delta=100,receivable_share_delta={s:-100},action_id='bonus',source_event_key='bonus:CREDIT'))
    cp('SESSION_PRE_FLOW','2024-01-03',200,0,600);cp('SESSION_END','2024-01-03',200,0,600)
    return {'action_coverage':'COMPLETE','ledger':events,'valuation_checkpoints':points,'fills':[]},{'completeness':'COMPLETE','valuation_policy':'EXACT_SESSION_CLOSE','flows':[]}


def test_initial_record_and_receivable_share_credit_do_not_duplicate_value():
    report,flows=share_entitlement_golden();result=evaluate(report,flows)
    assert result['status']=='EXACT'
    rows=result['daily'];assert len(rows)==2
    assert D(rows[0]['components_cny']['security_price_pnl'])==-500
    assert D(rows[0]['components_cny']['corporate_share_value'])==500
    assert D(rows[0]['nav_change_cny'])==0
    assert D(rows[1]['components_cny']['security_price_pnl'])==200
    assert D(rows[1]['components_cny']['corporate_share_value'])==0
    assert D(result['totals']['nav_change_cny'])==200


@pytest.mark.parametrize('case',['wrong_record_quantity','wrong_record_symbol'])
def test_entitlement_cannot_borrow_another_holding_record(case):
    report,flows=cash_dividend_golden()
    record=next(v for v in report['ledger'] if v['event_type']=='ACTION_RECORD')
    if case=='wrong_record_quantity':record['entitlement_quantity']=99
    else:
        record['symbol']='SZ.000001'
        for point in report['valuation_checkpoints']:
            point['positions'].append(dict(symbol='SZ.000001',quantity=0,mark_cents=1000))
    with pytest.raises(HTTPException) as exc:evaluate(report,flows)
    assert exc.value.status_code==422 and exc.value.detail['code']=='ATTRIBUTION_LEDGER_INVALID'


def test_future_entitlement_record_cannot_authorize_past_ex_date():
    report,flows=cash_dividend_golden()
    next(v for v in report['ledger'] if v['event_type']=='ACTION_RECORD')['date']='2030-01-01'
    with pytest.raises(HTTPException) as exc:evaluate(report,flows)
    assert exc.value.status_code==422 and exc.value.detail['code']=='ATTRIBUTION_LEDGER_INVALID'
