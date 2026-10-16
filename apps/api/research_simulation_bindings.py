"""Explicit immutable research targets to LOCAL_SIM; never automatic execution."""
from __future__ import annotations
import json
import sqlite3
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo
from typing import Literal
from fastapi import APIRouter, Request, HTTPException
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from .core import account_coordinator, database, db, digest, now, require_running
from . import ledger as l, ledger_lifecycle as lc
from . import research_strategy_governance as governance
from .portfolio_research import read_object

class BindingRoute(lc.AuditedLifecycleRoute):
    def get_route_handler(self):
        # Preview must remain read-only: auditing it would change its own frozen baseline.
        if self.path.endswith('/preview'):return APIRoute.get_route_handler(self)
        return super().get_route_handler()

router = APIRouter(route_class=BindingRoute)
SCHEMA = 'research-simulation-binding-v1'
POLICY = 'EXACT_SOURCE_ACCOUNT_NO_RESCALE_V1'
MAX_BYTES = 16 * 1024 * 1024
TZ = ZoneInfo('Asia/Shanghai')
ALLOWED_EVENTS = {'ORDER_ACCEPTED','SIMULATOR_ORDER_PENDING','FILL','LIFECYCLE_FILL_APPLIED',
                  'CANCEL_CONFIRMED','SIMULATOR_CANCEL_REQUESTED','SIMULATOR_CANCEL_CONFIRMED',
                  'SIMULATOR_DISPATCH','SIMULATOR_QUERY','SIMULATOR_CANCEL_CONFIRM'}

def fail(code, message='研究到本地模拟绑定校验失败', status=409):
    raise HTTPException(status, {'code':code, 'message':message})

def bounded(value):
    if len(json.dumps(value,ensure_ascii=False,allow_nan=False).encode()) > MAX_BYTES:
        fail('SIMULATION_BUNDLE_LIMIT',status=413)
    return value

class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')
class SourceSpec(Strict):
    family: str = Field(min_length=1,max_length=40)
    source_id: str = Field(min_length=1,max_length=180)
    source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    report_id: str = Field(min_length=1,max_length=180)
    report_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    run_id: str = Field(min_length=1,max_length=180)
    strategy_version_id: str = Field(min_length=1,max_length=180)
class PreviewInput(Strict):
    source: SourceSpec
    execution_session: date
class RegisterInput(PreviewInput):
    business_key: str = Field(min_length=1,max_length=128)
    expected_preview_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    expected_head_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    approval_confirmed: Literal[True]
class ApplyInput(Strict):
    target_item_id: str = Field(min_length=1,max_length=180)
    business_key: str = Field(min_length=1,max_length=128)
    expected_head_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    approval_confirmed: Literal[True]

def check_schema(c):
    from .research_simulation_schema import validate_schema
    try:
        version = c.execute('PRAGMA user_version').fetchone()[0]
        if version not in (2, 3, 4):
            raise ValueError('unsupported ledger schema version')
        validate_schema(c)
        if version in (3,4):
            from .ledger_cash_flow_schema import validate_schema as validate_flows
            validate_flows(c)
        if version==4:
            from .ledger_period_schema import validate_schema as validate_periods
            validate_periods(c)
    except (ValueError, sqlite3.DatabaseError) as exc:
        fail('SIMULATION_SCHEMA_MIGRATION_REQUIRED','绑定需要正式v2结构与约束验证；请使用迁移/恢复流程')


def runtime_identity(var):
    from .release_runtime import BINDING, read_json, safe_directory, ReleaseRuntimeError
    try:
        root=safe_directory(var);path=root/BINDING
        generation=read_json(path).get('runtime_generation') if path.exists() else None
        if path.exists() and (not isinstance(generation,str) or not generation or len(generation)>180):
            raise ValueError('managed generation missing')
        value={'absolute_var_path':str(root),'managed_binding_generation':generation}
        return {**value,'sha256':digest(value)}
    except (ValueError,OSError,ReleaseRuntimeError):
        fail('SIMULATION_RUNTIME_IDENTITY_UNAVAILABLE','运行目录/代际身份无法核验，请受控恢复复核')


def validate_runtime_identity(value):
    if not isinstance(value,dict) or set(value)!={'absolute_var_path','managed_binding_generation','sha256'}:
        raise ValueError('RUNTIME_IDENTITY_STRUCTURE')
    path=value['absolute_var_path'];generation=value['managed_binding_generation']
    if not isinstance(path,str) or not path or len(path)>4096 or not Path(path).is_absolute() or '\x00' in path:
        raise ValueError('RUNTIME_PATH')
    if generation is not None and (not isinstance(generation,str) or not generation or len(generation)>180):
        raise ValueError('RUNTIME_GENERATION')
    if digest({k:value[k] for k in ('absolute_var_path','managed_binding_generation')})!=value['sha256']:
        raise ValueError('RUNTIME_IDENTITY_HASH')


def assert_runtime_admission(c,var):
    current=runtime_identity(var)
    for row in c.execute('SELECT manifest_json,sha256 FROM research_simulation_bindings'):
        value=json.loads(row['manifest_json'])
        if digest(value)!=row['sha256']:fail('SIMULATION_BINDING_INTEGRITY')
        if value.get('runtime_identity')!=current:
            fail('SIMULATION_RUNTIME_REVIEW_REQUIRED','恢复目录或运行代际已变化：旧绑定仅可历史读取/同键重放；新增应用需受控恢复复核，本版本不自动再批准')
    return current


def _owner(request):
    if getattr(request.state,'role',None) != 'owner':
        # Existing auth middleware exposes role via actor in some installations.
        actor=getattr(request.state,'actor',None)
        if actor != 'owner':fail('SIMULATION_OWNER_REQUIRED',status=403)
    return 'authenticated_owner_role'

def verify_object(obj,kind=None):
    if kind and obj['kind'] != kind:raise ValueError('OBJECT_KIND')
    if digest(obj['content']) != obj['content_sha256'] or obj['id'] != 'pf_'+obj['kind']+'_'+obj['content_sha256'][:24]:
        raise ValueError('OBJECT_IDENTITY')

def target_items(target_obj, rules, day):
    target=target_obj['content']['target']; session=date.fromisoformat(day)
    cutoff=datetime.fromisoformat(target['valid_until']).astimezone(TZ)
    decision=datetime.fromisoformat(target['decision_time']).astimezone(TZ)
    if session <= decision.date() or datetime.combine(session,time(15),TZ) > cutoff:
        fail('SIMULATION_TARGET_EXPIRED','执行会话须在决策后、固定目标有效期内')
    result=[]
    for i,item in enumerate(target['orders']):
        if day < item['earliest_session']:fail('SIMULATION_BEFORE_EARLIEST_SESSION')
        matches=[r for r in rules['rules'] if r['rule_id']==item['rule_id'] and item['symbol'] in r['symbols']
                 and r['effective_from'] <= day < r['effective_to']]
        if len(matches)!=1:fail('SIMULATION_RULE_IDENTITY')
        r=matches[0]
        numeric={'commission_rate_buy':'.0003','commission_rate_sell':'.0003','min_commission_cny_buy':'5',
                 'min_commission_cny_sell':'5','stamp_rate_buy':'0','stamp_rate_sell':'.0005',
                 'transfer_rate_buy':'0','transfer_rate_sell':'0','tick_size':'.01'}
        if any(Decimal(r[k])!=Decimal(v) for k,v in numeric.items()) or any(r[k]!=v for k,v in {
                'tplus_sessions':1,'buy_lot_size':100,'sell_lot_size':100,'allow_odd_lot_full_exit':True,
                'fee_rounding':'HALF_UP_CENTS','commission_granularity':'CUMULATIVE_LOGICAL_ORDER'}.items()):
            fail('SIMULATION_LEDGER_RULES_INCOMPATIBLE','目标费用或数量规则与固定本地账本政策不兼容')
        if type(item['quantity']) is not int or item['quantity']<=0:fail('SIMULATION_INVALID_TARGET_ITEM')
        result.append({'target_item_id':'item_'+digest({'target_sha256':target_obj['content_sha256'],'index':i})[:32],
                       **{k:item[k] for k in ('symbol','side','quantity','reference_price_cny','earliest_session','rule_id')}})
    if not result:fail('SIMULATION_NO_EXECUTABLE_TARGET','原目标无可执行订单，不生成替代目标')
    return result

def account_precondition(snapshot, target):
    account=snapshot['account']; source=target['account']
    if account['cash']!=l.money(l.cents(source['cash_cny'])) or account['frozen_cash']!=l.money(l.cents(source['frozen_cash_cny'])):
        fail('SIMULATION_ACCOUNT_MISMATCH','当前现金/冻结与原研究账户不一致；不自动缩放')
    if account['restricted'] or any(r['active'] for r in snapshot['restrictions']) or l.cents(account['frozen_cash']) or any(r['quantity'] for r in snapshot['lot_reservations']):
        fail('SIMULATION_ACCOUNT_NOT_IDLE','初始账户必须无未知、限制或外部冻结')
    if any(r['remaining'] for r in snapshot['obligations']) or any(r['remaining_cents'] for r in snapshot['reference_adjustments']):
        fail('SIMULATION_ACCOUNT_UNREPRESENTED','原研究账户未表达当前权益、负债或参考补偿')
    reserved={}
    for r in snapshot['lot_reservations']:reserved[r['lot_id']]=reserved.get(r['lot_id'],0)+r['quantity']
    origins={r['lot_id']:json.loads(r['payload']) for r in snapshot['lot_origins']}
    day=datetime.fromisoformat(source['as_of']).astimezone(TZ).date().isoformat()
    actual=[]
    for row in snapshot['lots']:
        if not row['quantity']:continue
        frozen=reserved.get(row['id'],0); origin=origins.get(row['id'],{})
        sellable=(row['quantity']-frozen) if (day>=origin['sellable_from_session'] if origin.get('sellable_from_session') else row['buy_date']<day and day in snapshot['protocol']['session_dates']) else 0
        actual.append((row['symbol'],row['buy_date'],row['quantity'],sellable,frozen,l.money(row['cost'])))
    expected=[(r['symbol'],r['acquired_date'],r['quantity'],r['sellable_quantity'],r['frozen_quantity'],l.money(l.cents(r['reference_cost_cny']))) for r in source['lots']]
    if sorted(actual)!=sorted(expected):fail('SIMULATION_ACCOUNT_LOTS_MISMATCH','批次数量/可卖/冻结/成本与固定源账户不一致')
    return {'cash_cny':account['cash'],'frozen_cash_cny':account['frozen_cash'],'lots':sorted(actual)}

def source_evidence(var, spec):
    if spec.family not in {'PORTFOLIO','COMPARISON'}:
        fail('UNSUPPORTED_SOURCE_FAMILY','仅支持固定PORTFOLIO及COMPARISON原候选目标',422)
    source=read_object(var,spec.source_id,'target' if spec.family=='PORTFOLIO' else 'comparison')
    report=read_object(var,spec.report_id,'report' if spec.family=='PORTFOLIO' else 'comparison_report')
    if source['content_sha256']!=spec.source_sha256 or report['content_sha256']!=spec.report_sha256:
        fail('SIMULATION_SOURCE_HASH_MISMATCH')
    with database(var) as c:
        if spec.family=='PORTFOLIO':
            relation=c.execute('SELECT * FROM portfolio_runs WHERE job_id=? AND target_id=? AND report_id=?',(spec.run_id,spec.source_id,spec.report_id)).fetchone()
        else:
            relation=c.execute('SELECT * FROM comparison_reports WHERE job_id=? AND comparison_id=? AND report_id=?',(spec.run_id,spec.source_id,spec.report_id)).fetchone()
        job=c.execute('SELECT status,payload FROM jobs WHERE id=?',(spec.run_id,)).fetchone()
    if not relation or not job or job['status']!='SUCCEEDED':fail('SIMULATION_REPORT_RUN_IDENTITY')
    if spec.family=='COMPARISON' and json.loads(job['payload']).get('run_kind') not in (None,'PRIMARY'):
        fail('SIMULATION_PRIMARY_REQUIRED')
    tid=source['id'] if spec.family=='PORTFOLIO' else source['content']['config']['target_id']
    from .portfolio_research import _inputs, TargetInput
    target=read_object(var,tid,'target');v=target['content']
    args=TargetInput(**{k:v['inputs'].get(k) for k in TargetInput.model_fields})
    batch,policy,account,rows,reference,rules,bindings,hashes,actions,flows=_inputs(var,args)
    if v['inputs']!=bindings or v['input_hashes']!=hashes:fail('SIMULATION_INPUT_IDENTITY')
    history=governance.export_strategy_history(var,spec.strategy_version_id)
    manifest=history['snapshot']['version']['content']['manifest']
    if any(manifest[k]!=v for k,v in {'family':spec.family,'source_id':spec.source_id,'source_sha256':spec.source_sha256}.items()):
        fail('SIMULATION_STRATEGY_SOURCE_MISMATCH')
    benchmark_id=source['content'].get('config',{}).get('benchmark_version_id') if spec.family=='COMPARISON' else None
    benchmark=read_object(var,benchmark_id,'benchmark') if benchmark_id else None
    evidence={'source':source,'report':report,'target':target,'strategy_history':history,'benchmark':benchmark,
              'run_relation':dict(relation),'job':{'id':spec.run_id,'status':job['status'],'payload':json.loads(job['payload'])},
              'target_inputs':{'batch':batch,'policy':policy,'account':account,'rows':rows,'reference':reference,'rules':rules,'actions':actions,'flows':flows}}
    validate_source_evidence(evidence,spec.model_dump())
    return bounded(evidence)

def validate_source_evidence(evidence,spec):
    from .portfolio_engine import build_target
    source= evidence['source'];report=evidence['report'];target=evidence['target'];inp=evidence['target_inputs']
    for obj in (source,report,target):verify_object(obj)
    if source['id']!=spec['source_id'] or source['content_sha256']!=spec['source_sha256'] or report['id']!=spec['report_id'] or report['content_sha256']!=spec['report_sha256']:
        raise ValueError('SOURCE_SPEC_MISMATCH')
    relation=evidence['run_relation'];job=evidence['job']
    if relation['job_id']!=spec['run_id'] or relation['report_id']!=report['id'] or job['id']!=spec['run_id'] or job['status']!='SUCCEEDED':raise ValueError('RUN_RELATION')
    if spec['family']=='PORTFOLIO':
        verify_object(source,'target');verify_object(report,'report')
        if source!=target or relation['target_id']!=target['id'] or report['content']['target_id']!=target['id'] or report['content']['inputs']!=target['content']['inputs'] or report['content']['input_hashes']!=target['content']['input_hashes']:raise ValueError('PORTFOLIO_REPORT_IDENTITY')
    elif spec['family']=='COMPARISON':
        verify_object(source,'comparison');verify_object(report,'comparison_report')
        if source['content']['config']['target_id']!=target['id'] or source['content']['input_hashes']['target']!=target['content_sha256'] or relation['comparison_id']!=source['id']:raise ValueError('COMPARISON_TARGET')
        content=report['content']
        if content['comparison_id']!=source['id'] or content['run_id']!=spec['run_id'] or content['manifest_hash']!=source['content_sha256']:raise ValueError('COMPARISON_REPORT_IDENTITY')
        from .comparison_engine import ARM_IDS
        if [a['arm_id'] for a in content['arms']]!=list(ARM_IDS):raise ValueError('COMPARISON_ARMS')
        from .research_campaign import _validate_report_structure
        _validate_report_structure('COMPARISON',source['content'],content)
        if content['economic_sha256']!=digest({'arms':content['arms'],'comparison':content['comparison']}):raise ValueError('REPORT_ECONOMIC_HASH')
    else:raise ValueError('UNSUPPORTED_SOURCE_FAMILY')
    reconstructed=build_target(inp['batch'],inp['policy'],inp['account'],inp['rows'],inp['reference'],inp['rules'],action_version=inp['actions'],flow_version=inp['flows'])
    if reconstructed!=target['content']['target']:raise ValueError('TARGET_RECONSTRUCTION')
    # Reuse the independent bounded evaluator, rather than trusting rehashed NAV.
    from .unified_replay import compute
    numeric_inputs={'target':target['content'],'rows':inp['rows'],'reference':inp['reference'],'rules':inp['rules'],
                    'actions':inp['actions'],'flows':inp['flows'],'synthetic':True}
    if spec['family']=='PORTFOLIO':
        numeric_inputs['end_date']=report['content']['end_date']
        expected_report=report['content']['report']
    else:
        benchmark=evidence['benchmark']
        if benchmark is not None:
            verify_object(benchmark,'benchmark')
            if source['content']['config']['benchmark_version_id']!=benchmark['id'] or source['content']['input_hashes']['benchmark']!=benchmark['content_sha256']:raise ValueError('BENCHMARK_IDENTITY')
        elif source['content']['config'].get('benchmark_version_id') is not None:raise ValueError('BENCHMARK_MISSING')
        numeric_inputs.update(batch=inp['batch'],config=source['content']['config'],benchmark=benchmark['content'] if benchmark else None)
        expected_report={k:report['content'][k] for k in ('arms','comparison')}
    if compute(spec['family'],numeric_inputs)!=expected_report:raise ValueError('REPORT_NUMERICAL_RECONSTRUCTION')
    history=evidence['strategy_history'];hs=history['snapshot'];manifest=hs['version']['content']['manifest']
    checked=governance.verify_strategy_history(hs,history['sha256'])
    if checked['status']!='VERIFIED' or hs['historical_state']!='RESEARCH_USE_APPROVED' or hs['version']['id']!=spec['strategy_version_id']:raise ValueError('STRATEGY_HISTORY')
    if any(manifest[k]!=spec[k] for k in ('family','source_id','source_sha256')):raise ValueError('STRATEGY_SOURCE')

def _preview(c,var,account_id,body):
    from .ledger_lifecycle_replay import build_lifecycle_bundle
    check_schema(c);identity=assert_runtime_admission(c,var);protocol=lc.protocol(c,account_id,True)
    try:evidence=source_evidence(var,body.source)
    except (KeyError,ValueError,TypeError) as exc:
        fail('SIMULATION_SOURCE_SEMANTICS','来源输入或报告身份不符合绑定契约')
    eligibility=governance.require_usage_eligible(var,body.source.strategy_version_id)
    day=body.execution_session.isoformat();lc.session(c,account_id,day)
    baseline=build_lifecycle_bundle(c,account_id)
    if baseline['snapshot']['account']['last_trade_date'] and baseline['snapshot']['account']['last_trade_date']>day:fail('SIMULATION_SESSION_PAST_ACCOUNT')
    items=target_items(evidence['target'],evidence['target_inputs']['rules'],day)
    projection=account_precondition(baseline['snapshot'],evidence['target']['content']['target'])
    value={'schema_version':SCHEMA,'mode':'LOCAL_SIM','runtime_identity':identity,'source':body.source.model_dump(),'source_evidence':evidence,
           'account_id':account_id,'protocol_sha256':digest(protocol),'account_head_sha256':lc.head(c,account_id),
           'account_baseline':baseline,'account_precondition':projection,'mapping_policy':POLICY,
           'execution_session':day,'items':items,'historical_qualification':eligibility,'current_eligibility':eligibility,
           'warnings':['HISTORICAL_REFERENCE_PRICE_NOT_LIVE_QUOTE','POST_HOC_LOCAL_SIM_NOT_FORWARD','EXTERNAL_QUALIFICATION_UNKNOWN','NO_AUTOMATIC_ORDER_OR_PROMOTION']}
    return bounded({'preview':value,'preview_sha256':digest(value)})

def _stored(c,account_id,body,operation):
    row=c.execute('SELECT * FROM research_simulation_commands WHERE account_id=? AND business_key=?',(account_id,body.business_key)).fetchone()
    if row:
        if row['operation']!=operation.split(':')[0] or row['request_sha256']!=digest({'operation':operation,'body':body.model_dump(mode='json')}):fail('SIMULATION_BUSINESS_KEY_CONFLICT')
        return json.loads(row['response_json'])

def _remember(c,account_id,body,operation,result):
    payload={'operation':operation,'body':body.model_dump(mode='json')}
    at=result['binding']['created_at'] if operation=='REGISTER' else result['order']['created_at']
    c.execute('INSERT INTO research_simulation_commands(account_id,business_key,operation,request_sha256,request_json,response_json,created_at) VALUES(?,?,?,?,?,?,?)',
              (account_id,body.business_key,operation.split(':')[0],digest(payload),json.dumps(payload,ensure_ascii=False),json.dumps(result,ensure_ascii=False),at))
    return result

def read_binding(c,account_id,identifier):
    row=c.execute('SELECT * FROM research_simulation_bindings WHERE id=? AND account_id=?',(identifier,account_id)).fetchone()
    if not row:fail('SIMULATION_BINDING_NOT_FOUND',status=404)
    value=json.loads(row['manifest_json'])
    if digest(value)!=row['sha256'] or identifier!='sim_binding_'+row['sha256'][:32]:fail('SIMULATION_BINDING_INTEGRITY')
    return {'binding_id':identifier,'binding_sha256':row['sha256'],'binding':value}

def applications(c,identifier):
    return [dict(r) for r in c.execute('SELECT * FROM research_simulation_applications WHERE binding_id=? ORDER BY created_at,id',(identifier,))]

def validate_command_coverage(c,account_id):
    check_schema(c)
    bindings={r['id']:r for r in c.execute('SELECT id,sha256 FROM research_simulation_bindings WHERE account_id=?',(account_id,))}
    apps={r['id']:dict(r) for r in c.execute('SELECT a.* FROM research_simulation_applications a JOIN research_simulation_bindings b ON b.id=a.binding_id WHERE b.account_id=?',(account_id,))}
    registered=[];consumed=[]
    for row in c.execute('SELECT * FROM research_simulation_commands WHERE account_id=?',(account_id,)):
        request=json.loads(row['request_json']);response=json.loads(row['response_json']);bid=response.get('binding_id')
        if bid not in bindings or digest(request)!=row['request_sha256'] or request['body']['business_key']!=row['business_key'] or request['operation'].split(':')[0]!=row['operation']:
            fail('SIMULATION_ORPHAN_COMMAND')
        if request['operation']=='REGISTER':
            if response.get('binding_sha256')!=bindings[bid]['sha256']:fail('SIMULATION_COMMAND_BINDING')
            registered.append(bid)
        elif request['operation']=='APPLY:'+bid:
            app=apps.get(response.get('application_id'))
            if not app or app['binding_id']!=bid or app['order_id']!=response['order']['id'] or app['target_item_id']!=request['body']['target_item_id']:fail('SIMULATION_ORPHAN_COMMAND')
            consumed.append(app['id'])
        else:fail('SIMULATION_ORPHAN_COMMAND')
    if sorted(registered)!=sorted(bindings) or sorted(consumed)!=sorted(apps):fail('SIMULATION_COMMAND_COVERAGE')
    return {'status':'VERIFIED_COMMAND_COVERAGE','bindings':len(bindings),'applications':len(apps)}


def binding_commands(c,account_id,identifier):
    validate_command_coverage(c,account_id)
    known={r[0] for r in c.execute('SELECT id FROM research_simulation_bindings WHERE account_id=?',(account_id,))}
    values=[]
    for row in c.execute('SELECT * FROM research_simulation_commands WHERE account_id=? ORDER BY created_at,business_key',(account_id,)):
        item=dict(row);response=json.loads(item['response_json']);request=json.loads(item['request_json'])
        bid=response.get('binding_id')
        if bid not in known or request.get('operation') not in {'REGISTER','APPLY:'+bid}:
            fail('SIMULATION_ORPHAN_COMMAND')
        if bid==identifier:values.append(item)
    return values


def validate_successor(binding,current,apps):
    before=binding['account_baseline']['snapshot'];old=before['ledger_events'];events=current['ledger_events']
    if events[:len(old)]!=old or current['account']['id']!=binding['account_id'] or digest(current['protocol'])!=binding['protocol_sha256']:fail('SIMULATION_BASELINE_CHANGED')
    allowed={r['order_id'] for r in apps}
    if any(e['order_id'] not in allowed or e['event_type'] not in ALLOWED_EVENTS for e in events[len(old):]):
        fail('SIMULATION_UNRELATED_ACCOUNT_CHANGE','原绑定后发生其它账户事实，请创建明确新决策')

@router.post('/accounts/{account_id}/research-bindings/preview')
def preview(account_id:str,body:PreviewInput,request:Request):
    with account_coordinator(request.app.state.var_dir),db(request,l.DB_NAME) as c:
        return _preview(c,request.app.state.var_dir,account_id,body)

@router.post('/accounts/{account_id}/research-bindings',status_code=201)
def register(account_id:str,body:RegisterInput,request:Request):
    actor=_owner(request);var=request.app.state.var_dir
    with account_coordinator(var),db(request,l.DB_NAME) as c:
        check_schema(c);old=_stored(c,account_id,body,'REGISTER')
        if old is not None:return old
        assert_runtime_admission(c,var)
        require_running(var)
        value=_preview(c,var,account_id,body)
        if body.expected_head_sha256!=value['preview']['account_head_sha256'] or body.expected_preview_sha256!=value['preview_sha256']:fail('SIMULATION_PREVIEW_STALE')
        for prior in c.execute('SELECT manifest_json FROM research_simulation_bindings WHERE account_id=?',(account_id,)):
            previous=json.loads(prior['manifest_json'])
            if previous['source_evidence']['target']['content_sha256']==value['preview']['source_evidence']['target']['content_sha256'] and previous['execution_session']==value['preview']['execution_session']:
                fail('SIMULATION_TARGET_ALREADY_BOUND','相同账户/固定目标/会话已登记，不能换键创建重复绑定')
        manifest={**value['preview'],'approval_actor':actor,'approval_confirmed':True,'created_at':now()}
        sha=digest(manifest);identifier='sim_binding_'+sha[:32]
        c.execute('INSERT INTO research_simulation_bindings(id,account_id,sha256,manifest_json,created_at) VALUES(?,?,?,?,?)',(identifier,account_id,sha,json.dumps(manifest,ensure_ascii=False),manifest['created_at']))
        return _remember(c,account_id,body,'REGISTER',{'binding_id':identifier,'binding_sha256':sha,'binding':manifest})

@router.get('/accounts/{account_id}/research-bindings')
def list_bindings(account_id:str,request:Request):
    with db(request,l.DB_NAME) as c:
        check_schema(c);return {'items':[read_binding(c,account_id,r['id']) for r in c.execute('SELECT id FROM research_simulation_bindings WHERE account_id=? ORDER BY created_at,id',(account_id,))]}

@router.get('/accounts/{account_id}/research-bindings/{identifier}')
def detail(account_id:str,identifier:str,request:Request):
    with account_coordinator(request.app.state.var_dir),db(request,l.DB_NAME) as c:
        value=read_binding(c,account_id,identifier)
        return {**value,'applications':applications(c,identifier),'current_account_head_sha256':lc.head(c,account_id),
                'current_eligibility':governance.usage_eligibility(request.app.state.var_dir,value['binding']['source']['strategy_version_id'])}

@router.post('/accounts/{account_id}/research-bindings/{identifier}/applications',status_code=201)
def apply(account_id:str,identifier:str,body:ApplyInput,request:Request):
    from .ledger_lifecycle_replay import build_lifecycle_bundle
    _owner(request);var=request.app.state.var_dir;operation='APPLY:'+identifier
    with account_coordinator(var),db(request,l.DB_NAME) as c:
        check_schema(c);wrapped=read_binding(c,account_id,identifier)
        old=_stored(c,account_id,body,operation)
        if old is not None:return old
        assert_runtime_admission(c,var)
        binding=wrapped['binding'];apps=applications(c,identifier)
        if any(r['target_item_id']==body.target_item_id for r in apps):fail('SIMULATION_TARGET_ALREADY_CONSUMED','该目标项已消费；换键不会重复下单')
        require_running(var)
        if lc.head(c,account_id)!=body.expected_head_sha256:fail('SIMULATION_ACCOUNT_HEAD_STALE')
        governance.require_usage_eligible(var,binding['source']['strategy_version_id'])
        current=build_lifecycle_bundle(c,account_id)['snapshot'];validate_successor(binding,current,apps)
        day=binding['execution_session'];lc.session(c,account_id,day)
        if current['account']['last_trade_date'] and current['account']['last_trade_date']>day:fail('SIMULATION_TARGET_EXPIRED')
        items=target_items(binding['source_evidence']['target'],binding['source_evidence']['target_inputs']['rules'],day)
        item=next((x for x in items if x['target_item_id']==body.target_item_id),None)
        if item is None:fail('SIMULATION_TARGET_ITEM_NOT_FOUND')
        client='sim_'+digest({'binding':identifier,'item':body.target_item_id})[:40]
        order=l.create_order_in_transaction(c,var,account_id,l.OrderInput(symbol=item['symbol'],side=item['side'],quantity=item['quantity'],price=item['reference_price_cny'],trade_date=day,client_order_id=client,reason='固定研究目标显式本地模拟应用'))
        aid='sim_application_'+digest({'binding':identifier,'item':body.target_item_id})[:32]
        c.execute('INSERT INTO research_simulation_applications(id,binding_id,target_item_id,order_id,request_sha256,created_at) VALUES(?,?,?,?,?,?)',(aid,identifier,body.target_item_id,order['id'],digest(body.model_dump(mode='json')),order['created_at']))
        result={'application_id':aid,'binding_id':identifier,'target_item_id':body.target_item_id,'order':order,'account_head_sha256':lc.head(c,account_id)}
        return _remember(c,account_id,body,operation,result)

@router.get('/research-binding-sources')
def sources(request:Request):
    var=request.app.state.var_dir;items=[]
    with database(var) as c:
        rows=[('PORTFOLIO',dict(r)) for r in c.execute('SELECT * FROM portfolio_runs WHERE report_id IS NOT NULL ORDER BY created_at,job_id LIMIT 200')]
        rows += [('COMPARISON',dict(r)) for r in c.execute('SELECT * FROM comparison_reports WHERE report_id IS NOT NULL ORDER BY job_id LIMIT 200')]
    for family,row in rows:
        sid=row['target_id'] if family=='PORTFOLIO' else row['comparison_id']
        source=read_object(var,sid);report=read_object(var,row['report_id'])
        items.append({'family':family,'source_id':sid,'source_sha256':source['content_sha256'],'report_id':report['id'],
                      'report_sha256':report['content_sha256'],'run_id':row['job_id'],
                      'target_id':sid if family=='PORTFOLIO' else source['content']['config']['target_id']})
    return {'items':items,'current_eligibility':'NOT_EVALUATED','limit_per_family':200}
