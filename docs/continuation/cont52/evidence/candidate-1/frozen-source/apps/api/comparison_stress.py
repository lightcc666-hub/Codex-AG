"""Fixed five-arm execution sensitivities and numerical screens, never admission."""
from __future__ import annotations

import copy
import re
import time
from datetime import date
from decimal import Decimal, localcontext
from typing import Literal

from fastapi import HTTPException
from pydantic import Field, StrictInt, field_validator, ValidationError

from .core import digest
from .portfolio_engine import Strict, build_target, fail, aware, TZ
from .comparison_engine import ARM_IDS, compare_targets
from .comparison_evaluation import evaluate_comparison
from .research_stress import StressSpec, CASES, _axis, _transform

VERSION = 'comparison-execution-stress-v1'
CANDIDATES = ARM_IDS[:3]


class ComparisonThresholdSpec(Strict):
    scope: Literal['SOFTWARE_RESEARCH_SCREEN']
    min_observations: StrictInt = Field(ge=2, le=10000)
    max_drawdown: str
    min_after_cost_return: str
    min_stress_return: str
    minimum_executed_stress_scenarios: StrictInt = Field(ge=1, le=6)
    minimum_observable_stress_scenarios: StrictInt = Field(ge=0, le=6)
    max_unfilled_order_fraction: str

    @field_validator('max_drawdown','min_after_cost_return','min_stress_return','max_unfilled_order_fraction')
    @classmethod
    def decimal_threshold(cls,value,info):
        if len(value)>40 or re.fullmatch(r'[+-]?[0-9]+(?:\.[0-9]+)?',value) is None:
            raise ValueError('threshold must be an ordinary decimal string of at most 40 characters')
        number=Decimal(value)
        low,high=(Decimal(0),Decimal(1)) if info.field_name in ('max_drawdown','max_unfilled_order_fraction') else (Decimal(-1),Decimal('1e12'))
        if not number.is_finite() or not low<=number<=high:raise ValueError('threshold out of bounds')
        return value


class ComparisonExecutionStressSpec(Strict):
    schema_version: Literal['comparison-execution-stress-v1']
    stress: StressSpec
    thresholds: ComparisonThresholdSpec


def _decision(checks):
    if any(c['status']=='FAIL' for c in checks):return 'FAIL'
    return 'PASS' if checks and all(c['status']=='PASS' for c in checks) else 'INCONCLUSIVE'


def _outcome(arm):
    report=arm['report']
    return {'fills':[{k:f.get(k) for k in ('symbol','side','date','quantity','price_cny','fee_cny')} for f in report['fills']],
            'nav':[{k:p.get(k) for k in ('date','checkpoint_type','nav_cents','stale_symbols')} for p in report['valuation_checkpoints']],
            'orders':[{k:o.get(k) for k in ('symbol','side','quantity','remaining_quantity','filled_quantity','status','blocks')} for o in report['orders']],
            'evaluation':arm['metrics']['evaluation']}


def evaluate_comparison_thresholds(cases,spec):
    protocol=ComparisonThresholdSpec.model_validate(spec).model_dump(mode='json')
    by_arm={}
    for identifier in CANDIDATES:
        checks=[];executed=observable=0
        def add(name,status,case=None,observed=None,threshold=None,reason=None):
            checks.append(dict(name=name,status=status,case=case,observed=observed,threshold=threshold,reason=reason))
        if [c.get('case') for c in cases]!=list(CASES):
            add('stress_family','INCONCLUSIVE',reason='STRESS_FAMILY_MISSING_DUPLICATED_OR_CHANGED')
        for case in cases:
            name=case['case'];arm=next((a for a in case.get('arms',[]) if a['arm_id']==identifier),None)
            if arm is None or arm['status']!='COMPLETED':
                add('case_execution','INCONCLUSIVE',name,reason='STRESS_ARM_'+(arm['status'] if arm else 'MISSING'));continue
            if name!='BASELINE':
                executed+=1
                if case['effect_by_arm'].get(identifier)=='OBSERVED_CHANGE':observable+=1
            evaluation=arm.get('metrics',{}).get('evaluation',{})
            if evaluation.get('status')!='EXACT' or evaluation.get('strict_drawdown_eligible') is not True:
                add('ledger_evaluation','INCONCLUSIVE',name,reason='NONEXACT_OR_MISSING_ARM_EVALUATION');continue
            points=evaluation.get('unit_nav_points')
            try:
                dates=[date.fromisoformat(p['date']) for p in points]
                if any(a>=b for a,b in zip(dates,dates[1:])):raise ValueError('invalid dates')
            except (ValueError,TypeError,KeyError):
                add('sample','INCONCLUSIVE',name,reason='SAMPLE_DATES_INVALID');continue
            enough=len(points)>=protocol['min_observations']
            add('sample','PASS' if enough else 'INCONCLUSIVE',name,len(points),protocol['min_observations'],None if enough else 'INSUFFICIENT_SAMPLE')
            for metric,limit,lower in (('total_return','min_after_cost_return' if name=='BASELINE' else 'min_stress_return',True),('max_drawdown','max_drawdown',False)):
                value=evaluation.get(metric)
                try:
                    number=Decimal(value)
                    if not number.is_finite() or number < -1 or (metric=='max_drawdown' and not 0<=number<=1):raise ValueError('invalid metric')
                    passed=number>=Decimal(protocol[limit]) if lower else number<=Decimal(protocol[limit])
                    add('after_cost_return' if lower else metric,'PASS' if passed else 'FAIL',name,value,protocol[limit])
                except (ValueError,TypeError,ArithmeticError):add(metric,'INCONCLUSIVE',name,reason='METRIC_UNAVAILABLE_OR_INVALID')
            orders=arm['report'].get('orders')
            if not isinstance(orders,list) or any(type(o.get('quantity')) is not int or o['quantity']<=0 or type(o.get('filled_quantity')) is not int or not 0<=o['filled_quantity']<=o['quantity'] for o in orders):
                add('unfilled_order_fraction','INCONCLUSIVE',name,reason='INVALID_ORDER_EVIDENCE')
            elif not orders:add('unfilled_order_fraction','NOT_APPLICABLE',name,observed={'numerator':0,'denominator':0},reason='ZERO_ORDER_DENOMINATOR')
            else:
                count=sum(o['filled_quantity']<o['quantity'] for o in orders)
                with localcontext() as ctx:
                    ctx.prec=80;fraction=str(Decimal(count)/len(orders));passed=Decimal(count)<=Decimal(protocol['max_unfilled_order_fraction'])*len(orders)
                add('unfilled_order_fraction','PASS' if passed else 'FAIL',name,{'numerator':count,'denominator':len(orders),'fraction':fraction},protocol['max_unfilled_order_fraction'])
        for metric,value,key in [('executed_stress_scenarios',executed,'minimum_executed_stress_scenarios'),('observable_stress_scenarios',observable,'minimum_observable_stress_scenarios')]:
            add(metric,'PASS' if value>=protocol[key] else 'INCONCLUSIVE',observed=value,threshold=protocol[key])
        by_arm[identifier]={'threshold_screen':_decision(checks),'checks':checks}
    overall=_decision([{'status':v['threshold_screen']} for v in by_arm.values()])
    return {'overall':overall,'by_arm':by_arm,'spec':protocol,'spec_sha256':digest(protocol),
            'research_decision':'INCONCLUSIVE','historical_claim':'POST_HOC_TRANSFER','external_history':'UNKNOWN',
            'candidate_fit_budget':'NOT_APPLICABLE','live_permission':False,'promotion_authorized':False,
            'control_arm_policy':'DISPLAY_COMPLETE_EXCLUDE_FROM_CANDIDATE_AGGREGATE',
            'warnings':['NUMERICAL_SCREEN_NOT_STRATEGY_VALIDITY','COUNTERFACTUALS_NOT_INDEPENDENT_SAMPLES']}


def run_comparison_stress(target,batch,rows,reference,rules,end_date,exit_policies,*,action_version,flow_version,
                          uncertainty,spec,benchmark=None,metrics_spec=None,baseline_arms=None,baseline_comparison=None,
                          deadline=None,checkpoint=None,on_progress=None):
    protocol=ComparisonExecutionStressSpec.model_validate(spec).model_dump(mode='json')
    stress=StressSpec.model_validate(protocol['stress'])
    source={'target':target,'batch':batch,'rows':rows,'reference':reference,'rules':rules,'end_date':str(end_date),
            'exit_policies':exit_policies,'actions':action_version,'flows':flow_version,'uncertainty':uncertainty.model_dump(mode='json') if hasattr(uncertainty,'model_dump') else uncertainty,
            'benchmark':benchmark,'metrics_spec':metrics_spec.model_dump(mode='json') if hasattr(metrics_spec,'model_dump') else metrics_spec}
    slots=[{'case':case,'arm_id':identifier,'status':'NOT_EXECUTED','arm':None,'error':None} for case in CASES for identifier in ARM_IDS]
    def publish(complete=False):
        if on_progress is not None:on_progress(copy.deepcopy({'schema_version':'comparison-execution-progress-v1','slots':slots,'complete':complete}))
    def check():
        if checkpoint is not None:checkpoint()
        if deadline is not None and time.monotonic()>deadline:fail('COMPARISON_TIME_BUDGET','比较压力超过预登记时限，保留执行快照而不发布部分报告')
    def progress(case,identifier,arm):
        slot=next(s for s in slots if s['case']==case and s['arm_id']==identifier)
        slot.update(status='RUNNING_UNKNOWN' if arm is None else arm['status'],arm=copy.deepcopy(arm),error=arm.get('error') if arm else None)
        publish()
    publish();check()
    axis=_axis(reference,rules,target['account'],target['policy']['allowed_symbols'],aware(batch['decision_time']).astimezone(TZ).date().isoformat(),str(end_date))
    cases=[]
    for name in CASES:
        check()
        record={'case':name,'arms':[],'comparison':None,'status':'NOT_EXECUTED','error':None,'decision':'INCONCLUSIVE'}
        record['provenance']={'kind':'SYNTHETIC_COUNTERFACTUAL','source_sha256':digest(source),'forecasts':'FROZEN_NOT_RETRAINED'}
        try:
            with localcontext() as ctx:
                ctx.prec=40
                policy,changed_rows,changed_rules,delay,changes=_transform(name,stress,target['policy'],rows,rules,axis)
            record['provenance'].update(policy_sha256=digest(policy),rows_sha256=digest(changed_rows),rules_sha256=digest(changed_rules),execution_delay_sessions=delay,changes=changes)
        except (ValueError,HTTPException) as exc:
            status='FAILED' if isinstance(exc,(HTTPException,ValidationError)) else 'NOT_APPLICABLE'
            error={'code':'SCENARIO_TRANSFORM_REJECTED','detail':exc.detail if isinstance(exc,HTTPException) else str(exc)}
            record.update(status=status,error=error)
            for identifier in ARM_IDS:
                arm={'arm_id':identifier,'status':status,'target':None,'report':None,'error':error};record['arms'].append(arm);progress(name,identifier,arm)
            cases.append(record);continue
        check()
        try:
            changed_target=target if name=='BASELINE' else build_target(batch,policy,target['account'],changed_rows,reference,changed_rules,action_version=action_version,flow_version=flow_version)
            if name=='CONCENTRATION':
                equal_batch=copy.deepcopy(batch)
                for row in equal_batch['rows']:row['score']=0
                equal_policy={**policy,'top_n':len(policy['allowed_symbols'])}
                equal_target=build_target(equal_batch,equal_policy,target['account'],changed_rows,reference,changed_rules,action_version=action_version,flow_version=flow_version)
                if set(equal_target.get('excluded_symbols',[]))!=set(changed_target.get('excluded_symbols',[])):
                    raise ValueError('CONCENTRATION_COMMON_ELIGIBILITY_CONFLICT')
        except (ValueError,HTTPException) as exc:
            error={'code':'SCENARIO_TARGET_REJECTED','detail':exc.detail if isinstance(exc,HTTPException) else str(exc)}
            status='NOT_APPLICABLE' if name=='CONCENTRATION' else 'FAILED'
            record.update(status=status,error=error)
            for identifier in ARM_IDS:
                arm={'arm_id':identifier,'status':status,'target':None,'report':None,'error':error};record['arms'].append(arm);progress(name,identifier,arm)
            cases.append(record);continue
        if name=='BASELINE' and baseline_arms is not None:
            arms=copy.deepcopy(baseline_arms);comparison=copy.deepcopy(baseline_comparison)
        else:
            arms=compare_targets(changed_target,batch,changed_rows,reference,changed_rules,end_date,exit_policies,
                action_version=action_version,flow_version=flow_version,execution_delay_sessions=delay,
                checkpoint=check,on_arm_progress=lambda identifier,arm:progress(name,identifier,arm))
            check()
            arms,comparison=evaluate_comparison(arms,changed_rows,flow_version,uncertainty,benchmark,metrics_spec=metrics_spec)
        check()
        record.update(arms=arms,comparison=comparison,status='COMPLETED' if all(a['status']=='COMPLETED' for a in arms) else 'FAILED')
        for arm in arms:progress(name,arm['arm_id'],arm)
        cases.append(record)
    baseline={a['arm_id']:a for a in cases[0]['arms']}
    for case in cases:
        effects={}
        for arm in case['arms']:
            base=baseline[arm['arm_id']]
            effects[arm['arm_id']]='BASELINE' if case['case']=='BASELINE' else 'NOT_COMPARABLE' if arm['status']!='COMPLETED' or base['status']!='COMPLETED' else 'NO_OBSERVABLE_EFFECT' if _outcome(arm)==_outcome(base) else 'OBSERVED_CHANGE'
            if arm['status']=='COMPLETED':
                orders=arm['report']['orders'];arm['order_execution_evidence']={'denominator':len(orders),'numerator':sum(o['filled_quantity']<o['quantity'] for o in orders),'status':'APPLICABLE' if orders else 'NOT_APPLICABLE','reason':None if orders else 'ZERO_ORDER_DENOMINATOR'}
        case['effect_by_arm']=effects
    # Keep the reused baseline byte-for-byte equal to the original five-arm output.
    for case in cases:
        case['order_execution_evidence_by_arm']={a['arm_id']:a.pop('order_execution_evidence') for a in case['arms'] if 'order_execution_evidence' in a}
    threshold=evaluate_comparison_thresholds(cases,protocol['thresholds']);check();publish(True)
    return {'schema_version':VERSION,'spec':protocol,'spec_sha256':digest(protocol),'source_sha256':digest(source),
            'cases':cases,'threshold_screen':threshold,'research_decision':'INCONCLUSIVE','live_permission':False,
            'warnings':['SYNTHETIC_EXECUTION_SENSITIVITY_ONLY','FROZEN_FORECASTS_NOT_RETRAINED','POST_HOC_TRANSFER_NOT_BLIND_TEST']}
