"""Read-only period analytics from replayed cents; diagnostic views are not approvals."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, localcontext
from .core import digest
from .portfolio_evaluation import evaluate_portfolio, amount
from .ledger_attribution import evaluate_ledger_attribution

VERSION='research-report-analysis-v1'

def aggregate(points, dates, *, exact, definition):
    selected=[p for p in points if p['date'] in dates]
    valid=exact and bool(dates) and [p['date'] for p in selected]==dates and all(p['daily_return'] is not None for p in selected)
    wealth=peak=Decimal(1);drawdown=Decimal(0);total_return=None
    if valid:
        with localcontext() as ctx:
            ctx.prec=60
            for p in selected:
                wealth*=1+Decimal(p['daily_return']);peak=max(peak,wealth);drawdown=max(drawdown,1-wealth/peak)
            total_return=str(wealth-1)
    return {'status':'AVAILABLE_DIAGNOSTIC' if valid else 'UNKNOWN','total_return':total_return,
            'max_drawdown':str(drawdown) if valid else None,'daily':selected,'reason':None if valid else 'INCOMPLETE_NONEXACT_OR_UNALIGNED_SESSIONS',
            'definition':definition,'qualification_eligible':False}

def fee_neutral_points(report,evaluation):
    """Add cumulative confirmed transaction fees/withholding to each NAV checkpoint.

    Cashflows keep their actual timing. This fixes quantities and prices; it does
    not rerun execution with larger available cash or remove price slippage.
    """
    events=report['ledger'];cost=0;index=0;previous=None;daily=defaultdict(lambda:Decimal(1));points=[]
    with localcontext() as ctx:
        ctx.prec=60
        for cp in report['valuation_checkpoints']:
            while index<cp['ledger_event_count']:
                e=events[index]
                if e['event_type']=='SIMULATED_FILL':cost+=sum(e.get('fee_components_cents',{}).values())
                if e['event_type']=='ACTION_EX_CASH':cost+=e['withholding_cents']
                index+=1
            nav=cp['nav_cents']+cost
            if previous is not None and cp['checkpoint_type']!='FLOW_POST':
                if previous<=0 or nav<=0:return []
                daily[cp['date']]*=Decimal(nav)/previous
            if cp['checkpoint_type']=='SESSION_END':points.append({'date':cp['date'],'daily_return':str(daily[cp['date']]-1),'fee_neutral_nav_cny':amount(nav),'confirmed_fee_tax_addback_cny':amount(cost)})
            previous=nav
    return points

def trading_summary(report,start,end,complete):
    ends=[p for p in report['valuation_checkpoints'] if p['checkpoint_type']=='SESSION_END'];prior=report['valuation_checkpoints'][0];daily=[]
    before=[p for p in ends if p['date']<start];opening=before[-1] if before else prior
    def concentration(p):
        return str(Decimal(max(((v['quantity']+p['receivable_shares'].get(v['symbol'],0))*v['mark_cents'] for v in p['positions']),default=0))/p['nav_cents']) if p['nav_cents']>0 and p['valuation_status']=='CURRENT' else None
    for cp in ends:
        if start<=cp['date']<=end:
            fills=[f for f in report['fills'] if f['date']==cp['date']]
            traded=sum((Decimal(f['notional_cny']) for f in fills),Decimal(0));fees=sum((Decimal(f['fee_cny']) for f in fills),Decimal(0))
            # Match existing transaction metric: prior session end, including flows then posted.
            daily.append({'date':cp['date'],'gross_traded_notional_cny':str(traded),'fees_cny':str(fees),
                'turnover':str(traded/(Decimal(prior['nav_cents'])/100)) if prior['nav_cents']>0 else None,
                'denominator_prior_session_nav_cny':amount(prior['nav_cents']),
                'concentration':concentration(cp),'cash_share':str(Decimal(cp['cash_cents'])/cp['nav_cents']) if cp['nav_cents']>0 else None})
        prior=cp
    first=concentration(opening);last=daily[-1]['concentration'] if daily else None
    return {'status':'AVAILABLE_DIAGNOSTIC' if complete and daily else 'UNKNOWN','daily':daily,
        'turnover':str(sum((Decimal(p['turnover']) for p in daily),Decimal(0))) if complete and daily and all(p['turnover'] is not None for p in daily) else None,
        'cost_cny':str(sum((Decimal(p['fees_cny']) for p in daily),Decimal(0))) if daily else None,
        'concentration_start':first,'concentration_end':last,'concentration_change':str(Decimal(last)-Decimal(first)) if complete and first is not None and last is not None else None,
        'cash_share_end':daily[-1]['cash_share'] if daily else None,
        'definitions':{'turnover':'SUM_BUY_PLUS_SELL_NOTIONAL_OVER_PRIOR_SESSION_END_NAV_NO_HALF_FACTOR','concentration':'MAX_SECURITY_MARK_VALUE_INCLUDING_RECEIVABLE_SHARES_OVER_NAV','change':'LAST_MINUS_PRE_INTERVAL_CHECKPOINT','fees':'CONFIRMED_TRANSACTION_FEES_NOT_EXTERNAL_RESOURCE_COST_OR_CAUSAL_RETURN_DRAG'}}

def benchmark_view(arms,policy,source,dates,selected,flow_version,basis):
    mode=policy.get('benchmark_mode','UNKNOWN');ref=source.get('analysis_context',{}).get('benchmark')
    result={'id':policy.get('benchmark_id'),'mode':mode,'status':'UNKNOWN','qualification_status':'UNKNOWN','reason':'NO_AUTHORITATIVE_ALIGNED_BENCHMARK_SERIES','return':None,'excess_return_ratio':None,'excess_return_difference':None,'fee_basis':basis,'promotion_eligible':False}
    if selected['total_return'] is None:return result
    if mode in ('EQUAL_WEIGHT','CASH'):
        arm=arms[mode.lower()];evaluation=evaluate_portfolio(arm['report'],flow_version=flow_version)
        # Validate components as well as balances before any fee-neutral view.
        evaluate_ledger_attribution(arm['report'],flow_version=flow_version)
        points=fee_neutral_points(arm['report'],evaluation) if basis=='BEFORE_FEES_DIAGNOSTIC' else evaluation['unit_nav_points']
        value=aggregate(points,dates,exact=evaluation['status']=='EXACT',definition='SAME_SOURCE_TRADABLE_CONTROL')
        result.update(qualification_status='SYNTHETIC_ENGINEERING_ONLY' if source['synthetic'] else 'REAL_MARKET_QUALIFICATION_UNKNOWN',scope='REGISTERED_SAME_SOURCE_CONTROL_NOT_EXTERNAL_MARKET_INDEX')
    elif mode=='EXTERNAL_REFERENCE' and ref:
        from datetime import datetime,time
        from zoneinfo import ZoneInfo
        observations=ref['content']['observations'];points=[p for p in observations if dates and dates[0]<=p['date']<=dates[-1]]
        cutoff=time.fromisoformat(policy['valuation_cutoff']);zone=ZoneInfo('Asia/Shanghai')
        timely=all(datetime.fromisoformat(p['available_at']).astimezone(zone)<=datetime.combine(date.fromisoformat(p['date']),cutoff,zone) for p in points)
        value=aggregate(points,dates,exact=timely,definition='DECLARED_REFERENCE_NOT_VERIFIED_MARKET_AUTHORITY')
        result.update(qualification_status='SYNTHETIC_ENGINEERING_ONLY' if ref['content']['synthetic'] else 'UNKNOWN',return_kind=ref['content']['return_kind'],scope='DECLARED_REFERENCE_DIAGNOSTIC',reference_sha256=ref['content_sha256'])
        if not timely:value.update(total_return=None,reason='REFERENCE_NOT_AVAILABLE_BY_SESSION_CUTOFF')
    else:return result
    if value['total_return'] is None:return {**result,'reason':value['reason']}
    a=Decimal(selected['total_return']);b=Decimal(value['total_return'])
    with localcontext() as ctx:
        ctx.prec=60
        result.update(status='AVAILABLE_DIAGNOSTIC',reason=None,return_value=value['total_return'],excess_return_difference=str(a-b),excess_return_ratio=str((1+a)/(1+b)-1))
    result['return']=result.pop('return_value')
    return result

def build_analysis(arms,policy,content,source,flow_version):
    from .position_cycles import position_cycles
    report=arms[content['report_input']['arm']]['report'];ev=evaluate_portfolio(report,flow_version=flow_version)
    start,end=content['interval_start'],content['interval_end'];dates=[d for d in source['expected_sessions'] if start<=d<=end]
    exact=content['complete_for_elapsed_sessions'] and ev['status']=='EXACT'
    after=aggregate(ev['unit_nav_points'],dates,exact=exact,definition='OFFICIAL_AFTER_COST_SEGMENTED_TWR')
    before=aggregate(fee_neutral_points(report,ev),dates,exact=exact and content['attribution']['status']=='EXACT',definition='FIXED_FILLED_PATH_CUMULATIVE_CONFIRMED_TRANSACTION_FEES_AND_DIVIDEND_WITHHOLDING_ADDBACK_SEGMENTED_TWR_NOT_RESIMULATION')
    basis=policy['fee_basis'];selected=before if basis=='BEFORE_FEES_DIAGNOSTIC' else after
    context=source.get('analysis_context',{})
    cycles=position_cycles(report,flow_version,start_date=start,end_date=end,cost_policy=policy.get('cost_policy'))
    return {'schema_version':VERSION,'return_views':{'after_cost':after,'before_fees_diagnostic':before,'selected_basis':basis},
        'benchmark':benchmark_view(arms,policy,source,dates,selected,flow_version,basis),
        'trading':trading_summary(report,start,end,exact),'positions':cycles,
        'prediction_diagnostics':prediction_diagnostics(context.get('predictions',[]),start,end),
        'monthly_governance':{'research_gate_reference':context.get('research_gate_reference',{'status':'UNKNOWN'}),'strategy_version':source['plan_id'],'plan_sha256':source['plan_sha256'],'development_report_sha256':source['development_report_sha256'],
            'policy_id':source['policy_id'],'policy_head_sha256':source['policy_head_sha256'],'trial_accounting':context.get('trial_accounting',{'status':'UNKNOWN','reason':'NO_REGISTERED_TRIAL_PROTOCOL'}),
            'promotion_authorized':False,'promotion_status':'NOT_GRANTED_BY_REPORT','snapshot_semantics':'CURRENT_RESEARCH_STATE_FROZEN_AT_REPORT_GENERATION_NOT_HISTORICAL_APPROVAL',
            'cumulative_deviation':{'status':'UNKNOWN','reason':'NO_FIXED_REAL_FORWARD_OBSERVATIONS_FOR_THIS_VERSION'}},
        'daily_operations':{'status':'PUBLISHED_RESEARCH_SNAPSHOT','holdings':cycles['positions'],'account_snapshot':next(({'date':p['date'],'nav_cny':amount(p['nav_cents']),'cash_cny':amount(p['cash_cents']),'receivable_cash_cny':amount(p['receivable_cash_cents']),'receivable_shares':p['receivable_shares'],'valuation_status':p['valuation_status']} for p in reversed(report['valuation_checkpoints']) if p['date']<=end),None),'fills':[f for f in report['fills'] if start<=f['date']<=end],
            'exit_signals':[s for s in report.get('exit_signals',[]) if start<=s['date']<=end],
            'data_status':'COMPLETE_CURRENT' if exact else 'INCOMPLETE_OR_STALE','task_status':'PUBLISHED_COMPLETED',
            'source_time_semantics':'FROZEN_HISTORICAL_SESSION_LABELS_NOT_ACTUAL_PUBLICATION_TIMES'},
        'warnings':['ACCOUNTING_NOT_CAUSAL_EXIT_EFFECT','BEFORE_FEES_DIAGNOSTIC_IS_NOT_EXECUTABLE_ZERO_COST_STRATEGY','SLIPPAGE_REMAINS_IN_FILL_PRICES','MARKET_QUALIFICATION_NOT_GRANTED','NO_AUTOMATIC_PROMOTION']}


def prediction_context(training, end, cutoff):
    """Retrospective OOS diagnostic rows; mask outcomes unavailable by report cutoff."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    limit=datetime.fromisoformat(end+'T'+cutoff).replace(tzinfo=ZoneInfo('Asia/Shanghai'))
    rows=[]
    for fold in training.get('folds',[]):
        for p in fold.get('predictions',[]):
            if p['date']>end:continue
            valid=p.get('label_end') is not None and p['label_end']<=end and p.get('label_available_at') is not None and datetime.fromisoformat(p['label_available_at'])<=limit
            rows.append({'sample_id':p['sample_id'],'symbol':p['symbol'],'date':p['date'],'score':str(p['score']),
                'label':str(p['label']) if valid and p.get('label') is not None else None,
                'label_status':'AVAILABLE_BY_REPORT_CUTOFF' if valid and p.get('label') is not None else 'NOT_AVAILABLE_BY_REPORT_CUTOFF'})
    return rows

def prediction_diagnostics(rows,start,end):
    selected=[r for r in rows if start<=r['date']<=end];days=sorted({r['date'] for r in selected});daily=[]
    def corr(x,y):
        if len(x)<3:return None
        mx=sum(x)/len(x);my=sum(y)/len(y);xx=sum((v-mx)**2 for v in x);yy=sum((v-my)**2 for v in y)
        return str(sum((a-mx)*(b-my) for a,b in zip(x,y))/(xx*yy).sqrt()) if xx and yy else None
    def ranks(values):
        return [Decimal(sum(v<x for v in values))+Decimal(sum(v==x for v in values)+1)/2 for x in values]
    with localcontext() as ctx:
        ctx.prec=40
        for day in days:
            registered=[r for r in selected if r['date']==day];usable=[r for r in registered if r['label'] is not None]
            x=[Decimal(r['score']) for r in usable];y=[Decimal(r['label']) for r in usable]
            daily.append({'date':day,'registered_predictions':len(registered),'mature_labels':len(usable),'missing_label_rate':str(Decimal(len(registered)-len(usable))/len(registered)),
                'ic':corr(x,y),'rank_ic':corr(ranks(x),ranks(y)),
                'mean_prediction_error':str(sum((a-b for a,b in zip(x,y)),Decimal(0))/len(x)) if x else None,
                'status':'AVAILABLE_DIAGNOSTIC' if len(x)>=3 and corr(x,y) is not None else 'UNKNOWN'})
    return {'status':'AVAILABLE_DIAGNOSTIC' if daily and any(p['status']=='AVAILABLE_DIAGNOSTIC' for p in daily) else 'UNKNOWN',
        'daily':daily,'registered_prediction_count':len(selected),'missing_label_count':sum(r['label'] is None for r in selected),
        'coverage_denominator':'REGISTERED_OOS_PREDICTIONS_NOT_ALL_MARKET_SECURITIES','group_stability_status':'UNKNOWN_NO_REGISTERED_GROUP_PROTOCOL',
        'claim':'PREDICTION_DIAGNOSTIC_NOT_TRADABLE_RETURN_OR_CAUSAL_EXIT_EFFECT'}
