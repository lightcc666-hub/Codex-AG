"""Ledger-derived comparative diagnostics. Software evidence, never strategy approval."""
from __future__ import annotations
from datetime import date,datetime
from decimal import Decimal,localcontext
from typing import Literal
import numpy as np
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator
from fastapi import HTTPException
from .core import digest
from .portfolio_engine import aware,dec,cents,money
from .portfolio_evaluation import evaluate_portfolio
from .research_metrics import evaluate_research_metrics

VERSION='same-condition-ledger-evaluation-v1'
class Strict(BaseModel):model_config=ConfigDict(extra='forbid')
class BootstrapSpec(Strict):
    method:Literal['PAIRED_CIRCULAR_MOVING_BLOCK']
    block_length:int=Field(ge=1,le=20,strict=True)
    repetitions:int=Field(ge=50,le=1000,strict=True)
    seed:int=Field(ge=0,le=4294967295,strict=True)
    confidence:Literal['0.95']
    minimum_sessions:Literal[20]
class BenchmarkLevel(Strict):
    date:date
    level:str
    available_at:datetime
    @field_validator('level')
    @classmethod
    def positive(cls,v):
        if dec(v)<=0:raise ValueError('总收益指数必须为有限正数')
        return v
    @field_validator('available_at')
    @classmethod
    def zoned(cls,v):return aware(v)
class BenchmarkVersion(Strict):
    id:str=Field(min_length=1,max_length=100)
    version:int=Field(ge=1,strict=True)
    synthetic:Literal[True]
    series_type:Literal['TOTAL_RETURN_INDEX']
    distribution_policy:Literal['ALREADY_INCLUDED_NO_ADDITIONAL_DISTRIBUTION']
    return_basis:Literal['GROSS','NET']
    currency:Literal['CNY']
    source:str=Field(min_length=1,max_length=300)
    source_version:str=Field(min_length=1,max_length=100)
    license:str=Field(min_length=1,max_length=1000)
    levels:list[BenchmarkLevel]=Field(min_length=2,max_length=1000)
    @model_validator(mode='after')
    def unique_dates(self):
        if len({x.date for x in self.levels})!=len(self.levels):raise ValueError('总收益基准日期不可重复或隐式修订')
        self.levels.sort(key=lambda x:x.date)
        return self

def _ratio(n,d):return str(Decimal(n)/Decimal(d)) if d else None

def arm_metrics(report,rows,policy,flow_version):
    """Ignore uploaded performance; replay full cents/share ledger first."""
    evaluation=evaluate_portfolio(report,flow_version=flow_version)
    initial=cents(evaluation['initial_nav_cny']);fills=report['fills'];nav=report['nav']
    end_points=[p for p in report['valuation_checkpoints'] if p['checkpoint_type']=='SESSION_END']
    if len(nav)!=len(end_points) or any(p['date']!=q['date'] or cents(p['nav_cny'])!=q['nav_cents'] or p['valuation_status']!=q['valuation_status'] for p,q in zip(nav,end_points)):
        raise HTTPException(409,{'code':'COMPARISON_NAV_LEDGER_INTEGRITY','message':'展示净值、日期轴与估值状态必须对应已重放的会话末账本检查点'})
    ledger={e['event_id']:e for e in report['ledger']};seen=set();seen_events=set()
    for fill in fills:
        event=ledger.get(fill['ledger_event_id']);quantity=fill['quantity'];notional=cents(fill['notional_cny']);fee=cents(fill['fee_cny']);sign=1 if fill['side']=='BUY' else -1
        if (fill['fill_id'] in seen or fill['ledger_event_id'] in seen_events or event is None or event['event_type']!='SIMULATED_FILL' or
            event['symbol']!=fill['symbol'] or event['date']!=fill['date'] or event['order_id']!=fill['order_id'] or
            event['quantity_delta']!=sign*quantity or notional!=quantity*cents(fill['price_cny']) or
            event['cash_delta_cents']!=-sign*notional-fee or fee!=sum(event['fee_components_cents'].values())):
            raise HTTPException(409,{'code':'COMPARISON_FILL_LEDGER_INTEGRITY','message':'成交指标必须逐笔对应权威现金/股数/费用账本'})
        seen.add(fill['fill_id']);seen_events.add(fill['ledger_event_id'])
    if len(fills)!=sum(e['event_type']=='SIMULATED_FILL' for e in report['ledger']):
        raise HTTPException(409,{'code':'COMPARISON_FILL_LEDGER_INTEGRITY','message':'成交指标遗漏或重复了账本成交'})
    raw={(r['symbol'],r['date']):r for r in rows};byday={};byquantity={} 
    total_notional=sum(cents(f['notional_cny']) for f in fills)
    fees=sum(cents(f['fee_cny']) for f in fills)
    for fill in fills:
        byday[fill['date']]=byday.get(fill['date'],0)+cents(fill['notional_cny'])
        key=(fill['symbol'],fill['date']);byquantity[key]=byquantity.get(key,0)+fill['quantity']
    ratios=[];capacity=[]
    for (symbol,day),quantity in sorted(byquantity.items()):
        row=raw.get((symbol,day));volume=row['volume'] if row else 0
        if not volume or Decimal(quantity)>Decimal(volume)*dec(policy['max_participation']):
            raise HTTPException(409,{'code':'COMPARISON_CAPACITY_INTEGRITY','message':'实际累计成交超过固定参与率或没有原始量证据'})
        ratios.append(Decimal(quantity)/Decimal(volume));capacity.append({'symbol':symbol,'date':day,'filled_quantity':quantity,'raw_daily_volume':volume,'participation':str(ratios[-1]),'declared_max_participation':policy['max_participation']})
    turnover=[];previous=initial;concentration=[];cash_share=[]
    for point in end_points:
        turnover.append({'date':point['date'],'gross_traded_notional_cny':money(byday.get(point['date'],0)),
                         'denominator_prior_session_nav_cny':money(previous),'gross_one_way_turnover':_ratio(byday.get(point['date'],0),previous)})
        previous=point['nav_cents']
    # End checkpoints retain reliable marks for unsettled shares, unlike position-only tables.
    for point in end_points:
        denominator=point['nav_cents']
        if denominator<=0:continue
        exposure=[(p['quantity']+point['receivable_shares'].get(p['symbol'],0))*p['mark_cents'] for p in point['positions']]
        concentration.append(Decimal(max(exposure,default=0))/denominator);cash_share.append(Decimal(point['cash_cents'])/denominator)
    requested=sum(o['quantity'] for o in report['orders']);filled=sum(f['quantity'] for f in fills)
    stale=[p['date'] for p in end_points if p['valuation_status']!='CURRENT']
    blocked=[{'order_id':o['order_id'],'symbol':o['symbol'],'remaining_quantity':o['remaining_quantity'],'status':o['status'],'blocks':o.get('blocks',[])} for o in report['orders'] if o['remaining_quantity']]
    return {'evaluation':evaluation,'total_return':evaluation['total_return'],'max_drawdown':evaluation['max_drawdown'],
            'turnover':str(sum((Decimal(p['gross_one_way_turnover']) for p in turnover if p['gross_one_way_turnover'] is not None),Decimal(0))) if all(p['gross_one_way_turnover'] is not None for p in turnover) else None,
            'turnover_definition':'SUM_GROSS_BUY_PLUS_SELL_NOTIONAL_OVER_PRIOR_SESSION_POST_FLOW_NAV_NO_HALF_FACTOR',
            'turnover_daily':turnover,'fees_cny':money(fees),'traded_notional_cny':money(total_notional),
            'cost_to_initial_nav':_ratio(fees,initial),'cost_to_traded_notional':_ratio(fees,total_notional),
            'fill_ratio':_ratio(filled,requested),'fill_ratio_definition':'FILLED_SHARES_OVER_ALL_REGISTERED_ORDER_SHARES_INCLUDING_CANCELLED',
            'max_realized_participation':str(max(ratios,default=Decimal(0))) if fills else None,
            'capacity_status':'DAILY_VOLUME_ASSUMPTION_NOT_OPENING_LIQUIDITY','capacity_observations':capacity,
            'initial_capital_cny':money(initial),'unexecuted_orders':blocked,
            'concentration_max':str(max(concentration)) if concentration else None,
            'cash_share_mean':str(sum(cash_share)/len(cash_share)) if cash_share else None,
            'coverage':{'observed_sessions':len(nav),'stale_valuation_dates':stale,'strict_valuation_eligible':evaluation['strict_drawdown_eligible'],
                        'unexecuted_order_count':len(blocked),'source_authority':'SYNTHETIC_IMPORTER_ASSERTED'},
            'annualized_return':None,'information_ratio':None,'win_rate':None,
            'missing_metrics':['registered annualization','market-adjusted information ratio','declared complete-position win-rate sample'],
            'research_decision':'INCONCLUSIVE'}

def paired_interval(candidate,baseline,spec):
    spec=spec if isinstance(spec,BootstrapSpec) else BootstrapSpec.model_validate(spec)
    config=spec.model_dump(mode='json')
    if len(candidate)!=len(baseline) or not all(np.isfinite(x) and x>-1 for x in candidate+baseline):
        return {'status':'UNAVAILABLE','reason':'UNALIGNED_OR_NONPOSITIVE_WEALTH_RETURNS','config':config}
    n=len(candidate)
    if n<spec.minimum_sessions or n<2*spec.block_length:
        return {'status':'INSUFFICIENT_SAMPLE','sample_size':n,'required_sessions':max(spec.minimum_sessions,2*spec.block_length),'config':config,'interval':None}
    rng=np.random.default_rng(spec.seed);a=np.asarray(candidate);b=np.asarray(baseline);stats=[]
    for _ in range(spec.repetitions):
        starts=rng.integers(0,n,size=(n+spec.block_length-1)//spec.block_length)
        indices=np.concatenate([(np.arange(spec.block_length)+start)%n for start in starts])[:n]
        # Paired dates are resampled together; never independently reshuffle each arm.
        try:
            with np.errstate(over='raise',invalid='raise',divide='raise'):
                value=float(np.prod(1+a[indices])-np.prod(1+b[indices]))
            if not np.isfinite(value):raise FloatingPointError('nonfinite compound')
        except FloatingPointError:
            return {'status':'UNAVAILABLE','reason':'NONFINITE_RESAMPLED_COMPOUND','config':config,'sample_size':n,'interval':None}
        stats.append(value)
    low,high=np.quantile(stats,[.025,.975],method='linear')
    return {'status':'DIAGNOSTIC_ONLY','sample_size':n,'config':config,'interval':{'lower':str(low),'upper':str(high)},
            'statistic':'COMPOUNDED_RETURN_DIFFERENCE_VS_TRADABLE_EQUAL_WEIGHT',
            'resample_summary_sha256':digest(stats),'multiple_testing':'NO_SIGNIFICANCE_OR_SELECTION_CLAIM',
            'decision':'INCONCLUSIVE','limitations':['fixed block length is a declared assumption, not validated dependence structure','historically exposed synthetic observations are not independent forward evidence']}

def evaluate_benchmark(benchmark,report):
    if benchmark is None:return {'status':'MISSING','reason':'NO_AUTHORIZED_TOTAL_RETURN_SERIES','total_return':None,'distribution_added_again':False}
    b=BenchmarkVersion.model_validate(benchmark);levels={p.date.isoformat():p for p in b.levels}
    points=[p for p in report['valuation_checkpoints'] if p['checkpoint_type'] in ('INITIAL','SESSION_END')]
    missing=[p['date'] for p in points if p['date'] not in levels or levels[p['date']].available_at>aware(p['as_of'])]
    identity={'id':b.id,'version':b.version,'content_sha256':digest(b.model_dump(mode='json')),'return_basis':b.return_basis,'source':b.source,'license':b.license}
    if missing:return {'status':'INCOMPLETE_COVERAGE','missing_or_late_dates':missing,'total_return':None,'identity':identity,'distribution_added_again':False}
    values=[dec(levels[p['date']].level) for p in points];units=[v/values[0] for v in values];peak=Decimal(1);dd=Decimal(0)
    for unit in units:peak=max(peak,unit);dd=max(dd,1-unit/peak)
    return {'status':'AVAILABLE_REFERENCE_ONLY','identity':identity,'total_return':str(units[-1]-1),'max_drawdown':str(dd),
            'daily_returns':[{'date':points[i]['date'],'return':str(values[i]/values[i-1]-1)} for i in range(1,len(values))],
            'distribution_added_again':False,'cost_comparability':'INDEX_REFERENCE_NOT_COST_MATCHED_TRADABLE_CONTROL','provider_verified':False}

def registered_metrics(arms,spec):
    base=next((a for a in arms if a['arm_id']=='universe_equal_weight_none'),None)
    baseline=base.get('metrics',{}).get('evaluation') if base and base.get('status')=='COMPLETED' else None
    points=baseline.get('unit_nav_points') if baseline and baseline.get('status')=='EXACT' and baseline.get('strict_drawdown_eligible') else None
    output={}
    for arm in arms:
        evaluation=arm.get('metrics',{}).get('evaluation') if arm['status']=='COMPLETED' else None
        stats=evaluate_research_metrics(evaluation or {},spec,points)
        if evaluation is None:
            for value in stats['metrics'].values():value.update(value=None,status='UNAVAILABLE',reason='ARM_FAILED',sample_size=0)
        stats.update(benchmark_kind='TRADABLE_SAME_UNIVERSE_EQUAL_WEIGHT_AFTER_COST',
                     benchmark_arm_id='universe_equal_weight_none',
                     benchmark_status=baseline.get('status') if baseline else 'UNAVAILABLE',
                     market_index_information_ratio=None,market_index_reason='NO_COST_MATCHED_MARKET_INDEX_STATISTICS',
                     source={'evaluation_sha256':digest(evaluation) if evaluation else None,
                             'unit_nav_points_sha256':digest(evaluation['unit_nav_points']) if evaluation and evaluation.get('unit_nav_points') is not None else None,
                             'benchmark_points_sha256':digest(points) if points is not None else None,
                             'metrics_spec_sha256':digest(stats['config']) if stats['config'] is not None else None})
        output[arm['arm_id']]=stats
    return output


def evaluate_comparison(arms,rows,flow_version,uncertainty,benchmark=None,*,metrics_spec=None):
    with localcontext() as ctx:
        ctx.prec=40
        output=[]
        for arm in arms:
            if arm['status']!='COMPLETED':output.append(dict(arm));continue
            metrics=arm_metrics(arm['report'],rows,arm['target']['policy'],flow_version)
            output.append({**arm,'metrics':metrics})
        base=next(a for a in output if a['arm_id']=='universe_equal_weight_none')
        reference=next((a for a in output if a['status']=='COMPLETED'),None)
        benchmark_result=evaluate_benchmark(benchmark,reference['report']) if reference else {'status':'UNAVAILABLE','reason':'NO_COMPLETED_LEDGER'}
        comparison=[];intervals=[]
        for arm in output:
            if arm['status']!='COMPLETED' or base['status']!='COMPLETED':
                comparison.append({'arm_id':arm['arm_id'],'status':'UNAVAILABLE','reason':'ARM_OR_CONTROL_FAILED','total_return_difference_vs_equal_weight':None,'wealth_ratio_excess_vs_equal_weight':None});intervals.append({'arm_id':arm['arm_id'],'status':'UNAVAILABLE','reason':comparison[-1]['reason'],'interval':None});continue
            am,bm=arm['metrics'],base['metrics'];a,b=am['total_return'],bm['total_return']
            strict=am['coverage']['strict_valuation_eligible'] and bm['coverage']['strict_valuation_eligible']
            if a is None or b is None or not strict:
                comparison.append({'arm_id':arm['arm_id'],'status':'UNAVAILABLE','reason':'MISSING_OR_APPROXIMATE_VALUATION','total_return_difference_vs_equal_weight':None,'wealth_ratio_excess_vs_equal_weight':None});intervals.append({'arm_id':arm['arm_id'],'status':'UNAVAILABLE','reason':comparison[-1]['reason'],'interval':None});continue
            comparison.append({'arm_id':arm['arm_id'],'status':'DIAGNOSTIC_ONLY','total_return_difference_vs_equal_weight':str(Decimal(a)-Decimal(b)),
              'wealth_ratio_excess_vs_equal_weight':str((1+Decimal(a))/(1+Decimal(b))-1) if 1+Decimal(b)>0 else None,
              'return_difference_vs_market_reference':str(Decimal(a)-Decimal(benchmark_result['total_return'])) if benchmark_result.get('total_return') is not None else None})
            ap=am['evaluation']['unit_nav_points'];bp=bm['evaluation']['unit_nav_points']
            interval=paired_interval([float(p['daily_return']) for p in ap],[float(p['daily_return']) for p in bp],uncertainty) if [p['date'] for p in ap]==[p['date'] for p in bp] else {'status':'UNAVAILABLE','reason':'SESSION_AXES_DIFFER'}
            intervals.append({'arm_id':arm['arm_id'],**interval})
        return output,{'metrics_by_arm':registered_metrics(output,metrics_spec),'primary_metric':'TOTAL_RETURN_DIFFERENCE_VS_TRADABLE_EQUAL_WEIGHT','rows':comparison,'benchmark':benchmark_result,
                       'uncertainty':intervals,'decision':'INCONCLUSIVE','selection_performed':False,
                       'multiple_testing_status':'EXPLORATORY_FIXED_ARMS_NO_SIGNIFICANCE_CLAIM',
                       'definitions':{'total_return_difference_vs_equal_weight':'R_arm - R_equal_weight','wealth_ratio_excess_vs_equal_weight':'(1+R_arm)/(1+R_equal_weight)-1','cash_control':'same initial flat cash and external flows, zero interest, no hidden liquidation'},
                       'warnings':['SYNTHETIC_SOFTWARE_ACCEPTANCE_NOT_STRATEGY_VALIDATION','ALREADY_EXPOSED_HISTORICAL_WINDOW_NOT_BLIND_TEST','REGISTERED_ANNUALIZATION_DESCRIPTIVE_NOT_CAPACITY_CERTIFICATION']}
