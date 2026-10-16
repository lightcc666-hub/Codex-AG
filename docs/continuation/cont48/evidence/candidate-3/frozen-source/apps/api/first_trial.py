"""Explicit synthetic first-use journey over existing DEVELOPMENT research APIs."""
from __future__ import annotations
import hashlib,json,time
from pathlib import Path
from datetime import date,timedelta
from decimal import Decimal
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,ConfigDict,Field,field_validator
from .core import database,digest,require_running,now
from .portfolio_research import store_object,read_object

router=APIRouter()
BOUNDARIES=['SYNTHETIC_SOFTWARE_TRIAL_NOT_REAL_RESEARCH_ACCEPTANCE','REAL_DATA_QUALIFICATION_UNKNOWN','WINDOWS_NOT_VERIFIED','NO_FINAL_ACCESS_OR_AUTOMATIC_PROMOTION','LIVE_DISABLED']

class TrialInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(default='首次合成研究',min_length=1,max_length=80)
    cash_cny:str=Field(default='100000.00',pattern=r'^\d{1,8}\.\d{2}$')
    max_holding_sessions:int=Field(default=3,strict=True,ge=1,le=20)
    @field_validator('cash_cny')
    @classmethod
    def cash(cls,v):
        if not Decimal('10000')<=Decimal(v)<=Decimal('10000000'):raise ValueError('初始现金须在10000.00至10000000.00元之间')
        return v
    @field_validator('name')
    @classmethod
    def name_valid(cls,v):
        if not v.strip():raise ValueError('请填写名称')
        return v.strip()
class RegisterInput(TrialInput):
    expected_preview_sha256:str=Field(pattern='^[a-f0-9]{64}$')

def fail(code,message,status=409):raise HTTPException(status,{'code':code,'message':message})

def trial_inputs(body):
    from .data import demo_payload
    raw=demo_payload().model_dump(mode='json');raw['name']='首次试用：自著合成日线';raw['source']='first-trial-synthetic-v1'
    for row in raw['rows']:
        row['limit_up_price']=str((Decimal(row['high'])*Decimal('1.2')).quantize(Decimal('.01')))
        row['limit_down_price']=str((Decimal(row['low'])*Decimal('.8')).quantize(Decimal('.01')))
    dates=sorted({r['date'] for r in raw['rows']});symbols=sorted({r['symbol'] for r in raw['rows']})
    days=[];day=date.fromisoformat(dates[0]);last=date.fromisoformat(dates[-1])
    while day<=last:
        days.extend({'date':day.isoformat(),'exchange':exchange,'is_open':day.weekday()<5,'available_at':'2024-01-01T00:00:00+08:00','reason':'自著合成工作日日历，非真实交易所日历'} for exchange in ('SH','SZ'));day+=timedelta(days=1)
    instruments=[]
    for s in symbols:
        exchange,code=s.split('.');base={'effective_from':'2000-01-01','available_at':'2000-01-01T00:00:00+08:00'}
        instruments.append({'instrument_id':'ins_'+exchange+'_'+code,'exchange':exchange,'local_code':code,'listed_at':'2000-01-01','name_history':[{**base,'name':'合成证券'+code}],'status_history':[{**base,'status':'TRADING'}]})
    reference={'name':'首次试用合成参考','source':'first-trial-synthetic-v1','source_version':'1','source_document':'fixture://first-trial/v1','license':'项目自著合成数据；不含真实市场授权','synthetic':True,'provenance':'synthetic_fixture','coverage_start':dates[0],'coverage_end':dates[-1],'instruments':instruments,'calendar':days}
    end=lambda d:d+'T23:59:59.999999+08:00'
    policy={'id':'first-trial-policy','version':1,'strategy_version':'first-trial-fixed-v1','top_n':2,'allowed_symbols':symbols,'max_weight':'0.6','cash_buffer':'0.05','max_participation':'0.01','slippage_bps':'5','valid_until':end(dates[-1]),'session_close_time':'15:00','data_cutoff_time':'16:00'}
    account=lambda label,day:{'id':label,'version':1,'as_of':end(day),'cash_cny':body.cash_cny,'frozen_cash_cny':'0.00','lots':[]}
    rule={'rule_id':'first-trial-mainboard','symbols':symbols,'board':'MAINBOARD','effective_from':dates[0],'effective_to':(last+timedelta(days=1)).isoformat(),'available_at':'2024-01-01T00:00:00+08:00','tplus_sessions':1,'buy_lot_size':100,'sell_lot_size':100,'allow_odd_lot_full_exit':True,'tick_size':'0.01','commission_rate_buy':'0.0003','commission_rate_sell':'0.0003','min_commission_cny_buy':'5.00','min_commission_cny_sell':'5.00','stamp_rate_buy':'0','stamp_rate_sell':'0.0005','transfer_rate_buy':'0','transfer_rate_sell':'0','account_agreement':'合成软件假设，不是当前真实税费或账户协议'}
    actions={'id':'first-trial-actions','version':1,'source_version':'synthetic-v1','synthetic':True,'available_at':'2024-01-01T00:00:00+08:00','coverage':[{'symbol':s,'coverage_start':dates[0],'coverage_end':dates[-1],'status':'COMPLETE'} for s in symbols],'actions':[]}
    flows={'id':'first-trial-flows','version':1,'synthetic':True,'coverage_start':dates[0],'coverage_end':dates[-1],'completeness':'COMPLETE','valuation_policy':'EXACT_SESSION_CLOSE','flows':[]}
    rng=lambda a,b:{'start':dates[a],'end':dates[b]}
    protocol={'name':body.name,'question':'核对合成输入、实际开发计算和持有退出证据','hypothesis':'工程可复现不证明策略有效','research_view_id':None,'model':{'factors':['momentum','volume_ratio'],'lookback':2,'horizon':1,'candidate_alphas':[.1,1.]},'plan':{'id':'first-trial-two-expanding','version':1,'mode':'EXPANDING','refit_every_sessions':13,'folds':[{'fold_id':'F1','train':rng(0,24),'validation':rng(27,34),'test':rng(37,45),'refit_cutoff':end(dates[34])},{'fold_id':'F2','train':rng(0,37),'validation':rng(40,47),'test':rng(50,58),'refit_cutoff':end(dates[47])}],'final_holdout':rng(62,79),'evaluation_cutoff':end(dates[61]),'final_evaluation_cutoff':end(dates[79]),'embargo':{'label_horizon_sessions':1,'publish_delay_sessions':0}},'uncertainty':{'method':'PAIRED_CIRCULAR_MOVING_BLOCK','block_length':2,'repetitions':50,'seed':7,'confidence':'0.95','minimum_sessions':20},'method_known_at':'2024-01-01T00:00:00+08:00','historical_claim':'POST_HOC_TRANSFER','research_source':{'kind':'USER_PROPOSAL','id':'first-trial-self-authored','version':'1','known_at':'2024-01-01T00:00:00+08:00'},'max_seconds':60,
        'governance':{'candidate_ids':[f+':alpha:'+format(a,'.17g') for f in ('F1','F2') for a in (.1,1.)],'primary_metric':'TOTAL_RETURN_DIFFERENCE_VS_TRADABLE_EQUAL_WEIGHT','search_budget':4,'prior_screening_attempts':0,'correction_method':'NO_SIGNIFICANCE_CLAIM','rationale':'只记录当前合成试用；不证明外部未登记试验为零'}}
    schedule={'id':'first-trial-daily','version':1,'rebalance_every_forecast_sessions':1,'gap_policy':'KEEP_PENDING','cross_fold_policy':'CARRY','receivable_policy':'BLOCK_WHILE_RECEIVABLES','stale_policy':'BLOCK_REBALANCE','partial_universe_policy':'BLOCK_DAY','order_replace_policy':'KEEP_IDENTICAL_CANCEL_CHANGED'}
    exit_policy={'id':'first-trial-max-holding','version':1,'kind':'MAX_HOLDING_SESSIONS','max_holding_sessions':body.max_holding_sessions}
    report_policy={'enabled_periods':['DAILY','WEEKLY','MONTHLY'],'timezone':'Asia/Shanghai','week_boundary':'MONDAY','month_boundary':'CALENDAR_MONTH','valuation_cutoff':'16:00:00','benchmark_id':None,'benchmark_mode':'EQUAL_WEIGHT','fee_basis':'AFTER_COST','cashflow_method':'SEGMENTED_TWR','delivery_scope':'IN_APP','cost_policy':{'method':'FIFO_CENTS_V1','initial_cost_basis':[]}}
    return {'raw':raw,'reference':reference,'policy':policy,'development_account':account('first-trial-dev',dates[37]),'final_account':account('first-trial-final',dates[62]),'rules':{'id':'first-trial-rules','version':1,'provenance':'SYNTHETIC_ASSUMPTION','rules':[rule]},'actions':actions,'flows':flows,'protocol':protocol,'schedule':schedule,'exit_policy':exit_policy,'report_policy':report_policy,'dates':dates}

def preview_value(body):
    from .walkforward_research import code_identity,environment
    from .research_report_governance import identity
    inputs=trial_inputs(body);raw=inputs['raw'];dates=inputs['dates']
    value={'config':body.model_dump(),'inputs':inputs,'identity':{'first_trial.py':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'training':code_identity(),'report':identity()},'environment':environment()}
    return {'preview_sha256':digest(value),'config':body.model_dump(),'summary':{'synthetic':True,'symbols':inputs['policy']['allowed_symbols'],'start_date':dates[0],'end_date':dates[-1],'row_count':len(raw['rows']),'development_end':dates[58],'period_date':dates[58],'initial_cash_cny':body.cash_cny,'exit_kind':'MAX_HOLDING_SESSIONS','max_holding_sessions':body.max_holding_sessions,'fee_basis':'AFTER_COST'},'protocol':{k:v for k,v in inputs.items() if k not in ('raw','reference','dates')},'not_authorized':BOUNDARIES}

def trial_list(var):
    with database(var) as c:ids=[r[0] for r in c.execute("SELECT id FROM portfolio_objects WHERE kind='first_trial' ORDER BY created_at,id LIMIT 201")]
    if len(ids)>200:fail('FIRST_TRIAL_HISTORY_BUDGET','首次试用历史超过200条，请使用既有研究入口查询，不能截断历史')
    return [read_object(var,i,'first_trial') for i in ids]

@router.get('/first-trial/status')
def status(request:Request):
    from .platform import controls
    v=request.app.state.var_dir;control=controls(request)
    with database(v) as c:worker=bool(c.execute('SELECT 1 FROM worker_presence WHERE last_seen>?',(time.time()-30,)).fetchone())
    return {'version':(Path(__file__).resolve().parents[2]/'VERSION').read_text().strip(),'role':request.state.actor,'worker_ready':worker,'stopped':control['stopped'],'stop_reason':control['reason'],'live_enabled':False,'trials':[{'id':t['id'],'plan_id':t['content']['plan_id'],'name':t['content']['config']['name'],'period_date':t['content']['period_date']} for t in trial_list(v)]}

@router.post('/first-trial/preview')
def preview(body:TrialInput,request:Request):return preview_value(body)

@router.post('/first-trial/register',status_code=201)
def register(body:RegisterInput,request:Request):
    var=request.app.state.var_dir;require_running(var);config=TrialInput(**body.model_dump(exclude={'expected_preview_sha256'}));checked=preview_value(config)
    if checked['preview_sha256']!=body.expected_preview_sha256:fail('FIRST_TRIAL_PREVIEW_CHANGED','输入或代码版本变化，请重新预览协议')
    for old in trial_list(var):
        if old['content']['preview_sha256']==body.expected_preview_sha256:return detail(old['id'],request)
    inputs=trial_inputs(config)
    from .reference_data import import_reference,ReferenceImport
    from .data import import_dataset,DatasetImport
    from .portfolio_engine import PortfolioPolicy,AccountSnapshot,Rules
    from .portfolio_actions import ActionVersion,FlowVersion
    from .walkforward_research import create_plan,PlanInput
    from .research_report_governance import ResearchReportPolicy
    ref=import_reference(ReferenceImport.model_validate(inputs['reference']),request)
    raw={**inputs['raw'],'reference_version_id':ref['id']};dataset=import_dataset(DatasetImport.model_validate(raw),request)
    objects={}
    for name,kind,cls in [('policy','policy',PortfolioPolicy),('development_account','account',AccountSnapshot),('final_account','account',AccountSnapshot),('rules','rules',Rules),('actions','actions',ActionVersion),('flows','flows',FlowVersion),('report_policy','research_report_policy',ResearchReportPolicy)]:
        objects[name]=store_object(var,kind,cls.model_validate(inputs[name]).model_dump(mode='json'))
    portfolio={**{k:objects[v]['id'] for k,v in [('policy_id','policy'),('rules_id','rules'),('development_account_id','development_account'),('final_account_id','final_account'),('action_version_id','actions'),('flow_version_id','flows')]},'schedule':inputs['schedule'],'exit_policy':inputs['exit_policy']}
    # One coordinated transaction binds newly created plan, first policy and trial.
    # All dependencies above are content-addressed; failed preparation is reusable.
    with database(var):
        plan=create_plan(PlanInput.model_validate({**inputs['protocol'],'dataset_id':dataset['id'],'portfolio':portfolio}),request)
        store_object(var,'research_report_binding',{'plan_id':plan['id'],'policy_id':objects['report_policy']['id'],'previous_sha256':None,'sequence':1,'reason':'用户明确确认首次试用固定报告政策','actor':request.state.actor,'created_at':now()})
        trial=store_object(var,'first_trial',{'schema_version':'first-trial-v1','preview_sha256':checked['preview_sha256'],'config':config.model_dump(),'plan_id':plan['id'],'plan_sha256':plan['content_sha256'],'dataset_id':dataset['id'],'policy_id':objects['report_policy']['id'],'period_date':inputs['dates'][58],'boundaries':BOUNDARIES})
    return detail(trial['id'],request)

@router.get('/first-trial/{identifier}')
def detail(identifier:str,request:Request):
    var=request.app.state.var_dir;trial=read_object(var,identifier,'first_trial');value=trial['content'];plan=read_object(var,value['plan_id'],'wf_plan')
    if plan['content_sha256']!=value['plan_sha256']:fail('FIRST_TRIAL_PLAN_IDENTITY','原计划身份不一致')
    with database(var) as c:
        row=c.execute("SELECT j.id,j.status,j.error FROM walkforward_runs r JOIN jobs j ON j.id=r.job_id WHERE r.plan_id=? AND r.phase='DEVELOPMENT' ORDER BY r.requested_at DESC LIMIT 1",(value['plan_id'],)).fetchone()
        ids=[r[0] for r in c.execute("SELECT id FROM portfolio_objects WHERE kind='research_period_report' ORDER BY created_at,id LIMIT 1001")]
    if len(ids)>1000:fail('FIRST_TRIAL_REPORT_HISTORY_BUDGET','报告历史超过有界查询预算，不能静默截断')
    reports=[i for i in ids if read_object(var,i,'research_period_report')['content']['source']['plan_id']==value['plan_id']]
    job=dict(row) if row else None;next_step='RUN_DEVELOPMENT' if not job else 'WAIT_FOR_JOB' if job['status'] in ('QUEUED','RUNNING','CANCEL_REQUESTED') else 'GENERATE_REPORT' if job['status']=='SUCCEEDED' else 'INSPECT_FAILURE'
    from .data_withdrawals import impact_overlay
    eligibility=impact_overlay(var,{},[value['dataset_id']])['reassessment']
    if not eligibility['new_runs_allowed']:next_step='BLOCKED_SOURCE'
    return {**value,'id':identifier,'job':job,'report_ids':reports,'next_step':next_step,'source_eligibility':eligibility}
