from __future__ import annotations
import json, shutil, sqlite3, time, tempfile
from contextlib import ExitStack
from decimal import Decimal
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, ConfigDict
from .core import db,database,now,uid,digest,runtime_state,audit,lock_for,storage_coordinator,account_coordinator
from .versioning import current_version,require_version,advance_version

router=APIRouter()

def init_platform(var_dir):
    with database(var_dir) as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS research_proposals(id TEXT PRIMARY KEY,question TEXT NOT NULL,component TEXT NOT NULL,budget TEXT NOT NULL,status TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS promotion_decisions(id TEXT PRIMARY KEY,strategy_id TEXT NOT NULL,target TEXT NOT NULL,evidence TEXT NOT NULL,reason TEXT NOT NULL,status TEXT NOT NULL,created_at TEXT NOT NULL);
        ''')

@router.get('/health')
def health():return {'status':'ok','version':'0.1.0','scope':'process_only'}

@router.get('/shadow-compute-options')
def shadow_compute_options(request:Request):
    """Read-only UI prerequisites, never a strategy/retry authorization."""
    import sys
    from .workbench_writer import owner_session,WriterUnavailable
    from . import shadow_inputs,shadow_unique_inputs
    supported=sys.platform=='linux'
    try:managed=bool(owner_session(request.app.state.var_dir));ownership_known=True
    except (WriterUnavailable,OSError):managed=False;ownership_known=False
    owner=request.state.actor=='owner'
    reasons=[]
    if not supported:reasons.append('PLATFORM_NOT_VALIDATED')
    if not ownership_known:reasons.append('OWNERSHIP_UNVERIFIED')
    elif not managed:reasons.append('MANAGED_WRITER_REQUIRED')
    if not owner:reasons.append('OWNER_REQUIRED')
    return {'schema_version':'shadow-compute-options-v1','platform_supported':supported,
            'managed_writer':managed,'owner_authorized':owner,
            'session_synthetic_selectable':not reasons,'blocked_reasons':reasons,
            'required_account_mode':'BACKFILL','synthetic_only':True,
            'retry_eligibility_granted':False,'real_forward_days_increment':0,'live_enabled':False,
            'unique_input':{'contract':shadow_unique_inputs.CONTRACT,'selectable':not reasons,
                'compute_modes':['IN_PROCESS','SESSION_SYNTHETIC'],'fresh_account_required':True,
                'max_document_bytes':shadow_inputs.MAX_BYTES,
                'shared_max_bindings':shadow_unique_inputs.MAX_BINDINGS,
                'shared_max_content_bytes':shadow_unique_inputs.MAX_STORED_BYTES,
                'unknown_recovery_allowed':False,'cross_restart_recovery_allowed':False}}

@router.get('/readiness')
def readiness(request:Request):
    with db(request) as c:
        worker_ready=bool(c.execute('SELECT 1 FROM worker_presence WHERE last_seen>?',(time.time()-30,)).fetchone())
    return {'status':'DEGRADED','live_enabled':False,'checked_at':now(),'modules':[
        {'name':'business_api','status':'READY','reason':'本机持久化业务服务'},
        {'name':'research','status':'READY' if worker_ready else 'WAITING_WORKER','reason':'可信白名单计算，worker最近30秒心跳正常' if worker_ready else '独立worker尚无近期心跳，任务可排队但尚未开始计算'},
        {'name':'literature','status':'MANUAL','reason':'支持手工登记和证据管理；远程来源未验证'},
        {'name':'market_data','status':'NOT_CONFIGURED','reason':'可导入授权数据或使用合成演示'},
        {'name':'llm','status':'NOT_CONFIGURED','reason':'无供应商凭证；不会伪造调用'},
        {'name':'broker','status':'DISABLED','reason':'实盘关闭；未提供账户与SDK'}]}

@router.get('/runtime-controls')
def controls(request:Request):
    with db(request) as c:
        result=dict(c.execute('SELECT * FROM runtime_controls WHERE id=1').fetchone())
        result['version']=current_version(c,'runtime')
    result['stopped']=bool(result['stopped']);result['live_enabled']=False
    return result

class Reason(BaseModel):
    reason:str=Field(min_length=2,max_length=500)
    expected_version:int|None=Field(default=None,ge=0,strict=True)

@router.post('/runtime-controls/stop')
def stop(body:Reason,request:Request):
    with account_coordinator(request.app.state.var_dir):
        with db(request) as c:
            c.execute('UPDATE runtime_controls SET stopped=1,reason=?,updated_at=? WHERE id=1',(body.reason,now()))
            advance_version(c,'runtime',current_version(c,'runtime'))
        result=controls(request);result['gateway_confirmation']='NOT_APPLICABLE_SHADOW_ONLY';return result

@router.post('/runtime-controls/resume')
def resume(body:Reason,request:Request):
    with account_coordinator(request.app.state.var_dir):
        path=request.app.state.var_dir/'ledger_shadow.sqlite'
        if path.exists():
            with database(request.app.state.var_dir,'ledger_shadow.sqlite') as c:
                names={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if 'accounts' in names:
                    # Actual schema may use flags; ledger guard also verifies persisted restrictions.
                    columns={r[1] for r in c.execute('PRAGMA table_info(accounts)')}
                    if 'restricted' in columns and c.execute('SELECT 1 FROM accounts WHERE restricted=1').fetchone():
                        raise HTTPException(409,{'code':'RECONCILIATION_REQUIRED','message':'账户尚有对账差异，无法恢复'})
                    from .ledger_lifecycle import validate_resume
                    validate_resume(c)
        with db(request) as c:
            old=dict(c.execute('SELECT stopped,reason FROM runtime_controls WHERE id=1').fetchone())
            version=require_version(c,'runtime',request,body.expected_version,old,{'stopped':0,'reason':body.reason},'runtime')
            c.execute('UPDATE runtime_controls SET stopped=0,reason=?,updated_at=? WHERE id=1',(body.reason,now()))
            advance_version(c,'runtime',version)
        return controls(request)

DEFAULTS={'project_name':'衡川量化研究','timezone':'Asia/Shanghai','mode':'research','onboarding_complete':False,'live_enabled':False,'providers':{'market_data':'NOT_CONFIGURED','llm':'NOT_CONFIGURED','broker':'DISABLED'}}

@router.get('/settings')
def settings(request:Request):
    with db(request) as c:
        row=c.execute("SELECT value FROM settings WHERE key='draft'").fetchone()
        return {**DEFAULTS,**(json.loads(row[0]) if row else {}),'version':current_version(c,'settings')}

class Settings(BaseModel):
    model_config=ConfigDict(extra='forbid')
    project_name:str=Field(default='衡川量化研究',min_length=1,max_length=100)
    timezone:str='Asia/Shanghai'
    mode:str='research'
    onboarding_complete:bool=False
    expected_version:int|None=Field(default=None,ge=0,strict=True)

@router.put('/settings')
def save_settings(body:Settings,request:Request):
    if body.timezone!='Asia/Shanghai' or body.mode not in ('research','backtest','shadow'):raise HTTPException(422,'仅支持上海交易日语义与研究/回测/影子模式')
    values=body.model_dump(exclude={'expected_version'})
    with db(request) as c:
        row=c.execute("SELECT value FROM settings WHERE key='draft'").fetchone()
        latest={**DEFAULTS,**(json.loads(row[0]) if row else {})}
        version=require_version(c,'settings',request,body.expected_version,latest,values,'settings',allow_initial=row is None)
        c.execute("INSERT INTO settings VALUES('draft',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(json.dumps(values,ensure_ascii=False),))
        advance_version(c,'settings',version)
    return settings(request)

@router.get('/audit')
def audit_list(request:Request):
    with db(request) as c:
        rows = [dict(r) for r in c.execute('SELECT * FROM audit_events ORDER BY at DESC,id DESC LIMIT 200')]
    # Controller receipts contain private approval bindings and accounting prose.
    # Retain the full persisted proof for recovery, but never serve it to API roles.
    from .training_cost_settlement import ACTION, validate_receipt
    for row in rows:
        if row['action'] != ACTION:
            continue
        summary = {'private_controller_evidence_omitted': True, 'status': 'INVALID_OR_UNREADABLE'}
        try:
            receipt = json.loads(row['detail'])
            payload = validate_receipt(receipt, receipt['payload']['context'])
            declaration = payload['declaration']
            summary.update(status='KNOWN_DECLARED', receipt_sha256=receipt['sha256'],
                           total_cost_cny=declaration['total_cost_cny'], currency='CNY',
                           components_cny=declaration['components_cny'],
                           evidence_scope='LOCAL_OPERATOR_ACCOUNTING_DECLARATION', provider_invoice_verified=False,
                           historical_snapshots_modified=False)
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
        row['detail'] = json.dumps(summary, ensure_ascii=False)
    return {'items': rows}

def count(var_dir,file,table):
    path=var_dir/file
    if not path.exists():return 0
    with database(var_dir,file) as c:
        if not c.execute('SELECT name FROM sqlite_master WHERE type=? AND name=?',('table',table)).fetchone():return 0
        return c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]

@router.get('/overview')
def overview(request:Request):
    v=request.app.state.var_dir
    out={name:count(v,file,table) for name,file,table in [('datasets','business.sqlite','datasets'),('experiments','business.sqlite','experiments'),('jobs','business.sqlite','jobs'),('library_items','research_catalog.sqlite','research_item'),('accounts','ledger_shadow.sqlite','accounts')]}
    with db(request) as c:
        out['failed_jobs']=c.execute("SELECT COUNT(*) FROM jobs WHERE status='FAILED'").fetchone()[0]
        out['active_jobs']=c.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('QUEUED','RUNNING','CANCEL_REQUESTED')").fetchone()[0]
    out.update(runtime=controls(request),live_enabled=False,provenance='SYNTHETIC_OR_IMPORTED',latest_experiment=None)
    return out

class Proposal(BaseModel):
    question:str=Field(min_length=5,max_length=4000)
    budget:Decimal=Field(default=Decimal('0'),ge=0,le=10000,allow_inf_nan=False)
    component:str=Field(default='exit',pattern='^(factor|model|portfolio|exit|evaluation)$')

@router.get('/research/proposals')
def proposals(request:Request):
    with db(request) as c:return {'items':[dict(r)|{'execution_enabled':False,'provider_status':'NOT_CONFIGURED'} for r in c.execute('SELECT * FROM research_proposals ORDER BY created_at DESC')]}

@router.post('/research/proposals',status_code=201)
def create_proposal(body:Proposal,request:Request):
    obj={'id':uid('proposal'),'question':body.question,'component':body.component,'budget':str(body.budget),'status':'DRAFT','created_at':now()}
    with db(request) as c:c.execute('INSERT INTO research_proposals VALUES(:id,:question,:component,:budget,:status,:created_at)',obj)
    return obj|{'execution_enabled':False,'provider_status':'NOT_CONFIGURED','next_step':'固定数据、评价协议与预算后，使用已审核基线；外部模型尚未配置'}

class Promotion(BaseModel):
    strategy_id:str=Field(min_length=1,max_length=120)
    target:str
    evidence:list[str]=Field(default_factory=list)
    reason:str=Field(min_length=2,max_length=1000)
    expected_version:int|None=Field(default=None,ge=0,strict=True)

@router.get('/promotion-decisions')
def promotions(request:Request):
    with db(request) as c:return {'items':[dict(r)|{'version':current_version(c,'promotion:'+r['strategy_id'])} for r in c.execute('SELECT * FROM promotion_decisions ORDER BY created_at DESC')]}

@router.post('/promotion-decisions')
def promote(body:Promotion,request:Request):
    if body.target.lower() in ('live','production','approved'):raise HTTPException(403,{'code':'LIVE_DISABLED','message':'实盘准入未完成；程序不提供启用实盘能力'})
    if body.target not in ('research','shadow_review'):raise HTTPException(422,'不支持的晋级阶段')
    if not body.evidence:raise HTTPException(422,'需要证据引用')
    obj={'id':uid('promotion'),'strategy_id':body.strategy_id,'target':body.target,'evidence':json.dumps(body.evidence),'reason':body.reason,'status':'REVIEW','created_at':now()}
    with db(request) as c:
        old=c.execute('SELECT target,reason,status FROM promotion_decisions WHERE strategy_id=? ORDER BY created_at DESC LIMIT 1',(body.strategy_id,)).fetchone()
        latest=dict(old) if old else {'target':'research','status':'UNREVIEWED'}
        version=require_version(c,'promotion:'+body.strategy_id,request,body.expected_version,latest,body.model_dump(),'promotion',allow_initial=old is None)
        c.execute('INSERT INTO promotion_decisions VALUES(:id,:strategy_id,:target,:evidence,:reason,:status,:created_at)',obj)
        obj['version']=advance_version(c,'promotion:'+body.strategy_id,version)
    return obj

@router.get('/backups')
def backups(request:Request):
    root=request.app.state.var_dir/'backups'
    return {'items':[json.loads(p.read_text()) for p in sorted(root.glob('*/manifest.json'),reverse=True)] if root.exists() else []}

@router.post('/backups',status_code=201)
def backup(request:Request):
    return create_backup(request.app.state.var_dir)

def create_backup(var_dir):
    from .workbench_writer import require_owner
    require_owner(var_dir)
    # Hold the API writer coordinator across all snapshots and immutable assets.
    # SQLite guards also exclude a separately launched local writer; workers use
    # the API and never compete with this writer. An offline CLI holds lifecycle.
    var_dir=Path(var_dir)
    with account_coordinator(var_dir), storage_coordinator(var_dir), ExitStack() as stack:
        guards=[]
        for path in sorted(var_dir.glob('*.sqlite')):
            stack.enter_context(lock_for(path))
            guard=sqlite3.connect(path,timeout=5)
            stack.callback(guard.close)
            guard.execute('BEGIN IMMEDIATE')
            guards.append(path)
        bid=uid('backup');dest=var_dir/'backups'/bid;dest.mkdir(parents=True)
        started=time.monotonic();files=[]
        try:
            for path in guards:
                src=sqlite3.connect(path);target=sqlite3.connect(dest/path.name)
                try:src.backup(target)
                finally:target.close();src.close()
                files.append({'path':path.name,'sha256':digest((dest/path.name).read_bytes())})
            for dirname in ('datasets','raw_inputs','research_library','artifacts','experiments','models','artifact_staging','artifact_objects','artifact_manifests','artifact_quarantine','artifact_migration_snapshots'):
                source=var_dir/dirname
                if source.exists():
                    if source.is_symlink():raise ValueError('备份产物不能包含符号链接')
                    for candidate in source.rglob('*'):
                        if candidate.is_symlink():raise ValueError('备份产物不能包含符号链接')
                    shutil.copytree(source,dest/dirname)
                    for path in sorted((dest/dirname).rglob('*')):
                        if path.is_file():files.append({'path':path.relative_to(dest).as_posix(),'sha256':digest(path.read_bytes())})
            manifest={'id':bid,'created_at':now(),'schema_version':1,'files':files,'elapsed_seconds':round(time.monotonic()-started,4),'credentials_included':False,'status':'VERIFIED','consistency':'coordinated-all-database-snapshot'}
            if (var_dir/'.workbench-writer.lock').exists():manifest['workbench_managed']=True
            (dest/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
            return manifest
        except Exception:
            shutil.rmtree(dest,ignore_errors=True)
            raise


def verify_migration_backup(var_dir, backup_id):
    """Validate and actually restore a backup before accepting it for migration.

    This proves the backup is recoverable, not that its rows match current data.
    The migration must compare each original row against this exact snapshot.
    """
    if not isinstance(backup_id,str) or not backup_id.startswith('backup_') or not all(c.isalnum() or c=='_' for c in backup_id):
        raise ValueError('备份标识无效')
    base=Path(var_dir).resolve()/'backups';source=base/backup_id
    if source.is_symlink() or not source.resolve().is_relative_to(base):raise ValueError('备份路径无效')
    manifest=json.loads((source/'manifest.json').read_text())
    if manifest.get('id')!=backup_id or manifest.get('status')!='VERIFIED' or manifest.get('schema_version')!=1:
        raise ValueError('备份身份或状态无效')
    names=[row['path'] for row in manifest['files']]
    if len(names)!=len(set(names)) or not {'business.sqlite','research_catalog.sqlite'}.issubset(names):
        raise ValueError('备份缺少迁移所需数据库或存在重复路径')
    with tempfile.TemporaryDirectory(prefix='ashare-migration-restore-') as temporary:
        restore_backup(source,Path(temporary)/'restored')
    return {'backup_id':backup_id,'manifest_sha256':digest((source/'manifest.json').read_bytes()),
            'files_verified':len(names),'database_integrity':'PASS','isolated_restore':'PASS','source':str(source)}


def restore_backup(source,target):
    from .workbench_writer import require_owner
    require_owner(target)
    source=Path(source).resolve();target=Path(target).resolve()
    if target.exists() and any(target.iterdir()):raise ValueError('恢复目标必须为空目录；不得覆盖正在使用的数据')
    manifest=json.loads((source/'manifest.json').read_text())
    for row in manifest['files']:
        rel=Path(row['path']);path=(source/rel).resolve()
        if '.workbench-writer.lock' in rel.parts:raise ValueError('备份不得替换运行时所有权标记')
        if rel.is_absolute() or not path.is_relative_to(source):raise ValueError('备份包含路径穿越')
        if not path.is_file() or digest(path.read_bytes())!=row['sha256']:raise ValueError('备份摘要不匹配：'+str(rel))
    from .workbench_writer import RuntimeWriter
    with ExitStack() as stack:
        if manifest.get('workbench_managed') is True:
            stack.enter_context(RuntimeWriter(target))
        target.mkdir(parents=True,exist_ok=True)
        for row in manifest['files']:
            dest=target/row['path'];dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source/row['path'],dest)
        for path in target.glob('*.sqlite'):
            with sqlite3.connect(path) as c:
                if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('恢复数据库校验失败')
    return manifest


@router.get('/request-status/{key}')
def request_status(key:str,request:Request):
    scope=digest({'actor':request.state.actor,'key':key})
    with db(request) as c:
        row=c.execute('SELECT * FROM api_idempotency WHERE scope=?',(scope,)).fetchone()
        if not row:raise HTTPException(404,'没有此角色的请求记录')
        from .response_payloads import cached_body
        return {'state':'OUTCOME_UNKNOWN' if row['status']==0 else 'COMPLETED','http_status':row['status'] or None,'created_at':row['created_at'],'response':cached_body(request.app.state.var_dir,row['response'],scope,row['status']),'retry_allowed':False}
