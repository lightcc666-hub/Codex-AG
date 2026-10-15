"""Preregistered synthetic execution sensitivities; never a strategy admission gate."""
from __future__ import annotations
import copy
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_UP, localcontext
from pydantic import Field, StrictInt, field_validator, ValidationError
from fastapi import HTTPException
from .core import digest
from .portfolio_engine import Strict, PortfolioPolicy, RuleSet, _context, cents, money, aware
from .walkforward_portfolio_engine import simulate_walkforward_portfolio

VERSION = 'research-stress-v1'
CASES = ('BASELINE', 'COSTS', 'EXECUTION_DELAY', 'WORSE_FILLS', 'MISSING_QUOTES', 'CONCENTRATION', 'CONSECUTIVE_LIMIT_DOWN')

class StressSpec(Strict):
    fee_multiplier: str
    slippage_add_bps: str
    execution_delay_sessions: StrictInt = Field(ge=1, le=5)
    participation_multiplier: str
    missing_session_offset: StrictInt = Field(ge=1, le=59)
    missing_session_count: StrictInt = Field(ge=1, le=5)
    concentration_top_n: StrictInt = Field(ge=1, le=100)
    concentration_max_weight: str
    limit_down_session_offset: StrictInt = Field(ge=1, le=59)
    limit_down_session_count: StrictInt = Field(ge=2, le=5)
    limit_down_daily_fraction: str

    @field_validator('fee_multiplier', 'slippage_add_bps', 'participation_multiplier', 'concentration_max_weight', 'limit_down_daily_fraction')
    @classmethod
    def bounded_decimal(cls, value, info):
        try:
            if len(value)>40: raise ValueError('decimal length limit')
            number=Decimal(value)
            bounds={'fee_multiplier':(1,10,False), 'slippage_add_bps':(0,500,False),
                    'participation_multiplier':(0,1,True), 'concentration_max_weight':(0,1,False),
                    'limit_down_daily_fraction':(0,Decimal('.5'),False)}
            low,high,open_high=bounds[info.field_name]
            if not number.is_finite() or not low<number<=high or open_high and number==high:
                raise ValueError('stress parameter out of bounds')
        except InvalidOperation as exc: raise ValueError('invalid stress decimal') from exc
        return value


def _axis(reference, rules, account, symbols, start, end):
    _,_,_,_,calendar=_context(reference,rules,aware(account['as_of']))
    days=sorted({r['date'] for r in reference['calendar'] if start<=r['date']<=end})
    return [day for day in days if all(calendar(symbol,day) for symbol in symbols)]


def _transform(case, spec, policy, rows, rules, axis):
    p,r,rs=copy.deepcopy(policy),copy.deepcopy(rows),copy.deepcopy(rules)
    changes={};delay=0
    if case=='COSTS':
        p['slippage_bps']=str(Decimal(p['slippage_bps'])+Decimal(spec.slippage_add_bps))
        for rule in rs['rules']:
            for side in ('buy','sell'):
                for prefix in ('commission_rate_','stamp_rate_','transfer_rate_','min_commission_cny_'):
                    key=prefix+side;value=Decimal(rule[key])*Decimal(spec.fee_multiplier)
                    rule[key]=str(value.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)) if prefix=='min_commission_cny_' else str(value)
        changes={'fee_multiplier':spec.fee_multiplier,'slippage_add_bps':spec.slippage_add_bps}
    elif case=='EXECUTION_DELAY':
        delay=spec.execution_delay_sessions;changes={'additional_declared_sessions_per_order':delay}
    elif case=='WORSE_FILLS':
        p['max_participation']=str(Decimal(p['max_participation'])*Decimal(spec.participation_multiplier))
        changes={'participation_before':policy['max_participation'],'participation_after':p['max_participation']}
    elif case=='CONCENTRATION':
        if spec.concentration_top_n>policy['top_n'] or Decimal(spec.concentration_max_weight)<Decimal(policy['max_weight']):
            raise ValueError('CONCENTRATION_MUST_NOT_DIVERSIFY')
        if spec.concentration_top_n==policy['top_n'] and Decimal(spec.concentration_max_weight)==Decimal(policy['max_weight']):
            raise ValueError('CONCENTRATION_POLICY_ALREADY_AT_REGISTERED_STRESS')
        p.update(top_n=spec.concentration_top_n,max_weight=spec.concentration_max_weight)
        changes={'top_n':p['top_n'],'max_weight':p['max_weight'],'scope':'HYPOTHETICAL_POLICY_ONLY_EQUAL_WEIGHT_CONTROL_REMAINS_EQUAL_WEIGHT'}
    elif case in ('MISSING_QUOTES','CONSECUTIVE_LIMIT_DOWN'):
        offset=spec.missing_session_offset if case=='MISSING_QUOTES' else spec.limit_down_session_offset
        count=spec.missing_session_count if case=='MISSING_QUOTES' else spec.limit_down_session_count
        if offset+count>len(axis): raise ValueError('INSUFFICIENT_DECLARED_STRESS_SESSIONS')
        days=axis[offset:offset+count];symbols=set(policy['allowed_symbols'])
        changes={'dates':days,'symbols':sorted(symbols)}
        if case=='MISSING_QUOTES':
            r=[row for row in r if not(row['date'] in days and row['symbol'] in symbols)]
            if len(r)==len(rows): raise ValueError('NO_QUOTES_TO_REMOVE')
            changes['removed_rows']=len(rows)-len(r)
        else:
            indexed={(row['symbol'],row['date']):row for row in r}
            for symbol in sorted(symbols):
                prior=indexed.get((symbol,axis[offset-1]))
                if prior is None: raise ValueError('LIMIT_DOWN_PREVIOUS_MARK_MISSING')
                previous=cents(str(prior['close']))
                for day in days:
                    row=indexed.get((symbol,day))
                    if row is None: raise ValueError('LIMIT_DOWN_QUOTE_MISSING')
                    matching=[rule for rule in rs['rules'] if symbol in rule['symbols'] and rule['effective_from']<=day<rule['effective_to']]
                    if len(matching)!=1: raise ValueError('LIMIT_DOWN_RULE_MISSING')
                    tick=cents(matching[0]['tick_size'])
                    price=int((Decimal(previous)*(1-Decimal(spec.limit_down_daily_fraction))/tick).to_integral_value(rounding=ROUND_FLOOR))*tick
                    if price<=0 or price>=previous: raise ValueError('LIMIT_DOWN_PRICE_UNREPRESENTABLE')
                    for key in ('open','high','low','close','limit_down_price'):row[key]=money(price)
                    row['limit_up_price']=money(previous+tick)
                    previous=price
            changes['daily_fraction']=spec.limit_down_daily_fraction
            changes['post_window_policy']='ORIGINAL_QUOTES_RESUME_NO_CLAIM_OF_REALISTIC_RECOVERY_PATH'
    PortfolioPolicy.model_validate(p);RuleSet.model_validate(rs)
    return p,r,rs,delay,changes


def run_stress_matrix(batches, policy, account, rows, reference, rules, end_date, *,
                      action_version, flow_version, schedule_policy, exit_policy, spec, deadline=None):
    """Keep frozen forecasts/actions/flows; independently rerun three ledgers per case.

    These are one-at-a-time counterfactual sensitivities, not retrained forecasts or
    observed market data. Even exact positive results remain INCONCLUSIVE.
    """
    spec=StressSpec.model_validate(spec)
    policy=PortfolioPolicy.model_validate(policy).model_dump(mode='json')
    rules=RuleSet.model_validate(rules).model_dump(mode='json')
    if not batches: raise ValueError('stress needs an initial forecast batch')
    axis=_axis(reference,rules,account,policy['allowed_symbols'],batches[0]['date'],str(end_date))
    base={'batches':batches,'policy':policy,'account':account,'rows':rows,'reference':reference,'rules':rules,
          'end_date':str(end_date),'actions':action_version,'flows':flow_version,'schedule':schedule_policy,'exit':exit_policy}
    cases=[]
    for case in CASES:
        record={'case':case,'decision':'INCONCLUSIVE','arms':{}}
        try:
            with localcontext() as ctx:
                ctx.prec=40
                p,r,rs,delay,changes=_transform(case,spec,policy,rows,rules,axis)
            record['provenance']={'kind':'SYNTHETIC_COUNTERFACTUAL','source_sha256':digest(base),
                'policy_sha256':digest(p),'rows_sha256':digest(r),'rules_sha256':digest(rs),
                'execution_delay_sessions':delay,'changes':changes,'forecasts':'FROZEN_NOT_RETRAINED'}
            for name,mode in (('candidate','CANDIDATE'),('equal_weight','EQUAL_WEIGHT'),('cash','CASH')):
                try:
                    kwargs={} if delay==0 else {'execution_delay_sessions':delay}
                    value=simulate_walkforward_portfolio(batches,p,account,r,reference,rs,end_date,
                        action_version=action_version,flow_version=flow_version,schedule_policy=schedule_policy,
                        exit_policy=exit_policy,control_mode=mode,deadline=deadline,**kwargs)
                    record['arms'][name]={'status':'COMPLETED',**_compact_arm(value)}
                except (HTTPException,ValidationError,ValueError) as exc:
                    record['arms'][name]={'status':'FAILED','error':_error(exc)}
            record['status']='COMPLETED' if all(a['status']=='COMPLETED' for a in record['arms'].values()) else 'FAILED'
        except (HTTPException,ValidationError,ValueError) as exc:
            record.update(status='NOT_APPLICABLE' if isinstance(exc,ValueError) and not isinstance(exc,ValidationError) else 'FAILED',error=_error(exc))
        cases.append(record)
    baseline=cases[0]['arms']
    for case in cases:
        effects={}
        for name,arm in case['arms'].items():
            base_arm=baseline.get(name,{})
            if case['case']=='BASELINE':effects[name]='BASELINE'
            elif arm['status']!='COMPLETED' or base_arm.get('status')!='COMPLETED':effects[name]='NOT_COMPARABLE'
            else:effects[name]='NO_OBSERVABLE_EFFECT' if _economic_outcome(arm)==_economic_outcome(base_arm) else 'OBSERVED_CHANGE'
        case['effect_by_arm']=effects
        case['effect_scope']='FIXED_SAMPLE_LEDGER_OUTCOMES_NOT_PROOF_OF_SCENARIO_SEVERITY'
    return {'schema_version':VERSION,'spec':spec.model_dump(mode='json'),'spec_sha256':digest(spec.model_dump(mode='json')),
            'source_sha256':digest(base),'cases':cases,'decision':'INCONCLUSIVE','live_permission':False,
            'warnings':['SYNTHETIC_EXECUTION_SENSITIVITY_ONLY','FROZEN_FORECASTS_NOT_RETRAINED',
                        'NO_YEAR_REGIME_COMPLEXITY_OR_FORWARD_ACCEPTANCE','NO_AUTOMATIC_PASS_FROM_COMPLETION']}


def _error(exc):
    if isinstance(exc,HTTPException): return {'type':'ENGINE_REJECTION','detail':exc.detail}
    if isinstance(exc,ValidationError): return {'type':'SCHEMA_REJECTION','detail':str(exc)}
    return {'type':'STRESS_NOT_APPLICABLE','detail':str(exc)}


def _economic_outcome(arm):
    report=arm['report']
    return {'fills':[{key:fill.get(key) for key in ('symbol','side','date','quantity','price_cny','fee_cny')} for fill in report['fills']],
            'nav':[{key:point.get(key) for key in ('date','checkpoint_type','nav_cents','stale_symbols')} for point in report['valuation_checkpoints']],
            'orders':[{key:order.get(key) for key in ('symbol','side','quantity','remaining_quantity','filled_quantity','status','blocks')} for order in report['orders']],
            'valuation_status':arm['evaluation']['status']}


def _compact_arm(value):
    """Do not duplicate complete immutable target inputs for every rebalance.

    Orders/fills/ledger/nav/checkpoints/evaluation remain exact; targets are
    reproducible from frozen inputs and have a retained canonical digest.
    """
    value=copy.deepcopy(value)
    for boundary in value['report'].get('rebalance_events',[]):
        if 'target' in boundary:
            target=boundary.pop('target')
            boundary['target_sha256']=digest(target)
            boundary['target_detail']='REBUILD_FROM_FROZEN_INPUTS'
    value['boundaries']=copy.deepcopy(value['report'].get('rebalance_events',[]))
    value['evidence_detail']='FULL_LEDGER_WITH_HASHED_REBALANCE_TARGETS'
    return value
