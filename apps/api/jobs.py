"""Durable leased queue with fencing; only API process publishes worker output."""
from __future__ import annotations
import json, time
from pathlib import Path
from typing import Any
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from .core import database, db, now, uid
from . import queue_clock
from .document_diagnostics import DocumentDiagnostic

router=APIRouter()
handlers={}
publishers={}
MAX_ATTEMPTS=3
LEASE_SECONDS=45

def register_handler(kind, handler, publisher=None):
    handlers[kind]=handler
    if publisher: publishers[kind]=publisher

def init_jobs(var_dir):
    with database(var_dir) as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS worker_presence(id TEXT PRIMARY KEY,last_seen REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS jobs(
          id TEXT PRIMARY KEY,kind TEXT NOT NULL,payload TEXT NOT NULL,status TEXT NOT NULL,
          created_at TEXT NOT NULL,updated_at TEXT NOT NULL,attempt INTEGER NOT NULL DEFAULT 0,
          fence INTEGER NOT NULL DEFAULT 0,worker TEXT,lease_until REAL,cancel_requested INTEGER NOT NULL DEFAULT 0,
          result TEXT,error TEXT);
        CREATE TABLE IF NOT EXISTS job_events(
          seq INTEGER PRIMARY KEY AUTOINCREMENT,job_id TEXT NOT NULL REFERENCES jobs(id),at TEXT NOT NULL,event TEXT NOT NULL,detail TEXT NOT NULL);
        ''')

def event(c,jid,action,detail=None):
    c.execute('INSERT INTO job_events(job_id,at,event,detail) VALUES(?,?,?,?)',(jid,now(),action,json.dumps(detail or {},ensure_ascii=False)))

def decode(row,var_dir=None):
    result=dict(row)
    for key in ('payload','result'):
        if result.get(key): result[key]=json.loads(result[key])
    if var_dir is not None and isinstance(result.get('result'),dict) and any(key in result['result'] for key in ('artifact_encoding','publication_ref','publication_intent')):
        from .response_payloads import read_payload
        result['result']=read_payload(var_dir,result['result'],'job_result',result['id'])['result']
    if result.get('kind')=='walkforward_final' and result.get('result') is not None:
        heldout=result['result']
        result['result']={'status':heldout.get('status'),'plan_id':heldout.get('plan_id'),'heldout_metrics':'EXPLICIT_FINAL_REPORT_REQUIRED','report_path':'/walk-forward-plans/'+heldout['plan_id']+'/final-report'}
    result['cancel_requested']=bool(result['cancel_requested'])
    return result

def enqueue(request:Request,kind:str,payload:dict):
    if kind not in handlers: raise HTTPException(422,{'code':'UNKNOWN_JOB_KIND','message':'任务类型未注册'})
    with db(request) as c:
        jid=uid('job');ts=now()
        c.execute('INSERT INTO jobs(id,kind,payload,status,created_at,updated_at) VALUES(?,?,?,?,?,?)',(jid,kind,json.dumps(payload,ensure_ascii=False),'QUEUED',ts,ts))
        if kind=='model_train':
            from .models import training_limits
            from .budgets import reserve_training
            experiment=c.execute('SELECT metadata FROM model_experiments WHERE id=?',(payload.get('experiment_id'),)).fetchone()
            if not experiment:raise HTTPException(404,'模型实验不存在')
            limits=training_limits(json.loads(experiment['metadata']))
            if payload.get('training_limits')!=limits:raise HTTPException(409,'任务训练限额与实验不一致')
            payload={**payload,'budget_snapshot':reserve_training(c,jid,payload['experiment_id'],limits)}
            c.execute('UPDATE jobs SET payload=? WHERE id=?',(json.dumps(payload,ensure_ascii=False),jid))
        event(c,jid,'QUEUED')
        return decode(c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone(),request.app.state.var_dir)

@router.get('/jobs')
def list_jobs(request:Request,summary:bool=False):
    with db(request) as c:
        if summary:
            rows=c.execute('SELECT id,kind,status,created_at,updated_at,attempt,fence,worker,lease_until,cancel_requested,error FROM jobs ORDER BY created_at DESC,id DESC LIMIT 200')
            return {'items':[{**dict(r),'cancel_requested':bool(r['cancel_requested'])} for r in rows],'projection':'summary'}
        return {'items':[decode(r,request.app.state.var_dir) for r in c.execute('SELECT * FROM jobs ORDER BY created_at DESC,id DESC LIMIT 200')]}

@router.get('/jobs/{job_id}')
def get_job(job_id:str,request:Request):
    with db(request) as c:
        row=c.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
        if not row: raise HTTPException(404,'任务不存在')
        return decode(row,request.app.state.var_dir)

@router.get('/jobs/{job_id}/events')
def events(job_id:str,request:Request,after:int=0):
    get_job(job_id,request)
    with db(request) as c:
        return {'items':[dict(r) for r in c.execute('SELECT * FROM job_events WHERE job_id=? AND seq>? ORDER BY seq LIMIT 500',(job_id,after))]}

@router.post('/jobs/{job_id}/cancel')
def cancel(job_id:str,request:Request):
    with db(request) as c:
        row=c.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
        if not row: raise HTTPException(404,'任务不存在')
        if row['status'] in ('SUCCEEDED','FAILED','CANCELLED'): return decode(row,request.app.state.var_dir)
        status='CANCELLED' if row['status'] in ('QUEUED','BUDGET_BLOCKED') else 'CANCEL_REQUESTED'
        if row['kind']=='model_train' and status=='CANCELLED':
            from .budgets import finish_training
            from .training_recovery import never_started
            reserved=c.execute('SELECT 1 FROM training_reservations WHERE job_id=?',(job_id,)).fetchone()
            if reserved:finish_training(c,job_id,status,row['attempt'])
            elif not never_started(c,row):raise HTTPException(409,'旧尝试执行状态未知，不能当作未启动取消')
        c.execute('UPDATE jobs SET cancel_requested=1,status=?,updated_at=? WHERE id=?',(status,now(),job_id))
        from .walkforward_research import record_governance_job_terminal
        record_governance_job_terminal(request.app.state.var_dir,job_id)
        from .research_campaign import record_job_state
        record_job_state(c,request.app.state.var_dir,job_id)
        event(c,job_id,'CANCEL_REQUESTED',{'safe_point_confirmed':status=='CANCELLED'})
        return decode(c.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone(),request.app.state.var_dir)

@router.get('/jobs/{job_id}/document-checkpoints')
def document_checkpoint_status(job_id:str,request:Request):
    from .document_checkpoints import inspect_checkpoints
    return inspect_checkpoints(request.app.state.var_dir,job_id)

@router.get('/jobs/{job_id}/document-diagnostics')
def document_diagnostics(job_id:str,request:Request):
    from .document_diagnostics import get_history
    return get_history(request.app.state.var_dir,job_id)

class DocumentResume(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_attempt:int=Field(ge=0,strict=True)
    expected_fence:int=Field(ge=0,strict=True)
    reason:str=Field(min_length=3,max_length=500)

@router.post('/jobs/{job_id}/resume-document')
def resume_document(job_id:str,body:DocumentResume,request:Request):
    from .document_checkpoints import validate_resume
    with db(request) as c:
        queue_clock.check(c)
        row=c.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
        if not row:raise HTTPException(404,'任务不存在')
        if row['attempt']!=body.expected_attempt or row['fence']!=body.expected_fence:
            raise HTTPException(409,{'code':'DOCUMENT_RESUME_STALE','message':'任务尝试已变化，请重新核对状态'})
        summary=validate_resume(request.app.state.var_dir,row,max_attempts=MAX_ATTEMPTS)
        event(c,job_id,'DOCUMENT_RESUME_APPROVED',{
            'reason':body.reason,'previous_status':row['status'],'previous_error':row['error'],
            'attempt':row['attempt'],'fence':row['fence'],'checkpoint':summary,
        })
        c.execute("UPDATE jobs SET status='QUEUED',cancel_requested=0,worker=NULL,lease_until=NULL,fence=fence+1,error=NULL,updated_at=? WHERE id=?",(now(),job_id))
        return decode(c.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone(),request.app.state.var_dir)

class Claim(BaseModel):
    worker_id:str=Field(min_length=1,max_length=120)

@router.post('/internal/jobs/claim')
def claim(body:Claim,request:Request):
    with db(request) as c:
        queue_clock.check(c)
        stamp=time.time()
        c.execute('INSERT INTO worker_presence VALUES(?,?) ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen',(body.worker_id,stamp))
        stale=queue_clock.expired_jobs(c)
        for row in stale:
            state='CANCELLED' if row['cancel_requested'] else ('FAILED' if row['kind'] in ('document_translate','model_train') or row['attempt']>=MAX_ATTEMPTS else 'QUEUED')
            if row['kind']=='model_train':
                from .budgets import finish_training
                if c.execute('SELECT 1 FROM training_reservations WHERE job_id=?',(row['id'],)).fetchone():
                    finish_training(c,row['id'],'OUTCOME_UNKNOWN',row['attempt'])
                state='FAILED'
            c.execute('UPDATE jobs SET status=?,worker=NULL,lease_until=NULL,updated_at=?,error=? WHERE id=?',(state,now(),('付费调用结果未知；禁止自动重试，保留预算并核对账单' if row['kind']=='document_translate' else '租约过期；保留尝试历史'),row['id']))
            if row['kind']=='model_train':
                c.execute('UPDATE jobs SET error=? WHERE id=?',('训练进程终止状态未知；保留并发占用，禁止自动重试或视为安全取消',row['id']))
            from .walkforward_research import record_governance_job_terminal
            record_governance_job_terminal(request.app.state.var_dir,row['id'])
            from .research_campaign import record_job_state
            record_job_state(c,request.app.state.var_dir,row['id'])
            event(c,row['id'],'LEASE_EXPIRED',{'next_state':state,'fence':row['fence']})
        # Legacy rows remain visible and cannot monopolize the head of the queue.
        for legacy in c.execute("SELECT j.* FROM jobs j LEFT JOIN training_reservations r ON j.id=r.job_id WHERE j.kind='model_train' AND j.status='QUEUED' AND r.job_id IS NULL").fetchall():
            c.execute("UPDATE jobs SET status='BUDGET_BLOCKED',error=?,updated_at=? WHERE id=?",('旧任务缺少预算快照；请核对后采用或安全取消未启动任务，禁止静默执行',now(),legacy['id']))
            event(c,legacy['id'],'BUDGET_BLOCKED',{'attempt':legacy['attempt'],'reason':'TRAINING_RESERVATION_MISSING'})
        row=None
        for candidate in c.execute("SELECT * FROM jobs WHERE status='QUEUED' AND cancel_requested=0 ORDER BY created_at,id").fetchall():
            if candidate['kind']=='model_train':
                from .budgets import claim_training
                try:claim_training(c,candidate['id'],candidate['attempt']+1)
                except HTTPException as exc:
                    if exc.status_code!=409:raise
                    reason=json.dumps(exc.detail,ensure_ascii=False)
                    if candidate['error']!=reason:
                        c.execute('UPDATE jobs SET error=?,updated_at=? WHERE id=?',(reason,now(),candidate['id']))
                        event(c,candidate['id'],'CLAIM_DEFERRED',{'reason':exc.detail})
                    continue
            row=candidate;break
        if not row:return {'job':None}
        c.execute("UPDATE jobs SET status='RUNNING',worker=?,lease_until=?,attempt=attempt+1,fence=fence+1,updated_at=? WHERE id=?",(body.worker_id,stamp+LEASE_SECONDS,now(),row['id']))
        fresh=c.execute('SELECT * FROM jobs WHERE id=?',(row['id'],)).fetchone()
        queue_clock.register_lease(c,fresh,seconds=LEASE_SECONDS)
        if row['kind']=='model_train':
            from .training_recovery import capture_process
            capture_process(c,request.app.state.var_dir,fresh,body.worker_id)
        from .research_campaign import record_job_state
        record_job_state(c,request.app.state.var_dir,row['id'])
        event(c,row['id'],'CLAIMED',{'worker':body.worker_id,'attempt':fresh['attempt'],'fence':fresh['fence']})
        return {'job':decode(fresh,request.app.state.var_dir)}

class Lease(BaseModel):
    worker_id:str
    fence:int

class Completion(Lease):
    result:dict[str,Any]|None=None
    error:str|None=Field(default=None,max_length=2000)
    actual_wall_seconds:float|None=Field(default=None,ge=0,allow_inf_nan=False)
    document_diagnostic:DocumentDiagnostic|None=None

def validate_lease(c,jid,body):
    row=c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
    if not row:raise HTTPException(404,'任务不存在')
    if row['status'] not in ('RUNNING','CANCEL_REQUESTED') or row['worker']!=body.worker_id or row['fence']!=body.fence:
        raise HTTPException(409,{'code':'STALE_LEASE','message':'租约过期或围栏令牌失效，禁止发布结果'})
    queue_clock.validate_lease(c,row)
    return row

@router.post('/internal/jobs/{job_id}/heartbeat')
def heartbeat(job_id:str,body:Lease,request:Request):
    with db(request) as c:
        row=validate_lease(c,job_id,body)
        queue_clock.renew_lease(c,row,seconds=LEASE_SECONDS)
        c.execute('UPDATE jobs SET lease_until=?,updated_at=? WHERE id=?',(time.time()+LEASE_SECONDS,now(),job_id))
        c.execute('INSERT INTO worker_presence VALUES(?,?) ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen',(body.worker_id,time.time()))
        return {'cancel_requested':bool(row['cancel_requested'])}

@router.post('/internal/jobs/{job_id}/complete')
def complete(job_id:str,body:Completion,request:Request):
    # Publisher uses the same process write coordinator; no open transaction before publish.
    with db(request) as c:
        row=validate_lease(c,job_id,body)
        if body.document_diagnostic is not None:
            if row['kind'] not in ('document_parse','document_translate') or not body.error or not body.error.strip() or body.result is not None:
                raise HTTPException(422,{'code':'DOCUMENT_DIAGNOSTIC_CONTEXT','message':'仅文档任务的失败完成可附检查点诊断'})
            unit=body.document_diagnostic.unit_key
            if unit and unit.startswith('translation:') != (row['kind']=='document_translate'):
                raise HTTPException(422,{'code':'DOCUMENT_DIAGNOSTIC_CONTEXT','message':'诊断单元与文档任务类型不一致'})
        if row['cancel_requested']:
            state='CANCELLED'; result=None;error=None
        elif body.error:
            state='FAILED';result=None;error=body.error
        elif body.result is None:
            raise HTTPException(422,'成功任务必须提供结果')
        else:
            state='SUCCEEDED';result=body.result;error=None
            publisher=publishers.get(row['kind'])
            if publisher:
                try:published = publisher(json.loads(row['payload']),result,request.app.state.var_dir)
                except HTTPException as exc:
                    if not isinstance(exc.detail,dict) or exc.detail.get('code')!='DATASET_REVOKED':raise
                    state='FAILED';result=None;error='DATASET_REVOKED: 计算结束前数据已撤回，拒绝发布；历史报告保留';published=None
                if row['kind'] in ('document_parse', 'document_translate', 'document_download') and isinstance(published, dict) and published.get('publication_ref'):
                    from .artifact_publication import bind_after_commit
                    bind_after_commit(request.app.state.var_dir, published['publication_ref']['publication_id'])
            if row['kind']=='literature_search' and result.get('status')!='COMPLETED':
                state='FAILED';error='检索范围未全部完成：'+str(result.get('status','UNKNOWN'))+'；部分结果与游标已保留'
        if result is not None:
            from .response_payloads import stage_payload
            from .artifact_publication import bind_after_commit
            result,reference=stage_payload(request.app.state.var_dir,'job_result',job_id,{'result':result})
            bind_after_commit(request.app.state.var_dir,reference['publication_id'])
        if row['kind']=='model_train':
            from .budgets import finish_training
            finish_training(c,job_id,state,row['attempt'],body.actual_wall_seconds)
        # API accepted a valid worker lease above and holds the write transaction
        # throughout publication. No concurrent claim can replace its fence. Check
        # clock health again without extending or resurrecting the worker lease.
        queue_clock.check(c)
        c.execute('UPDATE jobs SET status=?,result=?,error=?,lease_until=NULL,updated_at=? WHERE id=?',(state,json.dumps(result,ensure_ascii=False) if result is not None else None,error,now(),job_id))
        from .walkforward_research import record_governance_job_terminal
        record_governance_job_terminal(request.app.state.var_dir,job_id)
        from .research_campaign import record_job_state
        record_job_state(c,request.app.state.var_dir,job_id)
        event(c,job_id,state,{'fence':body.fence})
        if body.document_diagnostic is not None:
            event(c,job_id,'DOCUMENT_STORAGE_DIAGNOSTIC',{'attempt':row['attempt'],'fence':body.fence,
                'diagnostic':body.document_diagnostic.model_dump()})
        if row['kind']=='research_batch':
            from .research_failures import record_terminal
            record_terminal(c,request.app.state.var_dir,job_id)
    return get_job(job_id,request)
