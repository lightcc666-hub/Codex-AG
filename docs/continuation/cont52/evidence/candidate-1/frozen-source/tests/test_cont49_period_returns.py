"""Independent rational goldens; no app, database or market authority fixture."""
from copy import deepcopy
from datetime import date, timedelta
import pytest
from apps.api.ledger_period_returns import evaluate_checkpoint_series


def protocol(days=None):
    days = days or ['2026-09-29', '2026-09-30', '2026-10-01', '2026-10-02']
    return dict(account_id='local', protocol_sha256='a'*64, session_dates=days,
                baseline_session=days[0], timezone='Asia/Shanghai', drawdown_sampling='SESSION_END',
                approximation_policy='NONE', flow_completeness='COMPLETE')


def point(pid, day, cash, seq, kind='SESSION_END', fid=None, flow=0):
    return dict(id=pid, kind=kind, account_id='local', protocol_sha256='a'*64, session=day,
                business_time=day+'T15:00:00+08:00', event_sequence=seq, event_head=f'{seq:064x}',
                mark_set_hash='b'*64, flow_event_id=fid, external_flow_cents=flow,
                cash_cents=cash, positions=[], share_rights=[], cash_receivables_cents=0,
                liabilities_cents=0, valuation_status='CURRENT', flow_kind='CASH' if fid else None)


def golden():
    days=protocol()['session_dates']
    return [point('b',days[0],10000,1,'INITIAL'),
            point('p1',days[1],11000,2,'FLOW_PRE','f1'),
            point('q1',days[1],16000,3,'FLOW_POST','f1',5000),
            point('e1',days[1],16000,3),
            point('p2',days[2],14400,4,'FLOW_PRE','f2'),
            point('q2',days[2],10000,5,'FLOW_POST','f2',-4400),
            point('e2',days[2],10000,5),point('e3',days[3],11000,6)]


def test_independent_cross_month_golden_not_sum_or_reset_peak():
    r=evaluate_checkpoint_series(protocol(),golden())
    assert r['total_return']=='0.089000000000'
    assert r['maximum_drawdown']=='0.100000000000'
    assert [x['return'] for x in r['periods']['monthly']]==['0.100000000000','-0.010000000000']
    assert r['daily'][1]['drawdown']=='0.100000000000'
    assert r['daily'][2]['factor_numerator']=='11'
    assert r['daily'][2]['factor_denominator']=='10'
    assert r['authority']=='UNTRUSTED_CALCULATION_INPUT'
    assert not any(r[k] for k in ['accounting_verified','strict_drawdown_input_eligible','promotion_approved','current_authority_restored'])


def test_same_time_two_flows_are_not_netted_or_return():
    p=protocol();a,b=p['session_dates'][:2]
    pts=[point('b',a,10000,1,'INITIAL'),point('p',b,10000,1,'FLOW_PRE','in'),
         point('q',b,15000,2,'FLOW_POST','in',5000),point('r',b,15000,2,'FLOW_PRE','out'),
         point('s',b,13000,3,'FLOW_POST','out',-2000),point('end',b,13000,3)]
    r=evaluate_checkpoint_series(p,pts)
    assert r['observed_flow_count']==2
    assert r['total_return']==r['maximum_drawdown']=='0.000000000000'


def test_zero_nav_is_not_skipped_or_rebased():
    p=protocol();a,b=p['session_dates'][:2]
    pts=[point('b',a,10000,1,'INITIAL'),point('p',b,10000,1,'FLOW_PRE','out'),
         point('q',b,0,2,'FLOW_POST','out',-10000),point('r',b,0,2,'FLOW_PRE','in'),
         point('s',b,10000,3,'FLOW_POST','in',10000),point('e',b,10000,3)]
    r=evaluate_checkpoint_series(p,pts)
    assert r['total_return'] is None and 'NONPOSITIVE_NAV' in r['unknown_reasons']


def test_dividend_and_liability_settlement_not_double_charged():
    p=protocol();pts=[]
    for n,day in enumerate(p['session_dates']):
        x=point(str(n),day,0 if n<2 else 1000 if n==2 else 800,n+1,'INITIAL' if n==0 else 'SESSION_END')
        x['positions']=[dict(symbol='SH.600000',quantity=10,price_cents=1000 if n==0 else 900)]
        x['cash_receivables_cents']=1000 if n==1 else 0
        x['liabilities_cents']=200 if n in (1,2) else 0
        pts.append(x)
    r=evaluate_checkpoint_series(p,pts)
    assert [d['return'] for d in r['daily']]==['-0.020000000000','0.000000000000','0.000000000000']


@pytest.mark.parametrize('quality,policy,status',[('STALE','NONE','UNAVAILABLE'),('STALE','APPROXIMATE_PREVIOUS_CLOSE','APPROXIMATE'),('MISSING','APPROXIMATE_PREVIOUS_CLOSE','UNAVAILABLE')])
def test_quality_never_implies_market_qualification(quality,policy,status):
    pts=golden();pts[-1]['valuation_status']=quality;p=protocol();p['approximation_policy']=policy
    r=evaluate_checkpoint_series(p,pts)
    assert r['calculation_status']==status
    assert not r['strict_drawdown_input_eligible']


def test_missing_price_is_not_zero():
    pts=golden();pts[-1]['positions']=[dict(symbol='SH.600000',quantity=1,price_cents=None)]
    r=evaluate_checkpoint_series(protocol(),pts)
    assert r['total_return'] is None and 'VALUATION_MISSING' in r['unknown_reasons']


def test_flat_forty_sessions_then_gap_unknown():
    days=[str(date(2026,1,1)+timedelta(days=i)) for i in range(41)]
    pts=[point(str(i),d,10000,1,'INITIAL' if i==0 else 'SESSION_END') for i,d in enumerate(days)]
    r=evaluate_checkpoint_series(protocol(days),pts)
    assert len(r['daily'])==40 and r['total_return']=='0.000000000000'
    del pts[20]
    r=evaluate_checkpoint_series(protocol(days),pts)
    assert r['total_return'] is None and 'DECLARED_SESSION_MISSING' in r['unknown_reasons']


def test_large_valid_unit_does_not_overflow_decimal_display():
    p=protocol();pts=[point('base',p['session_dates'][0],1,1,'INITIAL')]
    for i,day in enumerate(p['session_dates'][1:],1):
        pts.extend([point(f'p{i}',day,10**20,2*i,'FLOW_PRE',f'f{i}'),
                    point(f'q{i}',day,1,2*i+1,'FLOW_POST',f'f{i}',-(10**20-1)),
                    point(f'e{i}',day,1,2*i+1)])
    r=evaluate_checkpoint_series(p,pts)
    assert r['total_return']==str(10**60-1)+'.000000000000'
    assert r['maximum_drawdown']=='0.000000000000'


@pytest.mark.parametrize('mutation',[
    lambda p:p[2].update(cash_cents=16001),
    lambda p:p[2].update(liabilities_cents=1),
    lambda p:p[2].update(mark_set_hash='c'*64),
    lambda p:p[2].update(event_sequence=2,event_head=f'{2:064x}'),
    lambda p:p[2].update(flow_kind='IN_KIND'),
    lambda p:p[2].update(account_id='other'),
    lambda p:p[2].update(cash_cents=True),
    lambda p:p[2].update(nav_cents=16000),
    lambda p:p[2].update(business_time='2026-09-30T15:01:00+08:00'),
    lambda p:p.pop(1),
    lambda p:p[4].update(flow_event_id='f1'),
])
def test_reject_malformed_or_tampered_pairs(mutation):
    pts=deepcopy(golden());mutation(pts)
    with pytest.raises(ValueError): evaluate_checkpoint_series(protocol(),pts)
