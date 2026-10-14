"""Frozen in-app DEVELOPMENT reports; no shadow or real-data authority expansion."""
from __future__ import annotations
import copy
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Literal
from fastapi import APIRouter,Request,HTTPException,Query
from pydantic import BaseModel,ConfigDict,Field
from .core import database,digest,now,require_running
from .portfolio_research import store_object,read_object,_list
from .shadow_reports import ReportPolicy,build_period_report

router=APIRouter()
ARMS=('candidate','equal_weight','cash')
LIMIT=16*1024*1024


def fail(code,message,status=409):raise HTTPException(status,{'code':code,'message':message})


def identity():
    names=('research_report_governance.py','research_report_replay.py','ledger_attribution.py','shadow_reports.py','portfolio_evaluation.py')
    return {name:hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest() for name in names}


class Strict(BaseModel):model_config=ConfigDict(extra='forbid')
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
def create_policy(body:ReportPolicy,request:Request):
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
    built=build_period_report(records,policy,period=report_input['period'],as_of=expected[-1]+'T23:59:59+08:00',
        strategy_version=report_input['plan_id'],version_start=expected[0],expected_sessions=expected,period_date=report_input['period_date'])
    if built['status']=='DISABLED':return built
    content=built['content']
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
