from __future__ import annotations
import json, shutil, sqlite3, time, tempfile, os, stat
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

def create_backup(var_dir, *, retain_failed=False):
    # Hold the API writer coordinator across all snapshots and immutable assets.
    # SQLite guards also exclude a separately launched local writer; workers use
    # the API and never compete with this writer. An offline CLI holds lifecycle.
    if type(retain_failed) is not bool: raise ValueError('BACKUP_RETENTION_CONFIGURATION')
    var_dir=Path(var_dir)
    from .backup_limits import ENV_NAME, LIMIT, BROWSER_ROOT
    setting = os.environ.get(ENV_NAME)
    if setting is not None or str(var_dir.absolute()) == BROWSER_ROOT:
        if setting != str(LIMIT) or str(var_dir.absolute()) != BROWSER_ROOT or retain_failed:
            raise ValueError('BACKUP_LIMIT_CONFIGURATION')
        return _limited_browser_backup(var_dir)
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
            (dest/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
            return manifest
        except Exception:
            if not retain_failed:
                shutil.rmtree(dest,ignore_errors=True)
            raise


def _backup_directory_fd(path, identities=None):
    """Walk every directory without following a symlink, including ancestors."""
    path = Path(path)
    if not path.is_absolute(): raise ValueError('BACKUP_ABSOLUTE_ROOT_REQUIRED')
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    prefix = Path('/')
    if identities is not None:
        info = os.fstat(fd); identities[str(prefix)] = (info.st_dev, info.st_ino)
    try:
        for part in path.parts[1:]:
            next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd); fd = next_fd
            prefix = prefix / part
            if identities is not None:
                info = os.fstat(fd); identities[str(prefix)] = (info.st_dev, info.st_ino)
        return fd
    except BaseException:
        os.close(fd); raise


def _backup_identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _backup_inventory(root_fd):
    from .backup_limits import ASSET_DIRS, MAX_ENTRIES, relative_path
    files = {}; directories = {}
    def scan(fd, prefix):
        with os.scandir(fd) as entries:
            for entry in entries:
                name = prefix + '/' + entry.name
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    relative_path(name, directory=True); directories[name] = _backup_identity(info)
                    if len(files) + len(directories) > MAX_ENTRIES: raise ValueError('BACKUP_ENTRY_LIMIT')
                    child = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                    try:
                        if _backup_identity(os.fstat(child)) != directories[name]: raise ValueError('BACKUP_SOURCE_CHANGED')
                        scan(child, name)
                    finally: os.close(child)
                elif stat.S_ISREG(info.st_mode):
                    relative_path(name); files[name] = _backup_identity(info)
                else: raise ValueError('BACKUP_NONREGULAR_SOURCE')
                if len(files) + len(directories) > MAX_ENTRIES: raise ValueError('BACKUP_ENTRY_LIMIT')
    for name in ASSET_DIRS:
        try: info = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
        except FileNotFoundError: continue
        if not stat.S_ISDIR(info.st_mode): raise ValueError('BACKUP_NONREGULAR_SOURCE')
        directories[name] = _backup_identity(info)
        child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
        try:
            if _backup_identity(os.fstat(child)) != directories[name]: raise ValueError('BACKUP_SOURCE_CHANGED')
            scan(child, name)
        finally: os.close(child)
    return files, directories


def _backup_open_relative(root_fd, path, flags, directories):
    """Open only a frozen path through the original no-follow directory identities."""
    fd = os.dup(root_fd); prefix = []
    try:
        parts = path.split('/')
        for part in parts[:-1]:
            prefix.append(part)
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd); fd = child
            if _backup_identity(os.fstat(fd)) != directories['/'.join(prefix)]: raise ValueError('BACKUP_SOURCE_CHANGED')
        return os.open(parts[-1], flags | os.O_NOFOLLOW, 0o600, dir_fd=fd)
    finally: os.close(fd)


def _backup_database_namespace(root_fd, name):
    """Inspect names without following links; assumes the frozen writer contract."""
    result = {}
    for suffix in ('', '-wal', '-shm', '-journal'):
        try: info = os.stat(name + suffix, dir_fd=root_fd, follow_symlinks=False)
        except FileNotFoundError:
            if not suffix: raise ValueError('BACKUP_DATABASE_MISSING')
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('BACKUP_NONREGULAR_DATABASE')
        result[name + suffix] = (info.st_dev, info.st_ino, info.st_mode)
    return result


def _backup_open_database_pair(root_fd, path, stack):
    """No CREATE or immutable mode: retain normal SQLite WAL and locking rules.

    This is namespace-stability checking in a closed synthetic writer model,
    not an SQLite FD-binding defense against arbitrary same-UID host mutation.
    """
    before = _backup_database_namespace(root_fd, path.name)
    guard = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=5)
    stack.callback(guard.close)
    if _backup_database_namespace(root_fd, path.name) != before: raise ValueError('BACKUP_SOURCE_CHANGED')
    guard.execute('BEGIN IMMEDIATE')
    locked = _backup_database_namespace(root_fd, path.name)
    if locked[path.name] != before[path.name]: raise ValueError('BACKUP_SOURCE_CHANGED')
    source = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)
    stack.callback(source.close)
    if _backup_database_namespace(root_fd, path.name) != locked: raise ValueError('BACKUP_SOURCE_CHANGED')
    source.execute('BEGIN')
    return source


def _limited_browser_backup(var_dir):
    """One authorized synthetic backup; logical bytes only, never a disk quota.

    Required closed-world contract: the fresh root is exclusively created by the
    frozen harness; only its registered API and HTTP-only worker may write it.
    No external CLI, migrations, restore, or manual namespace edits run during
    this operation. Legal participants never replace database/root directory
    names. Coordinators exclude API writes; SQLite guards exclude DB writers.
    This is NOT a generic same-UID adversarial namespace or SQLite FD guarantee.

    No backup directory is created before the complete fixed payload and manifest
    reservation fit. SQLite native backup produces each consistent memory DB;
    serialize then yields the database image, preserving schema/user_version/data.
    There is no disk SQLite target, journal, copytree or growing-source copy loop.
    """
    from .backup_limits import (ONCE_PATH, LIMIT, MAX_ENTRIES, plan_backup, manifest_value,
                               validate_manifest, require_unused)
    with account_coordinator(var_dir), storage_coordinator(var_dir), ExitStack() as stack:
        ancestors = {}
        root_fd = _backup_directory_fd(var_dir, ancestors); stack.callback(os.close, root_fd)
        def unchanged_ancestors():
            current = {}; fd = _backup_directory_fd(var_dir, current)
            os.close(fd)
            if current != ancestors: raise ValueError('BACKUP_ROOT_CHANGED')
        marker = Path(ONCE_PATH)
        marker_parent = _backup_directory_fd(marker.parent); stack.callback(os.close, marker_parent)
        bid = uid('backup'); created_at = now(); started = time.monotonic()
        # O_EXCL is the durable once fence. A later failure does not remove it.
        try: marker_fd = os.open(marker.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=marker_parent)
        except FileExistsError:
            require_unused(True)
        with os.fdopen(marker_fd, 'wb') as stream:
            stream.write(json.dumps({'status': 'ATTEMPT_CONSUMED', 'id': bid, 'root': str(var_dir),
                'created_at': created_at, 'logical_limit_bytes': LIMIT, 'restore_count': 0,
                'retry_allowed': False, 'allocation_limit_enforced': False}, sort_keys=True).encode())
            stream.flush(); os.fsync(stream.fileno())
        os.fsync(marker_parent)
        database_pages = {}; db_sources = {}; database_identities = {}; database_metadata = {}; database_schema = {}; database_sidecars = {}
        def database_names():
            return sorted(name for name in os.listdir(root_fd) if name.endswith('.sqlite'))
        names = database_names()
        if not names or len(names) > MAX_ENTRIES: raise ValueError('BACKUP_DATABASE_COUNT')
        for name in names:
            unchanged_ancestors()
            info = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
            path = var_dir / name
            stack.enter_context(lock_for(path))
            source = _backup_open_database_pair(root_fd, path, stack)
            pages = source.execute('PRAGMA page_count').fetchone()[0]
            page_size = source.execute('PRAGMA page_size').fetchone()[0]
            if pages * page_size + sum(count * size for count, size in database_pages.values()) > LIMIT: raise ValueError('BACKUP_LOGICAL_LIMIT')
            current = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
            if (current.st_dev, current.st_ino, current.st_mode) != (info.st_dev, info.st_ino, info.st_mode): raise ValueError('BACKUP_SOURCE_CHANGED')
            database_metadata[name] = {key: source.execute('PRAGMA ' + key).fetchone()[0] for key in ('user_version', 'application_id')}
            database_schema[name] = source.execute('SELECT type,name,tbl_name,rootpage,sql FROM sqlite_schema ORDER BY type,name').fetchall()
            database_pages[name] = (pages, page_size); db_sources[name] = source
            database_identities[name] = _backup_identity(current)
            database_sidecars[name] = _backup_database_namespace(root_fd, name)
        asset_files, directories = _backup_inventory(root_fd)
        plan = plan_backup({path: identity[3] for path, identity in asset_files.items()}, database_pages,
                           list(directories), bid, created_at)
        payloads = {}
        for name, source in db_sources.items():
            memory = sqlite3.connect(':memory:')
            try:
                def progress(status, remaining, total, expected=database_pages[name][0]):
                    if total > expected: raise ValueError('BACKUP_DATABASE_GREW')
                    if time.monotonic() - started > 3600: raise ValueError('BACKUP_TIME_LIMIT')
                source.backup(memory, pages=64, progress=progress)
                # Native SQLite backup intentionally updates the schema cookie.
                # Compare actual schema definitions and application metadata instead.
                if memory.execute('SELECT type,name,tbl_name,rootpage,sql FROM sqlite_schema ORDER BY type,name').fetchall() != database_schema[name]: raise ValueError('BACKUP_DATABASE_SCHEMA_CHANGED')
                for key, value in database_metadata[name].items():
                    if memory.execute('PRAGMA ' + key).fetchone()[0] != value: raise ValueError('BACKUP_DATABASE_METADATA_CHANGED')
                if memory.execute('PRAGMA integrity_check').fetchall() != [('ok',)]: raise ValueError('BACKUP_DATABASE_INTEGRITY')
                image = memory.serialize()
                if len(image) != plan['files'][name]: raise ValueError('BACKUP_DATABASE_SIZE_CHANGED')
                if image[:16] != b'SQLite format 3\x00' or image[18:20] not in (b'\x01\x01', b'\x02\x02'): raise ValueError('BACKUP_DATABASE_FORMAT')
                payloads[name] = image
            finally: memory.close()
        for path, identity in sorted(asset_files.items()):
            fd = _backup_open_relative(root_fd, path, os.O_RDONLY, directories)
            with os.fdopen(fd, 'rb') as stream:
                if _backup_identity(os.fstat(stream.fileno())) != identity: raise ValueError('BACKUP_SOURCE_CHANGED')
                data = stream.read(plan['files'][path])
                if len(data) != plan['files'][path] or stream.read(1): raise ValueError('BACKUP_SOURCE_CHANGED')
                if _backup_identity(os.fstat(stream.fileno())) != identity: raise ValueError('BACKUP_SOURCE_CHANGED')
                payloads[path] = data
        def unchanged():
            unchanged_ancestors()
            if database_names() != names or _backup_inventory(root_fd) != (asset_files, directories): raise ValueError('BACKUP_SOURCE_CHANGED')
            for name, identity in database_identities.items():
                if _backup_database_namespace(root_fd, name) != database_sidecars[name]: raise ValueError('BACKUP_DATABASE_NAMESPACE_CHANGED')
                if _backup_identity(os.stat(name, dir_fd=root_fd, follow_symlinks=False)) != identity: raise ValueError('BACKUP_SOURCE_CHANGED')
        unchanged()
        manifest = manifest_value(bid, created_at, payloads, time.monotonic() - started)
        for entry in manifest['files']: entry['sha256'] = digest(payloads[entry['path']])
        manifest_raw = validate_manifest(plan, manifest)
        # Every file written below has an exact reserved length, including manifest.
        # No bytes are copied directly from mutable paths during output creation.
        try: os.mkdir('backups', mode=0o700, dir_fd=root_fd)
        except FileExistsError: pass
        parent_fd = os.open('backups', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
        stack.callback(os.close, parent_fd)
        if os.listdir(parent_fd): raise ValueError('BACKUP_BROWSER_DESTINATION_NOT_EMPTY')
        os.mkdir(bid, mode=0o700, dir_fd=parent_fd)
        dest = var_dir / 'backups' / bid
        try:
            dest_fd = os.open(bid, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
            stack.callback(os.close, dest_fd)
            output_dirs = {}
            for path in plan['directories']:
                parts = path.split('/'); parent = '/'.join(parts[:-1]); fd = dest_fd if not parent else output_dirs[parent]
                os.mkdir(parts[-1], mode=0o700, dir_fd=fd)
                child = os.open(parts[-1], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                stack.callback(os.close, child); output_dirs[path] = child
            for path, data in [*payloads.items(), ('manifest.json', manifest_raw)]:
                expected = len(manifest_raw) if path == 'manifest.json' else plan['files'][path]
                if len(data) != expected: raise ValueError('BACKUP_WRITE_RESERVATION')
                parts = path.split('/'); parent = '/'.join(parts[:-1]); fd = dest_fd if not parent else output_dirs[parent]
                target = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
                with os.fdopen(target, 'wb') as stream:
                    stream.write(data); stream.flush(); os.fsync(stream.fileno())
            unchanged()
            return manifest
        except BaseException:
            # Authorization covers exactly one cleanup attempt for this new ID.
            # The external consumed marker and all other backups are preserved.
            shutil.rmtree(bid, dir_fd=parent_fd, ignore_errors=True)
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
    source=Path(source).resolve();target=Path(target).resolve()
    if target.exists() and any(target.iterdir()):raise ValueError('恢复目标必须为空目录；不得覆盖正在使用的数据')
    manifest=json.loads((source/'manifest.json').read_text())
    for row in manifest['files']:
        rel=Path(row['path']);path=(source/rel).resolve()
        if rel.is_absolute() or not path.is_relative_to(source):raise ValueError('备份包含路径穿越')
        if not path.is_file() or digest(path.read_bytes())!=row['sha256']:raise ValueError('备份摘要不匹配：'+str(rel))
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
