"""Offline minute snapshots and fenced research replay; never a market adapter."""
from __future__ import annotations
import hashlib,json,sqlite3,time
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq
from fastapi import APIRouter,Request,Query,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from .core import database,db,digest,now,require_running
from . import artifact_publication as ap
from .portfolio_research import store_object,read_object,_list
from .minute_schema import apply_schema
from packages.quant.minute_research import TapeInput,ReplayConfig,InitialAccount,validate_tape,replay_minute,demo_tape,demo_config,demo_account
router=APIRouter()
LIMITATIONS=['OFFLINE_RESEARCH_ONLY','NO_REALTIME_SUBSCRIPTION','NO_BROKER_OR_LIVE_EXECUTION','IMPORTER_ASSERTED_CALENDAR_AND_LICENSE','SYNTHETIC_ENGINEERING_NOT_STRATEGY_VALIDATION']
def fail(code,message,status=409):raise HTTPException(status,{'code':code,'message':message})
def checked(fn,*args):
    try:return fn(*args)
    except ValueError:fail('MINUTE_CONTRACT_INVALID','分钟输入、账户或规则不符合冻结契约',422)
def init_db(var):
    with database(var) as c:apply_schema(c)
def _owner(var,record):
    with sqlite3.connect((Path(var)/'business.sqlite').resolve().as_uri()+'?mode=ro',uri=True) as c:
        row=c.execute('SELECT data FROM minute_snapshots WHERE id=?',(record['owner_id'],)).fetchone()
    return 'COMMITTED' if row and ap.owner_reference(json.loads(row[0])).get('publication_id')==record['id'] else 'ORPHAN'
ap.register_owner('minute_snapshot',_owner)
def identity():
    root=Path(__file__).resolve().parents[2]
    return {n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in ('apps/api/minute_research.py','apps/api/minute_schema.py','packages/quant/minute_research.py','requirements.lock','apps/web/pnpm-lock.yaml')}
def snapshot(var,identifier):
    with database(var) as c:row=c.execute('SELECT * FROM minute_snapshots WHERE id=?',(identifier,)).fetchone()
    if not row:fail('MINUTE_SNAPSHOT_NOT_FOUND','分钟快照不存在',404)
    value=json.loads(row['data']);ap.pending_guard(value)
    manifest=ap.verify_publication(var,value['publication_ref'])
    if manifest['owner_kind']!='minute_snapshot' or manifest['owner_id']!=identifier or identifier!='minute_'+row['sha256'][:24] or value['content_sha256']!=row['sha256']:fail('MINUTE_SNAPSHOT_INTEGRITY','分钟输入身份不一致')
    try:
        rows=pq.read_table(Path(var)/manifest['path']).to_pylist()
        tape={**value['tape_metadata'],'events':rows};source=tape['source']
        valid=(digest(tape)==row['sha256'] and value['source']==source and value['name']==source['source_id']
               and value['synthetic']==(source['provenance']=='SYNTHETIC_FIXTURE') and value['license']==source['license_declaration']
               and value['row_count']==len(rows) and value['frequency']=='1m' and value['created_at']==row['created_at'])
    except (ValueError,KeyError,TypeError,OSError):fail('MINUTE_SNAPSHOT_INTEGRITY','分钟快照无法校验')
    if not valid:fail('MINUTE_SNAPSHOT_INTEGRITY','分钟元数据与固定输入不一致')
    return value

def read_tape(var,identifier):
    value=snapshot(var,identifier)
    try:rows=pq.read_table(Path(var)/value['publication_ref']['path']).to_pylist()
    except Exception:fail('MINUTE_PARQUET_INVALID','分钟Parquet无法读取')
    tape={**value['tape_metadata'],'events':rows}
    if digest(tape)!=value['content_sha256']:fail('MINUTE_INPUT_INTEGRITY','分钟内容摘要不一致')
    return tape

@router.get('/minute-research/template')
def template():return {'tape':demo_tape(),'config':demo_config(),'account':demo_account(),'limitations':LIMITATIONS}
@router.post('/minute-snapshots',status_code=201)
def create_snapshot(body:TapeInput,request:Request):
    var=request.app.state.var_dir;require_running(var)
    tape=checked(validate_tape,body.model_dump(mode='json'));checksum=digest(tape);identifier='minute_'+checksum[:24]
    rows=tape['events'];metadata={k:v for k,v in tape.items() if k!='events'}
    with db(request) as c:
        if c.execute('SELECT 1 FROM minute_snapshots WHERE id=?',(identifier,)).fetchone():return snapshot(var,identifier)
        table=pa.Table.from_pylist(rows)
        def check(path):
            if pq.read_table(path).to_pylist()!=rows:fail('MINUTE_PARQUET_VALIDATION','分钟Parquet往返不一致')
        ref=ap.stage_file(var,'minute_snapshot',identifier,identifier,lambda p:pq.write_table(table,p),check,f'datasets/minute/{identifier}.parquet')
        value={'id':identifier,'name':tape['source']['source_id'],'frequency':'1m','synthetic':tape['source']['provenance']=='SYNTHETIC_FIXTURE','source':tape['source'],'license':tape['source']['license_declaration'],'row_count':len(rows),'content_sha256':checksum,'created_at':now(),'tape_metadata':metadata,'quality':{'status':'VALIDATED_DECLARED_CONTRACT','provider_verified':False},'publication_ref':ref,'limitations':LIMITATIONS}
        c.execute('INSERT INTO minute_snapshots VALUES(?,?,?,?)',(identifier,checksum,value['created_at'],json.dumps(ap.pending_value(value),ensure_ascii=False)))
        ap.bind_after_commit(var,ref['publication_id'])
    return value
@router.get('/minute-snapshots')
def snapshots(request:Request,limit:int=Query(100,ge=1,le=200)):
    var=request.app.state.var_dir
    with db(request) as c:ids=[r[0] for r in c.execute('SELECT id FROM minute_snapshots ORDER BY created_at DESC,id LIMIT ?',(limit,))]
    return {'items':[snapshot(var,i) for i in ids]}
@router.get('/minute-snapshots/{identifier}')
def snapshot_detail(identifier:str,request:Request):return snapshot(request.app.state.var_dir,identifier)
@router.get('/minute-snapshots/{identifier}/tape')
def tape_detail(identifier:str,request:Request):return read_tape(request.app.state.var_dir,identifier)

class ReplayInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(min_length=1,max_length=120)
    snapshot_id:str=Field(min_length=1,max_length=100)
    config:ReplayConfig
    account:InitialAccount
@router.post('/minute-replays',status_code=201)
def create_replay(body:ReplayInput,request:Request):
    var=request.app.state.var_dir;require_running(var);tape=read_tape(var,body.snapshot_id)
    config=body.config.model_dump(mode='json');account=body.account.model_dump(mode='json')
    # Validate joint account/calendar/rule assumptions before registering work.
    checked(replay_minute,tape,config,account)
    return store_object(var,'minute_replay',{'name':body.name,'snapshot_id':body.snapshot_id,'input_sha256':digest(tape),'config':config,'account':account,'code_identity':identity(),'mode':'offline-minute-research','created_at':now(),'limitations':LIMITATIONS})
def history(var,identifier):
    with database(var) as c:
        rows=[dict(r) for r in c.execute('SELECT r.*,j.status,j.error,p.report_id FROM minute_runs r LEFT JOIN jobs j ON j.id=r.job_id LEFT JOIN minute_reports p ON p.job_id=r.job_id WHERE r.manifest_id=? ORDER BY r.attempt_no',(identifier,))]
    for number,row in enumerate(rows,1):
        if row['attempt_no']!=number or row['status'] is None:fail('MINUTE_HISTORY_MISSING','分钟任务历史缺失')
    return rows
@router.get('/minute-replays')
def replays(request:Request,limit:int=Query(100,ge=1,le=200)):return _list(request.app.state.var_dir,'minute_replay',limit)
@router.get('/minute-replays/{identifier}')
def replay_detail(identifier:str,request:Request):
    var=request.app.state.var_dir
    return {**read_object(var,identifier,'minute_replay'),'attempts':history(var,identifier)}
def current(var,identifier):
    obj=read_object(var,identifier,'minute_replay');v=obj['content'];tape=read_tape(var,v['snapshot_id'])
    if identity()!=v['code_identity']:fail('MINUTE_CODE_CHANGED','回放代码或依赖已变化，请登记新研究，旧记录保留')
    if digest(tape)!=v['input_sha256']:fail('MINUTE_INPUT_CHANGED','分钟输入已变化')
    return obj,tape
@router.post('/minute-replays/{identifier}/runs',status_code=202)
def run(identifier:str,request:Request):
    from .jobs import enqueue
    var=request.app.state.var_dir;require_running(var);obj,tape=current(var,identifier)
    with db(request) as c:
        attempts=history(var,identifier)
        if any(a['status'] in ('QUEUED','RUNNING','CANCEL_REQUESTED') for a in attempts):fail('MINUTE_RUN_ACTIVE','此清单已有未终止任务，先查看原任务')
        if c.execute("SELECT COUNT(*) FROM jobs WHERE kind='minute_replay' AND status IN ('QUEUED','RUNNING','CANCEL_REQUESTED')").fetchone()[0]>=2:fail('MINUTE_QUEUE_BUDGET','分钟研究最多同时两个任务')
        stamp=now();payload={'manifest_id':identifier,'attempt_no':len(attempts)+1,'requested_at':stamp,'code_sha256':digest(identity())}
        job=enqueue(request,'minute_replay',payload)
        c.execute('INSERT INTO minute_runs VALUES(?,?,?,?)',(identifier,len(attempts)+1,job['id'],stamp))
    return {**job,'job_id':job['id']}
def execute_minute(payload,var):
    require_running(var);started=time.monotonic();obj,tape=current(var,payload['manifest_id']);v=obj['content']
    with database(var) as c:
        row=c.execute('SELECT * FROM minute_runs WHERE manifest_id=? AND attempt_no=?',(obj['id'],payload['attempt_no'])).fetchone()
    if not row or row['created_at']!=payload['requested_at'] or payload['code_sha256']!=digest(identity()):fail('MINUTE_ATTEMPT_IDENTITY','分钟任务身份不一致')
    result=replay_minute(tape,v['config'],v['account'])
    if time.monotonic()-started>30:fail('MINUTE_TIME_BUDGET','分钟回放超过30秒预算，不发表部分报告')
    if len(json.dumps(result,ensure_ascii=False).encode())>6*1024*1024:fail('MINUTE_REPORT_BUDGET','分钟报告超过6MiB预算')
    return {**result,'manifest_id':obj['id'],'manifest_sha256':obj['content_sha256'],'run_id':row['job_id'],'snapshot_id':v['snapshot_id'],'input_sha256':v['input_sha256'],'code_identity':v['code_identity'],'generated_at':payload['requested_at'],'economic_sha256':digest(result),'mode':'offline-minute-research','trading_authorized':False}
def publish_minute(payload,result,var):
    expected=execute_minute(payload,var)
    if digest(expected)!=digest(result):fail('MINUTE_RESULT_MISMATCH','分钟结果与固定输入独立重算不一致')
    with database(var) as c:
        job=c.execute('SELECT status,payload FROM jobs WHERE id=?',(expected['run_id'],)).fetchone()
        if not job or job['status']!='RUNNING' or json.loads(job['payload'])!=payload:fail('MINUTE_JOB_REQUIRED','分钟报告须由当前围栏任务发表')
        obj=store_object(var,'minute_report',expected,expected['run_id'])
        c.execute('INSERT INTO minute_reports VALUES(?,?,?)',(expected['run_id'],expected['manifest_id'],obj['id']))
    return obj

def report_value(var,identifier,job_id=None):
    attempts=history(var,identifier)
    chosen=next((a for a in reversed(attempts) if a['report_id'] and (job_id is None or a['job_id']==job_id)),None)
    if not chosen:fail('MINUTE_REPORT_NOT_READY','没有已发表分钟报告，请查看任务状态')
    return read_object(var,chosen['report_id'],'minute_report')
@router.get('/minute-replays/{identifier}/report')
def report(identifier:str,request:Request,job_id:str|None=None):
    read_object(request.app.state.var_dir,identifier,'minute_replay')
    return report_value(request.app.state.var_dir,identifier,job_id)
@router.get('/minute-replays/{identifier}/bundle')
def bundle(identifier:str,request:Request,job_id:str|None=None):
    var=request.app.state.var_dir;obj=read_object(var,identifier,'minute_replay')
    return {'manifest':obj,'snapshot':snapshot(var,obj['content']['snapshot_id']),'report':report_value(var,identifier,job_id),'attempts':history(var,identifier),'limitations':LIMITATIONS,'raw_data_exported':False}
