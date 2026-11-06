"""Independent small financial oracles; no genuine market data or services."""
from copy import deepcopy
from decimal import Decimal as D
import math,json
import pytest
from apps.api.quant import ExperimentInput,simulate,evaluate_curve
from apps.api.core import digest
from test_user_history import history_inputs,run

DAYS=['2025-01-02','2025-01-03','2025-01-06','2025-01-07','2025-01-08','2025-01-09']
def cfg(**kw):
    defaults=dict(name='independent hand calculation',dataset_id='artificial',strategy='equal_weight',initial_cash='10000.00',holding_days=1,
        stop_loss='0',commission_rate='0',minimum_commission='0',stamp_tax='0',slippage_bps='0',max_participation='0.1',top_n=1)
    return ExperimentInput(**{**defaults,**kw}).model_dump()
def rows(n=6):
    return [dict(symbol='SH.600000',date=d,open='10',high='10',low='10',close='10',volume=100000,
        available_at=d+'T16:00:00+08:00',revision=1,trade_status='TRADING',company_action='NONE',price_type='raw',
        limit_up_price='20',limit_down_price='1') for d in DAYS[:n]]


def test_partial_sell_halt_limit_down_and_retry_hand_cash():
    bars=rows();bars[1]['volume']=3000;bars[2]['volume']=1000
    bars[3].update(trade_status='SUSPENDED',volume=0);bars[4]['limit_down_price']='10';bars[5]['volume']=2000
    result=simulate(bars,cfg(),False,DAYS)
    assert [(t['date'],t['side'],t['quantity'],t['cash_after']) for t in result['trades']]==[
        (DAYS[1],'BUY',300,'7000.00'),(DAYS[2],'SELL',100,'8000.00'),(DAYS[5],'SELL',200,'10000.00')]
    assert all(p['equity']=='10000.00' for p in result['equity_curve'])
    assert any(e['date']==DAYS[3] and e['reason']=='SUSPENDED_OR_NO_VOLUME' for e in result['blocked_events'])
    assert any(e['date']==DAYS[4] and e['reason']=='LIMIT_DOWN' for e in result['blocked_events'])


def test_close_stop_loss_cannot_sell_on_entry_day():
    bars=rows(3);bars[1].update(close='5',low='5');bars[2].update(open='5',close='5',high='5',low='5')
    result=simulate(bars,cfg(holding_days=20,stop_loss='0.1'),False,DAYS[:3])
    assert [(t['date'],t['side']) for t in result['trades']]==[(DAYS[1],'BUY'),(DAYS[2],'SELL')]
    assert result['metrics']['final_equity']=='5000.00' and result['metrics']['max_drawdown']=='0.50000000'


def test_limit_up_skips_fill_and_cash_is_not_spent():
    bars=rows(3);bars[1]['limit_up_price']='10'
    result=simulate(bars,cfg(holding_days=10),False,DAYS[:3])
    assert result['equity_curve'][1]['cash']=='10000.00'
    assert result['trades'][0]['date']==DAYS[2] and result['trades'][0]['decision_date']==DAYS[1]


def test_metrics_have_independent_small_oracle():
    curve=[{'equity':str(v)} for v in [1000,1200,900,990]]
    metrics=evaluate_curve(curve,'1000',[{'notional':'400','fee':'7.50'}],252)
    daily=[0,.2,-.25,.1];mean=.0125;variance=sum((v-mean)**2 for v in daily)/3
    assert metrics['final_equity']=='990.00' and metrics['total_return']=='-0.01000000'
    assert metrics['max_drawdown']=='0.25000000' and curve[-1]['drawdown']=='0.17500000'
    assert metrics['win_rate']=='0.50000000' and metrics['annualized_return'] is None
    assert float(metrics['annualized_volatility'])==pytest.approx(math.sqrt(variance*252),abs=1e-8)
    assert float(metrics['turnover'])==pytest.approx(400/(2*1022.5),abs=1e-8)
    assert metrics['total_fees']=='7.50'


def test_revision_after_last_decision_never_changes_any_results():
    bars=rows(3);original=deepcopy(bars);baseline=simulate(bars,cfg(),False,DAYS[:3])
    late={**bars[0],'revision':2,'close':'19','high':'19','available_at':'2025-02-01T16:00:00+08:00'}
    assert simulate(bars+[late],cfg(),False,DAYS[:3])==baseline
    assert bars==original


def test_risk_warning_boolean_blocks_pending_buy():
    bars=rows(3);bars[1]['risk_warning']=True
    result=simulate(bars,cfg(),False,DAYS[:3])
    assert not any(t['date']==DAYS[1] and t['side']=='BUY' for t in result['trades'])

@pytest.mark.parametrize('field,value',[('limit_up_price','0.02'),('limit_down_price','100')])
def test_history_rejects_ohlc_outside_declared_limits(field,value):
    values,rights=history_inputs();bars=json.loads(values[0]);bars[0][field]=value
    values[0]=json.dumps(bars).encode();values[3]['sample_sha256']=digest(values[0])
    with pytest.raises(ValueError,match='HISTORICAL_PRICES_OUTSIDE_LIMITS'):run(values,rights)


def test_sell_cost_exceeding_proceeds_never_creates_negative_cash():
    bars=rows(3);bars[2].update(open='0.01',high='0.01',low='0.01',close='0.01',limit_down_price='0.001')
    result=simulate(bars,cfg(initial_cash='1005.00',minimum_commission='5'),False,DAYS[:3])
    assert [(t['side'],t['quantity'],t['cash_after']) for t in result['trades']]==[('BUY',100,'0.00')]
    assert result['equity_curve'][-1]['cash']=='0.00' and result['equity_curve'][-1]['equity']=='1.00'
    assert any(e['reason']=='INSUFFICIENT_CASH_FOR_SELL_COST' for e in result['blocked_events'])
    assert result['pending_intents'][0]['side']=='SELL'
