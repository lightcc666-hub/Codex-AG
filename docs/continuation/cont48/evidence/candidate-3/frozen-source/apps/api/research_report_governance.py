"""Frozen in-app DEVELOPMENT reports; no shadow or real-data authority expansion."""
from __future__ import annotations
import copy
import hashlib
import json
from datetime import date,datetime
from pathlib import Path
from typing import Literal
from fastapi import APIRouter,Request,HTTPException,Query
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator
from .core import database,digest,now,require_running
from .portfolio_research import store_object,read_object,_list
from .shadow_reports import ReportPolicy,build_period_report

router=APIRouter()
ARMS=('candidate','equal_weight','cash')
LIMIT=16*1024*1024


def fail(code,message,status=409):raise HTTPException(status,{'code':code,'message':message})


def identity():
    names=('research_report_governance.py','research_report_replay.py','ledger_attribution.py','shadow_reports.py','portfolio_evaluation.py','report_analysis.py','position_cycles.py')
    return {name:hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest() for name in names}


class Strict(BaseModel):model_config=ConfigDict(extra='forbid')
class InitialCost(Strict):
    event_id:str=Field(min_length=1,max_length=200)
    symbol:str=Field(min_length=1,max_length=100)
    quantity:int=Field(strict=True,gt=0,le=10**12)
    cost_cny:str=Field(pattern=r'^-?\d{1,18}(?:\.\d{1,2})?$')
    reason:str=Field(min_length=3,max_length=1000)
class CostPolicy(Strict):
    method:Literal['FIFO_CENTS_V1']='FIFO_CENTS_V1'
    initial_cost_basis:list[InitialCost]=Field(default_factory=list,max_length=100)
    @model_validator(mode='after')
    def unique(self):
        if len({p.event_id for p in self.initial_cost_basis})!=len(self.initial_cost_basis):raise ValueError('duplicate initial cost event')
        return self
class ResearchReportPolicy(ReportPolicy):
    fee_basis:Literal['AFTER_COST','BEFORE_FEES_DIAGNOSTIC']='AFTER_COST'
    benchmark_mode:Literal['UNKNOWN','EQUAL_WEIGHT','CASH','EXTERNAL_REFERENCE']='UNKNOWN'
    cost_policy:CostPolicy=Field(default_factory=CostPolicy)
class BenchmarkObservation(Strict):
    date:date
    daily_return:str=Field(max_length=80)
    available_at:datetime
    @field_validator('daily_return')
    @classmethod
    def valid_return(cls,value):
        from decimal import Decimal,InvalidOperation
        try:
            n=Decimal(value)
            if not n.is_finite() or n<=-1 or n>100:raise ValueError('reference return out of bounds')
        except InvalidOperation:raise ValueError('reference decimal required')
        return value
    @field_validator('available_at')
    @classmethod
    def aware(cls,value):
        if value.tzinfo is None or value.utcoffset() is None:raise ValueError('reference timestamp requires timezone')
        return value
class BenchmarkInput(Strict):
    label:str=Field(min_length=1,max_length=200)
    source:str=Field(min_length=3,max_length=1000)
    synthetic:bool=Field(strict=True)
    return_kind:Literal['TOTAL_RETURN','PRICE_RETURN']
    observations:list[BenchmarkObservation]=Field(min_length=1,max_length=10000)
    @model_validator(mode='after')
    def sorted_unique(self):
        days=[p.date for p in self.observations]
        if days!=sorted(set(days)):raise ValueError('reference days must be sorted and unique')
        return self
class MonthlyReviewInput(Strict):
    expected_head_sha256:str|None=Field(default=None,pattern='^[a-f0-9]{64}$')
    assessment:Literal['OBSERVATION_ONLY','NEEDS_INVESTIGATION','RESEARCH_FOLLOWUP']
    findings:str=Field(min_length=3,max_length=4000)
    next_actions:str=Field(min_length=3,max_length=4000)
    reason:str=Field(min_length=3,max_length=1000)
class BindingInput(Strict):
    policy_id:str=Field(min_length=1,max_length=150)
    expected_head_sha256:str|None=Field(default=None,pattern='^[a-f0-9]{64}$')
    reason:str=Field(min_length=3,max_length=1000)
class ReportInput(Strict):
    plan_id:str=Field(min_length=1,max_length=150)
    arm:Literal['candidate','equal_weight','cash']
    period:Literal['DAILY','WEEKLY','MONTHLY']
    period_date:date
class GenerateInput(ReportInput):
    expected_preview_sha256:str=Field(pattern='^[a-f0-9]{64}$')


def binding_history(var,plan_id):
    read_object(var,plan_id,'wf_plan')
    with database(var) as c:
        rows=c.execute("SELECT id FROM portfolio_objects WHERE kind='research_report_binding' ORDER BY created_at,id LIMIT 1001").fetchall()
    if len(rows)>1000:fail('REPORT_HISTORY_BUDGET','报告政策历史超出本地有界读取预算')
    items=[read_object(var,row[0],'research_report_binding') for row in rows]
    items=sorted((item for item in items if item['content']['plan_id']==plan_id),key=lambda item:item['content']['sequence'])
    previous=None
    for sequence,item in enumerate(items,1):
        content=item['content']
        if content['sequence']!=sequence or content['previous_sha256']!=previous:fail('REPORT_POLICY_HISTORY_INTEGRITY','报告政策追加历史不连续')
        read_object(var,content['policy_id'],'research_report_policy')
        previous=item['content_sha256']
    return {'head_sha256':previous,'policy_id':items[-1]['content']['policy_id'] if items else None,'items':items}


@router.post('/research-report-policies',status_code=201)
def create_policy(body:ResearchReportPolicy,request:Request):
    require_running(request.app.state.var_dir)
    return store_object(request.app.state.var_dir,'research_report_policy',body.model_dump(mode='json'))
@router.get('/research-report-policies')
def policies(request:Request,limit:int=Query(100,ge=1,le=200)):
    return _list(request.app.state.var_dir,'research_report_policy',limit)
@router.get('/walk-forward-plans/{identifier}/report-policy')
def get_binding(identifier:str,request:Request):return binding_history(request.app.state.var_dir,identifier)
@router.post('/walk-forward-plans/{identifier}/report-policy',status_code=201)
def bind_policy(identifier:str,body:BindingInput,request:Request):
    var=request.app.state.var_dir;require_running(var)
    with database(var):
        history=binding_history(var,identifier);read_object(var,body.policy_id,'research_report_policy')
        if body.expected_head_sha256!=history['head_sha256']:fail('REPORT_POLICY_CHANGED','报告政策历史已变化，请刷新后重试')
        content={'plan_id':identifier,'policy_id':body.policy_id,'previous_sha256':history['head_sha256'],
                 'sequence':len(history['items'])+1,'reason':body.reason,'actor':request.state.actor,'created_at':now()}
        value=store_object(var,'research_report_binding',content)
    return {'head_sha256':value['content_sha256'],'policy_id':body.policy_id,'items':history['items']+[value]}


def build_research_report(arms,policy,report_input,source,flow_version):
    """Pure reporting over authoritative/reconstructed complete DEVELOPMENT arm facts."""
    from .portfolio_evaluation import evaluate_portfolio
    from .ledger_attribution import evaluate_ledger_attribution
    selected=arms[report_input['arm']];report=selected['report']
    evaluation=evaluate_portfolio(report,flow_version=flow_version)
    if selected['evaluation']!=evaluation:fail('RESEARCH_REPORT_EVALUATION_MISMATCH','源评价与账本独立重放不一致')
    days=[point['date'] for point in evaluation['unit_nav_points']]
    if not days or len(days)>10000:fail('RESEARCH_REPORT_SESSION_BUDGET','报告没有有效会话或超过会话预算')
    expected=source['expected_sessions']
    if not expected or expected!=sorted(set(expected)):fail('REPORT_CALENDAR_INVALID','固定开发期交易日历无效')
    records=[]
    for day in days:
        records.append({'run_id':source['development_report_id']+':'+report_input['arm']+':'+day,
            'business_date':day,'strategy_version':report_input['plan_id'],'status':'COMPLETED',
            'mode':'HISTORICAL_RESEARCH','synthetic':source['synthetic'],
            'completed_at':day+'T23:59:59+08:00',
            'result':{'status':'COMPLETED','evaluation':evaluation,'report':report}})
    base_policy={key:value for key,value in policy.items() if key in ReportPolicy.model_fields};base_policy['fee_basis']='AFTER_COST'
    built=build_period_report(records,base_policy,period=report_input['period'],as_of=expected[-1]+'T23:59:59+08:00',
        strategy_version=report_input['plan_id'],version_start=expected[0],expected_sessions=expected,period_date=report_input['period_date'])
    if built['status']=='DISABLED':return built
    content=built['content']
    # Old shadow snapshots carry terminal order objects. Never expose future
    # terminal status/fees/cancellations as a historical day-end order state.
    from decimal import Decimal
    for snapshot in content['daily_records']:
        # The period evaluator deliberately removes economic evidence for invalid
        # source times. Prefix projection must never restore that excluded data.
        if set(snapshot.get('exclusion_reasons',[])) & {'RESULT_AFTER_REPORT_CUTOFF','SOURCE_TIME_INVALID','SOURCE_TIME_UNAVAILABLE'}:
            snapshot['orders']=[]
            snapshot['order_evidence_scope']='EXCLUDED_BY_SOURCE_TIME_CUTOFF'
            continue
        day=snapshot['business_date'];observed=[]
        for order in report.get('orders',[]):
            fills=[f for f in report.get('fills',[]) if f['order_id']==order['order_id'] and f['date']<=day]
            blocks=[b for b in order.get('blocks',[]) if b.get('date','9999')<=day]
            if not fills and not blocks:continue
            observed.append({'order_id':order['order_id'],'symbol':order['symbol'],'side':order['side'],
                'observed_filled_quantity':sum(f['quantity'] for f in fills),
                'observed_fees_cny':str(sum((Decimal(f['fee_cny']) for f in fills),Decimal(0))),
                'blocks':copy.deepcopy(blocks),'status':'UNKNOWN_HISTORICAL_ORDER_STATE_WITHOUT_COMPLETE_CANCELLATION_TIMELINE'})
        snapshot['orders']=observed
        snapshot['order_evidence_scope']='OBSERVED_PREFIX_ONLY_NOT_TERMINAL_ORDER_STATE'
    if content['interval_end']<content['interval_start']:fail('REPORT_INTERVAL_INVALID','报告区间早于固定开发期会话',422)
    attribution=evaluate_ledger_attribution(report,flow_version=flow_version)
    daily=[item for item in attribution['daily'] if content['interval_start']<=item['date']<=content['interval_end']]
    from decimal import Decimal
    keys=('nav_change_cny','net_external_flow_cny','reconciliation_residual_cny')
    components=sorted({key for item in daily for key in item.get('components_cny',{})})
    def total(values):return str(sum((Decimal(value) for value in values),Decimal(0))) if values and all(value is not None for value in values) else None
    totals={key:total([item.get(key) for item in daily]) for key in keys}
    totals['status']='EXACT' if daily and all(item['status']=='EXACT' for item in daily) else 'UNKNOWN'
    totals['components_cny']={key:total([item.get('components_cny',{}).get(key) for item in daily]) for key in components}
    content.update(schema_version='research-period-report-v1',family='WALKFORWARD',phase='DEVELOPMENT',
        policy_id=source['policy_id'],source=copy.deepcopy(source),report_input=copy.deepcopy(report_input),
        attribution={**attribution,'status':totals['status'],'daily':daily,'totals':totals,'scope':'REPORT_INTERVAL_DAILY_ACCOUNTING_COMPONENTS_NOT_TWR_CONTRIBUTIONS'})
    content['policy']=copy.deepcopy(policy)
    content['schema_version']='research-period-report-v2'
    from .report_analysis import build_analysis
    content['analysis']=build_analysis(arms,policy,content,source,flow_version)
    content['official_evaluation_fee_basis']='AFTER_COST'
    content['selected_return_view']=copy.deepcopy(content['analysis']['return_views']['before_fees_diagnostic' if policy['fee_basis']=='BEFORE_FEES_DIAGNOSTIC' else 'after_cost'])
    content['selected_return_view']['fee_basis']=policy['fee_basis']
    content['attribution_status']=totals['status']
    content['source_time_semantics']='FROZEN_HISTORICAL_SESSION_LABELS_NOT_ACTUAL_FORWARD_PUBLICATION_TIMES'
    return {**built,'content':content,'content_sha256':digest(content)}


def preview_value(var,body):
    from .walkforward_research import _current,_report
    obj,config,resolved=_current(var,body.plan_id)
    development=_report(var,body.plan_id,'DEVELOPMENT')
    if not development['content'].get('portfolio'):fail('REPORT_PORTFOLIO_REQUIRED','计划未登记连续组合研究',422)
    history=binding_history(var,body.plan_id)
    if not history['policy_id']:fail('REPORT_POLICY_REQUIRED','请先绑定报告政策',422)
    policy=read_object(var,history['policy_id'],'research_report_policy')
    objects=obj['content']['portfolio_protocol']['objects'];meta=resolved[0]
    source={'family':'WALKFORWARD','phase':'DEVELOPMENT','plan_id':obj['id'],'plan_sha256':obj['content_sha256'],
        'development_report_id':development['id'],'development_report_sha256':development['content_sha256'],
        'policy_id':policy['id'],'policy_sha256':policy['content_sha256'],'policy_head_sha256':history['head_sha256'],
        'identity':identity(),'synthetic':meta.get('synthetic') is True,
        'flow_sha256':digest(objects['flows']['content']),
        'expected_sessions':[day for day in resolved[2] if str(config.plan.folds[0].test.start)<day<=str(config.plan.folds[-1].test.end)]}
    from .shadow_reports import _period
    from .report_analysis import prediction_context
    _,period_end=_period(body.period,body.period_date)
    effective_end=min(str(period_end),source['expected_sessions'][-1])
    context={'predictions':prediction_context(development['content'],effective_end,policy['content']['valuation_cutoff']),
             'research_gate_reference':copy.deepcopy(development['content']['portfolio'].get('research_gate',{'status':'UNKNOWN','reason':'NO_REGISTERED_RESEARCH_GATE'}))}
    if config.governance is not None:
        from .research_governance import summarize
        context['trial_accounting']=summarize(var,body.plan_id)
    else:context['trial_accounting']={'status':'UNKNOWN','reason':'NO_REGISTERED_TRIAL_PROTOCOL'}
    if policy['content'].get('benchmark_mode')=='EXTERNAL_REFERENCE' and policy['content'].get('benchmark_id'):
        with database(var) as c:
            exists=c.execute("SELECT 1 FROM portfolio_objects WHERE id=? AND kind='research_report_benchmark'",(policy['content']['benchmark_id'],)).fetchone()
        context['benchmark']=read_object(var,policy['content']['benchmark_id'],'research_report_benchmark') if exists else None
    source['analysis_context']=context
    inputs=body.model_dump(mode='json',exclude={'expected_preview_sha256'})
    try:built=build_research_report(development['content']['portfolio']['arms'],policy['content'],inputs,source,objects['flows']['content'])
    except ValueError as exc:fail('REPORT_INTERVAL_INVALID','报告区间与固定会话不匹配',422)
    frozen={'source':source,'policy':policy['content'],'report_input':inputs,'report':built}
    return {'status':built['status'],'preview_sha256':digest(frozen),**frozen}


@router.post('/research-reports/preview')
def preview(body:ReportInput,request:Request):return preview_value(request.app.state.var_dir,body)
@router.post('/research-reports',status_code=201)
def generate(body:GenerateInput,request:Request):
    var=request.app.state.var_dir;require_running(var)
    with database(var):
        value=preview_value(var,body)
        if value['preview_sha256']!=body.expected_preview_sha256:fail('REPORT_SOURCE_CHANGED','报告来源、政策或评价器变化，请重新预览')
        if value['status']=='DISABLED':return {'status':'DISABLED','new_report_generated':False}
        return store_object(var,'research_period_report',value['report']['content'])
@router.get('/research-reports')
def reports(request:Request,limit:int=Query(100,ge=1,le=200)):
    return _list(request.app.state.var_dir,'research_period_report',limit)
@router.get('/research-reports/{identifier}')
def report_detail(identifier:str,request:Request):return read_object(request.app.state.var_dir,identifier,'research_period_report')
@router.get('/research-reports/{identifier}/bundle')
def report_bundle(identifier:str,request:Request):
    from .walkforward_research import training_replay_bundle
    from .research_report_replay import freeze_report_bundle
    var=request.app.state.var_dir;report=read_object(var,identifier,'research_period_report');content=report['content']
    if content['source']['identity']!=identity():fail('REPORT_CODE_CHANGED','历史报告评价代码变化，不能伪称已按原代码冻结重建包')
    envelope=training_replay_bundle(content['report_input']['plan_id'],request,scope='DEVELOPMENT')
    if envelope['bundle']['provenance']['development_report_sha256']!=content['source']['development_report_sha256']:
        fail('REPORT_SOURCE_CHANGED','当前训练包不属于报告固定来源')
    return freeze_report_bundle(envelope,report)


@router.post('/research-report-benchmarks',status_code=201)
def create_benchmark(body:BenchmarkInput,request:Request):
    require_running(request.app.state.var_dir)
    content=body.model_dump(mode='json')
    content.update(qualification_status='SYNTHETIC_ENGINEERING_ONLY' if body.synthetic else 'UNKNOWN',license_status='UNKNOWN',authority_verified=False)
    return store_object(request.app.state.var_dir,'research_report_benchmark',content)

@router.get('/research-report-benchmarks')
def benchmarks(request:Request,limit:int=Query(100,ge=1,le=200)):
    return _list(request.app.state.var_dir,'research_report_benchmark',limit)

def monthly_review_history(var,identifier):
    report=read_object(var,identifier,'research_period_report')
    if report['content']['period']!='MONTHLY':fail('MONTHLY_REPORT_REQUIRED','月度评审只能引用固定月报',422)
    with database(var) as c:
        rows=c.execute("SELECT id FROM portfolio_objects WHERE kind='research_monthly_review' ORDER BY created_at,id LIMIT 1001").fetchall()
    if len(rows)>1000:fail('MONTHLY_REVIEW_BUDGET','月度评审超过有界读取预算')
    items=[read_object(var,r[0],'research_monthly_review') for r in rows]
    items=sorted((i for i in items if i['content']['report_id']==identifier),key=lambda i:i['content']['sequence'])
    head=None
    for n,item in enumerate(items,1):
        v=item['content']
        if v['sequence']!=n or v['previous_sha256']!=head or v['report_sha256']!=report['content_sha256']:fail('MONTHLY_REVIEW_INTEGRITY','月度评审链或报告引用不一致')
        head=item['content_sha256']
    return {'report_id':identifier,'report_sha256':report['content_sha256'],'head_sha256':head,'items':items,'promotion_authorized':False}

@router.get('/research-reports/{identifier}/monthly-reviews')
def monthly_reviews(identifier:str,request:Request):return monthly_review_history(request.app.state.var_dir,identifier)

@router.post('/research-reports/{identifier}/monthly-reviews',status_code=201)
def append_monthly_review(identifier:str,body:MonthlyReviewInput,request:Request):
    var=request.app.state.var_dir;require_running(var)
    with database(var):
        history=monthly_review_history(var,identifier)
        if history['head_sha256']!=body.expected_head_sha256:fail('MONTHLY_REVIEW_CHANGED','月度评审已变化，请读取最新历史后重试')
        content={**body.model_dump(exclude={'expected_head_sha256'}),'report_id':identifier,'report_sha256':history['report_sha256'],
            'previous_sha256':history['head_sha256'],'sequence':len(history['items'])+1,'actor':request.state.actor,'created_at':now(),
            'promotion_authorized':False,'effect':'OBSERVATION_RECORD_ONLY_NO_APPROVAL_OR_EXECUTION'}
        value=store_object(var,'research_monthly_review',content)
    return {**history,'head_sha256':value['content_sha256'],'items':history['items']+[value]}
