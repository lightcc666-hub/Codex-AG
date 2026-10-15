"""Single-portfolio transaction diagnostics reuse the independent comparison evaluator."""
from decimal import Decimal
from fastapi import HTTPException
from .core import digest
from .comparison_evaluation import arm_metrics, VERSION as EVALUATOR_VERSION
from .portfolio_engine import cents, money

VERSION='portfolio-transaction-metrics-v1'
DEFINITIONS={
 'turnover':'SUM_SESSION_BUY_PLUS_SELL_NOTIONAL_OVER_PRIOR_SESSION_POST_FLOW_NAV_NO_HALF_FACTOR',
 'cost_to_initial_nav':'LEDGER_TRANSACTION_FEES_OVER_INITIAL_NAV_NOT_COUNTERFACTUAL_RETURN_DRAG',
 'cost_to_traded_notional':'LEDGER_TRANSACTION_FEES_OVER_BUY_PLUS_SELL_NOTIONAL',
 'fill_ratio':'FILLED_SHARES_OVER_ALL_REGISTERED_ORDER_SHARES_INCLUDING_CANCELLED_NOT_PROBABILITY',
 'concentration_max':'MAX_SESSION_END_SINGLE_SECURITY_INCLUDING_RECEIVABLE_SHARES_MARKET_VALUE_OVER_NAV',
 'cash_share_mean':'ARITHMETIC_MEAN_SESSION_END_CASH_INCLUDING_FROZEN_OVER_NAV_NOT_AVAILABLE_CASH',
 'fees_cny':'CONFIRMED_LEDGER_TRANSACTION_FEES_CNY_SLIPPAGE_ALREADY_IN_FILL_PRICE',
 'traded_notional_cny':'SUM_BUY_AND_SELL_FILL_NOTIONAL_CNY',
 'order_count':'ALL_UNIQUE_REGISTERED_LOGICAL_ORDERS_INCLUDING_CANCELLED_OR_UNFILLED',
 'executed_order_count':'UNIQUE_ORDERS_WITH_AT_LEAST_ONE_VALID_FILL',
 'fill_count':'UNIQUE_FILL_FACTS_NOT_SHARES_OR_ROUND_TRIPS',
 'round_trip_count':'UNAVAILABLE_NO_COMPLETE_POSITION_CYCLE_MATCHING_CONTRACT',
 'win_rate':'UNAVAILABLE_NO_COMPLETE_POSITION_CYCLE_SAMPLE_INCLUDING_OPEN_INITIAL_POSITIONS',
}
WARNINGS=['研究合成/导入事实的账本核验不证明真实市场策略有效。',
          '滑点已体现在成交价；费用占比不是反事实收益损失，不再次扣除滑点。',
          '容量只基于固定日线成交量和参与率，不能证明开盘流动性或实际可退出报价。',
          '外部API费用与历史总资源成本不包含在交易费用比例中；其UNKNOWN状态保持独立。']


def invalid(message):
    raise HTTPException(409,{'code':'PORTFOLIO_TRANSACTION_INTEGRITY','message':message})


def _integer(value,positive=False):
    if type(value) is not int or value<(1 if positive else 0) or value>10**20:
        invalid('订单及成交数量必须为有界整数')
    return value


def _orders(report):
    orders=report.get('orders');fills=report.get('fills')
    if not isinstance(orders,list) or not isinstance(fills,list):invalid('缺少完整订单和成交事实')
    ledger={event['event_id']:event for event in report.get('ledger',[])}
    indexed={};quantities={};fees={};fill_ids=set()
    for order in orders:
        identifier=order.get('order_id')
        if not isinstance(identifier,str) or not identifier or identifier in indexed:invalid('订单身份缺失或重复')
        if order.get('side') not in ('BUY','SELL') or not isinstance(order.get('symbol'),str) or not order['symbol']:
            invalid('订单证券或方向无效')
        quantity=_integer(order.get('quantity'),True);filled=_integer(order.get('filled_quantity'))
        remaining=_integer(order.get('remaining_quantity'));cancelled=_integer(order.get('cancelled_quantity',0))
        status=order.get('status')
        if not isinstance(status,str) or filled+remaining+cancelled!=quantity:
            invalid('订单已成、剩余和已取消数量不守恒')
        if cancelled and not status.startswith('CANCELLED'):invalid('非取消订单不能隐去已取消数量')
        if status.startswith('CANCELLED') and ('cancelled_quantity' not in order or remaining):invalid('已取消订单须保留明确取消量且不能保留可执行剩余量')
        indexed[identifier]=order;quantities[identifier]=0;fees[identifier]=0
    for fill in fills:
        identifier=fill.get('fill_id');order=indexed.get(fill.get('order_id'))
        if not isinstance(identifier,str) or not identifier or identifier in fill_ids or order is None:invalid('成交身份重复、缺失或不属于登记订单')
        if fill.get('side')!=order['side'] or fill.get('symbol')!=order['symbol']:invalid('成交方向或证券不属于原订单')
        fill_ids.add(identifier)
        quantities[order['order_id']]+=_integer(fill.get('quantity'),True)
        components=fill.get('fee_components');event=ledger.get(fill.get('ledger_event_id'))
        if not isinstance(components,dict) or not event or not isinstance(event.get('fee_components_cents'),dict):
            invalid('成交费用明细缺少对应账本事实')
        if {key:cents(value) for key,value in components.items()}!=event['fee_components_cents']:
            invalid('成交费用分项与账本不一致，不能仅按合计抵消')
        if any(type(value) is not int or value<0 for value in event['fee_components_cents'].values()):
            invalid('账本费用分项必须为非负整数分')
        fee=cents(fill['fee_cny'])
        if fee<0:invalid('成交费用不能为负')
        fees[order['order_id']]+=fee
    for identifier,order in indexed.items():
        if quantities[identifier]!=order['filled_quantity'] or fees[identifier]!=cents(order['fee_cny']):
            invalid('订单成交股数或费用与全部成交聚合不符')
    return len(orders),sum(count>0 for count in quantities.values()),len(fills)


def transaction_metrics(report,rows,policy,flow_version,*,engine_sha256,input_hashes):
    source={'engine_sha256':engine_sha256,'input_hashes':input_hashes,
            'report_facts_sha256':digest({key:report.get(key) for key in ('ledger','orders','fills','nav','valuation_checkpoints','action_coverage')})}
    result={'schema_version':VERSION,'status':'UNAVAILABLE','evaluator_version':EVALUATOR_VERSION,
            'source':source,'metrics':dict.fromkeys(DEFINITIONS),'definitions':DEFINITIONS,
            'daily':[],'coverage':{'valid_ratio_sessions':0,'invalid_ratio_dates':[]},
            'capacity_observations':[],'unexecuted_orders':[],
            'unavailable_reasons':{key:'LEGACY_COVERAGE_UNVERIFIED' for key in DEFINITIONS},
            'warnings':WARNINGS,'research_decision':'INCONCLUSIVE'}
    if (flow_version is None or not report.get('valuation_checkpoints')
            or report.get('action_coverage')=='LEGACY_UNVERIFIED_ACTION_COVERAGE'):
        return result
    counts=_orders(report)
    # This replays cents/share/flow accounting and rejects duplicate, orphan or
    # omitted ledger fills. Engine-uploaded performance values are never used.
    arm=arm_metrics(report,rows,policy,flow_version)
    metrics={key:arm.get(key) for key in DEFINITIONS}
    metrics.update(order_count=counts[0],executed_order_count=counts[1],fill_count=counts[2],round_trip_count=None,win_rate=None)
    reasons={'round_trip_count':'POSITION_CYCLE_NOT_DEFINED','win_rate':'POSITION_CYCLE_NOT_DEFINED'}
    daily=[];invalid_dates=[];turnover_invalid=[]
    ends=[point for point in report['valuation_checkpoints'] if point['checkpoint_type']=='SESSION_END']
    for point,turn in zip(ends,arm['turnover_daily']):
        denominator=point['nav_cents']
        exposure=max(((position['quantity']+point['receivable_shares'].get(position['symbol'],0))*position['mark_cents'] for position in point['positions']),default=0)
        if denominator<=0:invalid_dates.append(point['date'])
        prior=cents(turn['denominator_prior_session_nav_cny'])
        if prior<=0:turnover_invalid.append(point['date'])
        daily.append({'date':point['date'],'gross_traded_notional_cny':turn['gross_traded_notional_cny'],
                      'denominator_prior_session_nav_cny':turn['denominator_prior_session_nav_cny'],
                      'gross_one_way_turnover':turn['gross_one_way_turnover'] if prior>0 else None,
                      'cash_cny':money(point['cash_cents']),'nav_cny':money(denominator),
                      'cash_share':str(Decimal(point['cash_cents'])/denominator) if denominator>0 else None,
                      'max_security_exposure_cny':money(exposure),
                      'concentration':str(Decimal(exposure)/denominator) if denominator>0 else None,
                      'valuation_status':point['valuation_status']})
    if invalid_dates or not ends:
        metrics['cash_share_mean']=metrics['concentration_max']=None
        reasons.update(cash_share_mean='INCOMPLETE_POSITIVE_NAV_COVERAGE',concentration_max='INCOMPLETE_POSITIVE_NAV_COVERAGE')
    if turnover_invalid or not ends:
        metrics['turnover']=None;reasons['turnover']='NONPOSITIVE_PRIOR_NAV'
    if cents(arm['initial_capital_cny'])<=0:
        metrics['cost_to_initial_nav']=None;reasons['cost_to_initial_nav']='NONPOSITIVE_INITIAL_NAV'
    if cents(arm['traded_notional_cny'])<=0:reasons['cost_to_traded_notional']='NO_TRADED_NOTIONAL'
    if not counts[0]:reasons['fill_ratio']='NO_REGISTERED_ORDER_SHARES'
    status='AVAILABLE' if arm['evaluation']['status']=='EXACT' and not invalid_dates and not turnover_invalid else 'APPROXIMATE'
    return {**result,'status':status,'metrics':metrics,'daily':daily,
            'coverage':{**arm['coverage'],'valid_ratio_sessions':len(ends)-len(invalid_dates),'invalid_ratio_dates':invalid_dates,
                        'invalid_turnover_denominator_dates':turnover_invalid},
            'capacity_observations':arm['capacity_observations'],'unexecuted_orders':arm['unexecuted_orders'],
            'unavailable_reasons':reasons,'warnings':WARNINGS+arm['evaluation'].get('warnings',[])}
