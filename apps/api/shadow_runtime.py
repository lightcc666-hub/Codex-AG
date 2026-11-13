"""API-owned, persistent synthetic daily shadow workflow; no external scheduler or broker."""
from __future__ import annotations
import asyncio,copy,hashlib,json,shutil,time,os,uuid
from datetime import date,datetime,timedelta,timezone,time as day_time
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,ConfigDict,Field,model_validator,field_validator
from .core import database,digest,uid,require_running,runtime_state
from .portfolio_engine import cents,money,aware,AccountSnapshot,ExitPolicy
from .walkforward_portfolio_engine import SchedulePolicy
from .shadow_reports import ReportPolicy,build_period_report,build_shadow_review
from .shadow_admission import admit_snapshot, admit_snapshots, require_synthetic_account, require_synthetic_result
from . import shadow_inputs,shadow_parent_chain,shadow_unique_inputs,shadow_unique_packed,shadow_segmented_result

router=APIRouter();TZ=ZoneInfo('Asia/Shanghai');LEASE_SECONDS=45
TERMINAL={'COMPLETED','SKIPPED_CLOSED','SKIPPED_LATE','DEFERRED','RECONCILED_MISSING'}

_PROCESS_SESSION=uuid.uuid4().hex

def execution_owner(var):
    from .workbench_writer import owner_session
    from .process_start_gate import current_binding
    return {'writer_sessions':owner_session(var),'process_session':_PROCESS_SESSION,'pid':os.getpid(),'startup_binding':current_binding()}

def validate_execution_owner(var,live,data):
    expected=data.get('execution_owner')
    if not expected or execution_owner(var)!=expected or json.loads(live['content']).get('execution_owner')!=expected:
        fail('SHADOW_EXECUTION_OWNER_CHANGED','执行所有权无法确认；保留原任务，禁止旧任务发表或自动重派')

def unresolved_run(c,identifier):
    return c.execute("SELECT * FROM shadow_daily_runs WHERE account_id=(SELECT account_id FROM shadow_strategies WHERE id=?) AND status IN ('RUNNING','RETRY_AUTHORIZED') ORDER BY trade_date LIMIT 1",(identifier,)).fetchone()

def require_no_unresolved_run(c,identifier):
    if unresolved_run(c,identifier):fail('SHADOW_RUN_UNRESOLVED','任务退出与存储状态尚未核验；超时不授权接管或恢复')

def clock():return datetime.now(timezone.utc)
def stamp():return clock().isoformat()
def fail(code,message,status=409):raise HTTPException(status,{'code':code,'message':message})
def identity():
    names=('checked_sample_import.py','sample_inspection.py','shadow_action_timeline.py','shadow_action_readiness.py','symbol_encoding.py','shadow_admission.py','data_continuity.py','raw_inputs.py','raw_normalization.py','data_withdrawals.py','shadow_runtime.py','shadow_compute.py','shadow_process_scope.py','shadow_sessions.py','shadow_retry.py','workbench_writer.py','shadow_recovery.py','process_start_gate.py','shadow_engine.py','shadow_reports.py','models.py','portfolio_engine.py','portfolio_actions.py','portfolio_evaluation.py','walkforward_portfolio_engine.py','data.py','reference_data.py')
    return digest({'code':{n:hashlib.sha256((Path(__file__).parent/n).read_bytes()).hexdigest() for n in (*names,'shadow_inputs.py','shadow_packed_audit.py','shadow_packed_inputs.py','shadow_compute_wire.py','shadow_compute_dedup.py','shadow_parent_chain.py','shadow_unique_inputs.py','shadow_unique_packed.py','shadow_result_archive.py','shadow_prestate_compute.py','shadow_segmented_result.py','shadow_prestate_inputs.py','security.py','qlib_research.py')},'qlib_research_lock':hashlib.sha256((Path(__file__).resolve().parents[2]/'scripts/requirements-qlib-research.lock').read_bytes()).hexdigest()})

def init_db(var):
    with database(var) as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS shadow_accounts(id TEXT PRIMARY KEY,content TEXT NOT NULL,paused INTEGER NOT NULL DEFAULT 0,reason TEXT NOT NULL DEFAULT '',enabled INTEGER NOT NULL DEFAULT 0,last_clock TEXT);
        CREATE TABLE IF NOT EXISTS shadow_strategies(id TEXT PRIMARY KEY,account_id TEXT NOT NULL,content TEXT NOT NULL,sha TEXT NOT NULL,report_policy_id TEXT NOT NULL,state TEXT,active INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS shadow_observations(id TEXT PRIMARY KEY,strategy_id TEXT NOT NULL,snapshot_id TEXT NOT NULL,received_at TEXT NOT NULL,content TEXT NOT NULL,UNIQUE(strategy_id,snapshot_id));
        CREATE TABLE IF NOT EXISTS shadow_daily_runs(id TEXT PRIMARY KEY,account_id TEXT NOT NULL,strategy_id TEXT NOT NULL,trade_date TEXT NOT NULL,status TEXT NOT NULL,fence INTEGER NOT NULL DEFAULT 0,lease_until TEXT,content TEXT NOT NULL,UNIQUE(account_id,strategy_id,trade_date));
        CREATE TABLE IF NOT EXISTS shadow_events(seq INTEGER PRIMARY KEY AUTOINCREMENT,account_id TEXT NOT NULL,at TEXT NOT NULL,kind TEXT NOT NULL,data TEXT NOT NULL,previous_sha TEXT NOT NULL,sha TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS shadow_report_objects(id TEXT PRIMARY KEY,kind TEXT NOT NULL,content TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS shadow_scheduler_health(id INTEGER PRIMARY KEY CHECK(id=1),last_tick TEXT,last_error TEXT);
        CREATE TRIGGER IF NOT EXISTS shadow_report_no_update BEFORE UPDATE ON shadow_report_objects BEGIN SELECT RAISE(ABORT,'shadow report immutable'); END;
        CREATE TRIGGER IF NOT EXISTS shadow_report_no_delete BEFORE DELETE ON shadow_report_objects BEGIN SELECT RAISE(ABORT,'shadow report immutable'); END;
        CREATE TRIGGER IF NOT EXISTS shadow_event_no_update BEFORE UPDATE ON shadow_events BEGIN SELECT RAISE(ABORT,'shadow event immutable'); END;
        CREATE TRIGGER IF NOT EXISTS shadow_event_no_delete BEFORE DELETE ON shadow_events BEGIN SELECT RAISE(ABORT,'shadow event immutable'); END;
        CREATE TRIGGER IF NOT EXISTS shadow_strategy_identity BEFORE UPDATE OF content,sha,account_id ON shadow_strategies BEGIN SELECT RAISE(ABORT,'shadow strategy immutable'); END;
        CREATE TRIGGER IF NOT EXISTS shadow_strategy_history BEFORE DELETE ON shadow_strategies BEGIN SELECT RAISE(ABORT,'shadow strategy history immutable'); END;
        ''')

def event(c,account,kind,data):
    old=c.execute('SELECT sha FROM shadow_events WHERE account_id=? ORDER BY seq DESC LIMIT 1',(account,)).fetchone();previous=old[0] if old else 'GENESIS'
    body={'account_id':account,'at':stamp(),'kind':kind,'data':data,'previous_sha':previous};sha=digest(body)
    c.execute('INSERT INTO shadow_events(account_id,at,kind,data,previous_sha,sha) VALUES(?,?,?,?,?,?)',(account,body['at'],kind,json.dumps(data),previous,sha))

def account(c,identifier):
    row=c.execute('SELECT * FROM shadow_accounts WHERE id=?',(identifier,)).fetchone()
    if row is None:fail('SHADOW_ACCOUNT_NOT_FOUND','影子账户不存在',404)
    content=json.loads(row['content']);require_synthetic_account(content)
    return {**dict(row),'content':content}

def strategy(c,identifier,*,hydrate=True):
    row=c.execute('SELECT * FROM shadow_strategies WHERE id=?',(identifier,)).fetchone()
    if row is None:fail('SHADOW_STRATEGY_NOT_FOUND','冻结影子策略不存在',404)
    obj={**dict(row),'content':json.loads(row['content']),'state':json.loads(row['state']) if row['state'] else None}
    if digest(obj['content'])!=obj['sha']:fail('SHADOW_STRATEGY_INTEGRITY','冻结策略摘要不一致')
    from .shadow_prestate_inputs import handoff_mode
    handoff_mode(obj)  # Unknown/invalid frozen choices never silently downgrade.
    if hydrate:obj['state']=shadow_segmented_result.hydrate_state(c,obj)
    return obj

def _public_strategy(s):return {k:v for k,v in s.items() if k!='state'}
def _public_run(c,row):
    data=json.loads(row['content']);s=strategy(c,row['strategy_id'],hydrate=False)
    if shadow_segmented_result.enabled(s):
        if row['status'] in ('COMPLETED','RECONCILED_MISSING'):
            data={**data,'result':shadow_inputs.public_result(shadow_segmented_result.load(c,s,row))}
        else:shadow_segmented_result.require('result_ref' not in data and 'result' not in data,'UNCOMMITTED_REFERENCE')
    else:shadow_segmented_result.require('result_ref' not in data,'RESULT_MODE')
    return {**data,'completion_state':row['status'],'status':row['status'],'fence':row['fence'],'lease_until':row['lease_until']}
def save_run(c,row,data,status,*,bounded_parent=False):
    data.update(completion_state=status,status=status,updated_at=stamp())
    if bounded_parent:shadow_parent_chain.check_record(data)
    c.execute('UPDATE shadow_daily_runs SET content=?,status=? WHERE id=?',(json.dumps(data),status,row['id']))
    return _public_run(c,c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(row['id'],)).fetchone())

def verify_publication_readback(c,s):
    from . import shadow_prestate_inputs as reference_inputs
    if reference_inputs.selected(s['content']['config']):
        reference_inputs.require(c.in_transaction,'PUBLICATION_TRANSACTION')
        # link() verifies a RUNNING row, before its own result/commit event
        # exists. Read the actual terminal rows, state and complete history
        # under the normal fresh budgets BEFORE this transaction can commit.
        # Failure rolls back publication, not the earlier durable reservation.
        check_history(c,s['account_id'])

def current_guard(var,s):
    shadow_inputs.require_session_owner(var,s)
    if s['content']['code_identity']!=identity():fail('SHADOW_CODE_CHANGED','代码已变化，请保留旧记录并登记新策略版本')
    from .data_withdrawals import assert_dataset_active
    admit_snapshot(var,s['content']['training_dataset_id'])
    if s['content']['model_config'].get('framework')=='qlib':
        from .models import _detail,verify_model_report_identity
        published=verify_model_report_identity(var,_detail(var,s['content']['model_experiment_id']))
        if digest(published)!=s['content']['model_sha256']:fail('SHADOW_MODEL_IDENTITY','已发表模型与冻结策略不一致')
    if not s['active']:fail('SHADOW_STRATEGY_INACTIVE','旧策略版本已停止产生新决策')

class Strict(BaseModel):model_config=ConfigDict(extra='forbid')
class AccountInput(Strict):
    name:str=Field(min_length=1,max_length=100)
    mode:Literal['SYNTHETIC_SHADOW','BACKFILL']
    initial_cash:str
    @field_validator('initial_cash')
    @classmethod
    def cash(cls,v):
        amount=cents(v)
        if amount<=0:raise ValueError('初始模拟现金必须为正')
        return money(amount)
class DailySchedule(Strict):
    start_date:date
    end_date:date
    scheduled_time:str
    latest_decision_time:str
    late_policy:Literal['SKIP','DEFER']
    max_data_age_seconds:int=Field(ge=1,le=86400,strict=True)
    max_sessions:int=Field(ge=2,le=120,strict=True)
    @field_validator('scheduled_time','latest_decision_time')
    @classmethod
    def tod(cls,v):
        if len(v)!=5 or day_time.fromisoformat(v).isoformat(timespec='minutes')!=v:raise ValueError('时间必须HH:MM')
        return v
    @model_validator(mode='after')
    def bounds(self):
        if self.end_date<self.start_date or self.latest_decision_time<self.scheduled_time:raise ValueError('日程边界无效')
        return self
class StrategyInput(Strict):
    compute_mode:Literal['IN_PROCESS','SUBPROCESS_SYNTHETIC','SESSION_SYNTHETIC','SUBPROCESS_PRESTATE_V1']='IN_PROCESS'
    compute_transport:Literal['JSON_V1','FROZEN_PACKED_WIRE_V1','FROZEN_DEDUP_WIRE_V1']='JSON_V1'
    input_lineage:Literal['OFF','COMMITTED_PARENT_V1']='OFF'
    input_capture:Literal['NONE','FROZEN_V1','FROZEN_PACKED_V2','FROZEN_UNIQUE_V1','FROZEN_UNIQUE_PACKED_V1','FROZEN_PRESTATE_REF_V1']='NONE'
    packed_archive_check:Literal['OFF','DUAL_WRITE_V1']='OFF'
    result_archive_check:Literal['OFF','CAS_RESULT_AUDIT_V1']='OFF'
    result_storage:Literal['INLINE_V1','SEGMENTED_RESULT_V1']='INLINE_V1'
    parent_handoff:Literal['SERIALIZED_V1','DIRECT_SYNTHETIC_V1']='SERIALIZED_V1'
    action_timeline:dict|None=None
    account_id:str
    name:str=Field(min_length=1,max_length=100)
    model_experiment_id:str
    policy_id:str
    rules_id:str
    action_version_id:str
    flow_version_id:str
    reference_version_id:str
    report_policy_id:str
    daily_schedule:DailySchedule
    schedule_policy:SchedulePolicy
    exit_policy:ExitPolicy
    @model_validator(mode='after')
    def capture_mode(self):
        from .shadow_compute_wire import selected
        from . import shadow_prestate_compute as prestate
        if self.parent_handoff=='DIRECT_SYNTHETIC_V1' and (self.input_capture!=prestate.REFERENCE_CAPTURE
                or self.compute_mode!=prestate.MODE or self.result_storage!=shadow_segmented_result.CONTRACT
                or self.compute_transport!='JSON_V1' or any(x!='OFF' for x in
                    (self.input_lineage,self.packed_archive_check,self.result_archive_check))):
            raise ValueError('直接父节点交接仅限显式受管Linux合成补算、前态引用与分段结果；默认关闭，不增加真实权限或恢复权限')
        if self.result_storage!=shadow_segmented_result.INLINE:
            if self.compute_mode!=prestate.MODE or self.input_capture not in (shadow_unique_packed.CONTRACT,prestate.REFERENCE_CAPTURE) or self.compute_transport!='JSON_V1' or any(x!='OFF' for x in (self.input_lineage,self.packed_archive_check,self.result_archive_check)):
                raise ValueError('分段权威结果仅支持显式紧凑前态worker合成模式；不支持持续监督、重试或旧结果副本混用')
        if prestate.selected(self.model_dump()) and (self.input_capture not in (shadow_unique_packed.CONTRACT,prestate.REFERENCE_CAPTURE) or self.compute_transport!='JSON_V1' or self.input_lineage!='OFF' or self.packed_archive_check!='OFF' or self.result_archive_check!='OFF'):
            raise ValueError('紧凑前态worker首阶段仅支持受管Linux合成补算和压缩唯一档案；旧完整输入/输出限额仍有效，无持续监督或重试授权')
        if self.input_capture==prestate.REFERENCE_CAPTURE and (self.compute_mode!=prestate.MODE or self.result_storage!=shadow_segmented_result.CONTRACT):
            raise ValueError('紧凑前态引用仅支持显式分段结果和受管Linux合成worker；不支持旧结果、SESSION或自动恢复')
        if self.result_archive_check!='OFF' and (self.input_capture!=shadow_unique_packed.CONTRACT or self.compute_mode!='IN_PROCESS'):
            raise ValueError('结果双存核验仅支持受管Linux合成补算/压缩唯一输入/进程内计算；不是恢复授权')
        if self.input_capture==shadow_unique_inputs.CONTRACT and (self.compute_mode not in ('IN_PROCESS','SESSION_SYNTHETIC') or self.compute_transport!='JSON_V1' or self.input_lineage!='OFF' or self.packed_archive_check!='OFF'):
            raise ValueError('独立唯一输入仅支持受管Linux进程内或持续监督合成补算，不支持旧压缩传输混用')
        if self.input_capture==shadow_unique_packed.CONTRACT and (self.compute_mode not in ('IN_PROCESS',prestate.MODE) or self.compute_transport!='JSON_V1' or self.input_lineage!='OFF' or self.packed_archive_check!='OFF'):
            raise ValueError('压缩唯一输入首阶段仅支持受管Linux进程内合成补算；持续监督、重试及其它传输仍关闭')
        packed_wire=selected(self.model_dump())
        if self.input_lineage!='OFF' and not packed_wire:
            raise ValueError('持久父提交链仅支持受管合成压缩传输；不自动升级旧策略')
        if self.input_capture=='FROZEN_PACKED_V2' and (not packed_wire and self.compute_mode not in ('IN_PROCESS','SESSION_SYNTHETIC') or self.packed_archive_check!='OFF'):
            raise ValueError('独立压缩冻结V2仅支持原进程或受管Linux持续监督合成补算；不支持双存或普通子进程')
        if self.input_capture=='FROZEN_V1' and self.compute_mode not in ('IN_PROCESS','SESSION_SYNTHETIC'):
            raise ValueError('冻结输入支持 IN_PROCESS；持续监督仅限受管 Linux 合成补算，不支持普通子进程')
        if self.packed_archive_check!='OFF' and (self.input_capture!='FROZEN_V1' or self.compute_mode!='IN_PROCESS'):
            raise ValueError('压缩副本首阶段仅支持 FROZEN_V1 与 IN_PROCESS 合成双存校验；不支持独立运行或监督恢复')
        return self
class ObserveInput(Strict):
    strategy_version:str
    snapshot_id:str
    unavailable_fields:list[str]=Field(default_factory=list,max_length=10)
class RunInput(Strict):
    strategy_version:str
    trade_date:date|None=None
    snapshot_id:str|None=None
class Control(Strict):
    reason:str=Field(min_length=1,max_length=1000)
class Enable(Control):enabled:bool=Field(strict=True)
class PolicyChange(Control):report_policy_id:str
class ReportInput(Strict):
    strategy_version:str
    period:Literal['DAILY','WEEKLY','MONTHLY']
    period_date:date

@router.post('/shadow-accounts',status_code=201)
def create_account(body:AccountInput,request:Request):
    var=request.app.state.var_dir;identifier=uid('sha');content={**body.model_dump(),'id':identifier,'created_at':stamp(),'synthetic':True,'real_forward_verified':False,'live_enabled':False,'origin':'EXPLICIT_SIMULATED_CASH_NO_REAL_ACCOUNT'}
    with database(var) as c:
        c.execute('INSERT INTO shadow_accounts(id,content) VALUES(?,?)',(identifier,json.dumps(content)));event(c,identifier,'ACCOUNT_CREATED',{'mode':body.mode,'actor':request.state.actor})
    return content
@router.get('/shadow-accounts')
def list_accounts(request:Request):
    with database(request.app.state.var_dir) as c:return {'items':[account(c,r[0]) for r in c.execute('SELECT id FROM shadow_accounts ORDER BY id').fetchall()]}

@router.get('/shadow-input-capacity')
def input_capacity(request:Request):
    from . import shadow_packed_inputs
    with database(request.app.state.var_dir) as c:
        value=shadow_inputs.capacity(c)
        value['shared_primary']=shadow_packed_inputs.shared_capacity(c)
        return value

@router.get('/shadow-packed-input-capacity')
def packed_input_capacity(request:Request):
    from . import shadow_packed_inputs
    with database(request.app.state.var_dir) as c:return shadow_packed_inputs.shared_capacity(c)

@router.get('/shadow-packed-audit-capacity')
def packed_audit_capacity(request:Request):
    from . import shadow_packed_audit
    with database(request.app.state.var_dir) as c:return shadow_packed_audit.capacity(c)

@router.post('/report-policies',status_code=201)
def create_report_policy(body:ReportPolicy,request:Request):
    content=body.model_dump(mode='json');identifier='srp_'+digest(content)[:24]
    with database(request.app.state.var_dir) as c:c.execute('INSERT OR IGNORE INTO shadow_report_objects VALUES(?,?,?,?)',(identifier,'POLICY',json.dumps(content),stamp()))
    return {'id':identifier,'content':content,'content_sha256':digest(content)}
def policy(c,identifier):
    row=c.execute('SELECT content FROM shadow_report_objects WHERE id=? AND kind=?',(identifier,'POLICY')).fetchone()
    if not row:fail('SHADOW_REPORT_POLICY_NOT_FOUND','报告政策不存在',404)
    return json.loads(row[0])
@router.get('/report-policies')
def list_report_policies(request:Request):
    with database(request.app.state.var_dir) as c:return {'items':[{'id':r['id'],'content':json.loads(r['content'])} for r in c.execute("SELECT * FROM shadow_report_objects WHERE kind='POLICY'")]}

@router.post('/shadow-strategies',status_code=201)
def create_strategy(body:StrategyInput,request:Request):
    from .models import _detail,verify_model_report_identity,ModelExperiment
    from .portfolio_research import read_object
    from .reference_data import get_reference
    var=request.app.state.var_dir;require_running(var)
    if body.compute_mode!='IN_PROCESS':
        from .runtime_admission import require_workbench_platform
        require_workbench_platform()
    with database(var) as c:
        a=account(c,body.account_id);policy(c,body.report_policy_id)
        from . import shadow_packed_inputs
        used=c.execute('SELECT 1 FROM shadow_daily_runs WHERE account_id=?',(body.account_id,)).fetchone()
        if used and any(shadow_inputs.unique_archive(json.loads(r[0])['config']) is not None for r in c.execute('SELECT content FROM shadow_strategies WHERE account_id=?',(body.account_id,))):
            shadow_inputs.reject('UNIQUE_NEW_ACCOUNT_REQUIRED')
        if used and any(json.loads(r[0])['config'].get('input_capture')==shadow_packed_inputs.CONTRACT
                        for r in c.execute('SELECT content FROM shadow_strategies WHERE account_id=?',(body.account_id,))):
            shadow_inputs.reject('V2_NEW_ACCOUNT_REQUIRED')
        if body.input_capture!='NONE':
            candidate={'content':{'config':body.model_dump(),'account_mode':a['content']['mode'],'synthetic':a['content']['synthetic']}}
            shadow_inputs.enabled(candidate)
            shadow_inputs.require_session_owner(var,candidate)
            if c.execute('SELECT 1 FROM shadow_daily_runs WHERE account_id=?',(body.account_id,)).fetchone():
                shadow_inputs.reject('NEW_ACCOUNT_REQUIRED')
            archive=shadow_inputs.unique_archive(body.model_dump())
            if archive is not None:archive.schema(c,create=True)
            else:(shadow_packed_inputs.schema if body.input_capture==shadow_packed_inputs.CONTRACT else shadow_inputs.schema)(c,create=True)
            if body.input_capture==shadow_unique_inputs.CONTRACT and body.compute_mode=='SESSION_SYNTHETIC':
                shadow_unique_inputs.retry_schema(c,create=True)
            if shadow_segmented_result.enabled(candidate):shadow_segmented_result.schema(c,create=True)
            if body.result_archive_check!='OFF':
                from . import shadow_result_archive
                shadow_result_archive.enabled(candidate)
                shadow_result_archive.schema(c,create=True)
            if body.packed_archive_check!='OFF':
                from . import shadow_packed_audit
                shadow_packed_audit.enabled({'content':{'config':body.model_dump(),'account_mode':a['content']['mode'],'synthetic':a['content']['synthetic']}})
                shadow_packed_audit.schema(c,create=True)
        if c.execute("SELECT 1 FROM shadow_daily_runs WHERE account_id=? AND status IN ('RUNNING','RETRY_AUTHORIZED')",(body.account_id,)).fetchone():fail('SHADOW_RUN_UNRESOLVED','未解决执行不能通过更换策略版本绕过')
        report=_detail(var,body.model_experiment_id)
        if report['status']!='COMPLETED':fail('SHADOW_MODEL_NOT_READY','模型尚未完成训练')
        model=verify_model_report_identity(var,report);config=ModelExperiment.model_validate(report['config'])
        if config.framework=='qlib' and body.compute_mode!='IN_PROCESS':
            fail('SHADOW_QLIB_COMPUTE_MODE_UNVERIFIED','Qlib 当前仅验收同步合成逐日计算；独立监督模式尚未验收',422)
        if config.research_view_id:fail('SHADOW_ADJUSTED_MODEL_UNSUPPORTED','当前每日影子尚未支持调整视图模型，请使用明确原价模型')
        if model['input']['synthetic'] is not True:fail('SHADOW_SYNTHETIC_ONLY','当前流程仅验收合成数据与规则',403)
        admit_snapshot(var,config.dataset_id)
        objects={key:read_object(var,getattr(body,field),kind)['content'] for key,field,kind in [('policy','policy_id','policy'),('rules','rules_id','rules'),('action_version','action_version_id','actions'),('flow_version','flow_version_id','flows')]}
        ref=get_reference(var,body.reference_version_id)
        freeze_clock=clock()
        for item in [objects['action_version'],*objects['action_version'].get('actions',[]),*objects['flow_version'].get('flows',[])]:
            if item.get('available_at') and aware(item['available_at'])>freeze_clock:fail('SHADOW_FUTURE_CORPORATE_KNOWLEDGE','登记策略时公司行为或资金流条款尚未可用，不能提前冻结未来消息')
        if ref['synthetic'] is not True or any(objects[k].get('synthetic') is not True for k in ('action_version','flow_version')) or objects['rules']['provenance']!='SYNTHETIC_ASSUMPTION':fail('SHADOW_SYNTHETIC_ONLY','参考日历、规则、公司行为及资金流须明确合成',403)
        if set(objects['policy']['allowed_symbols'])!=set(model['universe']):fail('SHADOW_UNIVERSE','策略股票池须与冻结模型一致')
        exchanges={s[:2] for s in model['universe']};byday={}
        for row in ref['calendar']:
            if row['exchange'] in exchanges:byday.setdefault(row['date'],{})[row['exchange']]=row['is_open']
        axis=sorted(d for d,values in byday.items() if set(values)==exchanges and all(values.values()))
        from .shadow_engine import validate_model_contract
        validate_model_contract(model,config,axis)
        daily=body.daily_schedule
        if not ref['coverage_start']<=str(daily.start_date)<=str(daily.end_date)<=ref['coverage_end']:fail('SHADOW_CALENDAR_COVERAGE','日程超出冻结日历覆盖')
        if daily.scheduled_time<objects['policy']['data_cutoff_time']:fail('SHADOW_SCHEDULE_BEFORE_DATA_CUTOFF','日程不能早于组合数据截止时间')
        selected=[d for d in axis if str(daily.start_date)<=d<=str(daily.end_date)]
        if not selected or len(selected)>daily.max_sessions:fail('SHADOW_SESSION_BUDGET','日程必须包含有界有效会话')
        if body.input_capture!='NONE':
            shadow_inputs.require_plan_capacity(c,body.account_id,selected,contract=body.input_capture)
        content={'config':body.model_dump(mode='json'),'model':model,'model_sha256':digest(model),'model_config':config.model_dump(mode='json'),**objects,'reference':ref,'session_dates':axis,'scheduled_sessions':selected,'training_dataset_id':config.dataset_id,'model_experiment_id':body.model_experiment_id,'code_identity':identity(),'created_at':stamp(),'account_mode':a['content']['mode'],'synthetic':True,'live_enabled':False}
        if body.action_timeline is not None:
            from .shadow_action_timeline import select_timeline
            select_timeline(body.action_timeline,objects['action_version'],decision_at=freeze_clock.isoformat())
            content['action_timeline']=body.action_timeline
        identifier='shs_'+digest(content)[:24]
        prior_versions=[r[0] for r in c.execute('SELECT id FROM shadow_strategies WHERE account_id=? AND active=1',(body.account_id,))]
        c.execute('UPDATE shadow_strategies SET active=0 WHERE account_id=?',(body.account_id,))
        if prior_versions:event(c,body.account_id,'STRATEGY_VERSION_REPLACED',{'previous':prior_versions,'new':identifier,'initial_cash_reset':'NEW_EXPLICIT_STRATEGY_VERSION'})
        c.execute('INSERT INTO shadow_strategies(id,account_id,content,sha,report_policy_id) VALUES(?,?,?,?,?)',(identifier,body.account_id,json.dumps(content),digest(content),body.report_policy_id));event(c,body.account_id,'STRATEGY_REGISTERED',{'strategy_version':identifier,'model_sha256':digest(model),'actor':request.state.actor})
    return {'id':identifier,'content':content,'content_sha256':digest(content)}
@router.get('/shadow-strategies')
def list_strategies(request:Request):
    with database(request.app.state.var_dir) as c:return {'items':[_public_strategy(strategy(c,r[0])) for r in c.execute('SELECT id FROM shadow_strategies ORDER BY id').fetchall()]}
@router.get('/shadow-strategies/{identifier}')
def get_strategy(identifier:str,request:Request):
    with database(request.app.state.var_dir) as c:return _public_strategy(strategy(c,identifier))

@router.post('/shadow-observations',status_code=201)
def observe(body:ObserveInput,request:Request):return register_observation(request.app.state.var_dir,body,request.state.actor)
def register_observation(var,body,actor):
    from .data import get_dataset_manifest,load_rows
    from .data_withdrawals import assert_dataset_active
    with database(var) as c:
        s=strategy(c,body.strategy_version);current_guard(var,s);a=account(c,s['account_id'])
        admit_snapshot(var,body.snapshot_id)
        old=c.execute('SELECT * FROM shadow_observations WHERE strategy_id=? AND snapshot_id=?',(s['id'],body.snapshot_id)).fetchone()
        if old:
            obj=json.loads(old['content'])
            if obj['unavailable_fields']!=body.unavailable_fields:fail('SHADOW_OBSERVATION_CONFLICT','同一快照的到达声明不可改写')
            return obj
        assert_dataset_active(var,body.snapshot_id);meta=get_dataset_manifest(var,body.snapshot_id)
        if meta.get('synthetic') is not True or meta.get('contains_revisions') or meta['row_count']>20000:fail('SHADOW_INPUT_SCOPE','仅接受有界、明确合成且无修订的原始快照')
        if meta.get('reference_version_id')!=s['content']['reference']['id']:fail('SHADOW_REFERENCE_MISMATCH','快照必须绑定策略冻结参考日历')
        allowed={'open','high','low','close','volume','amount'}
        if not set(body.unavailable_fields)<=allowed:fail('SHADOW_UNKNOWN_FIELD','未知未到齐字段',422)
        rows=load_rows(var,body.snapshot_id,include_revisions=False);now=clock();today=now.astimezone(TZ).date().isoformat()
        if a['content']['mode']=='SYNTHETIC_SHADOW' and (meta['end_date']>today or any(aware(r['available_at'])>now for r in rows)):fail('SHADOW_FUTURE_OBSERVATION','实时影子不能登记尚未发生或尚不可用的行情')
        obj={'id':'sho_'+digest({'strategy':s['id'],'snapshot':body.snapshot_id})[:24],'strategy_version':s['id'],'snapshot_id':body.snapshot_id,'snapshot_sha256':meta['content_sha256'],'received_at':now.isoformat(),'unavailable_fields':body.unavailable_fields,'start_date':meta['start_date'],'end_date':meta['end_date'],'synthetic':True,'source_time_authority':'IMPORTER_ASSERTED_SYNTHETIC_FIXTURE'}
        c.execute('INSERT INTO shadow_observations VALUES(?,?,?,?,?)',(obj['id'],s['id'],body.snapshot_id,obj['received_at'],json.dumps(obj)));event(c,s['account_id'],'OBSERVATION_RECEIVED',obj)
    return obj


def day_time_at(day,tod):return datetime.combine(date.fromisoformat(day),day_time.fromisoformat(tod),TZ)
def make_run(c,a,s,day):
    identifier='day_'+digest({'account':a['id'],'strategy':s['id'],'day':day})[:24]
    row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(identifier,)).fetchone()
    if row:return row
    scheduled=day_time_at(day,s['content']['config']['daily_schedule']['scheduled_time']).isoformat()
    body={'id':identifier,'run_id':identifier,'account_id':a['id'],'strategy_version':s['id'],'trade_date':day,'business_date':day,'scheduled_at':scheduled,'started_at':None,'data_cutoff':None,'snapshot_id':None,'decision_id':None,'target_id':None,'execution_session':None,'completion_state':'WAITING_DATA','late_reason':None,'mode':a['content']['mode'],'synthetic':True,'real_forward_verified':False,'valid_forward_observation':False,'exclusion_reasons':['SYNTHETIC_SOFTWARE_ONLY'],'report_generation':'EXPLICIT_USER_REQUEST_REQUIRED','created_at':stamp()}
    c.execute('INSERT INTO shadow_daily_runs(id,account_id,strategy_id,trade_date,status,content) VALUES(?,?,?,?,?,?)',(identifier,a['id'],s['id'],day,'WAITING_DATA',json.dumps(body)));event(c,a['id'],'DAILY_RUN_CREATED',{'run_id':identifier,'trade_date':day})
    return c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(identifier,)).fetchone()

@router.post('/shadow-runs')
def run_daily(body:RunInput,request:Request):
    if body.snapshot_id:register_observation(request.app.state.var_dir,ObserveInput(strategy_version=body.strategy_version,snapshot_id=body.snapshot_id),request.state.actor)
    return advance(request.app.state.var_dir,body.strategy_version,str(body.trade_date) if body.trade_date else None,request.state.actor)


class RecoveryInput(Control):
    through_date:date|None=None


def _frozen_state(s,a,initial_time=None):
    prior=s['state']
    initial=prior['frozen_account'] if prior else AccountSnapshot(id=a['id'],version=1,as_of=initial_time,cash_cny=a['content']['initial_cash'],frozen_cash_cny='0.00',lots=[]).model_dump(mode='json')
    frozen={key:s['content'][key] for key in ('model','model_sha256','model_config','policy','rules','action_version','flow_version','reference','session_dates')}
    if 'action_timeline' in s['content']:frozen['action_timeline']=s['content']['action_timeline']
    frozen.update(account=initial,strategy_version=frozen['policy']['strategy_version'],protocol_sha256=s['sha'],schedule_policy=s['content']['config']['schedule_policy'],exit_policy=s['content']['config']['exit_policy'])
    return frozen,initial


def _market_row_identity(row):
    # Re-importing identical observations changes the enclosing snapshot's
    # ingestion timestamp. Keep the ORIGINAL accepted row (including its arrival
    # metadata), and compare every market/reference/availability field exactly.
    return digest({k:v for k,v in row.items() if k!='ingested_at'})


def _active_sources(c,var,s):
    admit_snapshots(var,[row['snapshot_id'] for row in c.execute(
        'SELECT snapshot_id FROM shadow_observations WHERE strategy_id=?',(s['id'],))])


def compute_for_run(var,s,row,fence,data,operation,payload,*,predecessor=None,pause_checkpoint=None):
    from . import shadow_engine,shadow_compute,shadow_prestate_compute as prestate
    from .shadow_compute_wire import selected
    from . import shadow_compute_dedup as dedup
    packed_wire=selected(s['content']['config'])
    transport=s['content']['config'].get('compute_transport','JSON_V1')
    deduplicated=transport==dedup.OPTION
    relation=None
    if shadow_inputs.enabled(s):
        if operation not in ('advance','gap') or predecessor is not None and operation!='advance':
            shadow_inputs.reject('OPERATION_UNSUPPORTED')
        if deduplicated or shadow_unique_inputs.selected(s['content']['config']) or prestate.selected(s['content']['config']):
            payload,envelope=shadow_inputs.load(var,s,row,fence,data,operation=operation,with_envelope=True)
            if deduplicated:relation=envelope['parent_chain']
        else:payload=shadow_inputs.load(var,s,row,fence,data,operation=operation)
    if s['content']['config'].get('compute_mode','IN_PROCESS')=='IN_PROCESS':
        function=shadow_engine.advance_shadow if operation=='advance' else shadow_engine.recover_missing_session
        return function(**payload)
    binding={'run_id':row['id'],'fence':fence,'execution_owner_sha256':digest(data['execution_owner']),
             'payload_sha256':digest(payload),'code_identity':s['content']['code_identity']}
    if shadow_inputs.enabled(s):
        binding.update(decision_input_ref=data['decision_input_ref'],input_operation=operation)
    if shadow_unique_inputs.selected(s['content']['config']):
        binding.update(input_capture=shadow_unique_inputs.CONTRACT,unique_document_sha256=envelope['payload_sha256'],
                       unique_retry_binding_sha256=envelope.get('retry_binding_sha256'),account_id=s['account_id'],strategy_id=s['id'])
    if packed_wire:
        binding.update(account_id=s['account_id'],strategy_id=s['id'],input_capture='FROZEN_PACKED_V2',compute_transport=transport)
        if deduplicated:
            binding.update(input_lineage=dedup.chain.OPTION,parent_chain_sha256=digest(relation),session_date=payload['session_date'])
    if prestate.selected(s['content']['config']):
        if predecessor is not None:shadow_inputs.reject('PRESTATE_RETRY_UNSUPPORTED')
        payload,binding=prestate.prepare(s,row,fence,data,operation,payload,envelope)
    persistent=s['content']['config'].get('compute_mode')=='SESSION_SYNTHETIC'
    session=None
    if persistent:
        from . import shadow_sessions
        from .shadow_retry import CONTRACT,seal
        if predecessor is not None:
            if digest(payload)!=predecessor.binding['payload_sha256']:fail('SHADOW_RETRY_INPUT_CHANGED','原合成输入已变化；禁止重试')
            seal(predecessor)
        elif operation=='advance' and data['mode']=='BACKFILL' and not data.get('retry_authorization') and data['execution_owner']['writer_sessions']:
            binding['retry_contract']=CONTRACT
        session=shadow_sessions.allocate(var,row['id'],binding,predecessor=predecessor)
        session.input_payload=copy.deepcopy(payload)
    def started(evidence):
        with database(var) as c:
            live=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(row['id'],)).fetchone()
            current_guard(var,strategy(c,s['id']));require_running(var)
            validate_execution_owner(var,live,data)
            a=account(c,s['account_id'])
            # Explicit frozen gap reconciliation makes no trading decision and
            # is offered while paused. Only its exact reservation-time control
            # state may pass; a subsequent stop still cancels startup.
            paused_gap=(operation=='gap' and persistent and shadow_inputs.enabled(s)
                        and data['mode']=='BACKFILL' and data.get('input_operation')=='gap'
                        and pause_checkpoint is not None)
            if paused_gap:
                shadow_inputs.require_session_owner(var,s)
                if pause_checkpoint!=digest({'account':a,'history':check_history(c,a['id'])}):
                    fail('SHADOW_COMPUTE_START_FENCE','缺日核对预约后控制状态已变化，禁止放行')
            if live['fence']!=fence or live['status']!='RUNNING' or a['paused'] and not paused_gap:
                fail('SHADOW_COMPUTE_START_FENCE','计算放行前所有权或账户状态已变化')
            data['compute_process']=evidence
            save_run(c,live,data,'RUNNING')
            event(c,s['account_id'],'COMPUTE_PROCESS_BOUND',{'run_id':row['id'],'fence':fence,'evidence':evidence})
            if persistent:return session.capture(c)
    try:
        if session is not None:
            with session.lock:
                if session.state!='STARTING':shadow_sessions.fail('SHADOW_SESSION_START_CANCELLED')
                result,evidence=shadow_compute.execute(operation,payload,binding,started,_session=session)
        elif packed_wire:result,evidence=shadow_compute.execute(operation,payload,binding,started,transport=transport,
                **({'parent_relation':relation} if deduplicated else {}))
        else:result,evidence=shadow_compute.execute(operation,payload,binding,started)
    except Exception:
        if session is not None and session.child is None:
            try:shadow_sessions.close(var,row['id'])
            except HTTPException:pass # A concurrent explicit close may already have removed it.
        raise
    data['compute_process']=evidence
    return result


def checkpoint_session(var,s,run_id):
    if s['content']['config'].get('compute_mode')=='SESSION_SYNTHETIC':
        from .shadow_sessions import get,close,retire
        session=get(var,run_id)
        if session.state!='CHECKPOINTED':fail('SHADOW_SESSION_NOT_CHECKPOINTED','提交确认不可用')
        with session.lock:
            if session.retry_parent is not None:
                if retire(session.retry_parent)['state']!='CLOSED':fail('SHADOW_SESSION_RETIRE_UNCONFIRMED','原尝试监督关闭未确认')
                session.retry_parent=None
        # Only retire the predecessor after its replacement checkpoint was acknowledged.
        if s['state']:
            with database(var) as c:
                row=c.execute('SELECT id FROM shadow_daily_runs WHERE strategy_id=? AND trade_date=?',(s['id'],s['state']['session_date'])).fetchone()
            if row and row['id']!=run_id:
                if close(var,row['id'])['state']!='CLOSED':fail('SHADOW_SESSION_RETIRE_UNCONFIRMED','前一监督会话关闭未确认')


def preserve_unknown_compute(c,live,data,exc):
    from .shadow_compute import ComputeUnresolved
    if not isinstance(exc,ComputeUnresolved):return
    data.update(compute_process=exc.evidence,blocked_reason='SHADOW_COMPUTE_OUTCOME_UNRESOLVED')
    save_run(c,live,data,'RUNNING')
    event(c,live['account_id'],'COMPUTE_OUTCOME_UNRESOLVED',{'run_id':live['id'],'fence':live['fence'],'evidence':exc.evidence})


def recover_gap_day(var,identifier,day,actor,reason):
    """Reconcile one missing business session without a historical trading decision.

    Each day has its own durable reservation and atomic commit. A failed later
    recovery never rolls back an earlier successfully reconciled prefix.
    """
    from .shadow_engine import recover_missing_session
    from .shadow_sessions import reservation_database,publication_database
    now=clock();require_running(var)
    with reservation_database(var,identifier) as c:
        s=strategy(c,identifier);a=account(c,s['account_id']);current_guard(var,s);check_history(c,a['id']);_active_sources(c,var,s)
        prior=s['state'];mode=a['content']['mode'];today=now.astimezone(TZ).date().isoformat()
        if not prior:fail('SHADOW_RECOVERY_INITIAL_STATE_REQUIRED','先完成首日现金和市场基准初始化，不能猜测初始权益')
        if day not in s['content']['scheduled_sessions']:fail('SHADOW_RECOVERY_SESSION_REQUIRED','只能恢复冻结日历中的交易会话')
        if day>today or mode=='SYNTHETIC_SHADOW' and day>=today:fail('SHADOW_RECOVERY_PAST_ONLY','当天影子仅恢复已经结束的历史会话；当前日使用正常日流程')
        existing=c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? AND trade_date=?',(identifier,day)).fetchone()
        if existing is not None:shadow_inputs.verify_existing(c,s,existing)
        if day<=prior['session_date']:
            if existing and existing['status'] in ('COMPLETED','RECONCILED_MISSING'):return _public_run(c,existing)
            fail('SHADOW_RECOVERY_PREFIX_CONFLICT','历史状态与日记录不一致，禁止覆盖')
        next_day=next((d for d in s['content']['scheduled_sessions'] if d>prior['session_date']),None)
        if next_day!=day:fail('SHADOW_RECOVERY_ORDER','必须逐个交易会话按序恢复')
        if a['last_clock'] and now<aware(a['last_clock']):fail('SHADOW_CLOCK_REGRESSION_UNRESOLVED','服务器时钟尚未回到最后可信时点')
        if shutil.disk_usage(var).free<16*1024*1024:fail('SHADOW_DISK_LOW','可用磁盘不足，不能保存恢复账本')
        active=unresolved_run(c,identifier)
        if active:fail('SHADOW_RUN_STILL_ACTIVE','同一账户仍有未解决执行；超时不授权恢复')
        row=make_run(c,a,s,day);data=json.loads(row['content'])
        if row['status']=='COMPLETED':fail('SHADOW_RECOVERY_COMPLETED_CONFLICT','已形成决策的日期不能改为缺失观察')
        if shadow_inputs.enabled(s) and row['fence']>0 and shadow_inputs.operation_of(row)!='gap':
            shadow_inputs.reject('OPERATION_CHANGE')
        frozen,initial=_frozen_state(s,a);fence=row['fence']+1;lease=(now+timedelta(seconds=LEASE_SECONDS)).isoformat()
        if 'pre_recovery_record' not in data:data['pre_recovery_record']={k:v for k,v in data.items() if k not in ('result','pre_recovery_record')}
        data.update(execution_owner=execution_owner(var),recovery_started_at=now.isoformat(),recovery_reason=reason,actual_decision_at=None,decision_id=None,target_id=None,
                    operation_kind='MISSING_SESSION_RECONCILIATION',blocked_reason=None,attempt=fence,
                    exclusion_reasons=sorted(set(data.get('exclusion_reasons',[])+['MISSING_OBSERVATION','RECOVERY_NOT_A_HISTORICAL_DECISION'])))
        if shadow_inputs.enabled(s):
            payload={'frozen':frozen,'accepted_rows':prior['accepted_rows'],'accepted_batches':prior['accepted_batches'],'session_date':day,'recovered_at':now.isoformat(),'previous':prior['engine_result']}
            data['input_operation']='gap';data['input_sha256']=shadow_inputs.reserved_hash(payload,'gap')
            data['decision_input_ref']=shadow_inputs.freeze(c,s,row,fence,data,payload,operation='gap')
        c.execute('UPDATE shadow_daily_runs SET fence=?,lease_until=?,status=?,content=? WHERE id=?',(fence,lease,'RUNNING',json.dumps(data),row['id']))
        c.execute('UPDATE shadow_accounts SET last_clock=? WHERE id=?',(now.isoformat(),a['id']))
        event(c,a['id'],'GAP_RECOVERY_RESERVED',{'run_id':row['id'],'fence':fence,'actor':actor,'reason':reason,'previous_session':prior['session_date'],'previous_state_sha256':digest(prior)})
        pause_checkpoint=(digest({'account':account(c,a['id']),'history':check_history(c,a['id'])})
                          if shadow_inputs.enabled(s) and s['content']['config'].get('compute_mode')=='SESSION_SYNTHETIC' else None)
    try:
        result=compute_for_run(var,s,row,fence,data,'gap',{'frozen':frozen,'accepted_rows':prior['accepted_rows'],'accepted_batches':prior['accepted_batches'],'session_date':day,'recovered_at':now.isoformat(),'previous':prior['engine_result']},pause_checkpoint=pause_checkpoint)
        finished=clock()
        with (publication_database(var,s,row['id']) if s['content']['config'].get('compute_mode')=='SESSION_SYNTHETIC' else database(var)) as c:
            live=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(row['id'],)).fetchone();latest=strategy(c,identifier)
            current_guard(var,latest);require_running(var);check_history(c,a['id']);_active_sources(c,var,latest)
            validate_execution_owner(var,live,data)
            if live['fence']!=fence or live['status']!='RUNNING' or not live['lease_until'] or finished>aware(live['lease_until']):fail('SHADOW_STALE_FENCE','旧恢复租约不能发表账本')
            if finished<now or (account(c,a['id'])['last_clock'] and finished<aware(account(c,a['id'])['last_clock'])):fail('SHADOW_CLOCK_REGRESSION_UNRESOLVED','计算期间时钟倒退，未发表恢复状态')
            if digest(latest['state'])!=digest(prior):fail('SHADOW_STATE_CHANGED','恢复期间账户状态变化，保留原任务身份后重试')
            require_synthetic_result(result)
            if result['reconciliation']['status']!='EXACT':fail('SHADOW_RECOVERY_RECONCILIATION_FAILED','缺失日账务未精确对账，不得继续')
            result_ref=shadow_inputs.link(c,latest,live,result,operation='gap',**shadow_inputs.admission_context(latest,var)) if shadow_inputs.enabled(latest) else None
            state={'session_date':day,'frozen_account':initial,'accepted_rows':result['accepted_rows'],'accepted_batches':result['accepted_batches'],'engine_result':result}
            state=shadow_segmented_result.persist_state(latest,state,result_ref)
            public={k:v for k,v in result.items() if k not in ('accepted_rows','accepted_batches')}
            bounded_parent=shadow_inputs.unique_archive(latest['content']['config']) is not None or shadow_parent_chain.enabled(latest)
            publication=dict(data) if bounded_parent else data
            publication.update(result=public,reconciliation=result['reconciliation'],recovered_at=finished.isoformat(),completed_at=finished.isoformat(),
                        actual_decision_at=None,decision_id=None,target_id=None,execution_session=None,late_reason='MISSING_SESSION_RECONCILED_WITHOUT_MARKET_REPLAY')
            if result_ref is not None:publication.pop('result');publication['result_ref']=result_ref
            c.execute('UPDATE shadow_strategies SET state=? WHERE id=?',(json.dumps(state),identifier))
            c.execute('UPDATE shadow_daily_runs SET lease_until=NULL WHERE id=?',(row['id'],))
            c.execute('UPDATE shadow_accounts SET last_clock=? WHERE id=?',(finished.isoformat(),a['id']))
            event(c,a['id'],'GAP_RECOVERY_COMMITTED',{'run_id':row['id'],'fence':fence,'business_date':day,'recovered_at':finished.isoformat(),'result_sha256':digest(public),'new_trading_decision':False})
            committed=save_run(c,dict(live),publication,'RECONCILED_MISSING',**({'bounded_parent':True} if bounded_parent else {}))
            verify_publication_readback(c,latest)
        checkpoint_session(var,s,row['id'])
        return committed
    except Exception as exc:
        from .shadow_compute import ComputeUnresolved
        if not isinstance(exc,ComputeUnresolved) and data.get('compute_process'):
            exc=ComputeUnresolved({**data['compute_process'],'failure_kind':type(exc).__name__,'publication_confirmed':False})
        with database(var) as c:
            live=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(row['id'],)).fetchone()
            validate_execution_owner(var,live,data)
            from .shadow_compute import ComputeUnresolved
            if isinstance(exc,ComputeUnresolved):
                if live['fence']==fence and live['status']=='RUNNING':preserve_unknown_compute(c,live,data,exc)
            elif live['fence']==fence and live['status']=='RUNNING':
                code=exc.detail.get('code') if isinstance(exc,HTTPException) and isinstance(exc.detail,dict) else type(exc).__name__
                data.update(blocked_reason=code,error={'code':code,'message':'缺失日恢复尚未成功。请核对冻结权益、除权估值、数据来源和账本；禁止手工改账或补造旧日成交'})
                save_run(c,live,data,'RECOVERY_BLOCKED');c.execute('UPDATE shadow_accounts SET paused=1,reason=? WHERE id=?',('RECOVERY_BLOCKED:'+code,a['id']))
                event(c,a['id'],'GAP_RECOVERY_FAILED',{'run_id':row['id'],'fence':fence,'reason':code})
        if isinstance(exc,ComputeUnresolved):fail('SHADOW_COMPUTE_OUTCOME_UNRESOLVED','子进程结果或完整进程树退出未确认；原任务保留，禁止自动重派')
        raise


def recover_through(var,identifier,through,actor,reason,*,automatic=False):
    require_running(var);now=clock();today=now.astimezone(TZ).date().isoformat()
    with database(var) as c:
        s=strategy(c,identifier);a=account(c,s['account_id']);current_guard(var,s)
        check_history(c,a['id']);_active_sources(c,var,s)
        require_no_unresolved_run(c,identifier)
        if a['last_clock'] and now<aware(a['last_clock']):
            if automatic:return {'status':'CLOCK_REGRESSION','items':[],'account_id':a['id']}
            fail('SHADOW_CLOCK_REGRESSION_UNRESOLVED','服务器时钟尚未回到最后可信时点')
        if automatic and a['paused']:return {'status':'PAUSED','items':[],'account_id':a['id']}
        if through>today or a['content']['mode']=='SYNTHETIC_SHADOW' and through>=today:fail('SHADOW_RECOVERY_PAST_ONLY','恢复截止日必须是已结束业务日')
        if through>s['content']['config']['daily_schedule']['end_date']:fail('SHADOW_RECOVERY_OUTSIDE_SCHEDULE','恢复截止日超出冻结日程')
        if not s['state']:return {'status':'INITIAL_STATE_REQUIRED','items':[],'account_id':a['id']}
        days=[d for d in s['content']['scheduled_sessions'] if s['state']['session_date']<d<=through]
    results=[recover_gap_day(var,identifier,d,actor,reason) for d in days]
    with database(var) as c:
        final=strategy(c,identifier)
        return {'status':'RECONCILED' if results else 'NO_MISSING_SESSIONS','strategy_version':identifier,'account_id':a['id'],
                'through_date':through,'reconciled_through':final['state']['session_date'],'items':results,'real_forward_days':0,
                'account_remains_paused':bool(account(c,a['id'])['paused']),'requires_explicit_resume':bool(account(c,a['id'])['paused'])}


@router.post('/shadow-strategies/{identifier}/recover')
def recover_strategy(identifier:str,body:RecoveryInput,request:Request):
    through=str(body.through_date) if body.through_date else (clock().astimezone(TZ).date()-timedelta(days=1)).isoformat()
    return recover_through(request.app.state.var_dir,identifier,through,request.state.actor,body.reason)

def advance(var,identifier,trade_day=None,actor='SYSTEM_SCHEDULER',*,_retry=None):
    """Persist reservation, compute without write lock, then atomically publish once."""
    from .data import load_rows,get_dataset_manifest
    from .data_withdrawals import assert_dataset_active
    from .models import FACTOR_REGISTRY
    from .shadow_engine import advance_shadow
    now=clock();today=now.astimezone(TZ).date().isoformat();require_running(var)
    from . import shadow_retry
    with database(var) as c:
        entry=strategy(c,identifier);entry_account=account(c,entry['account_id']);requested=trade_day or today
        existing=unresolved_run(c,identifier)
        if _retry is not None:shadow_retry.verify_authorized(_retry,c,identifier,requested)
        elif existing:
            shadow_inputs.verify_existing(c,entry,existing)
            if existing['strategy_id']==identifier and existing['trade_date']==requested:return _public_run(c,existing)
            fail('SHADOW_RUN_UNRESOLVED','先前任务尚未确认结束；超时不允许新日接管')
        if entry_account['content']['mode']=='SYNTHETIC_SHADOW' and requested!=today:fail('SHADOW_NO_BACKDATING','当天影子只处理服务器当前业务日')
        if not entry['content']['config']['daily_schedule']['start_date']<=requested<=entry['content']['config']['daily_schedule']['end_date']:fail('SHADOW_DAY_OUTSIDE_SCHEDULE','日期不在冻结日程内')
    if _retry is None:recover_through(var,identifier,(date.fromisoformat(requested)-timedelta(days=1)).isoformat(),actor,'自动核对缺失会话，未追补历史信号或成交',automatic=True)
    now=clock();today=now.astimezone(TZ).date().isoformat()
    from .shadow_sessions import reservation_database,publication_database
    with (shadow_retry.reservation_database(_retry,identifier,requested) if _retry is not None else reservation_database(var,identifier)) as c:
        s=strategy(c,identifier);a=account(c,s['account_id']);current_guard(var,s);mode=a['content']['mode'];schedule=s['content']['config']['daily_schedule']
        day=trade_day or today
        if mode=='SYNTHETIC_SHADOW' and day!=today:fail('SHADOW_NO_BACKDATING','实时影子只处理服务器当前业务日；中断历史须独立补算账户')
        if not schedule['start_date']<=day<=schedule['end_date']:fail('SHADOW_DAY_OUTSIDE_SCHEDULE','日期不在冻结日程内')
        existing=unresolved_run(c,identifier)
        if existing and _retry is None:
            shadow_inputs.verify_existing(c,s,existing)
            if existing['strategy_id']==identifier and existing['trade_date']==day:return _public_run(c,existing)
            fail('SHADOW_RUN_UNRESOLVED','先前任务尚未确认结束')
        if a['paused'] and s['content']['config'].get('compute_mode')=='SESSION_SYNTHETIC' and shadow_inputs.enabled(s):
            # A new PAUSED placeholder appends an event without a supervisor
            # handoff and invalidates the last committed checkpoint. Keep reads
            # of completed records, but refuse a new attempt before any write.
            completed=c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? AND trade_date=?',(identifier,day)).fetchone()
            if completed is not None and completed['status'] in TERMINAL:
                shadow_inputs.verify_existing(c,s,completed)
                return _public_run(c,completed)
            fail('SHADOW_SESSION_PAUSED','合成账户已暂停；未创建日任务。请明确恢复账户，或使用缺日核对入口')
        row=make_run(c,a,s,day);data=json.loads(row['content'])
        shadow_inputs.verify_existing(c,s,row)
        if row['status'] in TERMINAL:return _public_run(c,row)
        if shadow_inputs.enabled(s) and row['fence']>0 and shadow_inputs.operation_of(row)!='advance':
            shadow_inputs.reject('OPERATION_CHANGE')
        if data.get('retry_authorization') and _retry is None:fail('SHADOW_RETRY_AUTHORIZATION_UNAVAILABLE','已消费重试授权不能由普通请求重新使用')
        if a['paused']:return save_run(c,row,{**data,'blocked_reason':a['reason']},'PAUSED')
        if a['last_clock'] and now<aware(a['last_clock']):
            c.execute('UPDATE shadow_accounts SET paused=1,reason=? WHERE id=?',('CLOCK_REGRESSION',a['id']));event(c,a['id'],'CLOCK_REGRESSION',{'previous':a['last_clock'],'observed':now.isoformat()});return save_run(c,row,{**data,'blocked_reason':'CLOCK_REGRESSION'},'PAUSED')
        c.execute('UPDATE shadow_accounts SET last_clock=? WHERE id=?',(now.isoformat(),a['id']))
        if day not in s['content']['scheduled_sessions']:return save_run(c,row,{**data,'exclusion_reasons':data['exclusion_reasons']+['EXCHANGE_CALENDAR_CLOSED']},'SKIPPED_CLOSED')
        if s['state'] and day<=s['state']['session_date']:fail('SHADOW_HISTORY_IMMUTABLE','已完成日期不能插入或改写历史')
        active=unresolved_run(c,identifier)
        if active and _retry is None:fail('SHADOW_PRIOR_RUN_ACTIVE','先前日任务尚未确认退出')
        if mode=='SYNTHETIC_SHADOW' and now<day_time_at(day,schedule['scheduled_time']):return save_run(c,row,data,'WAITING_SCHEDULE')
        if mode=='SYNTHETIC_SHADOW' and now>day_time_at(day,schedule['latest_decision_time']):
            data['late_reason']='SERVER_TIME_AFTER_REGISTERED_DECISION_WINDOW';data['deferred_to']=next((d for d in s['content']['scheduled_sessions'] if d>day),None)
            event(c,a['id'],'LATE_'+schedule['late_policy'],{'run_id':row['id'],'deferred_to':data['deferred_to'],'rule':'NEXT_SESSION_RECOMPUTE_NO_OLD_SIGNAL_REPLAY'})
            return save_run(c,row,data,'DEFERRED' if schedule['late_policy']=='DEFER' else 'SKIPPED_LATE')
        candidates=c.execute('SELECT * FROM shadow_observations WHERE strategy_id=? ORDER BY received_at DESC,id DESC',(identifier,)).fetchall()
        observation=next((json.loads(o['content']) for o in candidates if json.loads(o['content'])['start_date']<=day<=json.loads(o['content'])['end_date']),None)
        if _retry is not None:
            observation=next((json.loads(o['content']) for o in candidates if o['snapshot_id']==data['snapshot_id']),None)
            if observation is None or any(observation[k]!=data[k] for k in ('snapshot_id','snapshot_sha256','received_at')):
                fail('SHADOW_RETRY_INPUT_CHANGED','原快照或到达记录已变化')
        if observation is None:return save_run(c,row,{**data,'blocked_reason':'DATA_NOT_ARRIVED'},'WAITING_DATA')
        if aware(observation['received_at'])>now:fail('SHADOW_ARRIVAL_IN_FUTURE','服务器时钟早于已记录的数据到达时间')
        fields={'open','high','low','close','volume'}|{f for factor in s['content']['model_config']['factors'] for f in FACTOR_REGISTRY[factor]['fields']}
        missing=fields&set(observation['unavailable_fields'])
        if missing:return save_run(c,row,{**data,'blocked_reason':'REQUIRED_FIELDS_NOT_READY','missing_fields':sorted(missing),'snapshot_id':observation['snapshot_id']},'WAITING_FIELDS')
        meta=admit_snapshot(var,observation['snapshot_id'])
        if meta['content_sha256']!=observation['snapshot_sha256']:fail('SHADOW_SNAPSHOT_CHANGED','登记快照内容已变化')
        rows=[r for r in load_rows(var,observation['snapshot_id'],include_revisions=False) if r['date']<=day]
        current=[r for r in rows if r['date']==day]
        if set(r['symbol'] for r in current)!=set(s['content']['policy']['allowed_symbols']):return save_run(c,row,{**data,'blocked_reason':'INCOMPLETE_CURRENT_UNIVERSE'},'WAITING_DATA')
        if mode=='SYNTHETIC_SHADOW':
            if any(aware(r['available_at'])>now for r in rows):return save_run(c,row,{**data,'blocked_reason':'FUTURE_AVAILABILITY'},'WAITING_DATA')
            if (now-min(aware(r['available_at']) for r in current)).total_seconds()>schedule['max_data_age_seconds'] or (now-aware(observation['received_at'])).total_seconds()>schedule['max_data_age_seconds']:return save_run(c,row,{**data,'blocked_reason':'STALE_DATA'},'WAITING_DATA')
        if shutil.disk_usage(var).free<16*1024*1024:
            c.execute('UPDATE shadow_accounts SET paused=1,reason=? WHERE id=?',('INSUFFICIENT_DISK',a['id']));event(c,a['id'],'DISK_PAUSE',{'run_id':row['id']})
            return save_run(c,row,{**data,'blocked_reason':'INSUFFICIENT_DISK'},'PAUSED')
        prior=s['state'];old_rows=prior['accepted_rows'] if prior else [];old_batches=prior['accepted_batches'] if prior else []
        index={(r['symbol'],r['date']):r for r in old_rows}
        if any((r['symbol'],r['date']) in index and _market_row_identity(r)!=_market_row_identity(index[(r['symbol'],r['date'])]) for r in rows):fail('SHADOW_HISTORY_REVISION','新快照改写已接受历史；保留原运行，需新版本独立重算')
        new_rows=[r for r in rows if (r['symbol'],r['date']) not in index]
        if mode=='SYNTHETIC_SHADOW' and meta.get('paged_ingestion_lineage'):
            # A declaration predating the cutoff is insufficient: replay also
            # checks the persisted server receipt and reference reception time.
            # Keep the full-snapshot revision check above; filtering first could
            # hide changes to the already accepted prefix. That prefix retains
            # its ORIGINAL receipts when an identical row is imported again.
            cutoff=day_time_at(day,s['content']['policy']['data_cutoff_time'])
            ready=load_rows(var,observation['snapshot_id'],include_revisions=False,
                            as_of=cutoff.isoformat(),knowledge_mode='replay')
            ready_index={(r['symbol'],r['date']):digest(r) for r in ready}
            if any(ready_index.get((r['symbol'],r['date']))!=digest(r) for r in new_rows):
                return save_run(c,row,{**data,'blocked_reason':'RECEIPT_NOT_READY_AT_CUTOFF',
                                      'snapshot_id':observation['snapshot_id']},'WAITING_DATA')
        decision=now.isoformat();economic_time=decision if mode=='SYNTHETIC_SHADOW' else day_time_at(day,s['content']['policy']['data_cutoff_time']).isoformat()
        if _retry is not None:
            decision=_retry.input_payload['server_decision_at']
            data['retry_execution_started_at']=now.isoformat()
            for key in ('error','failure_sha256','compute_process'):data.pop(key,None)
        frozen,initial=_frozen_state(s,a,economic_time)
        fence=row['fence'] if _retry is not None else row['fence']+1;lease=(now+timedelta(seconds=LEASE_SECONDS)).isoformat()
        data.update(execution_owner=execution_owner(var),started_at=decision,actual_decision_at=None,data_cutoff=max(r['available_at'] for r in current),snapshot_id=observation['snapshot_id'],received_at=observation['received_at'],snapshot_sha256=meta['content_sha256'],decision_id='decision_'+digest({'run':row['id']})[:24],blocked_reason=None,attempt=fence)
        data['input_sha256']=digest({'frozen':frozen,'rows':old_rows,'batches':old_batches,'new_rows':new_rows,'day':day,'decision':decision})
        if shadow_inputs.enabled(s):
            data['input_operation']='advance'
            candidate={'frozen':frozen,'accepted_rows':old_rows,'accepted_batches':old_batches,'new_rows':new_rows,'session_date':day,'server_decision_at':decision,'mode':mode,'previous':prior['engine_result'] if prior else None}
            if _retry is None:
                data['decision_input_ref']=shadow_inputs.freeze(c,s,row,fence,data,candidate)
            else:
                archived,_=shadow_inputs.for_run(c,s,row)
                # Retain live source/state admission checks above. Computation
                # below still reads the archive, never this reconstructed value.
                if shadow_unique_inputs.selected(s['content']['config']):
                    # Bound the compact new-contract view and verify the original
                    # supervisor payload commitment; do not reapply V1's limit.
                    shadow_unique_inputs.validate_compute(candidate,_retry.binding,'advance')
                    if digest(candidate)!=digest(archived):shadow_inputs.reject('RETRY_INPUT_CHANGED')
                elif shadow_inputs.encode(candidate)!=shadow_inputs.encode(archived):shadow_inputs.reject('RETRY_INPUT_CHANGED')
        c.execute('UPDATE shadow_daily_runs SET fence=?,lease_until=?,status=?,content=? WHERE id=?',(fence,lease,'RUNNING',json.dumps(data),row['id']));event(c,a['id'],'RUN_RESERVED',{'run_id':row['id'],'fence':fence,'actor':actor,'input_sha256':data['input_sha256']})
    try:
        result=compute_for_run(var,s,row,fence,data,'advance',{'frozen':frozen,'accepted_rows':old_rows,'accepted_batches':old_batches,'new_rows':new_rows,'session_date':day,'server_decision_at':decision,'mode':mode,'previous':prior['engine_result'] if prior else None},predecessor=_retry)
        finished=clock()
        with (publication_database(var,s,row['id']) if s['content']['config'].get('compute_mode')=='SESSION_SYNTHETIC' else database(var)) as c:
            live=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(row['id'],)).fetchone();latest=strategy(c,identifier);a=account(c,s['account_id']);current_guard(var,latest);require_running(var)
            validate_execution_owner(var,live,data)
            if live['fence']!=fence or live['status']!='RUNNING' or finished>aware(live['lease_until']):fail('SHADOW_STALE_FENCE','旧租约不能发表日运行')
            if finished<now or (a['last_clock'] and finished<aware(a['last_clock'])):fail('SHADOW_CLOCK_REGRESSION_UNRESOLVED','计算期间时钟倒退，未发表日运行')
            if a['paused']:fail('SHADOW_PAUSED_DURING_RUN','运行期间账户已暂停')
            if digest(latest['state'])!=digest(prior):fail('SHADOW_STATE_CHANGED','账户状态已变化，请恢复同一任务')
            if mode=='SYNTHETIC_SHADOW' and (finished.astimezone(TZ).date().isoformat()!=day or finished>day_time_at(day,schedule['latest_decision_time'])):fail('SHADOW_DECISION_WINDOW_EXPIRED','计算结束已越过决策窗口，禁止倒签发表')
            # Computation reuses the accepted prefix, whose original receipts
            # may belong to independent snapshots, not ancestors of today's
            # input. Recheck every observation inside the commit transaction;
            # the pre-compute check cannot authorize a later governance change.
            _active_sources(c,var,latest)
            require_synthetic_result(result)
            result_ref=shadow_inputs.link(c,latest,live,result,**shadow_inputs.admission_context(latest,var)) if shadow_inputs.enabled(latest) else None
            state={'session_date':day,'frozen_account':initial,'accepted_rows':result['accepted_rows'],'accepted_batches':result['accepted_batches'],'engine_result':result}
            state=shadow_segmented_result.persist_state(latest,state,result_ref)
            public={k:v for k,v in result.items() if k not in ('accepted_rows','accepted_batches')}
            bounded_parent=shadow_inputs.unique_archive(latest['content']['config']) is not None or shadow_parent_chain.enabled(latest)
            publication=dict(data) if bounded_parent else data
            publication.update(actual_decision_at=decision,decision_completed_at=finished.isoformat(),result=public,target_id=(public.get('initial_target') or {}).get('portfolio_id') or (public.get('report') or {}).get('target_id'),execution_session=next((d for d in s['content']['session_dates'] if d>day),None),reconciliation=public.get('reconciliation'),completed_at=finished.isoformat())
            c.execute('UPDATE shadow_accounts SET last_clock=? WHERE id=?',(finished.isoformat(),a['id']))
            if result_ref is not None:publication.pop('result');publication['result_ref']=result_ref
            c.execute('UPDATE shadow_strategies SET state=? WHERE id=?',(json.dumps(state),identifier));c.execute('UPDATE shadow_daily_runs SET lease_until=NULL WHERE id=?',(row['id'],));event(c,a['id'],'DAILY_RUN_COMMITTED',{'run_id':row['id'],'fence':fence,'decision_id':data['decision_id'],'result_sha256':digest(public)})
            committed=save_run(c,dict(live),publication,'COMPLETED',**({'bounded_parent':True} if bounded_parent else {}))
            verify_publication_readback(c,latest)
        checkpoint_session(var,s,row['id'])
        return committed
    except Exception as exc:
        from .shadow_compute import ComputeUnresolved,CleanComputeFailure
        if isinstance(exc,CleanComputeFailure):
            shadow_retry.persist_failure(var,row['id'],data,exc.evidence)
            fail('SHADOW_COMPUTE_FAILED_VERIFIED','合成计算失败且未提交；可先检查恢复预览，再由所有者批准一次原输入重试')
        if _retry is not None and not isinstance(exc,ComputeUnresolved):
            exc=ComputeUnresolved({**data.get('compute_process',{}),'failure_kind':type(exc).__name__,'publication_confirmed':False})
        if not isinstance(exc,ComputeUnresolved) and data.get('compute_process'):
            exc=ComputeUnresolved({**data['compute_process'],'failure_kind':type(exc).__name__,'publication_confirmed':False})
        with database(var) as c:
            live=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(row['id'],)).fetchone()
            validate_execution_owner(var,live,data)
            from .shadow_compute import ComputeUnresolved
            if isinstance(exc,ComputeUnresolved):
                if live['fence']==fence and live['status']=='RUNNING':preserve_unknown_compute(c,live,data,exc)
            elif live['fence']==fence and live['status']=='RUNNING':
                reason=exc.detail.get('code') if isinstance(exc,HTTPException) and isinstance(exc.detail,dict) else type(exc).__name__
                data.update(blocked_reason=reason,error={'code':reason,'message':'日运行未成功持久发表；请检查数据/冻结版本/账务，原决策身份保留后重试'})
                save_run(c,live,data,'FAILED');event(c,s['account_id'],'DAILY_RUN_FAILED',{'run_id':row['id'],'fence':fence,'reason':reason})
        if isinstance(exc,ComputeUnresolved):fail('SHADOW_COMPUTE_OUTCOME_UNRESOLVED','子进程结果或完整进程树退出未确认；原任务保留，禁止自动重派')
        raise


def check_history(c,identifier):
    from . import shadow_prestate_inputs as reference_inputs
    previous='GENESIS';count=0;committed={};input_strategies={};reference_histories={}
    for row in c.execute('SELECT * FROM shadow_events WHERE account_id=? ORDER BY seq',(identifier,)):
        body={'account_id':row['account_id'],'at':row['at'],'kind':row['kind'],'data':json.loads(row['data']),'previous_sha':row['previous_sha']}
        if row['previous_sha']!=previous or digest(body)!=row['sha']:fail('SHADOW_EVENT_HISTORY_INTEGRITY','账户事件链不一致')
        previous=row['sha'];count+=1
        if row['kind'] in ('DAILY_RUN_COMMITTED','GAP_RECOVERY_COMMITTED'):
            item=body['data'];run_id=item['run_id']
            if run_id in committed:fail('SHADOW_DAILY_COMMIT_INTEGRITY','同日存在重复提交事件')
            committed[run_id]=(row['kind'],item)
    seen=set()
    for row in c.execute('SELECT * FROM shadow_daily_runs WHERE account_id=?',(identifier,)):
        if row['status'] not in ('COMPLETED','RECONCILED_MISSING'):
            if row['id'] in committed:fail('SHADOW_DAILY_COMMIT_INTEGRITY','已提交日状态被改写')
            continue
        value=_public_run(c,row);result=value.get('result')
        if not isinstance(result,dict):fail('SHADOW_DAILY_COMMIT_INTEGRITY','已提交日结果缺失')
        require_synthetic_result(result)
        if (value.get('synthetic') is not True or value.get('real_forward_verified') is not False
                or value.get('valid_forward_observation') is not False
                or value.get('mode') != result.get('mode')
                or not isinstance(value.get('exclusion_reasons'),list)
                or 'SYNTHETIC_SOFTWARE_ONLY' not in value['exclusion_reasons']):
            fail('SHADOW_DAILY_PROVENANCE_INTEGRITY','日记录来源标签与合成运行边界不一致，禁止生成评审')
        kind='DAILY_RUN_COMMITTED' if row['status']=='COMPLETED' else 'GAP_RECOVERY_COMMITTED'
        stored=committed.get(row['id'])
        if not stored or stored[0]!=kind or stored[1]['fence']!=row['fence'] or stored[1]['result_sha256']!=digest(result):
            fail('SHADOW_DAILY_COMMIT_INTEGRITY','日结果与不可变提交事件不一致')
        if row['strategy_id'] not in input_strategies:input_strategies[row['strategy_id']]=strategy(c,row['strategy_id'])
        input_strategy=input_strategies[row['strategy_id']]
        if reference_inputs.selected(input_strategy['content']['config']):
            reference_histories[input_strategy['id']]=input_strategy
        else:shadow_inputs.verify_existing(c,input_strategy,row)
        seen.add(row['id'])
    if seen!=set(committed):fail('SHADOW_DAILY_COMMIT_INTEGRITY','已提交日记录缺失')
    for s in reference_histories.values():reference_inputs.verify_history(c,s)
    for row in c.execute('SELECT id FROM shadow_strategies WHERE account_id=?',(identifier,)):
        s=strategy(c,row['id']);state=s['state']
        if state:
            engine=state['engine_result'];require_synthetic_result(engine)
            if engine.get('state_sha256')!=digest({k:v for k,v in engine.items() if k!='state_sha256'}):fail('SHADOW_STATE_INTEGRITY','已保存影子状态摘要不一致')
            if state['accepted_rows']!=engine['accepted_rows'] or state['accepted_batches']!=engine['accepted_batches'] or state['session_date']!=engine['business_date']:fail('SHADOW_STATE_INTEGRITY','持久账户与已对账前缀不一致')
            if engine['reconciliation']['status']!='EXACT':fail('SHADOW_RECONCILIATION_REQUIRED','当前账本未精确对账')
    return {'status':'VERIFIED','events':count,'event_head_sha256':previous}


@router.get('/daily-runs')
@router.get('/shadow-runs')
def list_runs(request:Request,strategy_version:str|None=None):
    with database(request.app.state.var_dir) as c:
        rows=c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date',(strategy_version,)).fetchall() if strategy_version else c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date,id').fetchall()
        for row in rows:shadow_inputs.verify_existing(c,strategy(c,row['strategy_id']),row)
        return {'items':[_public_run(c,row) for row in rows]}
@router.get('/daily-runs/{identifier}')
@router.get('/shadow-runs/{identifier}')
def get_run(identifier:str,request:Request):
    with database(request.app.state.var_dir) as c:
        row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(identifier,)).fetchone()
        if row is None:fail('SHADOW_RUN_NOT_FOUND','日运行不存在',404)
        shadow_inputs.verify_existing(c,strategy(c,row['strategy_id']),row)
        return _public_run(c,row)


@router.post('/shadow-accounts/{identifier}/pause')
def pause(identifier:str,body:Control,request:Request):
    from .shadow_sessions import account_control
    def apply(c):
        account(c,identifier)
        c.execute('UPDATE shadow_accounts SET paused=1,reason=? WHERE id=?',(body.reason,identifier))
        event(c,identifier,'PAUSED',{'reason':body.reason,'actor':request.state.actor})
        return account(c,identifier)
    return account_control(request.app.state.var_dir,identifier,'PAUSED',body.reason,request.state.actor,apply)

def resume_account(var,identifier,reason,actor):
    from .shadow_sessions import account_control
    require_running(var)
    def apply(c):
        a=account(c,identifier);integrity=check_history(c,identifier);now=clock()
        if c.execute("SELECT 1 FROM shadow_daily_runs WHERE account_id=? AND status IN ('RUNNING','RETRY_AUTHORIZED')",(identifier,)).fetchone():fail('SHADOW_RUN_UNRESOLVED','账户仍有未解决执行，禁止恢复或自动重派')
        if a['last_clock'] and now<aware(a['last_clock']):fail('SHADOW_CLOCK_REGRESSION_UNRESOLVED','当前时钟仍早于最后可信时点')
        if shutil.disk_usage(var).free<16*1024*1024:fail('SHADOW_DISK_LOW','可用磁盘空间不足，不能恢复')
        active=[strategy(c,r[0]) for r in c.execute('SELECT id FROM shadow_strategies WHERE account_id=? AND active=1',(identifier,))]
        for s in active:
            current_guard(var,s)
            _active_sources(c,var,s)
            if s['state'] and a['reason'].startswith(('RECOVERY_BLOCKED:','MISSED_SESSION_REQUIRES_NEW_VERSION')):
                blocked=c.execute("SELECT 1 FROM shadow_daily_runs WHERE strategy_id=? AND status='RECOVERY_BLOCKED'",(s['id'],)).fetchone()
                if blocked:fail('SHADOW_GAP_UNRESOLVED','恢复失败原因尚未解除，请先核对并恢复缺失会话')
            if unresolved_run(c,s['id']):fail('SHADOW_RUN_STILL_ACTIVE','运行尚未确认退出，禁止通过恢复账户绕过')
        c.execute('UPDATE shadow_accounts SET paused=0,reason=? WHERE id=?',('',identifier));event(c,identifier,'RESUMED',{'reason':reason,'actor':actor,'integrity':integrity})
        return account(c,identifier)
    return account_control(var,identifier,'RESUMED',reason,actor,apply)
@router.post('/shadow-accounts/{identifier}/resume')
def resume(identifier:str,body:Control,request:Request):return resume_account(request.app.state.var_dir,identifier,body.reason,request.state.actor)
class RuntimeResume(Control):account_id:str
@router.post('/runtime/resume')
def runtime_resume(body:RuntimeResume,request:Request):return resume_account(request.app.state.var_dir,body.account_id,body.reason,request.state.actor)


@router.post('/shadow-accounts/{identifier}/schedule')
def set_schedule(identifier:str,body:Enable,request:Request):
    var=request.app.state.var_dir
    with database(var) as c:
        a=account(c,identifier);check_history(c,identifier)
        if body.enabled:
            if c.execute("SELECT 1 FROM shadow_daily_runs WHERE account_id=? AND status IN ('RUNNING','RETRY_AUTHORIZED')",(identifier,)).fetchone():fail('SHADOW_RUN_UNRESOLVED','账户仍有未解决执行，禁止启用调度')
            require_running(var)
            if a['paused']:fail('SHADOW_PAUSED','暂停账户不能启用调度')
            if a['content']['mode']!='SYNTHETIC_SHADOW':fail('SHADOW_BACKFILL_MANUAL_ONLY','补算账户必须显式逐日请求，不能伪装实时调度')
            active=[strategy(c,r[0]) for r in c.execute('SELECT id FROM shadow_strategies WHERE account_id=? AND active=1',(identifier,))]
            if not active:fail('SHADOW_STRATEGY_REQUIRED','先登记冻结策略版本')
            for s in active:
                current_guard(var,s);_active_sources(c,var,s);require_no_unresolved_run(c,s['id'])
        c.execute('UPDATE shadow_accounts SET enabled=? WHERE id=?',(int(body.enabled),identifier));event(c,identifier,'SCHEDULE_CHANGED',{'enabled':body.enabled,'reason':body.reason,'actor':request.state.actor})
        return account(c,identifier)


@router.get('/shadow-accounts/{identifier}/events')
def events(identifier:str,request:Request):
    with database(request.app.state.var_dir) as c:
        account(c,identifier);verified=check_history(c,identifier)
        return {**verified,'items':[{**dict(r),'data':json.loads(r['data'])} for r in c.execute('SELECT * FROM shadow_events WHERE account_id=? ORDER BY seq',(identifier,))]}
@router.get('/shadow-accounts/{identifier}/health')
def health(identifier:str,request:Request):
    var=request.app.state.var_dir
    with database(var) as c:
        a=account(c,identifier);verified=check_history(c,identifier)
        scheduler=c.execute('SELECT * FROM shadow_scheduler_health WHERE id=1').fetchone()
        running=c.execute("SELECT id,lease_until FROM shadow_daily_runs WHERE account_id=? AND status IN ('RUNNING','RETRY_AUTHORIZED')",(identifier,)).fetchall()
        return {'account_id':identifier,'paused':bool(a['paused']),'reason':a['reason'],'scheduler_enabled':bool(a['enabled']),
            'scheduler_process_active':bool(getattr(request.app.state,'shadow_scheduler_task',None) and not request.app.state.shadow_scheduler_task.done()),
            'scheduler':dict(scheduler) if scheduler else None,'integrity':verified,'runtime':runtime_state(var),
            'scheduler_error':getattr(request.app.state,'shadow_scheduler_error',None),
            'active_strategies':[{'id':s['id'],'last_session':s['state']['session_date'] if s['state'] else None,'last_reconciliation':s['state']['engine_result']['reconciliation'] if s['state'] else None,'account_state':s['state']['engine_result'].get('account_state') if s['state'] else None,'last_observation_state':s['state']['engine_result'].get('observation_state') if s['state'] else None,'ledger_sha256':digest(s['state']['engine_result']['canonical_ledger']) if s['state'] else None,'data_watermark':max((r['available_at'] for r in s['state']['accepted_rows']),default=None) if s['state'] else None} for s in [strategy(c,row[0]) for row in c.execute('SELECT id FROM shadow_strategies WHERE account_id=? AND active=1',(identifier,))]],
            'inflight':[dict(r) for r in running],'disk_available_bytes':shutil.disk_usage(var).free,'effective_forward_days':0,'live_enabled':False,'report_generation':'EXPLICIT_USER_REQUEST_REQUIRED'}


@router.post('/shadow-strategies/{identifier}/report-policy')
def change_report_policy(identifier:str,body:PolicyChange,request:Request):
    with database(request.app.state.var_dir) as c:
        s=strategy(c,identifier);policy(c,body.report_policy_id)
        c.execute('UPDATE shadow_strategies SET report_policy_id=? WHERE id=?',(body.report_policy_id,identifier))
        event(c,s['account_id'],'REPORT_POLICY_CHANGED',{'strategy_version':identifier,'previous':s['report_policy_id'],'new':body.report_policy_id,'reason':body.reason,'actor':request.state.actor})
        return _public_strategy(strategy(c,identifier))

def _records(c,identifier):
    s=strategy(c,identifier);records=[_public_run(c,row) for row in c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date',(identifier,))]
    audits=[{**dict(r),'data':json.loads(r['data'])} for r in c.execute('SELECT * FROM shadow_events WHERE account_id=? ORDER BY seq',(s['account_id'],))]
    for record in records:
        cutoff=record.get('completed_at') or record.get('updated_at') or record['created_at']
        relevant=[e for e in audits if aware(e['at'])<=aware(cutoff) and (e['data'].get('run_id')==record['id'] or e['kind'] in ('PAUSED','RESUMED','CLOCK_REGRESSION','DISK_PAUSE','MISSED_SESSIONS_PAUSED'))]
        record['risk_events']=[e for e in relevant if e['kind'] in ('CLOCK_REGRESSION','DISK_PAUSE','DAILY_RUN_FAILED','GAP_RECOVERY_FAILED')]
        record['downtime_events']=[e for e in relevant if e['kind'] in ('PAUSED','MISSED_SESSIONS_PAUSED','GAP_RECOVERY_RESERVED')]
        record['recovery_events']=[e for e in relevant if e['kind'] in ('RESUMED','GAP_RECOVERY_RESERVED','GAP_RECOVERY_COMMITTED')]
        record['manual_interventions']=[e for e in relevant if e['kind'] in ('PAUSED','RESUMED')]
    return records
def _store_report(c,kind,content):
    from . import shadow_packed_audit,shadow_packed_inputs
    s=strategy(c,content['strategy_version'])
    if shadow_packed_audit.enabled(s):
        content={**content,'packed_archive_contract':shadow_packed_audit.CONTRACT}
    elif shadow_inputs.unique_archive(s['content']['config']) is not None:
        archive=shadow_inputs.unique_archive(s['content']['config']);archive.require_mode(s)
        content={**content,'frozen_input_contract':archive.CONTRACT}
    elif s['content']['config'].get('input_capture')==shadow_packed_inputs.CONTRACT:
        shadow_packed_inputs.require_mode(s)
        content={**content,'frozen_input_contract':shadow_packed_inputs.CONTRACT}
    from . import shadow_result_archive
    if shadow_result_archive.enabled(s):content={**content,'result_archive_contract':shadow_result_archive.CONTRACT}
    if shadow_segmented_result.enabled(s):content={**content,'result_storage_contract':shadow_segmented_result.CONTRACT}
    identifier=('shr_' if kind=='REPORT' else 'shv_')+digest(content)[:24]
    c.execute('INSERT OR IGNORE INTO shadow_report_objects VALUES(?,?,?,?)',(identifier,kind,json.dumps(content),stamp()))
    return _read_report(c,identifier,kind)
@router.post('/reports',status_code=201)
@router.post('/shadow-reports',status_code=201)
def create_shadow_report(body:ReportInput,request:Request):
    from .shadow_sessions import report_database
    from .shadow_reports import report_window
    report_at=stamp()
    # A normal future-date request must not invalidate a healthy live session.
    # Only this pure input-window check is translated; integrity errors below
    # and every uncertain publication remain fail-closed.
    with database(request.app.state.var_dir) as c:
        s=strategy(c,body.strategy_version);report_policy=policy(c,s['report_policy_id'])
        if body.period in report_policy['enabled_periods']:
            try:report_window(report_policy,body.period,report_at,str(body.period_date))
            except ValueError:fail('SHADOW_REPORT_PERIOD_NOT_ELAPSED','请求区间尚未到报告估值截止时间，请选择已结束的日期或稍后再试',422)
    with report_database(request.app.state.var_dir,body.strategy_version,'REPORT_CREATED') as c:
        s=strategy(c,body.strategy_version);check_history(c,s['account_id']);report_policy=policy(c,s['report_policy_id'])
        report=build_period_report(_records(c,s['id']),report_policy,period=body.period,as_of=report_at,strategy_version=s['id'],
            version_start=s['content']['config']['daily_schedule']['start_date'],expected_sessions=s['content']['scheduled_sessions'],period_date=str(body.period_date))
        if report['status']=='DISABLED':return report
        content={**report['content'],'report_policy_id':s['report_policy_id']}
        result=_store_report(c,'REPORT',content);event(c,s['account_id'],'REPORT_CREATED',{'id':result['id'],'strategy_version':s['id'],'period':body.period});return result
class ReviewInput(Strict):strategy_version:str
@router.post('/shadow-reviews',status_code=201)
def create_review(body:ReviewInput,request:Request):
    from .shadow_sessions import report_database
    with report_database(request.app.state.var_dir,body.strategy_version,'SHADOW_REVIEW_CREATED') as c:
        s=strategy(c,body.strategy_version);check_history(c,s['account_id'])
        report=build_shadow_review(_records(c,s['id']),strategy_version=s['id'],version_start=s['content']['config']['daily_schedule']['start_date'],expected_sessions=s['content']['scheduled_sessions'],as_of=stamp())
        result=_store_report(c,'REVIEW',report['content']);event(c,s['account_id'],'SHADOW_REVIEW_CREATED',{'id':result['id'],'strategy_version':s['id']});return result

def _read_report(c,identifier,kind):
    row=c.execute('SELECT * FROM shadow_report_objects WHERE id=? AND kind=?',(identifier,kind)).fetchone()
    if not row:fail('SHADOW_REPORT_NOT_FOUND','报告不存在',404)
    content=json.loads(row['content'])
    if identifier!=('shr_' if kind=='REPORT' else 'shv_')+digest(content)[:24]:fail('SHADOW_REPORT_INTEGRITY','报告摘要不一致')
    saved_strategy=strategy(c,content['strategy_version'],hydrate=False)
    if shadow_segmented_result.enabled(saved_strategy):
        shadow_segmented_result.require(content.get('result_storage_contract')==shadow_segmented_result.CONTRACT
                                        and 'frozen_input_contract' in content,'REPORT_CONTRACT')
    else:shadow_segmented_result.require('result_storage_contract' not in content,'REPORT_MODE')
    from . import shadow_packed_audit,shadow_result_archive
    if 'result_archive_contract' in content:
        shadow_result_archive.require('frozen_input_contract' in content,'REPORT_CONTRACT')
    if 'packed_archive_contract' in content:
        shadow_packed_audit.require(content['packed_archive_contract']==shadow_packed_audit.CONTRACT,'REPORT_CONTRACT')
        s=strategy(c,content['strategy_version'])
        shadow_packed_audit.require(shadow_packed_audit.enabled(s),'REPORT_MODE')
        check_history(c,s['account_id'])
    if 'frozen_input_contract' in content:
        from . import shadow_packed_inputs
        s=strategy(c,content['strategy_version'])
        if shadow_segmented_result.enabled(s):
            shadow_segmented_result.require(content.get('result_storage_contract')==shadow_segmented_result.CONTRACT,'REPORT_CONTRACT')
        else:shadow_segmented_result.require('result_storage_contract' not in content,'REPORT_MODE')
        if shadow_result_archive.enabled(s):
            shadow_result_archive.require(content.get('result_archive_contract')==shadow_result_archive.CONTRACT,'REPORT_CONTRACT')
        else:shadow_result_archive.require('result_archive_contract' not in content,'REPORT_MODE')
        archive=shadow_inputs.unique_archive(s['content']['config'])
        if archive is not None:
            if content['frozen_input_contract']!=archive.CONTRACT:shadow_inputs.reject('REPORT_CONTRACT')
            archive.require_mode(s)
        else:
            shadow_packed_inputs.require(content['frozen_input_contract']==shadow_packed_inputs.CONTRACT,'REPORT_CONTRACT')
            shadow_packed_inputs.require_mode(s)
        check_history(c,s['account_id'])
    return {'id':identifier,'kind':kind,'content':content,'content_sha256':digest(content),'generated_at':row['created_at']}

def verify_cached_packed_report(var,cached):
    if not isinstance(cached,dict) or not isinstance(cached.get('content'),dict):return
    if not isinstance(cached.get('id'),str) or cached.get('kind') not in ('REPORT','REVIEW'):
        fail('SHADOW_REPORT_INTEGRITY','缓存报告身份缺失')
    with database(var) as c:
        actual=_read_report(c,cached['id'],cached['kind'])
        if digest(actual)!=digest(cached):fail('SHADOW_REPORT_INTEGRITY','缓存报告与已保存证据不一致')
@router.get('/shadow-reports')
def report_list(request:Request):
    with database(request.app.state.var_dir) as c:return {'items':[_read_report(c,r[0],'REPORT') for r in c.execute("SELECT id FROM shadow_report_objects WHERE kind='REPORT' ORDER BY created_at")]}
@router.get('/shadow-reports/{identifier}')
def report_detail(identifier:str,request:Request):
    with database(request.app.state.var_dir) as c:return _read_report(c,identifier,'REPORT')
@router.get('/shadow-reviews')
def review_list(request:Request):
    with database(request.app.state.var_dir) as c:return {'items':[_read_report(c,r[0],'REVIEW') for r in c.execute("SELECT id FROM shadow_report_objects WHERE kind='REVIEW' ORDER BY created_at")]}
@router.get('/shadow-reviews/{identifier}')
def review_detail(identifier:str,request:Request):
    with database(request.app.state.var_dir) as c:return _read_report(c,identifier,'REVIEW')


def scheduler_tick(var,stop_requested=None):
    """One bounded scan. Missed historical sessions never get backdated decisions."""
    if runtime_state(var)['stopped']:return
    errors=[];now=clock();today=now.astimezone(TZ).date().isoformat()
    with database(var) as c:
        selected=c.execute('SELECT s.id,s.content FROM shadow_strategies s JOIN shadow_accounts a ON s.account_id=a.id WHERE s.active=1 AND a.enabled=1 AND a.paused=0 ORDER BY s.id LIMIT 100').fetchall()
    for row in selected:
        if stop_requested is not None and stop_requested():break
        schedule=json.loads(row['content'])['config']['daily_schedule']
        if not schedule['start_date']<=today<=schedule['end_date']:continue
        try:advance(var,row['id'])
        except Exception as exc:
            errors.append({'strategy_version':row['id'],'code':exc.detail.get('code') if isinstance(exc,HTTPException) and isinstance(exc.detail,dict) else type(exc).__name__})
    with database(var) as c:c.execute('INSERT OR REPLACE INTO shadow_scheduler_health VALUES(1,?,?)',(now.isoformat(),json.dumps(errors) if errors else None))

async def _scheduler(app):
    stopped=app.state.shadow_scheduler_stop
    while not stopped.is_set():
        try:
            await asyncio.to_thread(scheduler_tick,app.state.var_dir,stopped.is_set)
            app.state.shadow_scheduler_error=None
        except Exception as exc:
            # Health failure is visible without dumping data or credentials.
            app.state.shadow_scheduler_error=type(exc).__name__
        try:await asyncio.wait_for(stopped.wait(),timeout=15)
        except asyncio.TimeoutError:pass

def start_scheduler(app):
    task=getattr(app.state,'shadow_scheduler_task',None)
    if task is not None and not task.done():return task
    app.state.shadow_scheduler_stop=asyncio.Event();app.state.shadow_scheduler_task=asyncio.create_task(_scheduler(app))
    return app.state.shadow_scheduler_task

async def stop_scheduler(app):
    task=getattr(app.state,'shadow_scheduler_task',None)
    if task is not None:
        app.state.shadow_scheduler_stop.set()
        await task


@router.get('/shadow-runs/{identifier}/recovery-preview')
def recovery_preview(identifier:str,request:Request):
    reject_segmented_recovery(request.app.state.var_dir,identifier)
    from .shadow_sessions import get
    from . import shadow_retry
    try:session=get(request.app.state.var_dir,identifier)
    except HTTPException:session=None
    if session is not None and session.state=='FAILURE_CHECKPOINTED':
        return shadow_retry.preview(request.app.state.var_dir,identifier)
    from .shadow_recovery import preview
    return preview(request.app.state.var_dir,identifier)


class RetryInput(Control):
    expected_preview_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')


@router.post('/shadow-runs/{identifier}/retry')
def retry_synthetic_run(identifier:str,body:RetryInput,request:Request):
    reject_segmented_recovery(request.app.state.var_dir,identifier)
    from .shadow_retry import execute
    return execute(request.app.state.var_dir,identifier,body.expected_preview_sha256,body.reason,request.state.actor)


def reject_segmented_recovery(var,identifier):
    with database(var) as c:
        row=c.execute('SELECT strategy_id FROM shadow_daily_runs WHERE id=?',(identifier,)).fetchone()
        if row is not None:
            shadow_segmented_result.require(not shadow_segmented_result.enabled(strategy(c,row[0],hydrate=False)),'RECOVERY_UNSUPPORTED')


@router.get('/shadow-runs/{identifier}/supervisor')
def supervisor_status(identifier:str,request:Request):
    from .shadow_sessions import get
    return get(request.app.state.var_dir,identifier).verify()


@router.post('/shadow-runs/{identifier}/supervisor/close')
def close_supervisor(identifier:str,body:Control,request:Request):
    from .shadow_sessions import close
    return close(request.app.state.var_dir,identifier)
