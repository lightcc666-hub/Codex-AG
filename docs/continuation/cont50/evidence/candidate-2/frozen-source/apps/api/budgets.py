"""Exact, transactional budget reservation separate from provider capabilities."""
import json
from decimal import Decimal
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,Field
from .core import db,database,uid,now
from .versioning import current_version,require_version,advance_version
router=APIRouter()
CATEGORIES={'metadata','download','parse','translation','review','experiment','storage'}

def init_db(var_dir):
    with database(var_dir) as c:c.executescript('''CREATE TABLE IF NOT EXISTS budgets(category TEXT PRIMARY KEY,limit_cents INTEGER NOT NULL,spent_cents INTEGER NOT NULL DEFAULT 0,reserved_cents INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS budget_reservations(id TEXT PRIMARY KEY,category TEXT NOT NULL REFERENCES budgets(category),estimate_cents INTEGER NOT NULL,actual_cents INTEGER,status TEXT NOT NULL,created_at TEXT NOT NULL);
    ''')
    from .budget_policy import init_schema,effective
    with database(var_dir) as c:
        init_schema(c);effective(c,'training_resources')

def cents(value):
    if value*100!=(value*100).to_integral_value():raise HTTPException(422,'预算精度限两位小数')
    return int(value*100)

def money(value):return format(Decimal(value)/100,'.2f')

class Limit(BaseModel):
    category:str
    limit:Decimal=Field(ge=0,le=1000000,allow_inf_nan=False)
    expected_version:int|None=Field(default=None,ge=0,strict=True)

class Reservation(BaseModel):
    category:str
    estimate:Decimal=Field(gt=0,le=1000000,allow_inf_nan=False)

class Settlement(BaseModel):
    actual:Decimal|None=Field(default=None,ge=0,le=1000000,allow_inf_nan=False)

@router.get('/budgets')
def budgets(request:Request):
    from .budget_policy import effective
    with db(request) as c:
        items=[]
        for row in c.execute('SELECT * FROM budgets ORDER BY category'):
            policy=effective(c,'money',row['category'])
            items.append({'category':row['category'],'limit':money(row['limit_cents']),'spent':money(row['spent_cents']),'reserved':money(row['reserved_cents']),'available':money(row['limit_cents']-row['spent_cents']-row['reserved_cents']),'version':current_version(c,'budget:'+row['category']),'policy_version_id':policy['id'],'policy_sha256':policy['sha256'],'soft_threshold_reached':(row['spent_cents']+row['reserved_cents'])*100>=row['limit_cents']*policy['parsed']['soft_threshold_percent'],'hard_limit_reached':row['spent_cents']+row['reserved_cents']>=row['limit_cents']})
        return {'items':items}

@router.put('/budgets')
def set_limit(body:Limit,request:Request):
    if body.category not in CATEGORIES:raise HTTPException(422,'不支持的预算类别')
    limit=cents(body.limit)
    with db(request) as c:
        old=c.execute('SELECT * FROM budgets WHERE category=?',(body.category,)).fetchone()
        version=require_version(c,'budget:'+body.category,request,body.expected_version,{'category':body.category,'limit':money(old['limit_cents']) if old else '0.00'},{'category':body.category,'limit':money(limit)},'budget',allow_initial=old is None)
        if old and limit<old['spent_cents']+old['reserved_cents']:raise HTTPException(409,'预算不可低于已用和已预留金额')
        c.execute('INSERT INTO budgets(category,limit_cents) VALUES(?,?) ON CONFLICT(category) DO UPDATE SET limit_cents=excluded.limit_cents',(body.category,limit))
        from .budget_policy import publish_value
        publish_value(c,'money',body.category,{'limit':money(limit),'soft_threshold_percent':'80'},getattr(request.state,'actor','unknown'),'COMPATIBLE_DIRECT_CAS')
        advance_version(c,'budget:'+body.category,version)
    return budgets(request)

@router.post('/budget-reservations',status_code=201)
def reserve(body:Reservation,request:Request):
    estimate=cents(body.estimate)
    with db(request) as c:return reserve_amount(c,body.category,estimate,{'origin':'EXPLICIT_RESERVATION'})

@router.post('/budget-reservations/{reservation_id}/settle')
def settle(reservation_id:str,body:Settlement,request:Request):
    with db(request) as c:
        row=c.execute('SELECT * FROM budget_reservations WHERE id=?',(reservation_id,)).fetchone()
        if not row:raise HTTPException(404,'预算预留不存在')
        active=c.execute("SELECT id FROM jobs WHERE kind='document_translate' AND json_extract(payload,'$.budget_reservation_id')=? AND status IN ('QUEUED','RUNNING','CANCEL_REQUESTED')",(reservation_id,)).fetchone()
        if active:raise HTTPException(409,{'code':'BUDGET_IN_USE','message':'关联翻译任务尚未终止，禁止提前结算释放预留'})
        if row['status']=='SETTLED':
            if body.actual is None or cents(body.actual)!=row['actual_cents']:raise HTTPException(409,'已经结算，金额不可改写')
            return {'id':reservation_id,'status':'SETTLED','actual':money(row['actual_cents'])}
        if body.actual is None:return {'id':reservation_id,'status':'PENDING_COST','actual':None,'reserved':money(row['estimate_cents'])}
        actual=cents(body.actual)
        if actual>row['estimate_cents']:raise HTTPException(409,'实际费用超出预留上限，需要单独核对补足；保留预留')
        c.execute('UPDATE budgets SET reserved_cents=reserved_cents-?,spent_cents=spent_cents+? WHERE category=?',(row['estimate_cents'],actual,row['category']))
        c.execute("UPDATE budget_reservations SET status='SETTLED',actual_cents=? WHERE id=?",(actual,reservation_id))
    return {'id':reservation_id,'status':'SETTLED','actual':money(actual)}


def reserve_amount(c,category,estimate_cents,context=None):
    from .budget_policy import effective
    if category not in CATEGORIES or type(estimate_cents)!=int or estimate_cents<=0:raise HTTPException(422,{'code':'BUDGET_ESTIMATE','message':'预计费用必须为正整数分'})
    row=c.execute('SELECT * FROM budgets WHERE category=?',(category,)).fetchone()
    if not row or row['limit_cents']-row['spent_cents']-row['reserved_cents']<estimate_cents:raise HTTPException(409,{'code':'BUDGET_EXHAUSTED','message':'预算不足或未配置，不能开始调用'})
    policy=effective(c,'money',category)
    if int(Decimal(policy['parsed']['limit'])*100)!=row['limit_cents']:raise HTTPException(409,{'code':'BUDGET_INTEGRITY','message':'有效预算版本与余额限额不一致'})
    identifier=uid('reserve')
    snapshot={'id':identifier,'category':category,'estimate':money(estimate_cents),'actual':None,'actual_status':'UNKNOWN','budget_version_id':policy['id'],'budget_sha256':policy['sha256'],'limit':money(row['limit_cents']),'spent_before':money(row['spent_cents']),'reserved_before':money(row['reserved_cents']),'currency':'CNY','created_at':now(),'context':context or {}}
    from .core import digest
    checksum=digest(snapshot)
    c.execute('UPDATE budgets SET reserved_cents=reserved_cents+? WHERE category=?',(estimate_cents,category))
    c.execute('INSERT INTO budget_reservations VALUES(?,?,?,?,?,?)',(identifier,category,estimate_cents,None,'RESERVED',snapshot['created_at']))
    c.execute('INSERT INTO budget_reservation_snapshots VALUES(?,?,?)',(identifier,json.dumps(snapshot,ensure_ascii=False),checksum))
    return {**snapshot,'sha256':checksum,'status':'RESERVED'}


def reserve_training(c,job_id,experiment_id,limits):
    from .budget_policy import effective,resource_counts,fail
    from .core import digest
    old=c.execute('SELECT snapshot,sha256 FROM training_reservations WHERE job_id=?',(job_id,)).fetchone()
    if old:
        snapshot=json.loads(old[0])
        if digest(snapshot)!=old[1] or snapshot['experiment_id']!=experiment_id or snapshot['limits']!={k:limits[k] for k in ('max_rows','max_seconds','max_candidates')} or any(snapshot.get(k)!=limits.get(k) for k in ('configuration_version_id','configuration_sha256')):fail('TRAINING_RESERVATION_CONFLICT','原任务预算快照不一致',409)
        return {**snapshot,'sha256':old[1]}
    policy=effective(c,'training_resources');settings=policy['parsed'];counts=resource_counts(c)
    for field in ('max_rows','max_seconds','max_candidates'):
        if type(limits.get(field))!=int or not 1<=limits[field]<=settings[field]:fail('TRAINING_LIMIT_EXCEEDED','任务资源限额超过当前项目策略',409)
    if counts['attempts_used']+counts['unstarted_reserved']>=settings['max_total_attempts'] or counts['active_reserved']>=settings['max_concurrent']:fail('TRAINING_BUDGET_EXHAUSTED','项目尝试或并发预留已达上限，不能拆分任务绕过',409)
    snapshot={'id':job_id,'job_id':job_id,'experiment_id':experiment_id,'limits':{k:limits[k] for k in ('max_rows','max_seconds','max_candidates')},'configuration_version_id':limits.get('configuration_version_id'),'configuration_sha256':limits.get('configuration_sha256'),'policy_version_id':policy['id'],'policy_sha256':policy['sha256'],'policy_limits':settings,'cost_basis':{'kind':'LOCAL_NO_EXTERNAL_CALLS','external_api_cost_cny':'0.00','total_cost_status':'UNKNOWN'},'created_at':now()}
    checksum=digest(snapshot)
    c.execute('INSERT INTO training_reservations VALUES(?,?,?,?,?)',(job_id,json.dumps(snapshot,ensure_ascii=False),checksum,'RESERVED',None))
    return {**snapshot,'sha256':checksum}


def verify_training_snapshot(var_dir,snapshot):
    import sqlite3
    from pathlib import Path
    from .core import digest
    from .budget_policy import fail
    if not isinstance(snapshot,dict):fail('TRAINING_SNAPSHOT_MISSING','任务缺少资源预算快照',409)
    with sqlite3.connect((Path(var_dir).resolve()/'business.sqlite').as_uri()+'?mode=ro',uri=True) as c:
        row=c.execute('SELECT snapshot,sha256,status FROM training_reservations WHERE job_id=?',(snapshot.get('job_id'),)).fetchone()
        if row:
            from .budget_policy import read_version
            frozen=json.loads(row[0]);policy=read_version(c,frozen['policy_version_id'])
            if policy['sha256']!=frozen['policy_sha256'] or policy['parsed']!=frozen['policy_limits']:fail('TRAINING_SNAPSHOT_INTEGRITY','任务预算策略引用不匹配',409)
    if not row or digest(json.loads(row[0]))!=row[1] or snapshot!={**json.loads(row[0]),'sha256':row[1]}:fail('TRAINING_SNAPSHOT_INTEGRITY','任务资源预算快照不匹配',409)
    return snapshot


def claim_training(c,job_id,next_attempt):
    from .budget_policy import effective,resource_counts,fail
    row=c.execute('SELECT * FROM training_reservations WHERE job_id=?',(job_id,)).fetchone()
    if row is None:fail('TRAINING_RESERVATION_MISSING','模型任务缺少资源预算预留，禁止执行或结算',409)
    same=c.execute('SELECT status FROM training_attempts WHERE job_id=? AND attempt=?',(job_id,next_attempt)).fetchone()
    if same:
        if same[0]=='RUNNING':return json.loads(row['snapshot'])
        fail('TRAINING_ATTEMPT_REUSED','不能重用已结束或未知结果的尝试',409)
    unknown=c.execute("SELECT 1 FROM training_attempts WHERE job_id=? AND status IN ('RUNNING','OUTCOME_UNKNOWN')",(job_id,)).fetchone()
    if unknown:fail('TRAINING_OUTCOME_UNKNOWN','旧尝试尚未确认终止，保留并发资源；请核对原工作进程，禁止盲目重试',409)
    settings=effective(c,'training_resources')['parsed'];counts=resource_counts(c)
    first=c.execute('SELECT COUNT(*) FROM training_attempts WHERE job_id=?',(job_id,)).fetchone()[0]==0
    if counts['attempts_used']+counts['unstarted_reserved']-(1 if first else 0)>=settings['max_total_attempts']:fail('TRAINING_BUDGET_EXHAUSTED','项目尝试总额耗尽',409)
    if row['status'] not in ('RESERVED','RETRY_PENDING','RUNNING') or counts['active_reserved']>settings['max_concurrent']:fail('TRAINING_BUDGET_EXHAUSTED','任务没有有效并发预留',409)
    if type(next_attempt)!=int or next_attempt!=c.execute('SELECT COUNT(*) FROM training_attempts WHERE job_id=?',(job_id,)).fetchone()[0]+1:fail('TRAINING_ATTEMPT','尝试号无效')
    c.execute('INSERT INTO training_attempts VALUES(?,?,?,?,?)',(job_id,next_attempt,'RUNNING',now(),None))
    c.execute("UPDATE training_reservations SET status='RUNNING' WHERE job_id=?",(job_id,))
    return json.loads(row['snapshot'])


def finish_training(c,job_id,state,attempt,actual_wall_seconds=None):
    import math
    from .budget_policy import fail
    row=c.execute('SELECT * FROM training_reservations WHERE job_id=?',(job_id,)).fetchone()
    if row is None:fail('TRAINING_RESERVATION_MISSING','模型任务缺少资源预算预留，禁止执行或结算',409)
    if actual_wall_seconds is not None and (type(actual_wall_seconds) not in (float,int) or not math.isfinite(actual_wall_seconds) or actual_wall_seconds<0):fail('TRAINING_ACTUAL','实际耗时无效')
    if state=='OUTCOME_UNKNOWN':
        c.execute("UPDATE training_attempts SET status='OUTCOME_UNKNOWN' WHERE job_id=? AND attempt=? AND status='RUNNING'",(job_id,attempt))
        c.execute("UPDATE training_reservations SET status='OUTCOME_UNKNOWN' WHERE job_id=? AND status IN ('RUNNING','RESERVED')",(job_id,));return
    if state not in ('SUCCEEDED','FAILED','CANCELLED'):fail('TRAINING_STATE','预算结算需要明确终态')
    if row['status'] in ('SUCCEEDED','FAILED','CANCELLED'):
        if row['status']!=state or (actual_wall_seconds is not None and actual_wall_seconds!=row['actual_wall_seconds']):fail('TRAINING_SETTLEMENT_CONFLICT','任务结算状态不可改写',409)
        return
    if row['status']=='OUTCOME_UNKNOWN':fail('TRAINING_OUTCOME_UNKNOWN','未知尝试不能自动释放预留',409)
    if attempt==0:
        if state!='CANCELLED' or c.execute('SELECT 1 FROM training_attempts WHERE job_id=?',(job_id,)).fetchone():fail('TRAINING_SETTLEMENT_CONFLICT','已开始的尝试不能按未启动取消释放',409)
    else:
        running=c.execute("SELECT status FROM training_attempts WHERE job_id=? AND attempt=?",(job_id,attempt)).fetchone()
        if not running or running[0]!='RUNNING':fail('TRAINING_SETTLEMENT_CONFLICT','结算必须对应已登记活动尝试',409)
        c.execute("UPDATE training_attempts SET status='FINISHED',actual_wall_seconds=? WHERE job_id=? AND attempt=?",(actual_wall_seconds,job_id,attempt))
    c.execute('UPDATE training_reservations SET status=?,actual_wall_seconds=? WHERE job_id=?',(state,actual_wall_seconds,job_id))

@router.get('/budget-reservations')
def reservation_list(request:Request):
    from .core import digest
    with db(request) as c:
        items=[]
        for row in c.execute('SELECT * FROM budget_reservations ORDER BY created_at DESC,id'):
            record=c.execute('SELECT payload,sha256 FROM budget_reservation_snapshots WHERE id=?',(row['id'],)).fetchone()
            snapshot=None
            if record:
                value=json.loads(record[0])
                if digest(value)!=record[1]:raise HTTPException(409,{'code':'BUDGET_SNAPSHOT_INTEGRITY','message':'预算预留快照摘要异常'})
                snapshot={**value,'sha256':record[1]}
            items.append({'id':row['id'],'category':row['category'],'estimate':money(row['estimate_cents']),'actual':money(row['actual_cents']) if row['actual_cents'] is not None else None,'actual_status':'KNOWN' if row['actual_cents'] is not None else 'UNKNOWN','status':row['status'],'snapshot':snapshot,'snapshot_status':'FROZEN' if snapshot else 'LEGACY_UNSNAPSHOTTED'})
        return {'items':items}


from .budget_policy import router as policy_router
router.include_router(policy_router)
