"""Independent hand-derived period returns and observation-only governance."""
from copy import deepcopy
from decimal import Decimal as D
import pytest
from apps.api.report_analysis import aggregate, benchmark_view, fee_neutral_points
from apps.api.portfolio_evaluation import evaluate_portfolio
from test_cont43_independent_positions import ledger_fixture
from test_cont42_report_governance import prepared
from test_portfolio_research import ok, post


def test_fee_neutral_flow_timing_hand_calculation():
    report,flows=ledger_fixture([(1,1000,1000,1000),(-1,1000,1000,1000)],initial_cash=100000,deposit=100000)
    ev=evaluate_portfolio(report,flow_version=flows)
    dates=['2024-01-02','2024-01-03']
    after=aggregate(ev['unit_nav_points'],dates,exact=True,definition='golden')
    expected=D(990)/1000*D(1980)/1990-1
    assert abs(D(after['total_return'])-expected)<D('1e-26')
    before=aggregate(fee_neutral_points(report,ev),dates,exact=True,definition='golden')
    assert D(before['total_return'])==0
    assert D(before['daily'][-1]['confirmed_fee_tax_addback_cny'])==20


@pytest.mark.parametrize('mutation',['missing','duplicate','wrong_axis','nonexact','unknown'])
def test_incomplete_axis_or_unknown_is_not_zero(mutation):
    dates=['2024-01-02','2024-01-03','2024-01-04']
    points=[{'date':d,'daily_return':'0'} for d in dates];exact=True
    if mutation=='missing':points.pop()
    if mutation=='duplicate':points.append(points[-1])
    if mutation=='wrong_axis':points[1]['date']='2024-01-05'
    if mutation=='nonexact':exact=False
    if mutation=='unknown':points[1]['daily_return']=None
    result=aggregate(points,dates,exact=exact,definition='golden')
    assert result['status']=='UNKNOWN' and result['total_return'] is None and result['max_drawdown'] is None


def reference():
    dates=['2024-01-02','2024-01-03','2024-01-04']
    rows=[{'date':d,'daily_return':r,'available_at':d+'T15:00:00+08:00'} for d,r in zip(dates,['0','.02','0'])]
    ref={'content':{'synthetic':False,'return_kind':'PRICE_RETURN','observations':rows},'content_sha256':'a'*64}
    return dates,{'analysis_context':{'benchmark':ref}}, {'benchmark_mode':'EXTERNAL_REFERENCE','benchmark_id':'ref','valuation_cutoff':'16:00:00'}


def test_reference_ratio_and_difference_distinct_without_authority_upgrade():
    dates,source,policy=reference()
    value=benchmark_view({},policy,source,dates,{'total_return':'.10'},None,'AFTER_COST')
    assert D(value['excess_return_difference'])==D('.08')
    assert abs(D(value['excess_return_ratio'])-D(4)/51)<D('1e-27')
    assert value['qualification_status']=='UNKNOWN' and value['promotion_eligible'] is False
    assert value['return_kind']=='PRICE_RETURN'


@pytest.mark.parametrize('bad',['late','missing','unknown_mode'])
def test_reference_missing_or_late_cannot_be_zero_benchmark(bad):
    dates,source,policy=reference()
    if bad=='late':source['analysis_context']['benchmark']['content']['observations'][0]['available_at']='2024-01-02T16:00:01+08:00'
    if bad=='missing':source['analysis_context']['benchmark']['content']['observations'].pop()
    if bad=='unknown_mode':policy['benchmark_mode']='UNKNOWN'
    value=benchmark_view({},policy,source,dates,{'total_return':'.1'},None,'AFTER_COST')
    assert value['status']=='UNKNOWN' and value['return'] is None and value['excess_return_ratio'] is None


def test_monthly_append_cas_permissions_and_report_immutability(client,app):
    _,_,_,body=prepared(client,app);body={**body,'period':'MONTHLY'}
    preview=ok(client,'/research-reports/preview',body)
    item=ok(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
    original=deepcopy(item['content']);path='/research-reports/'+item['id']+'/monthly-reviews'
    payload={'expected_head_sha256':None,'assessment':'RESEARCH_FOLLOWUP','findings':'Independent synthetic result remains unqualified','next_actions':'Inspect existing evidence only','reason':'Manual observation without promotion'}
    rejected=post(client,path,payload,app=app,role='viewer')
    assert rejected.status_code==403
    assert client.get('/api/v1'+path).json()['items']==[]
    first=ok(client,path,payload)
    assert first['promotion_authorized'] is False
    stale=post(client,path,{**payload,'reason':'Concurrent stale observation'})
    assert stale.status_code==409 and stale.json()['error']['code']=='MONTHLY_REVIEW_CHANGED'
    second=ok(client,path,{**payload,'expected_head_sha256':first['head_sha256'],'assessment':'OBSERVATION_ONLY'})
    assert len(second['items'])==2
    for key in ('id','content','content_sha256'):
        assert second['items'][0][key]==first['items'][0][key]
    assert second['promotion_authorized'] is False
    assert client.get('/api/v1/research-reports/'+item['id']).json()['content']==original
    assert original['analysis']['monthly_governance']['promotion_authorized'] is False


def cutoff_report_fixture():
    from apps.api.research_report_governance import ResearchReportPolicy
    from test_cont42_report_governance import POLICY
    report,flows=ledger_fixture()
    for row in report['nav']:row.update(valuation_status='CURRENT',stale_symbols=[])
    report['orders']=[{'order_id':'o4','symbol':'SH.600000','side':'SELL','status':'FILLED','filled_quantity':200,
        'cancelled_quantity':123,'fees_cny':'999.00','blocks':[{'date':'2024-01-04','reason':'OBSERVED'},{'date':'2024-01-05','reason':'FUTURE'}]},
        {'order_id':'o5','symbol':'SH.600000','side':'SELL','status':'CANCELLED','blocks':[]}]
    source={'development_report_id':'development','synthetic':True,'expected_sessions':['2024-01-02','2024-01-03','2024-01-04','2024-01-05'],
        'plan_id':'plan','plan_sha256':'a'*64,'development_report_sha256':'b'*64,'policy_id':'policy','policy_head_sha256':'c'*64}
    args=({'candidate':{'report':report,'evaluation':evaluate_portfolio(report,flow_version=flows)}},
        ResearchReportPolicy(**POLICY).model_dump(mode='json'),
        {'arm':'candidate','plan_id':'plan','period':'DAILY','period_date':'2024-01-04'},source,flows)
    return args


def test_daily_orders_use_observed_prefix_not_terminal_order_state():
    from apps.api.research_report_governance import build_research_report
    args=cutoff_report_fixture();before=deepcopy(args)
    content=build_research_report(*args)['content']
    row=content['daily_records'][0];orders=row['orders']
    assert len(orders)==1 and orders[0]['order_id']=='o4'
    assert orders[0]['observed_filled_quantity']==150 and D(orders[0]['observed_fees_cny'])==3
    assert orders[0]['blocks']==[{'date':'2024-01-04','reason':'OBSERVED'}]
    assert 'cancelled_quantity' not in orders[0] and '999' not in str(orders)
    assert orders[0]['status']=='UNKNOWN_HISTORICAL_ORDER_STATE_WITHOUT_COMPLETE_CANCELLATION_TIMELINE'
    assert args==before


@pytest.mark.parametrize('time_value',['2024-01-06T00:00:00+08:00','not-a-timestamp'])
def test_cutoff_excluded_snapshot_never_regains_order_evidence(monkeypatch,time_value):
    import apps.api.research_report_governance as governance
    original=governance.build_period_report
    def late_source(records,*args,**kwargs):
        records=deepcopy(records)
        for record in records:record['completed_at']=time_value
        return original(records,*args,**kwargs)
    monkeypatch.setattr(governance,'build_period_report',late_source)
    content=governance.build_research_report(*cutoff_report_fixture())['content']
    row=content['daily_records'][0]
    assert set(row['exclusion_reasons']) & {'RESULT_AFTER_REPORT_CUTOFF','SOURCE_TIME_INVALID'}
    assert row['orders']==[] and row['fills']==[] and row['ledger']==[] and row['nav'] is None
