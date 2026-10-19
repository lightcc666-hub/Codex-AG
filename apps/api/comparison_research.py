"""Preregistered finite controls and ablations with immutable attempt history."""
from __future__ import annotations
from .admission import coordinated_mutation
import hashlib,json,time
from datetime import date,datetime
from pathlib import Path
from fastapi import APIRouter,Request,Query,HTTPException
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator,model_serializer
from .core import database,db,digest,now,require_running
from .portfolio_research import read_object,store_object,_list,_execution_inputs,action_review_overlay
from .portfolio_engine import aware,cents,TZ
from .models import verify_model_report_identity
from .comparison_engine import ExitPolicy,compare_targets
from .comparison_evaluation import BenchmarkVersion,BootstrapSpec,evaluate_comparison,VERSION
from .research_metrics import MetricsSpec,VERSION as METRICS_VERSION
from . import research_campaign as campaign
from .research_campaign import CampaignBinding
from .comparison_stress import ComparisonExecutionStressSpec,run_comparison_stress
router=APIRouter()

def review_overlay(var,result,inputs):
    from .data_withdrawals import impact_overlay
    return action_review_overlay(var,impact_overlay(var,result,[inputs['dataset_id'],inputs['training_dataset_id']]),inputs)

def fail(code,message,status=409):raise HTTPException(status,{'code':code,'message':message})
def code_identity(execution_stress=False):
    names=('research_campaign.py','research_campaign_statistics.py','comparison_research.py','comparison_engine.py','comparison_evaluation.py','portfolio_engine.py','portfolio_actions.py','portfolio_evaluation.py','portfolio_research.py','research_views.py','research_adjustments.py','research_metrics.py')
    if execution_stress:names += ('comparison_stress.py','comparison_progress.py','comparison_progress_schema.py','research_stress.py')
    return {name:hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest() for name in names}
def _config_code_identity(config):
    # Preserve the legacy zero-argument identity provider contract.
    return code_identity(True) if config.execution_stress is not None else code_identity()

def environment_identity():
    root=Path(__file__).resolve().parents[2]
    return {'dependency_locks':{name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in ('requirements.lock','apps/web/pnpm-lock.yaml')},
            'code_commit':None,'code_version_kind':'CONTENT_HASHES_NO_GIT_COMMIT','full_clean_environment_reproduction_verified':False}
def init_db(var):
    with database(var) as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS comparison_registrations(
          id TEXT PRIMARY KEY,scope_key TEXT NOT NULL,start_date TEXT NOT NULL,end_date TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS comparison_registration_update BEFORE UPDATE ON comparison_registrations BEGIN SELECT RAISE(ABORT,'comparison registration immutable'); END;
        CREATE TRIGGER IF NOT EXISTS comparison_registration_delete BEFORE DELETE ON comparison_registrations BEGIN SELECT RAISE(ABORT,'comparison history immutable'); END;
        CREATE TABLE IF NOT EXISTS comparison_runs(
          comparison_id TEXT NOT NULL,attempt_no INTEGER NOT NULL,job_id TEXT NOT NULL UNIQUE,run_kind TEXT NOT NULL,prior_report_id TEXT,created_at TEXT NOT NULL,PRIMARY KEY(comparison_id,attempt_no));
        CREATE TRIGGER IF NOT EXISTS comparison_run_update BEFORE UPDATE ON comparison_runs BEGIN SELECT RAISE(ABORT,'comparison attempt immutable'); END;
        CREATE TRIGGER IF NOT EXISTS comparison_run_delete BEFORE DELETE ON comparison_runs BEGIN SELECT RAISE(ABORT,'comparison attempts retained'); END;
        CREATE TABLE IF NOT EXISTS comparison_reports(job_id TEXT PRIMARY KEY,comparison_id TEXT NOT NULL,report_id TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS comparison_report_update BEFORE UPDATE ON comparison_reports BEGIN SELECT RAISE(ABORT,'comparison report immutable'); END;
        CREATE TRIGGER IF NOT EXISTS comparison_report_delete BEFORE DELETE ON comparison_reports BEGIN SELECT RAISE(ABORT,'comparison report retained'); END;''')

class ComparisonInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    campaign:CampaignBinding|None=None
    execution_stress:ComparisonExecutionStressSpec|None=None
    @model_serializer(mode="wrap")
    def serialize_config(self,handler):
        value=handler(self)
        if self.execution_stress is None:value.pop("execution_stress",None)
        return value
    name:str=Field(min_length=1,max_length=120)
    hypothesis:str=Field(min_length=1,max_length=2000)
    target_id:str=Field(min_length=1,max_length=100)
    end_date:date
    primary_metric:str=Field(pattern='^TOTAL_RETURN_DIFFERENCE_VS_TRADABLE_EQUAL_WEIGHT$')
    method_known_at:datetime
    historical_claim:str=Field(pattern='^POST_HOC_TRANSFER$')
    exit_policies:list[ExitPolicy]=Field(min_length=2,max_length=2)
    uncertainty:BootstrapSpec
    metrics:MetricsSpec|None=None
    benchmark_version_id:str|None=None
    max_seconds:int=Field(default=30,ge=5,le=120,strict=True)
    @field_validator('method_known_at')
    @classmethod
    def zoned(cls,v):return aware(v)
    @model_validator(mode='after')
    def exits(self):
        if {e.kind for e in self.exit_policies}!={'MAX_HOLDING_SESSIONS','UNIT_NAV_DRAWDOWN'} or len({e.id for e in self.exit_policies})!=2:
            raise ValueError('必须预登记两个不同身份的持有期与单位净值回撤退出，不允许筛掉不利分支')
        return self

def _resolve(var,config,*,allow_feature_withdrawn=False):
    from .prediction_lineage import read_prediction
    target,rows,reference,rules,actions,flows=_execution_inputs(var,config.target_id,allow_feature_withdrawn=allow_feature_withdrawn)
    if actions is None or flows is None:fail('COMPARISON_ACTION_FLOW_REQUIRED','比较必须显式绑定公司行为与资金流覆盖',422)
    account=target['target']['account'];policy=target['target']['policy']
    if account['lots'] or cents(account['frozen_cash_cny']):fail('COMPARISON_FLAT_ACCOUNT_REQUIRED','当前现金及可交易对照仅接受共同的无持仓、无冻结初始现金账户',422)
    prediction,_=read_prediction(var,target['inputs']['prediction_batch_id']);batch=prediction['batch'];lineage=prediction['lineage']
    symbols=set(policy['allowed_symbols'])
    if len(symbols)>20:fail('COMPARISON_UNIVERSE_BUDGET','有限比较最多20只显式证券',422)
    if {row['symbol'] for row in batch['rows']}!=symbols:fail('COMPARISON_PREDICTION_COVERAGE','股票池必须与固定预测完整覆盖相同，不能静默删除缺失预测证券',422)
    start=aware(batch['decision_time']).astimezone(TZ).date()
    if config.end_date<=start or config.end_date>aware(policy['valid_until']).astimezone(TZ).date():fail('COMPARISON_WINDOW','比较日期必须位于共同预测政策有效窗口',422)
    benchmark=read_object(var,config.benchmark_version_id,'benchmark') if config.benchmark_version_id else None
    from .models import _detail,verify_model_report_identity
    model=_detail(var,batch['model_id']);verify_model_report_identity(var,model)
    return target,rows,reference,rules,actions,flows,batch,lineage,model,benchmark

@router.post('/benchmark-total-return-versions',status_code=201)
def create_benchmark(body:BenchmarkVersion,request:Request):return store_object(request.app.state.var_dir,'benchmark',body.model_dump(mode='json'))
@router.get('/benchmark-total-return-versions')
def benchmarks(request:Request,limit:int=Query(100,ge=1,le=200)):return _list(request.app.state.var_dir,'benchmark',limit)
@router.get('/benchmark-total-return-versions/{identifier}')
def benchmark_detail(identifier:str,request:Request):return read_object(request.app.state.var_dir,identifier,'benchmark')

@router.post('/portfolio-comparisons',status_code=201)
@coordinated_mutation
def create_comparison(body:ComparisonInput,request:Request):
    var=request.app.state.var_dir;require_running(var)
    if body.method_known_at>aware(now()):fail('COMPARISON_METHOD_TIME','方法可知时点不能晚于当前登记时点',422)
    target,rows,reference,rules,actions,flows,batch,lineage,model,benchmark=_resolve(var,body)
    common={'metrics_spec':body.metrics.model_dump(mode='json') if body.metrics else None,'metrics_version':METRICS_VERSION,'market':'CN_A_SYNTHETIC','frequency':'1d','feature_definition':model['config'].get('factors'),'label_definition':model.get('label'),'evaluator_version':VERSION,'dataset_id':target['inputs']['dataset_id'],'training_dataset_id':target['inputs']['training_dataset_id'],
            'prediction_batch_id':batch['batch_id'],'decision_time':batch['decision_time'],'start_date':aware(batch['decision_time']).astimezone(TZ).date().isoformat(),'end_date':body.end_date.isoformat(),
            'universe':sorted(target['target']['policy']['allowed_symbols']),
            'declared_universe':sorted(target['target']['policy']['allowed_symbols']),
            'eligible_universe':sorted(set(target['target']['policy']['allowed_symbols'])-set(target['target']['excluded_symbols'])),
            'decision_excluded_symbols':sorted(target['target']['excluded_symbols']),'initial_account':target['target']['account'],
            'portfolio_policy':target['target']['policy'],'rules_id':target['inputs']['rules_id'],
            'action_version_id':target['inputs']['action_version_id'],'flow_version_id':target['inputs']['flow_version_id'],
            'reference_id':target['inputs']['reference_id'],'model_split_protocol':model.get('split_protocol'),
            'fixed_model_parameters_sha256':digest(verify_model_report_identity(var,model)['parameters']),
            'fill_model':target['target']['policy']['fill_model'],'equal_weight_definition':'ALL_SAME_ELIGIBLE_UNIVERSE_EQUAL_WEIGHTS_SAME_CAP_BUFFER_LOTS_COST_FILLS',
            'cash_definition':'SAME_FLAT_CASH_AND_FLOW_LEDGER_ZERO_INTEREST',
            'arm_ids':['candidate_none','candidate_max_holding','candidate_drawdown','universe_equal_weight_none','cash']}
    if model['config'].get('feature_set_version_id'):
        snapshot=model['feature_set_snapshot']
        common.update(feature_set_snapshot=snapshot,feature_set_version_id=snapshot['version_id'],
                      feature_set_schema_hash=snapshot['schema_hash'])
    inputs={**target['input_hashes'],'target':read_object(var,body.target_id,'target')['content_sha256'],
            'benchmark':benchmark['content_sha256'] if benchmark else None}
    content={'schema_version':'same-condition-comparison-v1','config':body.model_dump(mode='json'),'input_hashes':inputs,
             'target_bindings':target['inputs'],'common_conditions':common,'code_identity':_config_code_identity(body),'environment':environment_identity(),
             'method_timing':{'method_known_at':body.method_known_at.isoformat(),'proposal_created_at':now(),'historical_claim':'POST_HOC_TRANSFER',
                              'blind_test':False,'holdout_access':model.get('holdout'),'assessment':'ALREADY_EXPOSED_HISTORICAL_EXPLORATORY','llm_provider':None,'llm_model':None,'prompt_version':None,'paper_version_date':None,'retrieval_cutoff':None},
             'model_diagnostics':{'model_id':model['id'],'training':model.get('training'),'validation':model.get('validation'),'test':model.get('test'),
                                  'label':model.get('label'),'purpose':'PREDICTIVE_DIAGNOSTICS_NOT_TRADABLE_PROFIT'},
             'budget':{'max_arms':35 if body.execution_stress else 5,'max_seconds':body.max_seconds,'max_rows':20000,'max_sessions':60,'max_symbols':20,'external_calls':0,'paid_calls':0,'all_arms_predeclared':True},
             'scope_key':digest({'dataset':inputs['dataset_content'],'start':common['start_date'],'end':common['end_date']})}
    if body.execution_stress is not None:
        content['budget'].update(max_execution_seconds=body.max_seconds,max_publication_verification_seconds=body.max_seconds,
            max_total_compute_seconds=2*body.max_seconds,max_simulated_arm_executions=70)
    with db(request) as c:
        obj=store_object(var,'comparison',content)
        campaign.bind_plan(c,var,'COMPARISON',obj,body.campaign)
        c.execute('INSERT OR IGNORE INTO comparison_registrations VALUES(?,?,?,?,?)',(obj['id'],content['scope_key'],common['start_date'],common['end_date'],content['method_timing']['proposal_created_at']))
    return obj

def _history(var,identifier):
    with database(var) as c:
        registration=c.execute('SELECT * FROM comparison_registrations WHERE id=?',(identifier,)).fetchone()
        if not registration:fail('COMPARISON_REGISTRATION_MISSING','比较登记历史缺失')
        scope=[r['id'] for r in c.execute('SELECT id FROM comparison_registrations WHERE start_date<=? AND end_date>=? ORDER BY created_at,id',(registration['end_date'],registration['start_date']))]
        result=[]
        for row in c.execute('SELECT r.*,j.status,j.error,p.report_id FROM comparison_runs r LEFT JOIN jobs j ON j.id=r.job_id LEFT JOIN comparison_reports p ON p.job_id=r.job_id WHERE r.comparison_id=? ORDER BY attempt_no',(identifier,)):
            value=dict(row)
            if value['status'] is None:fail('COMPARISON_ATTEMPT_HISTORY_MISSING','已登记尝试的任务记录缺失')
            result.append(value)
        for number,row in enumerate(result,1):
            if row['attempt_no']!=number:fail('COMPARISON_ATTEMPT_HISTORY_MISSING','已登记尝试序号不连续')
        count=c.execute('SELECT COUNT(*) FROM comparison_runs r JOIN comparison_registrations m ON m.id=r.comparison_id WHERE m.start_date<=? AND m.end_date>=?',(registration['end_date'],registration['start_date'])).fetchone()[0]
    return result,{'overlapping_registered_comparisons':scope,'registered_attempts_in_overlapping_windows':count,
                   'scope':'CONSERVATIVE_ALL_OVERLAPPING_COMPARISON_WINDOWS_INCLUDING_OTHER_SNAPSHOTS','assessment':'EXPLORATORY_NEVER_RESTORES_BLIND_TEST'}

def _current(var,identifier,*,allow_feature_withdrawn=False):
    obj=read_object(var,identifier,'comparison');content=obj['content'];config=ComparisonInput.model_validate(content['config'])
    if content['code_identity']!=_config_code_identity(config) or content['environment']!=environment_identity():fail('COMPARISON_CODE_ENVIRONMENT_CHANGED','比较代码或依赖已变化，保留旧版并显式创建新清单')
    resolved=_resolve(var,config,allow_feature_withdrawn=allow_feature_withdrawn);target=resolved[0];benchmark=resolved[-1]
    expected={**target['input_hashes'],'target':read_object(var,config.target_id,'target')['content_sha256'],'benchmark':benchmark['content_sha256'] if benchmark else None}
    if expected!=content['input_hashes']:fail('COMPARISON_INPUT_CHANGED','比较的固定输入摘要已变化')
    _history(var,identifier)
    return obj,config,resolved

@router.get('/portfolio-comparisons')
def comparisons(request:Request,limit:int=Query(100,ge=1,le=200)):return _list(request.app.state.var_dir,'comparison',limit)
@router.get('/portfolio-comparisons/{identifier}')
def comparison(identifier:str,request:Request):
    var=request.app.state.var_dir;obj=read_object(var,identifier,'comparison');attempts,scope=_history(var,identifier)
    return review_overlay(var,{**obj,'attempts':attempts,'scope_attempts':scope,'campaign_status':campaign.plan_status(var,'COMPARISON',obj)},obj['content']['target_bindings'])

@coordinated_mutation
def _queue(identifier,request,kind):
    from .jobs import enqueue,get_job
    var=request.app.state.var_dir
    from .library_lineage import require_comparison_source_eligible
    require_comparison_source_eligible(var,identifier)
    require_running(var);obj,config,_=_current(var,identifier)
    with db(request) as c:
        attempts,_=_history(var,identifier)
        if kind=='PRIMARY' and attempts:return {**get_job(attempts[0]['job_id'],request),'job_id':attempts[0]['job_id']}
        prior=next((r['report_id'] for r in reversed(attempts) if r['report_id']),None)
        if kind=='REPRODUCE' and not prior:fail('COMPARISON_PRIOR_REPORT_REQUIRED','需要已发表的固定清单报告才能比较复现差异')
        if c.execute("SELECT COUNT(*) FROM jobs WHERE kind='portfolio_comparison' AND status IN ('QUEUED','RUNNING','CANCEL_REQUESTED')").fetchone()[0]>=2:fail('COMPARISON_QUEUE_BUDGET','最多同时两个有界比较任务')
        stamp=now();payload={'comparison_id':identifier,'attempt_no':len(attempts)+1,'run_kind':kind,'prior_report_id':prior,'requested_at':stamp,'code_sha256':digest(_config_code_identity(config))}
        reservation=campaign.prepare_run(c,var,'COMPARISON',obj,kind)
        if reservation is not None:payload['campaign_reservation']=reservation
        job=enqueue(request,'portfolio_comparison',payload)
        campaign.commit_run(c,var,reservation,job['id'])
        c.execute('INSERT INTO comparison_runs VALUES(?,?,?,?,?,?)',(identifier,len(attempts)+1,job['id'],kind,prior,stamp))
    return {**job,'job_id':job['id'],'comparison_id':identifier}
@router.post('/portfolio-comparisons/{identifier}/runs',status_code=202)
def run(identifier:str,request:Request):return _queue(identifier,request,'PRIMARY')
@router.post('/portfolio-comparisons/{identifier}/reproduce',status_code=202)
def reproduce(identifier:str,request:Request):return _queue(identifier,request,'REPRODUCE')

def reproduction_checks(current,prior):
    def facts(value):
        if value is None:return {}
        stats=value.get('comparison',{}).get('metrics_by_arm',{})
        result={}
        for arm in value.get('arms',[]):
            item=stats.get(arm['arm_id'],{});source=item.get('source',{})
            ledger=(arm.get('report') or {}).get('ledger')
            result[arm['arm_id']]={'ledger':digest(ledger) if ledger is not None else None,
                'unit_nav':source.get('unit_nav_points_sha256'),'spec':source.get('metrics_spec_sha256'),
                'stats':digest(item) if item else None}
        return result
    left,right=facts(current),facts(prior)
    return {arm:{key:{'status':'UNKNOWN' if a is None or right.get(arm,{}).get(key) is None else 'MATCH' if a==right[arm][key] else 'DIFFERENT',
                         'current_sha256':a,'prior_sha256':right.get(arm,{}).get(key)} for key,a in values.items()}
            for arm,values in left.items()}


def research_chain(manifest,report):
    content=manifest['content'];bindings=content['target_bindings'];hashes=content['input_hashes']
    mapping=(('training_dataset_id','training_dataset_content'),('dataset_id','dataset_content'),
             ('reference_id','reference'),('prediction_batch_id','prediction'),('action_version_id','actions'),('flow_version_id','flows'))
    items=[{'kind':key,'id':bindings.get(key),'sha256':hashes.get(hashkey),
            'status':'FIXED_REFERENCE' if bindings.get(key) and hashes.get(hashkey) else 'UNKNOWN',
            'reason':None if bindings.get(key) and hashes.get(hashkey) else 'IDENTITY_OR_DIGEST_NOT_EMBEDDED'} for key,hashkey in mapping]
    for kind,identifier,sha in [('model',content['model_diagnostics'].get('model_id'),None),
            ('target',content['config']['target_id'],hashes.get('target')),
            ('comparison',manifest['id'],manifest['content_sha256']),('report',report['id'],report['content_sha256'])]:
        items.append({'kind':kind,'id':identifier,'sha256':sha,'status':'FIXED_REFERENCE' if sha else 'UNKNOWN',
                      'reason':None if sha else 'FOLLOW_PREDICTION_LINEAGE_FOR_MODEL_AND_TRAINING_EVIDENCE'})
    return {'items':items,'self_contained':False,'raw_data_exported':False,
            'scope':'BOUNDED_FROZEN_REFERENCE_INDEX_NOT_CLEAN_ENVIRONMENT_RECONSTRUCTION',
            'method_timing':content['method_timing'],'pit_claim':'FOLLOW_FIXED_PREDICTION_LINEAGE_NOT_PROVIDER_FACT_CERTIFICATION'}


def validate_complete_stress(matrix):
    """A complete experiment retains failed and inapplicable cases, never pending slots."""
    from .research_stress import CASES
    from .comparison_engine import ARM_IDS
    if not isinstance(matrix,dict) or [c.get('case') for c in matrix.get('cases',[])]!=list(CASES):
        fail('COMPARISON_STRESS_INCOMPLETE','压力矩阵必须保留全部七场景')
    for case in matrix['cases']:
        if case.get('status') not in {'COMPLETED','FAILED','NOT_APPLICABLE'} or [a.get('arm_id') for a in case.get('arms',[])]!=list(ARM_IDS):
            fail('COMPARISON_STRESS_INCOMPLETE','压力矩阵必须保留全部35执行槽')
        if any(a.get('status') not in {'COMPLETED','FAILED','NOT_APPLICABLE'} for a in case['arms']):
            fail('COMPARISON_STRESS_INCOMPLETE','未完成诊断不能冒充完整压力实验')


def execute_comparison(payload,var,*,persist_progress=True,progress_transport=None):
    from .library_lineage import require_comparison_source_eligible
    require_comparison_source_eligible(var,payload['comparison_id'])
    require_running(var);started=time.monotonic();obj,config,resolved=_current(var,payload['comparison_id']);content=obj['content']
    if payload.get('code_sha256')!=digest(_config_code_identity(config)):fail('COMPARISON_CODE_ENVIRONMENT_CHANGED','排队任务代码身份已变化')
    with database(var) as c:
        attempt=c.execute('SELECT * FROM comparison_runs WHERE comparison_id=? AND attempt_no=?',(obj['id'],payload['attempt_no'])).fetchone()
    if not attempt or any(attempt[k]!=payload[k] for k in ('run_kind','prior_report_id')) or attempt['created_at']!=payload['requested_at']:fail('COMPARISON_ATTEMPT_IDENTITY','任务与尝试登记不一致')
    campaign.verify_run(var,'COMPARISON',obj,payload,attempt['job_id'])
    target,rows,reference,rules,actions,flows,batch,lineage,model,benchmark=resolved
    deadline=started+config.max_seconds
    matrix=None;checkpoint=None;on_progress=None
    if config.execution_stress is not None:
        if persist_progress:
            from .comparison_progress import callbacks
            checkpoint,on_progress=callbacks(var,obj,payload,attempt['job_id'],deadline,transport=progress_transport)
        else:
            from .comparison_progress import readonly_checkpoint
            checkpoint=readonly_checkpoint(var,payload,attempt['job_id'],deadline)
        matrix=run_comparison_stress(target['target'],batch,rows,reference,rules,config.end_date.isoformat(),
            [p.model_dump(mode='json') for p in config.exit_policies],action_version=actions,flow_version=flows,
            uncertainty=config.uncertainty,benchmark=benchmark['content'] if benchmark else None,metrics_spec=config.metrics,
            spec=config.execution_stress,deadline=deadline,checkpoint=checkpoint,on_progress=on_progress)
        validate_complete_stress(matrix)
        arms=matrix['cases'][0]['arms'];evaluation=matrix['cases'][0]['comparison']
        if checkpoint:checkpoint()
    else:
        arms=compare_targets(target['target'],batch,rows,reference,rules,config.end_date.isoformat(),[p.model_dump(mode='json') for p in config.exit_policies],action_version=actions,flow_version=flows,deadline=deadline)
        arms,evaluation=evaluate_comparison(arms,rows,flows,config.uncertainty,benchmark['content'] if benchmark else None,metrics_spec=config.metrics)
    if time.monotonic()>deadline:fail('COMPARISON_TIME_BUDGET','比较超过预登记计算时间，禁止发表半个完整报告')
    economic_values={'arms':arms,'comparison':evaluation}
    if matrix is not None:economic_values['execution_stress']=matrix
    economic=digest(economic_values)
    reproduction={'status':'NOT_REQUESTED','fully_reproducible':False,'code_commit':None,'scope':'SAME_LOCKED_EXECUTOR_EXACT_CENTS_AND_SHARES','missing':'CLEAN_ENVIRONMENT_EVIDENCE_BUNDLE_REPLAY_NOT_YET_VERIFIED','checks':reproduction_checks({'arms':arms,'comparison':evaluation},None)}
    if payload['prior_report_id']:
        prior=read_object(var,payload['prior_report_id'],'comparison_report')['content']
        if prior['comparison_id']!=obj['id']:fail('COMPARISON_REPRODUCTION_PARENT','复现父报告必须属于同一固定清单')
        reproduction.update(status='EXACT_SAME_ENVIRONMENT' if economic==prior['economic_sha256'] else 'SUBSTANTIVE_LOGIC_DIFFERENCE',prior_report_id=payload['prior_report_id'],prior_economic_sha256=prior['economic_sha256'],current_economic_sha256=economic,ledger_tolerance_cents=0,share_tolerance=0,checks=reproduction_checks({'arms':arms,'comparison':evaluation},prior))
    return {'comparison_id':obj['id'],'run_id':attempt['job_id'],'manifest_hash':obj['content_sha256'],'data_hash':content['input_hashes']['dataset_content'],
            'evaluator_version':VERSION,'generated_at':payload['requested_at'],'status':'COMPLETED' if all(a['status']=='COMPLETED' for a in arms) else 'COMPLETED_WITH_FAILED_ARMS',
            **economic_values,'economic_sha256':economic,'reproducibility':reproduction,
            'common_conditions':content['common_conditions'],'model_diagnostics':content['model_diagnostics'],'method_timing':content['method_timing'],
            'warnings':['POST_HOC_EXPLORATORY_NOT_BLIND_TEST','NO_FAVORABLE_ARM_SELECTION','DAILY_CAPACITY_ASSUMPTION_NOT_MARKET_CERTIFICATION','SYNTHETIC_SOFTWARE_NOT_STRATEGY_ACCEPTANCE'],
            'budget':content['budget'],'mode':'research','trading_authorized':False}

def publish_comparison(payload,result,var):
    expected=execute_comparison(payload,var,persist_progress=False)
    if digest(result)!=digest(expected):fail('COMPARISON_RESULT_MISMATCH','比较报告与固定输入重放不一致，不能自报表现或删除失败分支')
    if len(json.dumps(result,ensure_ascii=False).encode())>8*1024*1024:fail('COMPARISON_REPORT_BUDGET','比较报告超过8MiB资源上限')
    with database(var) as c:
        job=c.execute("SELECT status,payload FROM jobs WHERE id=?",(expected['run_id'],)).fetchone()
        if not job or job['status']!='RUNNING' or json.loads(job['payload'])!=payload:fail('COMPARISON_JOB_REQUIRED','比较报告须由当前围栏任务发表')
        stored=store_object(var,'comparison_report',expected,expected['run_id'])
        c.execute('INSERT INTO comparison_reports VALUES(?,?,?)',(expected['run_id'],expected['comparison_id'],stored['id']))
    return stored

def _report(var,identifier):
    with database(var) as c:
        row=c.execute('SELECT p.report_id FROM comparison_reports p JOIN comparison_runs r ON r.job_id=p.job_id WHERE p.comparison_id=? ORDER BY r.attempt_no DESC LIMIT 1',(identifier,)).fetchone()
    if not row:fail('COMPARISON_REPORT_NOT_READY','比较没有已发表报告；请查看保留的尝试与失败原因')
    return read_object(var,row[0],'comparison_report')
def _translation_report_overlay(var,identifier,value):
    # Current corrections are separate from the immutable historical report bytes.
    from .library_translations import comparison_translation_overlay
    return {**value,'translation_review':comparison_translation_overlay(var,identifier)}

@router.get('/portfolio-comparisons/{identifier}/report')
def report(identifier:str,request:Request):
    var=request.app.state.var_dir;manifest=read_object(var,identifier,'comparison')
    return _translation_report_overlay(var,identifier,review_overlay(var,_report(var,identifier),manifest['content']['target_bindings']))
@router.get('/portfolio-comparisons/{identifier}/bundle')
def bundle(identifier:str,request:Request):
    var=request.app.state.var_dir;manifest=read_object(var,identifier,'comparison');attempts,scope=_history(var,identifier)
    return {'manifest':review_overlay(var,manifest,manifest['content']['target_bindings']),'report':_translation_report_overlay(var,identifier,review_overlay(var,_report(var,identifier),manifest['content']['target_bindings'])),'attempts':attempts,'scope_attempts':scope,
            'environment':manifest['content']['environment'],'source_hashes':manifest['content']['code_identity'],'input_hashes':manifest['content']['input_hashes'],
            'research_chain':research_chain(manifest,_report(var,identifier)),
            'raw_data_exported':False,'license_scope':'fixed synthetic provenance and authorized reconstruction identifiers only',
            'reproduction_status':'SAME_ENVIRONMENT_DIAGNOSTIC_NOT_CLEAN_INSTALL_CERTIFICATION'}
