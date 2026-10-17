"""Immutable budget settings, reviewed drafts, and current effective pointers."""
import json,re
from decimal import Decimal
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,ConfigDict,Field,StrictStr
from typing import Literal
from .core import database,db,digest,now,uid
from .versioning import current_version,require_version,advance_version
router=APIRouter()
CATEGORIES={'metadata','download','parse','translation','review','experiment','storage'}
TRAINING={'max_total_attempts':100,'max_concurrent':2,'max_seconds':30,'max_rows':20000,'max_candidates':8}

def fail(code,msg,status=422):raise HTTPException(status,{'code':code,'message':msg})
def key(kind,category=None):return 'training_resources' if kind=='training_resources' else 'money:'+str(category)
def init_schema(c):
    for sql in [
      'CREATE TABLE IF NOT EXISTS budget_policy_drafts(id TEXT PRIMARY KEY,payload TEXT NOT NULL)',
      'CREATE TABLE IF NOT EXISTS budget_policy_versions(id TEXT PRIMARY KEY,payload TEXT NOT NULL,sha256 TEXT NOT NULL)',
      'CREATE TABLE IF NOT EXISTS budget_policy_effective(scope TEXT PRIMARY KEY,version_id TEXT NOT NULL)',
      'CREATE TABLE IF NOT EXISTS budget_reservation_snapshots(id TEXT PRIMARY KEY,payload TEXT NOT NULL,sha256 TEXT NOT NULL)',
      'CREATE TABLE IF NOT EXISTS training_reservations(job_id TEXT PRIMARY KEY,snapshot TEXT NOT NULL,sha256 TEXT NOT NULL,status TEXT NOT NULL,actual_wall_seconds REAL)',
      'CREATE TABLE IF NOT EXISTS training_attempts(job_id TEXT NOT NULL,attempt INTEGER NOT NULL,status TEXT NOT NULL,started_at TEXT NOT NULL,actual_wall_seconds REAL,PRIMARY KEY(job_id,attempt))',
    ]:c.execute(sql)
    c.execute("CREATE TRIGGER IF NOT EXISTS training_snapshot_no_update BEFORE UPDATE OF snapshot,sha256,job_id ON training_reservations BEGIN SELECT RAISE(ABORT,'immutable training snapshot'); END")
    c.execute("CREATE TRIGGER IF NOT EXISTS training_reservations_no_delete BEFORE DELETE ON training_reservations BEGIN SELECT RAISE(ABORT,'training ledger cannot reset'); END")
    c.execute("CREATE TRIGGER IF NOT EXISTS training_attempts_no_delete BEFORE DELETE ON training_attempts BEGIN SELECT RAISE(ABORT,'attempt history cannot reset'); END")
    for table in ('budget_policy_versions','budget_reservation_snapshots'):
        for verb in ('UPDATE','DELETE'):
            c.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{verb.lower()} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'immutable budget evidence'); END")

def parse(kind,raw):
    expected=set(TRAINING) if kind=='training_resources' else {'limit','soft_threshold_percent'}
    if set(raw)!=expected or any(not isinstance(v,str) or not v.strip() or len(v)>40 for v in raw.values()):fail('BUDGET_FIELDS','预算字段必须完整且为非空原始文本')
    if kind=='training_resources':
        if any(not re.fullmatch('[0-9]{1,8}',v) for v in raw.values()):fail('BUDGET_INTEGER','资源预算必须为明确的正整数')
        result={k:int(v) for k,v in raw.items()}
        maxima={'max_total_attempts':1000000,'max_concurrent':16,'max_seconds':30,'max_rows':20000,'max_candidates':8}
        if any(not 1<=result[k]<=maxima[k] for k in result) or result['max_concurrent']>result['max_total_attempts']:fail('BUDGET_RANGE','资源预算超出本地研究安全范围或并发大于总尝试数')
        return result
    if not re.fullmatch(r'(0|[1-9][0-9]{0,6})(\.[0-9]{1,2})?',raw['limit']):fail('BUDGET_MONEY','限额必须为非负人民币金额，最多两位小数')
    amount=Decimal(raw['limit'])
    if amount>1000000 or not re.fullmatch(r'[0-9]{1,3}',raw['soft_threshold_percent']) or not 1<=int(raw['soft_threshold_percent'])<=100:fail('BUDGET_RANGE','金额或软阈值超出范围')
    return {'limit':format(amount,'.2f'),'soft_threshold_percent':int(raw['soft_threshold_percent'])}

def read_version(c,identifier):
    row=c.execute('SELECT payload,sha256 FROM budget_policy_versions WHERE id=?',(identifier,)).fetchone()
    if not row:fail('BUDGET_VERSION_NOT_FOUND','预算版本不存在',404)
    value=json.loads(row[0])
    if value.get('schema_version')!='budget-policy-v1' or value.get('kind') not in ('money','training_resources') or value.get('scope')!=key(value['kind'],value.get('category')):
        fail('BUDGET_SCHEMA_UNSUPPORTED','预算配置模式或作用域不兼容，请选择兼容历史版本',409)
    if digest(value)!=row[1] or parse(value['kind'],value['raw_input'])!=value['parsed']:fail('BUDGET_INTEGRITY','预算版本摘要或解析值不符',409)
    return {**value,'sha256':row[1]}

def publish_value(c,kind,category,raw,actor,origin,base=None):
    value={'id':uid('bpv'),'kind':kind,'category':category if kind=='money' else None,'raw_input':raw,'parsed':parse(kind,raw),'scope':key(kind,category),'currency':'CNY' if kind=='money' else None,'published_at':now(),'published_by':actor,'origin':origin,'base_version_id':base,'schema_version':'budget-policy-v1'}
    checksum=digest(value);c.execute('INSERT INTO budget_policy_versions VALUES(?,?,?)',(value['id'],json.dumps(value,ensure_ascii=False),checksum))
    c.execute('INSERT INTO budget_policy_effective VALUES(?,?) ON CONFLICT(scope) DO UPDATE SET version_id=excluded.version_id',(key(kind,category),value['id']))
    return {**value,'sha256':checksum}

def effective(c,kind,category=None):
    row=c.execute('SELECT version_id FROM budget_policy_effective WHERE scope=?',(key(kind,category),)).fetchone()
    if row:return read_version(c,row[0])
    if kind=='training_resources':return publish_value(c,kind,None,{k:str(v) for k,v in TRAINING.items()},'system','SHIPPED_LOCAL_RESEARCH_POLICY_NOT_PRODUCTION_APPROVAL')
    budget=c.execute('SELECT limit_cents FROM budgets WHERE category=?',(category,)).fetchone()
    if not budget:fail('BUDGET_UNCONFIGURED','预算尚未配置',409)
    return publish_value(c,kind,category,{'limit':format(Decimal(budget[0])/100,'.2f'),'soft_threshold_percent':'80'},'system','CURRENT_LEGACY_LIMIT_ADOPTION')

def resource_counts(c):
    legacy=c.execute("SELECT COALESCE(SUM(j.attempt),0),COALESCE(SUM(CASE WHEN j.attempt>0 AND j.status NOT IN ('SUCCEEDED','CANCELLED') THEN 1 ELSE 0 END),0) FROM jobs j LEFT JOIN training_reservations r ON j.id=r.job_id WHERE j.kind='model_train' AND r.job_id IS NULL").fetchone()
    return {'attempts_used':c.execute('SELECT COUNT(*) FROM training_attempts').fetchone()[0]+legacy[0],
      'unstarted_reserved':c.execute("SELECT COUNT(*) FROM training_reservations r WHERE status='RESERVED' AND NOT EXISTS(SELECT 1 FROM training_attempts a WHERE a.job_id=r.job_id)").fetchone()[0],
      'active_reserved':c.execute("SELECT COUNT(*) FROM training_reservations WHERE status IN ('RESERVED','RUNNING','RETRY_PENDING','OUTCOME_UNKNOWN')").fetchone()[0]+legacy[1]}

def balances(c,kind,category):
    if kind=='training_resources':return resource_counts(c)
    row=c.execute('SELECT spent_cents,reserved_cents FROM budgets WHERE category=?',(category,)).fetchone()
    return {'spent':format(Decimal(row[0] if row else 0)/100,'.2f'),'reserved':format(Decimal(row[1] if row else 0)/100,'.2f')}

class Draft(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(min_length=1,max_length=120)
    kind:Literal['money','training_resources']='money'
    category:str|None=None
    raw_input:dict[str,StrictStr]|None=None
    base_version_id:str|None=None
class Edit(Draft):expected_version:int=Field(ge=0,strict=True)
class Publish(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_version:int=Field(ge=0,strict=True)
    expected_effective_version:int=Field(ge=0,strict=True)
    preview_sha256:str=Field(pattern='^[a-f0-9]{64}$')

def payload(c,body):
    base=read_version(c,body.base_version_id) if body.base_version_id else None
    kind=base['kind'] if base else body.kind;category=base['category'] if base else body.category
    if kind=='money' and category not in CATEGORIES:fail('BUDGET_CATEGORY','不支持的预算类别')
    raw=body.raw_input if body.raw_input is not None else base['raw_input'] if base else None
    if raw is None:fail('BUDGET_INPUT_REQUIRED','需要完整原始参数或明确历史版本')
    return {'name':body.name,'kind':kind,'category':category,'raw_input':raw,'parsed':parse(kind,raw),'base_version_id':body.base_version_id}

def read_draft(c,identifier):
    row=c.execute('SELECT payload FROM budget_policy_drafts WHERE id=?',(identifier,)).fetchone()
    if not row:fail('BUDGET_DRAFT_NOT_FOUND','预算草稿不存在',404)
    return {**json.loads(row[0]),'version':current_version(c,'budget-draft:'+identifier)}
def scope_version(c,draft):return current_version(c,'budget:'+draft['category'] if draft['kind']=='money' else 'training-budget')
def preview(c,identifier):
    draft=read_draft(c,identifier);pointer=c.execute('SELECT version_id FROM budget_policy_effective WHERE scope=?',(key(draft['kind'],draft['category']),)).fetchone()
    previous=read_version(c,pointer[0])['parsed'] if pointer else None
    value={'draft':draft,'scope':key(draft['kind'],draft['category']),'effective_version':scope_version(c,draft),'balances':balances(c,draft['kind'],draft['category']),
      'diff':[{'field':k,'raw_input':draft['raw_input'][k],'parsed':v,'previous':previous.get(k) if previous else None,'changed':not previous or previous.get(k)!=v} for k,v in draft['parsed'].items()]}
    return {**value,'preview_sha256':digest(value)}
@router.get('/budgets/drafts')
def drafts(request:Request):
    with db(request) as c:return {'items':[read_draft(c,r[0]) for r in c.execute('SELECT id FROM budget_policy_drafts ORDER BY rowid DESC')]}
@router.post('/budgets/drafts',status_code=201)
def create(body:Draft,request:Request):
    with db(request) as c:
        identifier=uid('bpd');value={**payload(c,body),'id':identifier,'created_at':now()}
        current_version(c,'budget-draft:'+identifier)
        c.execute('INSERT INTO budget_policy_drafts VALUES(?,?)',(identifier,json.dumps(value,ensure_ascii=False)));advance_version(c,'budget-draft:'+identifier,0)
        return read_draft(c,identifier)
@router.get('/budgets/drafts/{identifier}')
def detail(identifier:str,request:Request):
    with db(request) as c:return read_draft(c,identifier)
@router.put('/budgets/drafts/{identifier}')
def edit(identifier:str,body:Edit,request:Request):
    with db(request) as c:
        old=read_draft(c,identifier);v=require_version(c,'budget-draft:'+identifier,request,body.expected_version,old['raw_input'],body.raw_input or {},'budget_draft')
        value={**payload(c,body),'id':identifier,'created_at':old['created_at'],'updated_at':now()}
        c.execute('UPDATE budget_policy_drafts SET payload=? WHERE id=?',(json.dumps(value,ensure_ascii=False),identifier));advance_version(c,'budget-draft:'+identifier,v)
        return read_draft(c,identifier)
@router.get('/budgets/drafts/{identifier}/preview')
def review(identifier:str,request:Request):
    with db(request) as c:return preview(c,identifier)
@router.post('/budgets/drafts/{identifier}/publish',status_code=201)
def publish(identifier:str,body:Publish,request:Request):
    with db(request) as c:
        draft=read_draft(c,identifier);v=require_version(c,'budget-draft:'+identifier,request,body.expected_version,draft['raw_input'],{},'budget_draft')
        if scope_version(c,draft)!=body.expected_effective_version:fail('VERSION_CONFLICT','当前有效预算已变化，请刷新预览',409)
        if preview(c,identifier)['preview_sha256']!=body.preview_sha256:fail('BUDGET_PREVIEW_STALE','草稿或预算用量已变化，请重新预览',409)
        parsed=parse(draft['kind'],draft['raw_input']);totals=balances(c,draft['kind'],draft['category'])
        if draft['kind']=='money':
            limit=int(Decimal(parsed['limit'])*100)
            if Decimal(parsed['limit'])<Decimal(totals['spent'])+Decimal(totals['reserved']):fail('BUDGET_BELOW_COMMITTED','限额不能低于已用与预留',409)
            c.execute('INSERT INTO budgets(category,limit_cents) VALUES(?,?) ON CONFLICT(category) DO UPDATE SET limit_cents=excluded.limit_cents',(draft['category'],limit))
            scope='budget:'+draft['category']
        else:
            if parsed['max_total_attempts']<totals['attempts_used']+totals['unstarted_reserved'] or parsed['max_concurrent']<totals['active_reserved']:fail('BUDGET_BELOW_COMMITTED','资源限额不能低于已用或预留',409)
            scope='training-budget'
        version=publish_value(c,draft['kind'],draft['category'],draft['raw_input'],getattr(request.state,'actor','unknown'),'REVIEWED_DRAFT',draft['base_version_id'])
        advance_version(c,scope,body.expected_effective_version);advance_version(c,'budget-draft:'+identifier,v)
        return version
@router.get('/budgets/versions')
def versions(request:Request):
    with db(request) as c:return {'items':[read_version(c,r[0]) for r in c.execute('SELECT id FROM budget_policy_versions ORDER BY rowid DESC')]}
@router.get('/budgets/versions/{identifier}')
def version(identifier:str,request:Request):
    with db(request) as c:return read_version(c,identifier)
@router.get('/budgets/training')
def training(request:Request):
    with db(request) as c:return {'effective':effective(c,'training_resources'),'version':current_version(c,'training-budget'),'usage':resource_counts(c),'scope':'local_project_training','limitations':['不等同CPU/内存/磁盘硬隔离','不包含生产或外部服务许可']}
