"""Append-only dataset withdrawals; historical artifacts are never rewritten."""
from .admission import coordinated_mutation
import json,sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from .core import database,db,digest,now,uid
router=APIRouter()

def fail(code,message,status=409):raise HTTPException(status,{'code':code,'message':message})
def init_db(var_dir):
    with database(var_dir) as c:
        c.execute('CREATE TABLE IF NOT EXISTS dataset_withdrawals(id TEXT PRIMARY KEY,dataset_id TEXT NOT NULL,created_at TEXT NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL)')
        for operation in ('UPDATE','DELETE'):
            c.execute(f"CREATE TRIGGER IF NOT EXISTS dataset_withdrawals_no_{operation.lower()} BEFORE {operation} ON dataset_withdrawals BEGIN SELECT RAISE(ABORT,'withdrawal history is immutable'); END")

@contextmanager
def _governance_connection(var_dir):
    """One call's read-only connection; no read transaction or facts cache.

    Recheck path identity before returning success. Existing caller ownership
    checks remain separate: research workers may read without becoming writers.
    This detects a persistent path replacement, not same-inode rollback or a
    malicious same-UID replace/restore race, and is not an SQLite FD proof.
    """
    lexical=Path(var_dir).absolute();root=lexical.resolve();path=root/'business.sqlite'
    def identity():
        try:
            directory=root.lstat();file=path.lstat()
            if (lexical.resolve()!=root or not stat.S_ISDIR(directory.st_mode)
                    or not stat.S_ISREG(file.st_mode) or file.st_nlink!=1
                    or not directory.st_ino or not file.st_ino):
                fail('GOVERNANCE_STORAGE_CHANGED','治理存储路径或文件身份无法确认')
            return (directory.st_dev,directory.st_ino,file.st_dev,file.st_ino)
        except OSError:
            fail('GOVERNANCE_STORAGE_CHANGED','治理存储路径或文件身份无法确认')
    expected=identity()
    c=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,isolation_level=None)
    try:
        if identity()!=expected:fail('GOVERNANCE_STORAGE_CHANGED','治理存储已替换，禁止拼接两代记录')
        yield c
        if identity()!=expected:fail('GOVERNANCE_STORAGE_CHANGED','治理存储已替换，禁止拼接两代记录')
    finally:
        c.close()


def _withdrawal_status(c,dataset_id):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dataset_withdrawals'").fetchone():return {'withdrawn':False,'status':'ACTIVE','events':[]}
    rows=c.execute('SELECT payload,sha256 FROM dataset_withdrawals WHERE dataset_id=? ORDER BY rowid',(dataset_id,)).fetchall()
    events=[]
    for raw,checksum in rows:
        value=json.loads(raw)
        if digest(value)!=checksum or value.get('dataset_id')!=dataset_id:fail('WITHDRAWAL_INTEGRITY','撤回事件摘要或归属异常')
        if value.get('state') not in {'REVOKED','RESTORED'}:fail('WITHDRAWAL_INTEGRITY','未知撤回事件状态')
        if events and value.get('previous_event_id')!=events[-1]['id']:fail('WITHDRAWAL_INTEGRITY','撤回恢复事件链断裂')
        if events and value['state']==events[-1]['state']:fail('WITHDRAWAL_INTEGRITY','撤回恢复事件状态没有转换')
        if not events and (value['state']!='REVOKED' or value.get('previous_event_id')):fail('WITHDRAWAL_INTEGRITY','撤回事件初始状态异常')
        events.append({**value,'sha256':checksum})
    withdrawn=bool(events) and events[-1]['state']=='REVOKED'
    return {'withdrawn':withdrawn,'ever_withdrawn':bool(events),'status':'REVOKED' if withdrawn else 'ACTIVE','latest_event_id':events[-1]['id'] if events else None,'events':events}

def withdrawal_status(var_dir,dataset_id):
    path=Path(var_dir).resolve()/'business.sqlite'
    if not path.is_file():return {'withdrawn':False,'status':'ACTIVE','events':[]}
    with _governance_connection(var_dir) as c:return _withdrawal_status(c,dataset_id)


def _dataset_dependencies(c,dataset_id):
    result=[];visiting=set()
    def visit(identifier):
        if identifier in visiting:fail('QUARANTINE_INTEGRITY','快照父链存在循环')
        if identifier in result:return
        visiting.add(identifier);result.append(identifier)
        row=c.execute('SELECT metadata FROM datasets WHERE id=?',(identifier,)).fetchone()
        if row:
            parent=json.loads(row[0]).get('parent_dataset_id')
            if parent:visit(parent)
        visiting.remove(identifier)
    visit(dataset_id)
    return result

def dataset_dependencies(var_dir,dataset_id):
    if not (Path(var_dir).resolve()/'business.sqlite').is_file():return [dataset_id]
    with _governance_connection(var_dir) as c:return _dataset_dependencies(c,dataset_id)


def assert_dataset_active(var_dir,dataset_id):
    from .data_continuity import _source_state
    with _governance_connection(var_dir) as c:
        for identifier in _dataset_dependencies(c,dataset_id):
            if _withdrawal_status(c,identifier)['withdrawn']:fail('DATASET_REVOKED','数据快照或祖先已撤回，禁止新增运行；历史报告保留并待重评')
            # Re-read and verify every node's source/events, including its current
            # expiry. Only the connection/SQLite statements are reused, not facts.
            row = c.execute('SELECT metadata FROM datasets WHERE id=?',(identifier,)).fetchone()
            lineage = json.loads(row[0]).get('paged_ingestion_lineage') if row else None
            if lineage:
                _, state = _source_state(c, lineage['source_version_id'])
                if state['state'] != 'ACTIVE' or state['expired']:
                    fail('SOURCE_UNAVAILABLE','分页快照来源已撤回或声明到期，禁止新增研究；历史证据保留')

def impact_overlay(var_dir,obj,dataset_ids):
    ids=set()
    for identifier in dataset_ids:
        if identifier:ids.update(dataset_dependencies(var_dir,identifier))
    states={identifier:withdrawal_status(var_dir,identifier) for identifier in sorted(ids)}
    withdrawn=[identifier for identifier,state in states.items() if state['withdrawn']]
    historical=[identifier for identifier,state in states.items() if state['events']]
    events=[{'dataset_id':identifier,'withdrawal_id':event['id'],'reason':event['reason'],'created_at':event['created_at'],'state':event['state']} for identifier,state in states.items() for event in state['events']]
    return {**obj,'reassessment':{'status':'REASSESSMENT_REQUIRED' if historical else 'NOT_REQUIRED','withdrawn_dataset_ids':withdrawn,'historically_withdrawn_dataset_ids':historical,'events':events,'historical_artifact_preserved':True,'new_runs_allowed':not withdrawn,'current_eligibility':'BLOCKED' if withdrawn else 'ELIGIBLE'}}


def _impacts(c,dataset_id):
    tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    affected={dataset_id}
    if 'datasets' in tables:
        parents={r[0]:json.loads(r[1]).get('parent_dataset_id') for r in c.execute('SELECT id,metadata FROM datasets')}
        for _ in range(len(parents)):
            additions={identifier for identifier,parent in parents.items() if parent in affected}-affected
            if not additions:break
            affected.update(additions)
    experiments=[r[0] for r in c.execute('SELECT id,dataset_id FROM experiments') if r[1] in affected] if 'experiments' in tables else []
    models=[]
    if 'model_experiments' in tables:
        for identifier,raw in c.execute('SELECT id,metadata FROM model_experiments'):
            value=json.loads(raw)
            if value.get('data',{}).get('id') in affected or value.get('config',{}).get('dataset_id') in affected:models.append(identifier)
    predictions=[r[0] for r in c.execute('SELECT id,prediction_dataset_id,training_dataset_id FROM prediction_batches') if r[1] in affected or r[2] in affected] if 'prediction_batches' in tables else []
    portfolios=sorted({r[0] for r in c.execute('SELECT target_id,dataset_id FROM portfolio_dependencies') if r[1] in affected}) if 'portfolio_dependencies' in tables else []
    return {'affected_dataset_ids':sorted(affected),'experiment_ids':sorted(experiments),'model_ids':sorted(models),'prediction_ids':sorted(predictions),'portfolio_target_ids':portfolios,'status':'REASSESSMENT_REQUIRED'}

class Withdrawal(BaseModel):
    model_config=ConfigDict(extra='forbid')
    reason:str=Field(min_length=1,max_length=1000)
    expected_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    expected_event_id:str|None=None

@router.post('/data/snapshots/{dataset_id}/withdraw',status_code=201)
@coordinated_mutation
def withdraw(dataset_id:str,body:Withdrawal,request:Request):
    from .data import get_dataset_manifest
    with db(request) as c:
        row=c.execute('SELECT metadata FROM datasets WHERE id=?',(dataset_id,)).fetchone()
        if row is None:fail('DATASET_NOT_FOUND','数据快照不存在',404)
        metadata=json.loads(row[0])
        if metadata.get('id')!=dataset_id:fail('DATASET_INTEGRITY','数据域记录身份不一致')
        if metadata['sha256']!=body.expected_sha256:fail('VERSION_CONFLICT','待撤回快照摘要与当前身份不一致')
        old=withdrawal_status(request.app.state.var_dir,dataset_id)
        if old['withdrawn']:
            previous=old['events'][-1]
            if body.expected_event_id!=previous.get('previous_event_id'):fail('VERSION_CONFLICT','撤回事件版本已变化')
            if previous['reason']!=body.reason:fail('DATASET_ALREADY_REVOKED','快照已撤回；不能覆盖原撤回事实')
            return {**previous,'duplicate':True}
        latest=old.get('latest_event_id')
        if body.expected_event_id!=latest:fail('VERSION_CONFLICT','撤回需要匹配最新事件版本')
        value={'previous_event_id':latest,'id':uid('withdrawal'),'dataset_id':dataset_id,'dataset_sha256':metadata['sha256'],'dataset_content_sha256':metadata['content_sha256'],'reason':body.reason,'created_at':now(),'actor':getattr(request.state,'actor','unknown'),'state':'REVOKED','impact_at_withdrawal':_impacts(c,dataset_id),'historical_bytes_modified':False}
        checksum=digest(value)
        c.execute('INSERT INTO dataset_withdrawals VALUES(?,?,?,?,?)',(value['id'],dataset_id,value['created_at'],json.dumps(value,ensure_ascii=False),checksum))
        return {**value,'sha256':checksum,'duplicate':False}

@router.get('/data/withdrawals')
def withdrawals(request:Request):
    with db(request) as c:ids=[r[0] for r in c.execute('SELECT DISTINCT dataset_id FROM dataset_withdrawals')]
    return {'items':[event for identifier in ids for event in withdrawal_status(request.app.state.var_dir,identifier)['events']]}

@router.get('/data/snapshots/{dataset_id}/withdrawal-impact')
def withdrawal_impact(dataset_id:str,request:Request):
    from .data import get_dataset_manifest
    with db(request) as c:
        if not c.execute('SELECT 1 FROM datasets WHERE id=?',(dataset_id,)).fetchone():fail('DATASET_NOT_FOUND','数据快照不存在',404)
        impact=_impacts(c,dataset_id)
    state=withdrawal_status(request.app.state.var_dir,dataset_id)
    overlay=impact_overlay(request.app.state.var_dir,{},[dataset_id])['reassessment']
    return {'dataset_id':dataset_id,**state,'impact':{**impact,'status':overlay['status']},'reassessment':overlay}


class Restoration(BaseModel):
    model_config=ConfigDict(extra='forbid')
    reason:str=Field(min_length=1,max_length=1000)
    expected_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    expected_event_id:str

@router.post('/data/snapshots/{dataset_id}/restore',status_code=201)
@coordinated_mutation
def restore(dataset_id:str,body:Restoration,request:Request):
    from .data import get_dataset_manifest,load_rows
    var=request.app.state.var_dir
    with db(request) as c:
        old=withdrawal_status(var,dataset_id)
        if not old['events']:fail('RESTORE_NOT_REVOKED','快照没有可恢复的撤回事件')
        previous=old['events'][-1]
        if not old['withdrawn']:
            if previous['state']=='RESTORED' and previous.get('previous_event_id')==body.expected_event_id and previous['reason']==body.reason and previous['dataset_sha256']==body.expected_sha256:return {**previous,'duplicate':True}
            fail('VERSION_CONFLICT','恢复事件版本已变化')
        if previous['id']!=body.expected_event_id:fail('VERSION_CONFLICT','恢复需要匹配最新撤回事件')
        metadata=get_dataset_manifest(var,dataset_id,allow_withdrawn=True)
        load_rows(var,dataset_id,include_revisions=True,allow_withdrawn=True,include_excluded=True)
        if metadata['sha256']!=body.expected_sha256:fail('VERSION_CONFLICT','恢复快照摘要不一致')
        for identifier in dataset_dependencies(var,dataset_id)[1:]:assert_dataset_active(var,identifier)
        value={'id':uid('restoration'),'dataset_id':dataset_id,'dataset_sha256':metadata['sha256'],'dataset_content_sha256':metadata['content_sha256'],'previous_event_id':previous['id'],'state':'RESTORED','reason':body.reason,'created_at':now(),'actor':getattr(request.state,'actor','unknown'),'historical_bytes_modified':False,'automatic_resume':False,'historical_review_status':'REASSESSMENT_REQUIRED'}
        checksum=digest(value)
        c.execute('INSERT INTO dataset_withdrawals VALUES(?,?,?,?,?)',(value['id'],dataset_id,value['created_at'],json.dumps(value,ensure_ascii=False),checksum))
        return {**value,'sha256':checksum,'duplicate':False}
