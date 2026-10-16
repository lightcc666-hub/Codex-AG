"""Auditable local queue recovery; never infer stopped execution from lease expiry."""
from __future__ import annotations
import json,os,hashlib
from pathlib import Path
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from .core import database,db,digest,now,uid
router=APIRouter()

def fail(code,message,status=409):raise HTTPException(status,{'code':code,'message':message})
def init_db(var_dir):
    with database(var_dir) as c:
        c.execute('CREATE TABLE IF NOT EXISTS training_process_bindings(job_id TEXT NOT NULL,attempt INTEGER NOT NULL,fence INTEGER NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL,PRIMARY KEY(job_id,attempt))')
        c.execute('CREATE TABLE IF NOT EXISTS training_reconciliations(job_id TEXT PRIMARY KEY,payload TEXT NOT NULL,sha256 TEXT NOT NULL)')
        for table in ('training_process_bindings','training_reconciliations'):
            for verb in ('UPDATE','DELETE'):
                c.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{verb.lower()} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'immutable execution evidence'); END")

def execution_domain():
    # Same kernel boot, machine and PID namespace only. Other platforms stay unverified.
    try:
        machine=Path('/etc/machine-id').read_bytes().strip()
        boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        namespace=os.readlink('/proc/self/ns/pid')
        if not machine or not boot or not namespace:raise ValueError()
        return {'machine_sha256':hashlib.sha256(machine).hexdigest(),'boot_id':boot,'pid_namespace':namespace}
    except (OSError,ValueError):return None

def capture_process(c,var_dir,job,worker_id):
    import psutil
    value={'job_id':job['id'],'attempt':job['attempt'],'fence':job['fence'],'worker_id':worker_id,'captured_at':now(),'status':'UNVERIFIABLE','domain':execution_domain()}
    try:
        record=json.loads((Path(var_dir)/'processes.json').read_text())
        process_record=record['worker'];process=psutil.Process(process_record['pid'])
        if (record.get('worker_id')!=worker_id or type(process_record['pid']) is not int or
            process.create_time()!=process_record['created'] or process.status() in (psutil.STATUS_ZOMBIE,psutil.STATUS_DEAD,psutil.STATUS_STOPPED,psutil.STATUS_TRACING_STOP) or
            not process.is_running() or 'services.worker.main' not in process.cmdline() or not value['domain']):
            raise ValueError('unverified managed process')
        value.update(status='CAPTURED_MANAGED_PROCESS',process={'pid':process.pid,'created':process.create_time()})
    except (OSError,ValueError,KeyError,TypeError,psutil.Error):pass
    c.execute('INSERT INTO training_process_bindings VALUES(?,?,?,?,?)',(job['id'],job['attempt'],job['fence'],json.dumps(value),digest(value)))
    return value

def probe_process(binding):
    from scripts.manage import inspect_process
    if binding.get('status')!='CAPTURED_MANAGED_PROCESS' or not binding.get('domain') or binding['domain']!=execution_domain():
        return {'status':'UNVERIFIABLE_DOMAIN_OR_IDENTITY','stopped_confirmed':False}
    state=inspect_process(binding.get('process'))
    return {**state,'stopped_confirmed':state['status'] in ('DEAD','ZOMBIE','PID_REUSED'),'scope':'same-domain original managed process absence; no OS resource isolation'}

class Recovery(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_attempt:int=Field(ge=0,strict=True)
    expected_fence:int=Field(ge=0,strict=True)
    reason:str=Field(min_length=3,max_length=500)

def require_job(c,identifier,body):
    row=c.execute('SELECT * FROM jobs WHERE id=?',(identifier,)).fetchone()
    if not row or row['kind']!='model_train':fail('TRAINING_JOB_NOT_FOUND','本地训练任务不存在',404)
    if row['attempt']!=body.expected_attempt or row['fence']!=body.expected_fence:fail('TRAINING_RECOVERY_STALE','任务尝试或围栏已变化，请重新核对')
    return row

def never_started(c,row):
    return row['attempt']==0 and row['fence']==0 and row['worker'] is None and not c.execute("SELECT 1 FROM job_events WHERE job_id=? AND event='CLAIMED'",(row['id'],)).fetchone()

@router.get('/budgets/training/recovery')
def recovery_status(request:Request):
    with db(request) as c:
        rows=c.execute("SELECT j.id,j.status,j.attempt,j.fence,j.error,r.status AS resource_status FROM jobs j LEFT JOIN training_reservations r ON j.id=r.job_id WHERE j.kind='model_train' AND (r.status='OUTCOME_UNKNOWN' OR r.job_id IS NULL) ORDER BY j.created_at").fetchall()
        return {'items':[dict(x) for x in rows],'limitations':['没有历史进程身份时不能释放未知占用','回收不退还历史尝试，不把未知总费用写为零','未实施OS CPU/内存隔离']}

@router.post('/budgets/training/{job_id}/adopt')
def adopt(job_id:str,body:Recovery,request:Request):
    from .budgets import reserve_training
    from .models import training_limits,_source_identity
    from .jobs import event
    with db(request) as c:
        row=require_job(c,job_id,body)
        if row['status'] not in ('QUEUED','BUDGET_BLOCKED') or row['cancel_requested'] or not never_started(c,row):fail('TRAINING_ADOPTION_UNSAFE','只允许采用从未执行的旧任务；未知旧执行不能重置')
        if c.execute('SELECT 1 FROM training_reservations WHERE job_id=?',(job_id,)).fetchone():fail('TRAINING_ALREADY_RESERVED','任务已存在预算快照，请查询原任务')
        payload=json.loads(row['payload']);experiment=c.execute('SELECT metadata FROM model_experiments WHERE id=?',(payload.get('experiment_id'),)).fetchone()
        if not experiment:fail('TRAINING_EXPERIMENT_MISSING','原实验缺失，禁止自动重建')
        metadata=json.loads(experiment[0]);configuration=metadata.get('configuration_snapshot')
        if (metadata.get('job_id') not in (None,job_id) or metadata.get('environment')!=_source_identity() or
            not configuration or digest(configuration)!=metadata.get('configuration_snapshot_sha256') or digest(metadata['config'])!=metadata.get('config_sha256')):
            fail('TRAINING_ADOPTION_INCOMPATIBLE','原实验代码或配置不兼容；安全取消未启动旧任务，显式创建新实验，不改写历史')
        if metadata.get('budget_snapshot'):fail('TRAINING_ADOPTION_CONFLICT','实验已有预算证据，不可覆盖')
        holdout=c.execute('SELECT experiment_id FROM model_holdout_access WHERE id=?',(metadata.get('holdout',{}).get('access_id'),)).fetchone()
        if not holdout or holdout[0]!=payload['experiment_id']:
            fail('TRAINING_ADOPTION_INCOMPATIBLE','旧实验缺少原保留集访问预留；请安全取消并显式创建新实验')
        from .data_withdrawals import assert_dataset_active
        assert_dataset_active(request.app.state.var_dir,metadata['config']['dataset_id'])
        limits=training_limits(metadata);snapshot=reserve_training(c,job_id,payload['experiment_id'],limits)
        payload.update(training_limits=limits,budget_snapshot=snapshot)
        metadata.update(job_id=job_id,budget_snapshot=snapshot,status='QUEUED')
        c.execute("UPDATE jobs SET status='QUEUED',payload=?,error=NULL,updated_at=? WHERE id=?",(json.dumps(payload),now(),job_id))
        c.execute("UPDATE model_experiments SET status='QUEUED',metadata=? WHERE id=?",(json.dumps(metadata),payload['experiment_id']))
        event(c,job_id,'BUDGET_ADOPTED',{'reason':body.reason,'actor':getattr(request.state,'actor','unknown'),'adopted_at':now(),'snapshot_sha256':snapshot['sha256'],'historical_execution':False})
        return {'job_id':job_id,'status':'QUEUED','budget_snapshot':snapshot,'adoption_is_current_not_historical':True}

@router.post('/budgets/training/{job_id}/reconcile')
def reconcile(job_id:str,body:Recovery,request:Request):
    from .jobs import event
    with db(request) as c:
        job=require_job(c,job_id,body)
        old=c.execute('SELECT payload,sha256 FROM training_reconciliations WHERE job_id=?',(job_id,)).fetchone()
        if old:
            receipt=json.loads(old[0])
            if digest(receipt)!=old[1] or receipt['request']!=body.model_dump():fail('TRAINING_RECONCILIATION_CONFLICT','原核对证据不可改写')
            return receipt
        reserved=c.execute('SELECT * FROM training_reservations WHERE job_id=?',(job_id,)).fetchone()
        if not reserved or reserved['status']!='OUTCOME_UNKNOWN' or job['status'] not in ('FAILED','CANCELLED'):
            fail('TRAINING_NOT_RECONCILABLE','只可核对已停止领取且结果未知的训练尝试')
        row=c.execute('SELECT payload,sha256,fence FROM training_process_bindings WHERE job_id=? AND attempt=?',(job_id,job['attempt'])).fetchone()
        if not row or row['fence']!=job['fence']:fail('TRAINING_PROCESS_UNVERIFIABLE','没有原尝试的受信进程身份，保留占用')
        binding=json.loads(row['payload'])
        if digest(binding)!=row['sha256']:fail('TRAINING_PROCESS_INTEGRITY','原进程身份摘要异常，保留占用')
        probe=probe_process(binding)
        if not probe['stopped_confirmed']:fail('TRAINING_PROCESS_NOT_STOPPED','原进程未证实终止，保留占用：'+probe['status'])
        attempt=c.execute('SELECT status FROM training_attempts WHERE job_id=? AND attempt=?',(job_id,job['attempt'])).fetchone()
        if not attempt or attempt[0]!='OUTCOME_UNKNOWN':fail('TRAINING_RECOVERY_STALE','原尝试状态已变化')
        receipt={'id':uid('reconcile'),'job_id':job_id,'request':body.model_dump(),'binding_sha256':row['sha256'],'probe':probe,'actor':getattr(request.state,'actor','unknown'),'at':now(),'released':'CONCURRENCY_ONLY','attempts_refunded':0,'actual_wall_seconds':reserved['actual_wall_seconds'],'total_cost_status':'UNKNOWN'}
        c.execute('INSERT INTO training_reconciliations VALUES(?,?,?)',(job_id,json.dumps(receipt),digest(receipt)))
        c.execute("UPDATE training_attempts SET status='STOP_CONFIRMED' WHERE job_id=? AND attempt=?",(job_id,job['attempt']))
        c.execute("UPDATE training_reservations SET status='STOP_CONFIRMED' WHERE job_id=?",(job_id,))
        event(c,job_id,'RESOURCE_RECONCILED',{'receipt_id':receipt['id'],'attempts_refunded':0})
        return receipt
