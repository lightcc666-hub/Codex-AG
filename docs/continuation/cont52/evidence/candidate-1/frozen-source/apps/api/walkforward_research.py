"""Immutable chronological research plans, frozen selection and separate final evaluator."""
from __future__ import annotations
import hashlib,json,time
from datetime import datetime
from pathlib import Path
from typing import Literal
import numpy as np
from fastapi import APIRouter,Request,Query,HTTPException
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator
from . import prediction_protocol as pp
from .core import database,db,digest,now,require_running
from .portfolio_research import read_object,store_object,_list
from .models import ModelExperiment,Factor
from .walkforward_engine import WalkForwardPlan,run_walkforward,evaluate_final_holdout,_validate,VERSION
from .comparison_evaluation import BootstrapSpec
from .research_metrics import MetricsSpec,evaluate_research_metrics
from .research_stress import StressSpec,run_stress_matrix
from .research_gate import ResearchGateSpec,evaluate_research_gate
from . import research_governance as governance
from .research_governance import GovernanceSpec
from .research_access import bounded_access,record_event,state,lineage
from .portfolio_engine import aware
from . import research_campaign as campaign
from .research_campaign import CampaignBinding
router=APIRouter()

def fail(code,message,status=409):raise HTTPException(status,{'code':code,'message':message})
def code_identity():
    names=('research_campaign.py','research_campaign_statistics.py','research_gate.py','research_training_replay.py','research_stress.py','research_governance.py','research_replay.py','research_metrics.py','walkforward_predictions.py','walkforward_portfolio_engine.py','portfolio_engine.py','portfolio_actions.py','portfolio_evaluation.py','walkforward_research.py','walkforward_engine.py','research_access.py','models.py','data.py','reference_data.py','research_adjustments.py','research_views.py','jobs.py','security.py')
    return {name:hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest() for name in names}
def environment():
    import platform
    root=Path(__file__).resolve().parents[2]
    return {'python':platform.python_version(),'numpy':np.__version__,'locks':{p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in ('requirements.lock','apps/web/pnpm-lock.yaml')},'git_commit':None,'clean_environment_reconstruction_verified':False}
def init_db(var):
    from .research_access import init_db as access_init
    access_init(var)
    governance.init_db(var)
    with database(var) as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS walkforward_runs(plan_id TEXT NOT NULL,phase TEXT NOT NULL,job_id TEXT NOT NULL UNIQUE,requested_at TEXT NOT NULL,PRIMARY KEY(plan_id,phase));
        CREATE TRIGGER IF NOT EXISTS wf_run_update BEFORE UPDATE ON walkforward_runs BEGIN SELECT RAISE(ABORT,'walkforward attempts immutable'); END;
        CREATE TRIGGER IF NOT EXISTS wf_run_delete BEFORE DELETE ON walkforward_runs BEGIN SELECT RAISE(ABORT,'walkforward attempts retained'); END;
        CREATE TABLE IF NOT EXISTS walkforward_reports(plan_id TEXT NOT NULL,phase TEXT NOT NULL,job_id TEXT NOT NULL UNIQUE,report_id TEXT NOT NULL,PRIMARY KEY(plan_id,phase));
        CREATE TRIGGER IF NOT EXISTS wf_report_update BEFORE UPDATE ON walkforward_reports BEGIN SELECT RAISE(ABORT,'walkforward reports immutable'); END;
        CREATE TRIGGER IF NOT EXISTS wf_report_delete BEFORE DELETE ON walkforward_reports BEGIN SELECT RAISE(ABORT,'walkforward reports retained'); END;
        CREATE TABLE IF NOT EXISTS walkforward_selections(plan_id TEXT PRIMARY KEY,selection_id TEXT NOT NULL UNIQUE);
        CREATE TRIGGER IF NOT EXISTS wf_selection_update BEFORE UPDATE ON walkforward_selections BEGIN SELECT RAISE(ABORT,'walkforward selection immutable'); END;
        CREATE TRIGGER IF NOT EXISTS wf_selection_delete BEFORE DELETE ON walkforward_selections BEGIN SELECT RAISE(ABORT,'walkforward selection retained'); END;''')
class Strict(BaseModel):model_config=ConfigDict(extra='forbid')
class ModelSpec(Strict):
    factors:list[Factor]=Field(min_length=1,max_length=5)
    lookback:int=Field(ge=2,le=20,strict=True)
    horizon:int=Field(ge=1,le=10,strict=True)
    candidate_alphas:list[float]=Field(min_length=1,max_length=8)
    @field_validator('candidate_alphas',mode='before')
    @classmethod
    def alphas(cls,v):return ModelExperiment.allowed_alphas(v)
    @field_validator('factors')
    @classmethod
    def factors_unique(cls,v):return ModelExperiment.unique_factors(v)
class ResearchSource(Strict):
    kind:Literal['USER_PROPOSAL','PAPER','LLM']
    id:str=Field(min_length=1,max_length=200)
    version:str=Field(min_length=1,max_length=200)
    known_at:datetime
    paper_version_date:datetime|None=None
    llm_provider:str|None=None
    llm_model:str|None=None
    prompt_version:str|None=None
    retrieval_cutoff:datetime|None=None
    @field_validator('known_at','paper_version_date','retrieval_cutoff')
    @classmethod
    def zoned(cls,v):return aware(v) if v else v
    @model_validator(mode='after')
    def details(self):
        if self.kind=='PAPER' and self.paper_version_date is None:raise ValueError('论文方法必须声明版本日期')
        if self.kind=='LLM' and not all([self.llm_provider,self.llm_model,self.prompt_version,self.retrieval_cutoff]):raise ValueError('LLM提案必须记录模型、提示版本及检索截止；不是知识隔离证明')
        return self
class PortfolioSchedule(Strict):
    id:str=Field(min_length=1,max_length=100)
    version:int=Field(strict=True,ge=1)
    rebalance_every_forecast_sessions:int=Field(strict=True,ge=1,le=60)
    gap_policy:Literal['KEEP_PENDING']
    cross_fold_policy:Literal['CARRY']
    receivable_policy:Literal['BLOCK_WHILE_RECEIVABLES']
    stale_policy:Literal['BLOCK_REBALANCE']
    partial_universe_policy:Literal['BLOCK_DAY']
    order_replace_policy:Literal['KEEP_IDENTICAL_CANCEL_CHANGED']

from .portfolio_engine import ExitPolicy,PortfolioPolicy,AccountSnapshot,Rules
class PortfolioProtocol(Strict):
    policy_id:str
    rules_id:str
    development_account_id:str
    final_account_id:str
    action_version_id:str
    flow_version_id:str
    exit_policy:ExitPolicy
    schedule:PortfolioSchedule

class PlanInput(pp.ProtocolInput,Strict):
    campaign:CampaignBinding|None=None
    portfolio:PortfolioProtocol|None=None
    metrics:MetricsSpec|None=None
    stress:StressSpec|None=None
    research_gate:ResearchGateSpec|None=None
    governance:GovernanceSpec|None=None
    name:str=Field(min_length=1,max_length=120)
    question:str=Field(min_length=1,max_length=2000)
    hypothesis:str=Field(min_length=1,max_length=2000)
    dataset_id:str=Field(pattern='^ds_[0-9a-f]{24}$')
    research_view_id:str|None=None
    model:ModelSpec
    plan:WalkForwardPlan
    uncertainty:BootstrapSpec
    method_known_at:datetime
    historical_claim:Literal['POST_HOC_TRANSFER']
    research_source:ResearchSource
    max_seconds:int=Field(default=30,ge=5,le=120,strict=True)
    @field_validator('method_known_at')
    @classmethod
    def zoned(cls,v):return aware(v)
    @model_validator(mode='after')
    def metrics_require_ledger(self):
        if (self.metrics is not None or self.stress is not None) and self.portfolio is None:
            raise ValueError('绩效指标协议必须绑定事前组合账户与成本后账本')
        if self.research_gate is not None and (self.portfolio is None or self.stress is None):
            raise ValueError('研究门槛必须绑定预登记组合与压力矩阵')
        if self.governance is not None:
            family=candidate_family(self)
            if set(self.governance.candidate_ids)!=set(family):
                raise ValueError('候选家族必须包含每个登记折与全部alpha，不能只登记赢家')
            if self.governance.search_budget<self.governance.prior_screening_attempts+len(family):
                raise ValueError('搜索预算须涵盖所有折和候选及前期筛选')
        return self

def candidate_family(body):
    return [f.fold_id+':alpha:'+format(a,'.17g') for f in body.plan.folds for a in body.model.candidate_alphas]

def _model(body):
    return ModelExperiment(name=body.name,dataset_id=body.dataset_id,research_view_id=body.research_view_id,**body.model.model_dump(),max_seconds=min(body.max_seconds,30),max_rows=20000)
def _metadata(var,body):
    from .data import get_dataset_manifest
    from .data_withdrawals import assert_dataset_active
    from .reference_data import get_reference
    assert_dataset_active(var,body.dataset_id);meta=get_dataset_manifest(var,body.dataset_id)
    if not meta['synthetic']:fail('WALKFORWARD_SYNTHETIC_ONLY','目前完成的是合成软件验证，真实来源须另验',422)
    if meta['row_count']>20000 or len(meta['symbols'])>20:fail('WALKFORWARD_DATA_BUDGET','逐折研究最多两万行和20只证券',422)
    if meta.get('contains_revisions'):fail('WALKFORWARD_REVISIONS','未经时点选定的多修订行情禁止进入滚动训练',422)
    if meta.get('normalization_lineage'):fail('WALKFORWARD_NORMALIZED_INPUT_UNSUPPORTED','封存读取尚未支持规范化派生快照全行复核',422)
    if not meta.get('reference_version_id'):fail('WALKFORWARD_REFERENCE_REQUIRED','需要固定完整证券历史与日历版本，不能从当前行情压缩时间轴',422)
    ref=get_reference(var,meta['reference_version_id'])
    axes={ex:sorted(d['date'] for d in ref['calendar'] if d['exchange']==ex and d['is_open'] and meta['start_date']<=d['date']<=meta['end_date']) for ex in ('SH','SZ')}
    if axes['SH']!=axes['SZ']:fail('WALKFORWARD_EXCHANGE_AXIS','当前适配要求沪深共同完整会话轴',422)
    axis=axes['SH'];model=_model(body);_validate(model,body.plan,axis)
    declared={x['exchange']+'.'+x['local_code'] for x in ref['instruments'] if x['listed_at']<=str(body.plan.final_holdout.end) and (not x.get('delisted_at') or x['delisted_at']>meta['start_date'])}
    if set(meta['symbols'])!=declared:fail('WALKFORWARD_HISTORICAL_UNIVERSE','快照必须覆盖固定参考期历史证券池，不能用当前幸存股票池回填',422)
    view=read_object(var,body.research_view_id,'research_view') if body.research_view_id else None
    if view:
        from .research_views import transform_identity,_sources
        from .research_adjustments import AdjustmentView
        content=view['content']
        if content['dataset_id']!=body.dataset_id or content['dataset_sha256']!=meta['content_sha256'] or content['reference_id']!=ref['id'] or content['reference_sha256']!=ref['content_sha256'] or content['transform_sha256']!=transform_identity():fail('WALKFORWARD_VIEW_DATASET','研究视图与固定快照、参考版本或转换代码不一致',422)
        _sources(var,AdjustmentView.model_validate(content['spec']))
    return meta,ref,axis,model,view

def _portfolio_protocol(var,body,meta,view):
    if body.portfolio is None:return None
    from .walkforward_engine import _end
    from .research_views import assert_action_source_active
    spec=body.portfolio
    assert_action_source_active(var,spec.action_version_id)
    ids={'policy':(spec.policy_id,'policy'),'rules':(spec.rules_id,'rules'),
         'development_account':(spec.development_account_id,'account'),'final_account':(spec.final_account_id,'account'),
         'actions':(spec.action_version_id,'actions'),'flows':(spec.flow_version_id,'flows')}
    objects={key:read_object(var,identifier,kind) for key,(identifier,kind) in ids.items()}
    policy=PortfolioPolicy.model_validate(objects['policy']['content'])
    Rules.model_validate(objects['rules']['content'])
    if set(policy.allowed_symbols)!=set(meta['symbols']):fail('WALKFORWARD_PORTFOLIO_UNIVERSE','组合允许池必须与预登记历史证券池完全一致',422)
    for name,day in [('development_account',body.plan.folds[0].test.start),('final_account',body.plan.final_holdout.start)]:
        account=AccountSnapshot.model_validate(objects[name]['content'])
        if account.lots or account.frozen_cash_cny!='0.00' or account.as_of!=_end(day):fail('WALKFORWARD_PORTFOLIO_ACCOUNT','开发/最终账户须独立事前登记：对应首测试日末精确时间、无初始持仓/冻结资金',422)
    actions=objects['actions']['content'];flows=objects['flows']['content']
    if not actions['synthetic'] or not flows['synthetic'] or flows['completeness']!='COMPLETE' or flows['valuation_policy']!='EXACT_SESSION_CLOSE':fail('WALKFORWARD_PORTFOLIO_COVERAGE','组合评价须声明完整合成公司行为及精确资金流覆盖',422)
    if view:
        versions=view['content']['spec']['action_versions']
        if {v['version_id'] for v in versions}!={spec.action_version_id}:fail('WALKFORWARD_PORTFOLIO_ACTION_VIEW','组合执行仅接受同一研究视图的单一公司行为版本；多修订适配尚未完成',422)
        hashes={a['action_id']:digest(a) for a in actions['actions']}
        if any(hashes.get(f['action_id'])!=f['action_sha256'] for f in view['content']['spec']['factors']):fail('WALKFORWARD_PORTFOLIO_ACTION_VIEW','研究调整与账本权益条款不一致',422)
    value={'spec':spec.model_dump(mode='json'),'objects':objects,'final_account_policy':'INDEPENDENT_PREREGISTERED_ACCOUNT',
           'controls':['CANDIDATE','EQUAL_WEIGHT','CASH'],'frozen_before_development':True,'scope':'SYNTHETIC_DECLARED_RULES_NOT_EMPIRICAL_ACCEPTANCE'}
    return {**value,'protocol_sha256':digest(value)}

def _identities(meta,ref,view):return {'dataset_id':meta['id'],'dataset_content':meta['content_sha256'],'dataset_file':meta['sha256'],'reference':ref['content_sha256'],'research_view':view['content_sha256'] if view else None}
def _current(var,identifier):
    obj=read_object(var,identifier,'wf_plan');body=PlanInput.model_validate(obj['content']['config'])
    if bool(body.prediction_protocol)!=bool(obj['content'].get('prediction_protocol')):pp.fail('PREDICTION_PROTOCOL_REQUIRED')
    if obj['content']['code_identity']!=code_identity() or obj['content']['environment']!=environment():fail('WALKFORWARD_CODE_ENVIRONMENT','代码或环境已变化，须保留旧版本并登记新计划')
    resolved=_metadata(var,body)
    if _identities(resolved[0],resolved[1],resolved[4])!=obj['content']['input_hashes']:fail('WALKFORWARD_INPUT_CHANGED','固定输入摘要已改变，禁止覆盖原研究')
    if obj['content'].get('prediction_protocol'):pp.verify(obj['content']['prediction_protocol'],obj['content']['config'])
    state(var,identifier)
    protocol=_portfolio_protocol(var,body,resolved[0],resolved[4])
    if protocol!=obj['content'].get('portfolio_protocol'):fail('WALKFORWARD_PORTFOLIO_IDENTITY','组合协议或固定对象摘要发生变化')
    return obj,body,resolved

def _overlay(var,obj,manifest):
    from .data_withdrawals import impact_overlay
    from .research_views import research_source_overlay
    body=manifest['content']['config'];value=impact_overlay(var,obj,[body['dataset_id']])
    if body.get('portfolio'):
        from .portfolio_research import action_review_overlay
        value=action_review_overlay(var,value,{'action_version_id':body['portfolio']['action_version_id']})
    if body['research_view_id']:
        v=read_object(var,body['research_view_id'],'research_view')
        value=research_source_overlay(var,value,[{'action_versions':v['content']['spec']['action_versions']}])
    return value

def _prediction_preview_arguments(body,request):
    meta,ref,axis,model,view=_metadata(request.app.state.var_dir,body)
    identity={**_identities(meta,ref,view),'code_identity':code_identity(),'environment':environment()}
    budget={'authority':'WALKFORWARD_EXISTING_BUDGET','limits':{'max_seconds':body.max_seconds,'max_rows':20000,
        'max_candidate_fits':len(body.plan.folds)*len(model.candidate_alphas)},'campaign_id':body.campaign.campaign_id if body.campaign else None}
    return identity,budget

@router.post('/walk-forward-plans/preview')
def preview_plan(body:PlanInput,request:Request):
    return pp.preview(body,'WALKFORWARD',*_prediction_preview_arguments(body,request))

@router.post('/walk-forward-plans',status_code=201)
def create_plan(body:PlanInput,request:Request):
    var=request.app.state.var_dir;require_running(var)
    protocol_preview=pp.prepare(body,'WALKFORWARD',*_prediction_preview_arguments(body,request)) if body.prediction_protocol is not None else pp.prepare(body,'WALKFORWARD',{}, {})
    if body.method_known_at>aware(now()) or body.research_source.known_at>aware(now()):fail('WALKFORWARD_METHOD_TIME','方法已知时间不能在未来',422)
    meta,ref,axis,model,view=_metadata(var,body)
    protocol=_portfolio_protocol(var,body,meta,view)
    content={'schema_version':VERSION,'portfolio_protocol':protocol,'config':body.model_dump(mode='json'),'model_config':model.model_dump(mode='json'),'input_hashes':_identities(meta,ref,view),'session_dates':axis,
             'universe':sorted(meta['symbols']),'market':'CN_A_SYNTHETIC','frequency':'1d','code_identity':code_identity(),'environment':environment(),
             'created_at':now(),'research_source_authority':'USER_DECLARED_NOT_EXTERNALLY_VERIFIED','selection_rule':'LAST_FOLD_VALIDATION_SELECTED_MODEL',
             'evaluator_version':VERSION,'benchmark':'TRAIN_MEAN_SAME_TEST_SAMPLES_NOT_TRADABLE_PORTFOLIO',
             'method_timing':{'method_known_at':body.method_known_at.isoformat(),'source':body.research_source.model_dump(mode='json'),'historical_claim':'POST_HOC_TRANSFER','blind_test':False,'llm_knowledge_contamination':'NOT_EXCLUDED_BY_OFFLINE_MODE_OR_SELF_REPORTED_TRAINING_CUTOFF'},
             'budget':{'max_folds':len(body.plan.folds),'max_candidates_per_fold':len(model.candidate_alphas),'max_candidate_fits':len(body.plan.folds)*len(model.candidate_alphas),'max_seconds_per_task':body.max_seconds,'max_rows':20000,'paid_calls':0,'external_calls':0,'max_final_reservations_per_plan':1}}
    if protocol_preview is not None:content['prediction_protocol']=pp.freeze(protocol_preview,content['config'],request.state.actor)
    with db(request) as c:
        obj=store_object(var,'wf_plan',content)
        campaign.bind_plan(c,var,'WALKFORWARD',obj,body.campaign)
        if body.governance is not None:governance.register_protocol(var,obj['id'],body.governance)
        c.execute('INSERT INTO walkforward_registrations VALUES(?,?,?,?,?,?,?,?)',(obj['id'],body.dataset_id,meta['content_sha256'],meta['start_date'],str(body.plan.folds[-1].test.end),str(body.plan.final_holdout.start),str(body.plan.final_holdout.end),content['created_at']))
        record_event(var,'PLAN_REGISTERED',plan_id=obj['id'],dataset_id=body.dataset_id,start_date=meta['start_date'],end_date=str(body.plan.final_holdout.end),actor=request.state.actor,details={'manifest_sha256':obj['content_sha256'],'selection_rule':content['selection_rule'],'research_source':content['config']['research_source']})
    return obj

@router.get('/walk-forward-plans')
def plans(request:Request,limit:int=Query(100,ge=1,le=200)):return _list(request.app.state.var_dir,'wf_plan',limit)
def _selection(var,identifier):
    with database(var) as c:row=c.execute('SELECT selection_id FROM walkforward_selections WHERE plan_id=?',(identifier,)).fetchone()
    return read_object(var,row[0],'wf_selection') if row else None

def _attempts(var,identifier):
    with database(var) as c:
        rows=[dict(r) for r in c.execute('SELECT r.*,j.status,j.error FROM walkforward_runs r LEFT JOIN jobs j ON j.id=r.job_id WHERE plan_id=? ORDER BY requested_at',(identifier,))]
    if any(r['status'] is None for r in rows):fail('WALKFORWARD_ATTEMPT_HISTORY','已登记任务被删除，禁止继续')
    return rows
@router.get('/walk-forward-plans/{identifier}')
def detail(identifier:str,request:Request):
    var=request.app.state.var_dir;obj=read_object(var,identifier,'wf_plan');attempts=_attempts(var,identifier)
    return _overlay(var,{**obj,'campaign_status':campaign.plan_status(var,'WALKFORWARD',obj),'development_attempts':[a for a in attempts if a['phase']=='DEVELOPMENT'],'final_attempts':[a for a in attempts if a['phase']=='FINAL'],'selection':_selection(var,identifier),'access_state':state(var,identifier),'governance':governance.summarize(var,identifier) if obj['content']['config'].get('governance') else None},obj)

def _report(var,identifier,phase,required=True):
    with database(var) as c:row=c.execute('SELECT report_id FROM walkforward_reports WHERE plan_id=? AND phase=?',(identifier,phase)).fetchone()
    if not row:
        if required:fail('WALKFORWARD_REPORT_NOT_READY','该阶段尚无已发表报告；保留失败/取消尝试')
        return None
    return read_object(var,row[0],'wf_report')
@router.get('/walk-forward-plans/{identifier}/development-report')
def development_report(identifier:str,request:Request):
    var=request.app.state.var_dir;obj=read_object(var,identifier,'wf_plan')
    return _overlay(var,_report(var,identifier,'DEVELOPMENT'),obj)
@router.get('/walk-forward-plans/{identifier}/final-report')
def final_report(identifier:str,request:Request):
    var=request.app.state.var_dir;obj=read_object(var,identifier,'wf_plan');report=_report(var,identifier,'FINAL')
    record_event(var,'FINAL_REPORT_READ',plan_id=identifier,dataset_id=obj['content']['config']['dataset_id'],start_date=obj['content']['config']['plan']['final_holdout']['start'],end_date=obj['content']['config']['plan']['final_holdout']['end'],actor=request.state.actor,details={'report_sha256':report['content_sha256']})
    return _overlay(var,{**report,'access_state':state(var,identifier)},obj)
@router.get('/walk-forward-plans/{identifier}/lineage')
def get_lineage(identifier:str,request:Request):return lineage(request.app.state.var_dir,identifier)

class SelectionInput(Strict):
    expected_development_report_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    reason:str=Field(min_length=1,max_length=2000)
@router.post('/walk-forward-plans/{identifier}/selections',status_code=201)
def select(identifier:str,body:SelectionInput,request:Request):
    var=request.app.state.var_dir;require_running(var);manifest,config,_=_current(var,identifier)
    report=_report(var,identifier,'DEVELOPMENT')
    if report['content_sha256']!=body.expected_development_report_sha256:fail('WALKFORWARD_STALE_SELECTION','开发报告版本不一致，刷新后明确冻结')
    model=report['content']['final_model']
    if model is None:fail('WALKFORWARD_NO_MODEL','最后预登记折没有合格训练/验证样本，不能改选较好测试折')
    with db(request) as c:
        previous=_selection(var,identifier)
        if previous:fail('WALKFORWARD_SELECTION_FROZEN','该计划选择已冻结，不能在最终评价后改选')
        value={'plan_id':identifier,'development_report_id':report['id'],'development_report_sha256':report['content_sha256'],'model':model,'model_sha256':model['model_sha256'],
               'rule':'LAST_FOLD_VALIDATION_SELECTED_MODEL','reason':body.reason,'actor':request.state.actor,'frozen_at':now(),'access_state_at_selection':state(var,identifier)}
        obj=store_object(var,'wf_selection',value);c.execute('INSERT INTO walkforward_selections VALUES(?,?)',(identifier,obj['id']))
        record_event(var,'SELECTION_FROZEN',plan_id=identifier,dataset_id=config.dataset_id,start_date=str(config.plan.folds[0].train.start),end_date=str(config.plan.folds[-1].test.end),actor=request.state.actor,details={'selection_id':obj['id'],'selection_sha256':obj['content_sha256'],'model_sha256':model['model_sha256'],'development_report_sha256':report['content_sha256'],'reason':body.reason})
    return obj

class FinalInput(Strict):selection_id:str=Field(min_length=1,max_length=100)
def _queue(identifier,request,phase,selection_id=None):
    from .jobs import enqueue,get_job
    var=request.app.state.var_dir;require_running(var);manifest,config,_=_current(var,identifier)
    with db(request) as c:
        selection=_selection(var,identifier)
        if phase=='FINAL' and (not selection or selection['id']!=selection_id):fail('WALKFORWARD_SELECTION_REQUIRED','最终评价必须引用已经冻结的唯一模型选择')
        previous=c.execute('SELECT job_id FROM walkforward_runs WHERE plan_id=? AND phase=?',(identifier,phase)).fetchone()
        if previous:return {**get_job(previous[0],request),'job_id':previous[0]}
        if c.execute("SELECT COUNT(*) FROM jobs WHERE kind IN ('walkforward_development','walkforward_final') AND status IN ('QUEUED','RUNNING','CANCEL_REQUESTED')").fetchone()[0]>=2:fail('WALKFORWARD_QUEUE_BUDGET','最多同时两个有界逐折任务')
        selection=_selection(var,identifier)
        if phase=='FINAL' and (not selection or selection['id']!=selection_id):fail('WALKFORWARD_SELECTION_REQUIRED','最终评价必须引用已经冻结的唯一模型选择')
        if phase=='DEVELOPMENT' and selection:fail('WALKFORWARD_SELECTION_FROZEN','选择冻结后不得重新训练同一计划')
        prior=state(var,identifier);stamp=now()
        event=record_event(var,'FINAL_ACCESS_RESERVED' if phase=='FINAL' else 'DEVELOPMENT_ACCESS_RESERVED',plan_id=identifier,dataset_id=config.dataset_id,
                           start_date=str(config.plan.final_holdout.start) if phase=='FINAL' else str(config.plan.folds[0].train.start),end_date=str(config.plan.final_holdout.end) if phase=='FINAL' else str(config.plan.folds[-1].test.end),actor=request.state.actor,
                           details={'selection_id':selection_id,'previous_overlapping_final_reservations':prior['overlapping_final_reservations'],'legacy_overlapping_reservations':prior['legacy_overlapping_reservations'],'failed_or_cancelled_attempt_stays_exposed':True})
        payload={'plan_id':identifier,'phase':phase,'selection_id':selection_id,'requested_at':stamp,'reservation_sha256':event['sha256'],'reservation_sequence':event['sequence'],'code_sha256':digest(code_identity()),'access_state_before_reservation':prior}
        if phase=='DEVELOPMENT' and manifest['content'].get('prediction_protocol'):payload['prediction_protocol_sha256']=manifest['content']['prediction_protocol']['protocol_sha256']
        reservation=campaign.prepare_run(c,var,'WALKFORWARD',manifest,phase) if phase=='DEVELOPMENT' else None
        if reservation is not None:payload['campaign_reservation']=reservation
        job=enqueue(request,'walkforward_development' if phase=='DEVELOPMENT' else 'walkforward_final',payload)
        campaign.commit_run(c,var,reservation,job['id'])
        c.execute('INSERT INTO walkforward_runs VALUES(?,?,?,?)',(identifier,phase,job['id'],stamp))
        if phase=='DEVELOPMENT' and config.governance is not None:
            for candidate in candidate_family(config):
                attempt=job['id']+':'+candidate
                governance.record_attempt(var,identifier,attempt,candidate,'DEVELOPMENT','REGISTERED',{'job_id':job['id'],'scope':'ONE_FOLD_ALPHA_FIT','worker_retries_are_same_logical_attempt':True},'register:'+attempt)
    return {**job,'job_id':job['id']}
@router.post('/walk-forward-plans/{identifier}/development-runs',status_code=202)
def run(identifier:str,request:Request,body:Strict=Strict()):return _queue(identifier,request,'DEVELOPMENT')
@router.post('/walk-forward-plans/{identifier}/final-evaluations',status_code=202)
def evaluate(identifier:str,body:FinalInput,request:Request):return _queue(identifier,request,'FINAL',body.selection_id)

def _uncertainty(predictions,constant,spec):
    bydate={}
    for p in predictions:
        delta=(p['score']-p['label'])**2-(constant-p['label'])**2
        bydate.setdefault(p['date'],[]).append(delta)
    values=np.asarray([np.mean(bydate[d]) for d in sorted(bydate)],dtype=float);n=len(values)
    base={'config':spec.model_dump(mode='json'),'sample_size_sessions':n,'statistic':'MEAN_DAILY_CROSS_SECTIONAL_MSE_DIFFERENCE_MODEL_MINUS_TRAIN_MEAN','interval':None,'decision':'INCONCLUSIVE'}
    if n<max(spec.minimum_sessions,2*spec.block_length):return {**base,'status':'INSUFFICIENT_SAMPLE','required_sessions':max(spec.minimum_sessions,2*spec.block_length)}
    if not np.isfinite(values).all():return {**base,'status':'UNAVAILABLE','reason':'NONFINITE_SQUARED_ERROR'}
    rng=np.random.default_rng(spec.seed);stats=[]
    for _ in range(spec.repetitions):
        starts=rng.integers(0,n,size=(n+spec.block_length-1)//spec.block_length)
        ix=np.concatenate([(np.arange(spec.block_length)+s)%n for s in starts])[:n];stats.append(float(np.mean(values[ix])))
    low,high=np.quantile(stats,[.025,.975])
    return {**base,'status':'DIAGNOSTIC_ONLY','interval':{'lower':str(low),'upper':str(high)},'resample_sha256':digest(stats),'multiple_testing':'NO_SIGNIFICANCE_OR_WINNER_SELECTION_CLAIM'}
def _comparison(result,spec):
    rows=[];intervals=[]
    for fold in result['folds']:
        diagnostics=fold['diagnostics']
        if not diagnostics:rows.append({'fold_id':fold['fold_id'],'status':'UNAVAILABLE','mse_difference':None});intervals.append({'fold_id':fold['fold_id'],'status':'UNAVAILABLE','interval':None});continue
        model=diagnostics['model']['test'];base=diagnostics['train_mean']['metrics']['test']
        rows.append({'fold_id':fold['fold_id'],'model':model,'train_mean':base,'mse_difference':model['mse']-base['mse'] if model['mse'] is not None and base['mse'] is not None else None,'status':'DIAGNOSTIC_ONLY'})
        intervals.append({'fold_id':fold['fold_id'],**_uncertainty(fold['predictions'],diagnostics['train_mean']['constant_prediction'],spec)})
    return {'rows':rows,'uncertainty':intervals,'decision':'INCONCLUSIVE','selection_performed':False,'metric_scope':'PREDICTIVE_DIAGNOSTICS_NOT_TRADABLE_PROFIT','tradable_comparison':{'status':'NOT_RUN','reason':'fold predictions not yet published as portfolio PredictionBatch; existing CONT14 comparisons remain separate'}}

def _execute(payload,var,phase):
    require_running(var);started=time.monotonic();obj,body,resolved=_current(var,payload['plan_id']);meta,ref,axis,model,view=resolved
    if phase=='DEVELOPMENT':pp.binding(obj['content'].get('prediction_protocol'),payload)
    if payload['phase']!=phase or payload['code_sha256']!=digest(code_identity()):fail('WALKFORWARD_JOB_IDENTITY','任务阶段或代码身份不一致')
    with database(var) as c:attempt=c.execute('SELECT * FROM walkforward_runs WHERE plan_id=? AND phase=?',(obj['id'],phase)).fetchone()
    if not attempt or attempt['requested_at']!=payload['requested_at']:fail('WALKFORWARD_ATTEMPT_HISTORY','任务与永久预约不一致')
    if phase=='DEVELOPMENT':campaign.verify_run(var,'WALKFORWARD',obj,payload,attempt['job_id'])
    history=lineage(var,obj['id'])['events'];reservation=next((e for e in history if e['sequence']==payload['reservation_sequence']),None)
    if not reservation or reservation['sha256']!=payload['reservation_sha256'] or reservation['kind']!=('FINAL_ACCESS_RESERVED' if phase=='FINAL' else 'DEVELOPMENT_ACCESS_RESERVED'):fail('WALKFORWARD_RESERVATION_INTEGRITY','访问预约不存在或不一致')
    from .data import load_rows
    read_start=axis[max(0,axis.index(str(body.plan.final_holdout.start))-model.lookback)] if phase=='FINAL' else meta['start_date']
    with bounded_access(var,obj['id'],phase,start_date=read_start):
        rows=load_rows(var,body.dataset_id,include_revisions=True)
        context=None
        if body.research_view_id:
            from .research_views import load_view_context
            context=load_view_context(var,body.research_view_id,body.dataset_id)['context']
    deadline=started+body.max_seconds
    if phase=='DEVELOPMENT':
        calculated=run_walkforward(rows,model,body.plan,axis,context,deadline,reference=ref)
        calculated['comparison']=_comparison(calculated,body.uncertainty)
        calculated['coverage']={'folds':len(calculated['folds']),'completed_folds':sum(f['status']=='COMPLETED' for f in calculated['folds']),'maximum_semantically_read_date':max((r['date'] for r in rows),default=None),'final_labels_read':False}
        calculated['final_holdout']['status']='SEALED_FOR_SELECTION'
    else:
        selection=_selection(var,obj['id'])
        if not selection or selection['id']!=payload['selection_id']:fail('WALKFORWARD_SELECTION_REQUIRED','任务冻结选择不存在')
        calculated=evaluate_final_holdout(rows,model,body.plan,axis,selection['content']['model'],evaluation_cutoff=body.plan.final_evaluation_cutoff,adjustment_context=context,deadline=deadline,reference=ref)
        calculated['selection_id']=selection['id'];calculated['uncertainty']=_uncertainty(calculated['predictions'],selection['content']['model']['parameters']['intercept'],body.uncertainty)
    if body.portfolio is not None:
        from .walkforward_predictions import build_oos_batches
        from .walkforward_portfolio_engine import simulate_walkforward_portfolio
        protocol=obj['content']['portfolio_protocol'];objects=protocol['objects']
        batches=build_oos_batches(rows,model,body.plan,axis,calculated,phase,
                  final_model=selection['content']['model'] if phase=='FINAL' else None,adjustment_context=context,reference=ref,deadline=deadline)
        account=objects['final_account' if phase=='FINAL' else 'development_account']['content']
        end=str(body.plan.final_holdout.end if phase=='FINAL' else body.plan.folds[-1].test.end)
        arms={}
        for name,mode in [('candidate','CANDIDATE'),('equal_weight','EQUAL_WEIGHT'),('cash','CASH')]:
            if time.monotonic()>deadline:fail('WALKFORWARD_TIME_BUDGET','组合计算超过固定预算')
            arms[name]=simulate_walkforward_portfolio(batches,objects['policy']['content'],account,rows,ref,objects['rules']['content'],end,
                action_version=objects['actions']['content'],flow_version=objects['flows']['content'],
                schedule_policy=body.portfolio.schedule.model_dump(mode='json'),exit_policy=body.portfolio.exit_policy.model_dump(mode='json'),control_mode=mode,deadline=deadline)
        prediction_set={'plan_id':obj['id'],'phase':phase,'protocol_sha256':protocol['protocol_sha256'],'batches':batches,
                        'labels_used_for_inference':False,'scope':'DECLARED_OOS_DATES_ONLY','final_account_policy':'INDEPENDENT_PREREGISTERED_ACCOUNT'}
        calculated['portfolio']={'phase':phase,'protocol_sha256':protocol['protocol_sha256'],'prediction_set':prediction_set,
             'prediction_set_id':'pf_wf_prediction_set_'+digest(prediction_set)[:24],'prediction_batches':batches,'arms':arms,
             'final_account_policy':'INDEPENDENT_PREREGISTERED_ACCOUNT','comparison':{'status':'AFTER_COST_INDEPENDENT_LEDGER_EVALUATION','selection_performed':False,
               'arms':{name:{'evaluation':arm['evaluation'],'total_fees_cny':arm['report']['metrics']['total_fees_cny']} for name,arm in arms.items()},
               'market_total_return':{'status':'MISSING','total_return':None},'decision':'INCONCLUSIVE','scope':'SYNTHETIC_SOFTWARE_NOT_PROFITABILITY'}}
        # These inputs are independently replayed ledger returns, never uploaded metrics.
        control=arms['equal_weight']['evaluation']
        control_points=control['unit_nav_points'] if control['status']=='EXACT' else None
        calculated['portfolio']['comparison']['metrics_by_arm']={
            name:{**evaluate_research_metrics(arm['evaluation'],body.metrics,control_points),
                  'benchmark_kind':'TRADABLE_SAME_UNIVERSE_EQUAL_WEIGHT_AFTER_COST',
                  'benchmark_status':control['status'],
                  'market_index_information_ratio':None,
                  'market_index_reason':'NO_FIXED_AUTHORIZED_TOTAL_RETURN_BENCHMARK'}
            for name,arm in arms.items()}
        if body.stress is not None:
            calculated['portfolio']['stress']=run_stress_matrix(batches,objects['policy']['content'],account,rows,ref,objects['rules']['content'],end,
                action_version=objects['actions']['content'],flow_version=objects['flows']['content'],
                schedule_policy=body.portfolio.schedule.model_dump(mode='json'),exit_policy=body.portfolio.exit_policy.model_dump(mode='json'),spec=body.stress,deadline=deadline)
        if body.research_gate is not None:
            calculated['portfolio']['research_gate']=evaluate_research_gate(calculated['portfolio']['stress'],body.research_gate,
                access_state_at_reservation=payload['access_state_before_reservation'],
                candidate_fit_budget=(len(candidate_family(body))+body.governance.prior_screening_attempts) if body.governance else None)
        if phase=='DEVELOPMENT':calculated['comparison']['tradable_comparison']={'status':'COMPLETED','report_field':'portfolio','protocol_sha256':protocol['protocol_sha256']}
    if phase=='DEVELOPMENT' and obj['content'].get('prediction_protocol'):
        calculated['prediction_evaluation']=pp.wf_evaluation(obj['content']['prediction_protocol'],calculated,body.plan,axis,obj['id'],attempt['job_id'],deadline)
    if time.monotonic()>deadline:fail('WALKFORWARD_TIME_BUDGET','计算超过预登记预算，不能发表部分成功')
    return {'plan_id':obj['id'],'run_id':attempt['job_id'],'phase':phase,'manifest_hash':obj['content_sha256'],'data_hash':meta['content_sha256'],'evaluator_version':VERSION,'generated_at':payload['requested_at'],
            **calculated,'access_reservation':{'sequence':payload['reservation_sequence'],'sha256':payload['reservation_sha256'],'prior_state':payload['access_state_before_reservation']},
            'method_timing':obj['content']['method_timing'],'budget':obj['content']['budget'],'research_decision':'INCONCLUSIVE','blind_test':False,'fresh_unbiased_evidence':False,
            'warnings':['SYNTHETIC_SOFTWARE_NOT_STRATEGY_ACCEPTANCE','OWNER_HELD_HISTORY_NOT_PHYSICALLY_SEALED','FINAL_EXPOSURE_IS_PERMANENT_ACROSS_RENAMES','PREDICTIVE_ERROR_NOT_COSTED_TRADING_RETURN'],
            'economic_or_model_sha256':digest(calculated),'mode':'research','trading_authorized':False}
def execute_development(payload,var):return _execute(payload,var,'DEVELOPMENT')
def execute_final(payload,var):return _execute(payload,var,'FINAL')
def _publish(payload,result,var,phase):
    expected=_execute(payload,var,phase)
    if digest(expected)!=digest(result):fail('WALKFORWARD_RESULT_MISMATCH','固定清单权威重放不一致，拒绝上传模型、漏掉失败折或自报指标')
    if len(json.dumps(result,ensure_ascii=False).encode())>8*1024*1024:fail('WALKFORWARD_REPORT_BUDGET','逐折报告超过8MiB上限')
    with database(var) as c:
        job=c.execute('SELECT status,payload FROM jobs WHERE id=?',(result['run_id'],)).fetchone()
        if not job or job['status']!='RUNNING' or json.loads(job['payload'])!=payload:fail('WALKFORWARD_JOB_REQUIRED','仅允许当前围栏任务发布')
        if expected.get('portfolio'):
            prediction=store_object(var,'wf_prediction_set',expected['portfolio']['prediction_set'],result['run_id'])
            if prediction['id']!=expected['portfolio']['prediction_set_id']:fail('WALKFORWARD_PREDICTION_IDENTITY','预测产物身份不一致')
        stored=store_object(var,'wf_report',expected,result['run_id']);c.execute('INSERT INTO walkforward_reports VALUES(?,?,?,?)',(payload['plan_id'],phase,result['run_id'],stored['id']))
        config=read_object(var,payload['plan_id'],'wf_plan')['content']['config']
        if phase=='DEVELOPMENT' and config.get('governance'):
            for fold in expected['folds']:
                for alpha in config['model']['candidate_alphas']:
                    candidate=fold['fold_id']+':alpha:'+format(alpha,'.17g');attempt=result['run_id']+':'+candidate
                    outcomes=[x for x in fold['candidates'] if x['alpha']==alpha]
                    status='SUCCEEDED' if outcomes else 'SCREENED_OUT'
                    governance.record_attempt(var,payload['plan_id'],attempt,candidate,'DEVELOPMENT',status,{'job_id':result['run_id'],'fold_status':fold['status'],'candidate_results':outcomes,'report_sha256':stored['content_sha256']},'terminal:'+attempt)
            governance.record_report_scope(var,payload['plan_id'],candidate_family(PlanInput.model_validate(config)),'report:'+stored['id'])
        record_event(var,'DEVELOPMENT_REPORT_PUBLISHED' if phase=='DEVELOPMENT' else 'FINAL_REPORT_PUBLISHED',plan_id=payload['plan_id'],details={'report_sha256':stored['content_sha256'],'job_id':result['run_id']})
    return stored

def publish_development(payload,result,var):return _publish(payload,result,var,'DEVELOPMENT')
def publish_final(payload,result,var):return _publish(payload,result,var,'FINAL')
@router.get('/walk-forward-plans/{identifier}/bundle')
def bundle(identifier:str,request:Request):
    var=request.app.state.var_dir;obj=read_object(var,identifier,'wf_plan');dev=_report(var,identifier,'DEVELOPMENT');final=_report(var,identifier,'FINAL',False)
    if final:record_event(var,'FINAL_BUNDLE_READ',plan_id=identifier,dataset_id=obj['content']['config']['dataset_id'],start_date=obj['content']['config']['plan']['final_holdout']['start'],end_date=obj['content']['config']['plan']['final_holdout']['end'],actor=request.state.actor,details={'report_sha256':final['content_sha256']})
    return {'manifest':_overlay(var,obj,obj),'development_report':_overlay(var,dev,obj),'selection':_selection(var,identifier),'final_report':_overlay(var,final,obj) if final else None,'access_state':state(var,identifier),'lineage':lineage(var,identifier),'raw_data_exported':False,'fully_reproducible':False,'limits':['API-level trusted components, not OS isolation','source inputs remain owner-held historical data','clean bundle reconstruction not yet verified','no strategy profitability claim']}

@router.get('/walk-forward-plans/{identifier}/predictions')
def portfolio_predictions(identifier:str,request:Request,phase:Literal['DEVELOPMENT','FINAL']='DEVELOPMENT'):
    var=request.app.state.var_dir;manifest=read_object(var,identifier,'wf_plan');report=_report(var,identifier,phase)
    value=report['content'].get('portfolio')
    if not value:fail('WALKFORWARD_PORTFOLIO_NOT_REGISTERED','该计划未预登记成本后组合协议',404)
    if phase=='FINAL':record_event(var,'FINAL_PREDICTIONS_READ',plan_id=identifier,dataset_id=manifest['content']['config']['dataset_id'],start_date=manifest['content']['config']['plan']['final_holdout']['start'],end_date=manifest['content']['config']['plan']['final_holdout']['end'],actor=request.state.actor,details={'report_sha256':report['content_sha256']})
    return _overlay(var,read_object(var,value['prediction_set_id'],'wf_prediction_set'),manifest)


def record_governance_job_terminal(var,job_id):
    """Called by the API's existing job transaction, including cancellation/recovery."""
    with database(var) as c:job=c.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
    if not job or job['kind']!='walkforward_development' or job['status'] not in ('FAILED','CANCELLED'):return
    payload=json.loads(job['payload']);obj=read_object(var,payload['plan_id'],'wf_plan');config=PlanInput.model_validate(obj['content']['config'])
    if config.governance is None:return
    status='FAILED' if job['status']=='FAILED' else 'INTERRUPTED' if job['attempt'] else 'ABANDONED'
    for candidate in candidate_family(config):
        attempt=job_id+':'+candidate
        governance.record_attempt(var,obj['id'],attempt,candidate,'DEVELOPMENT',status,{'job_id':job_id,'job_status':job['status'],'error':job['error'],'candidate_fit_completion':'UNKNOWN_NO_PUBLISHED_REPORT'},'terminal:'+attempt)

@router.get('/walk-forward-plans/{identifier}/ledger-replay-bundle')
def ledger_replay_bundle(identifier:str,request:Request,phase:Literal['DEVELOPMENT','FINAL']='DEVELOPMENT'):
    """Local synthetic-test export only; real or revised market datasets are rejected."""
    from .data import load_rows
    from .research_replay import freeze_bundle
    var=request.app.state.var_dir;obj,body,resolved=_current(var,identifier)
    report=_report(var,identifier,phase);meta,ref,axis,model,view=resolved
    if body.portfolio is None:fail('WALKFORWARD_PORTFOLIO_NOT_REGISTERED','没有可重建的组合账本',422)
    objects=obj['content']['portfolio_protocol']['objects']
    if meta.get('synthetic') is not True or ref.get('synthetic') is not True or meta.get('contains_revisions'):
        fail('REPLAY_SYNTHETIC_ONLY','重建包仅允许明确合成且无修订的测试数据，拒绝真实行情',403)
    if any(objects[k]['content'].get('synthetic') is not True for k in ('actions','flows')):
        fail('REPLAY_SYNTHETIC_ONLY','公司行为和资金流必须是合成测试夹具',403)
    if phase=='FINAL':
        record_event(var,'FINAL_BUNDLE_READ',plan_id=identifier,dataset_id=body.dataset_id,start_date=str(body.plan.final_holdout.start),end_date=str(body.plan.final_holdout.end),actor=request.state.actor,details={'scope':'SYNTHETIC_PORTFOLIO_LEDGER_REPLAY','report_sha256':report['content_sha256']})
    read_start=axis[max(0,axis.index(str(body.plan.final_holdout.start))-model.lookback)] if phase=='FINAL' else meta['start_date']
    with bounded_access(var,identifier,phase,start_date=read_start):rows=load_rows(var,body.dataset_id,include_revisions=False)
    pf=report['content']['portfolio']
    inputs={'batches':pf['prediction_batches'],'policy':objects['policy']['content'],
        'account':objects['final_account' if phase=='FINAL' else 'development_account']['content'],
        'rows':rows,'reference':ref,'rules':objects['rules']['content'],
        'end_date':str(body.plan.final_holdout.end if phase=='FINAL' else body.plan.folds[-1].test.end),
        'action_version':objects['actions']['content'],'flow_version':objects['flows']['content'],
        'schedule_policy':body.portfolio.schedule.model_dump(mode='json'),'exit_policy':body.portfolio.exit_policy.model_dump(mode='json'),
        'stress':body.stress.model_dump(mode='json') if body.stress else None}
    expected={'arms':pf['arms']}
    if 'stress' in pf:expected['stress']=pf['stress']
    value=freeze_bundle(inputs,expected,identity=obj['content']['code_identity'],environment=obj['content']['environment'],
        provenance={'plan_id':identifier,'phase':phase,'report_sha256':report['content_sha256'],'dataset_sha256':meta['content_sha256'],
                    'source_scope':'SYNTHETIC_SOFTWARE_FIXTURE','synthetic_rows_exported':True,'real_market_data_exported':False,'entire_experiment_reproducible':False})
    if len(json.dumps(value,ensure_ascii=False).encode())>16*1024*1024:fail('REPLAY_BUNDLE_BUDGET','重建包超过16MiB限制',413)
    return value

@router.get('/walk-forward-plans/{identifier}/training-replay-bundle')
def training_replay_bundle(identifier:str,request:Request,scope:Literal['DEVELOPMENT','FULL']='DEVELOPMENT'):
    """Export explicitly synthetic frozen inputs; FULL is an explicit final read."""
    from .data import load_rows
    from .research_training_replay import freeze_training_bundle,freeze_experiment_bundle,expected_from_report,expected_from_final_report
    var=request.app.state.var_dir;obj,body,resolved=_current(var,identifier)
    meta,ref,axis,model,view=resolved
    if meta.get('synthetic') is not True or ref.get('synthetic') is not True or meta.get('contains_revisions'):
        fail('REPLAY_SYNTHETIC_ONLY','训练重建仅允许明确合成且无修订的测试数据',403)
    protocol=obj['content'].get('portfolio_protocol');objects=protocol['objects'] if body.portfolio else None
    if objects and any(objects[k]['content'].get('synthetic') is not True for k in ('actions','flows')):
        fail('REPLAY_SYNTHETIC_ONLY','公司行为和资金流必须是合成测试夹具',403)
    dev=_report(var,identifier,'DEVELOPMENT');final=None
    if scope=='FULL':
        if not _selection(var,identifier):fail('WALKFORWARD_SELECTION_REQUIRED','完整重建需要已冻结选择',409)
        final=_report(var,identifier,'FINAL')
        record_event(var,'FINAL_BUNDLE_READ',plan_id=identifier,dataset_id=body.dataset_id,start_date=str(body.plan.final_holdout.start),end_date=str(body.plan.final_holdout.end),actor=request.state.actor,details={'scope':'FULL_SYNTHETIC_TRAINING_REPLAY','report_sha256':final['content_sha256']})
    def inputs(phase):
        start=axis[max(0,axis.index(str(body.plan.final_holdout.start))-model.lookback)] if phase=='FINAL' else meta['start_date']
        context=None
        with bounded_access(var,identifier,phase,start_date=start):
            rows=load_rows(var,body.dataset_id,include_revisions=False)
            if body.research_view_id:
                from .research_views import load_view_context
                loaded=load_view_context(var,body.research_view_id,body.dataset_id)
                if any(v.get('synthetic') is not True for v in loaded['action_versions'].values()):
                    fail('REPLAY_SYNTHETIC_ONLY','调整视图来源必须是合成夹具',403)
                context={'view':loaded['context'].spec.model_dump(mode='json'),'action_versions':loaded['action_versions']}
        portfolio=None
        if objects:
            portfolio={key:objects[source]['content'] for key,source in [('policy','policy'),('account','final_account' if phase=='FINAL' else 'development_account'),('rules','rules'),('action_version','actions'),('flow_version','flows')]}
            portfolio.update(schedule_policy=body.portfolio.schedule.model_dump(mode='json'),exit_policy=body.portfolio.exit_policy.model_dump(mode='json'),protocol_sha256=protocol['protocol_sha256'])
        value={'rows':rows,'model_config':model.model_dump(mode='json'),'plan':body.plan.model_dump(mode='json'),'session_dates':axis,'reference':ref,'adjustment_context':context,'uncertainty':body.uncertainty.model_dump(mode='json'),'portfolio':portfolio,'metrics':body.metrics.model_dump(mode='json') if body.metrics else None,'stress':body.stress.model_dump(mode='json') if body.stress else None,'max_seconds':body.max_seconds}
        if phase=='DEVELOPMENT' and obj['content'].get('prediction_protocol'):
            value['prediction_protocol']=obj['content']['prediction_protocol']
            value['prediction_binding']={'subject_id':obj['id'],'run_id':dev['content']['run_id'],'config':obj['content']['config']}
        return value
    frozen=inputs('DEVELOPMENT');expected=expected_from_report(dev['content'])
    freeze=freeze_training_bundle
    if scope=='FULL':
        frozen={'development':frozen,'final':inputs('FINAL')}
        expected={'development':expected,'final':expected_from_final_report(final['content'])};freeze=freeze_experiment_bundle
    value=freeze(frozen,expected,identity=obj['content']['code_identity'],environment=obj['content']['environment'],provenance={'plan_id':identifier,'scope':scope,'development_report_sha256':dev['content_sha256'],'final_report_sha256':final['content_sha256'] if final else None,'dataset_sha256':meta['content_sha256'],'source_scope':'SYNTHETIC_SOFTWARE_FIXTURE','synthetic_rows_exported':True,'real_market_data_exported':False})
    if len(json.dumps(value,ensure_ascii=False).encode())>16*1024*1024:fail('REPLAY_BUNDLE_BUDGET','重建包超过16MiB限制',413)
    return value
