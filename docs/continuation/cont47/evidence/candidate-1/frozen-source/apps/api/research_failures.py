"""Verified local sample failures and bounded explicit reevaluation; never promotion."""
from __future__ import annotations
import json
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from .core import database, db, digest, now
from . import research_batches as batches
from .data import get_dataset_manifest, load_rows

router = APIRouter()
CONFIRMATION = 'APPROVE_ONE_NEW_EVALUATION_KEEP_HISTORY'
FAMILY_LIMIT = 32
REASON = 'RESEARCH_SAMPLE_INSUFFICIENT'
TABLES = {
 'research_failure_records':'id TEXT PRIMARY KEY,batch_id TEXT NOT NULL UNIQUE,family TEXT NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL',
 'research_failure_approvals':'id TEXT PRIMARY KEY,batch_id TEXT NOT NULL,request_key TEXT NOT NULL UNIQUE,request_sha256 TEXT NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL',
 'research_failure_consumptions':'batch_id TEXT PRIMARY KEY,approval_id TEXT NOT NULL UNIQUE,job_id TEXT NOT NULL UNIQUE,payload TEXT NOT NULL,sha256 TEXT NOT NULL',
}


def fail(code, message):
    raise HTTPException(409, {'code':code,'message':message})


def apply_schema(c):
    names={r[0] for r in c.execute('SELECT name FROM sqlite_master')}
    if any(table in names or table+'_update' in names or table+'_delete' in names for table in TABLES):
        return validate_schema(c)
    for table, columns in TABLES.items():
        c.execute(f'CREATE TABLE IF NOT EXISTS {table}({columns})')
        for verb in ('UPDATE','DELETE'):
            c.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_{verb.lower()} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'research failure history immutable'); END")


def validate_schema(c):
    for table, columns in TABLES.items():
        expected='CREATE TABLE '+table+'('+columns+')'
        row=c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone()
        normalize=lambda v: ''.join(v.replace('IF NOT EXISTS ','').split()).lower()
        if not row or normalize(row[0])!=normalize(expected):fail('RESEARCH_FAILURE_SCHEMA','失败知识结构缺失或不匹配')
        for verb in ('UPDATE','DELETE'):
            name=table+'_'+verb.lower()
            sql=f"CREATE TRIGGER {name} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'research failure history immutable'); END"
            row=c.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?",(name,)).fetchone()
            if not row or normalize(row[0])!=normalize(sql):fail('RESEARCH_FAILURE_SCHEMA','不可变触发器缺失或不匹配')
    return {'status':'VALID'}


SCHEMA_MARKER = 'research_failure_schema_initialized'
SCHEMA_MARKER_VALUE = 'research-failures-v1'


def init_db(var):
    with database(var) as c:
        version=c.execute('PRAGMA user_version').fetchone()[0]
        marker=c.execute('SELECT value FROM settings WHERE key=?',(SCHEMA_MARKER,)).fetchone()
        if marker and marker['value']!=SCHEMA_MARKER_VALUE:
            fail('RESEARCH_FAILURE_SCHEMA','失败知识初始化标记不匹配')
        if version!=0 or marker:
            validate_schema(c)
        else:
            # Only an unmarked legacy bootstrap may create the complete schema.
            # Existing partial objects are rejected by apply_schema. Persist the
            # marker in the same transaction so total table loss is detectable.
            apply_schema(c)
            c.execute('INSERT INTO settings(key,value) VALUES(?,?)',(SCHEMA_MARKER,SCHEMA_MARKER_VALUE))


def _decode(row):
    value=json.loads(row['payload'])
    if digest(value)!=row['sha256']:fail('RESEARCH_FAILURE_INTEGRITY','失败知识摘要不一致')
    return value


def _manifest(row):
    m=json.loads(row['manifest'])
    if digest(m)!=row['manifest_hash']:fail('RESEARCH_FAILURE_MANIFEST','批次清单损坏')
    return m


def _protocol(m):
    config={k:v for k,v in m['baseline_config'].items() if k not in ('name','dataset_id','configuration_version_id')}
    return {'component':m['component'],'config':config,'candidates':m['candidates'],
            'selection_fraction':m['selection_fraction'],'scope':m['evaluation_scope'],
            'comparison_method':m['comparison_method']}


def _family(m):
    return digest({'strategy':m['baseline_config']['strategy'],'component':m['component']})


def _evidence(c,var,m,*,current=True):
    if current:batches._assert_identity(m)
    meta=get_dataset_manifest(var,m['dataset_id'])
    if meta['sha256']!=m['data_hash']:fail('RESEARCH_FAILURE_DATA_CHANGED','固定数据摘要变化')
    for r in c.execute('SELECT holdout_start,holdout_end FROM walkforward_registrations'):
        if meta['start_date']<=r['holdout_end'] and r['holdout_start']<=meta['end_date']:
            fail('RESEARCH_FAILURE_PROTECTED_DATA','永久保留集不能作为重新评价开发证据，即使已暴露')
    rows=load_rows(var,m['dataset_id'],include_revisions=True)
    # Share the caller transaction: rejected admission also rolls back this audit.
    # Deduplicate successful evidence reads; polling must not grow the access log.
    audit_scope='LOCAL_BATCH_FAILURE_EVIDENCE_REVIEW'
    seen=False
    for audit_row in c.execute("SELECT payload,sha256 FROM research_access_events ORDER BY sequence"):
        audit=json.loads(audit_row['payload'])
        if digest(audit)!=audit_row['sha256']:
            fail('RESEARCH_ACCESS_HISTORY_INTEGRITY','研究读取审计摘要异常')
        details=audit.get('details',{})
        if (audit.get('kind')=='DATA_READ' and audit.get('dataset_id')==m['dataset_id']
                and details.get('scope')==audit_scope and details.get('data_sha256')==meta['sha256']):
            seen=True
    if not seen:
        from .research_access import record_event
        record_event(var,'DATA_READ',dataset_id=m['dataset_id'],start_date=meta['start_date'],
                     end_date=meta['end_date'],actor='trusted_api_failure_review',
                     details={'scope':audit_scope,'data_sha256':meta['sha256']})
    if len(rows)>batches.MAX_ROWS:fail('RESEARCH_FAILURE_REVIEW_LIMIT','输入超过审查容量')
    dates=sorted({str(r['date']) for r in rows})
    if len(dates)>batches.MAX_DATES:fail('RESEARCH_FAILURE_REVIEW_LIMIT','日期超过审查容量')
    projected={}
    for r in rows:
        key=json.dumps([str(r['date']),r['symbol'],r.get('revision',1)],separators=(',',':'))
        if key in projected:fail('RESEARCH_FAILURE_DUPLICATE_ROW','重复行身份')
        projected[key]=digest({k:v for k,v in r.items() if k!='ingested_at'})
    count=int(len(dates)*m['selection_fraction']);minimum=max(3,m['baseline_config']['lookback']+2)
    return {'dataset_id':m['dataset_id'],'dataset_sha256':meta['sha256'],
            'reference_version_id':meta.get('reference_version_id'),
            'reference_sha256':meta.get('manifest',{}).get('reference_sha256'),
            'dates':dates,'rows':projected,'prefix_count':count,'minimum':minimum,
            'sufficient':count>=minimum and count<len(dates),'synthetic':meta['synthetic']}


def record_terminal(c,var,job_id):
    validate_schema(c)
    job=c.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
    if not job or job['kind']!='research_batch' or job['status']!='FAILED' :return None
    row=c.execute('SELECT * FROM research_batches WHERE job_id=?',(job_id,)).fetchone()
    if not row:return None
    old=c.execute('SELECT * FROM research_failure_records WHERE batch_id=?',(row['id'],)).fetchone()
    if old:return _decode(old)
    try:
        m=_manifest(row);family=_family(m);protocol=_protocol(m)
    except Exception:
        m=None;family='UNCLASSIFIED';protocol=None
    # The observed message is only a selector. Recompute the actual condition.
    evidence=None;verification_error=None
    try:
        if m is None:raise ValueError('MANIFEST_UNVERIFIABLE')
        if not (job['error'] or '').startswith(('ValueError: '+REASON+':',REASON+':')):raise ValueError('UNSUPPORTED_FAILURE_REASON')
        evidence=_evidence(c,var,m)
        if evidence['sufficient']:raise ValueError('FAILURE_CONDITION_NOT_REPRODUCED')
    except Exception as exc:
        evidence=None
        verification_error=(exc.detail.get('code') if isinstance(exc,HTTPException) and isinstance(exc.detail,dict) else type(exc).__name__)
    budget_row=c.execute('SELECT * FROM research_batch_budgets WHERE batch_id=?',(row['id'],)).fetchone()
    budget=dict(budget_row) if budget_row else None
    try:payload=json.loads(job['payload'])
    except Exception:payload={}
    if payload.get('batch_id')!=row['id'] or row['result'] is not None or budget is None:
        evidence=None;verification_error='RESEARCH_FAILURE_JOB_BINDING'
    value={'id':'failure_'+digest({'job':job_id,'manifest':row['manifest_hash']})[:32],
           'batch_id':row['id'],'family':family,'job_id':job_id,'attempt':job['attempt'],'fence':job['fence'],
           'reason_code':REASON if evidence else 'UNVERIFIED_BATCH_FAILURE','execution_status':'FAILED','research_conclusion':'INCONCLUSIVE',
           'stage':'PRE_BASELINE_SAMPLE_CHECK' if evidence else 'UNKNOWN','manifest_hash':row['manifest_hash'],'protocol':protocol,'evidence':evidence,
           'budget_snapshot':budget,'job_error':job['error'],'recorded_at':now(),
           'verification_error':verification_error,
           'authority':'API_VERIFIED_LOCAL_INPUT_PRECONDITION_NOT_STRATEGY_FAILURE' if evidence else 'UNVERIFIED'}
    c.execute('INSERT INTO research_failure_records VALUES(?,?,?,?,?)',(value['id'],row['id'],value['family'],json.dumps(value,ensure_ascii=False),digest(value)))
    return value


def _discover(c,var,family):
    rows=c.execute('SELECT * FROM research_batches ORDER BY id').fetchall()
    if len(rows)>10000:fail('RESEARCH_FAILURE_REVIEW_LIMIT','历史批次超过审查容量')
    used=0
    for row in rows:
        try:row_family=_family(_manifest(row))
        except Exception:row_family='UNCLASSIFIED'
        if row_family not in (family,'UNCLASSIFIED'):continue
        if row['job_id']:
            budget=c.execute('SELECT * FROM research_batch_budgets WHERE batch_id=?',(row['id'],)).fetchone()
            if not budget or budget['reserved_attempts']<0:fail('RESEARCH_FAILURE_BUDGET_INTEGRITY','家族预算缺失')
            used+=budget['reserved_attempts']
            record_terminal(c,var,row['job_id'])
    return used


def _review(c,var,row):
    validate_schema(c)
    m=_manifest(row);family=_family(m);used=_discover(c,var,family)
    records=[_decode(r) for r in c.execute("SELECT * FROM research_failure_records WHERE family IN (?, 'UNCLASSIFIED') ORDER BY id",(family,))]
    from .research_failure_revisions import family_reviews
    attributions=family_reviews(c,records)
    # Existing completed/failed batch remains readable, without treating it as a new run.
    blocked_reason=None
    try:current=_evidence(c,var,m)
    except Exception as exc:
        current=None
        blocked_reason=exc.detail.get('code') if isinstance(exc,HTTPException) and isinstance(exc.detail,dict) else 'RESEARCH_FAILURE_SOURCE_UNVERIFIABLE'
    deltas=[]
    for old in records:
        previous=old['evidence']
        if previous is None or current is None:
            deltas.append({'failure_id':old['id'],'eligible':False,'reason_code':'UNVERIFIED_HISTORY_REQUIRES_SEPARATE_REVIEW'})
            continue
        oldrow=c.execute('SELECT * FROM research_batches WHERE id=?',(old['batch_id'],)).fetchone()
        try:
            verified=bool(oldrow and oldrow['manifest_hash']==old['manifest_hash'] and _evidence(c,var,_manifest(oldrow))==previous)
        except Exception:
            verified=False
        if not verified:
            deltas.append({'failure_id':old['id'],'eligible':False,'reason_code':'RESEARCH_FAILURE_SOURCE_CHANGED'})
            continue
        same_protocol=old.get('protocol')==_protocol(m)
        same_reference=(previous['reference_version_id']==current['reference_version_id'] and previous['reference_sha256']==current['reference_sha256'] and previous['synthetic']==current['synthetic'])
        preserved=all(current['rows'].get(k)==v for k,v in previous['rows'].items())
        added=sorted(set(current['dates'])-set(previous['dates']))
        deltas.append({'failure_id':old['id'],'same_protocol':same_protocol,'same_reference':same_reference,'old_rows_preserved':preserved,
                       'added_dates':added,'eligible':same_protocol and same_reference and preserved and bool(added) and current['sufficient']})
    required=m['budgets']['max_candidates']
    eligible=bool(records) and all(d['eligible'] for d in deltas) and not attributions['disputed']
    if attributions['disputed']:
        blocked_reason='RESEARCH_FAILURE_ATTRIBUTION_DISPUTED'
    binding={'batch_id':row['id'],'manifest_hash':row['manifest_hash'],'family':family,
             'failures':{v['id']:digest(v) for v in records},'evidence':current,'family_used':used,'limit':FAMILY_LIMIT}
    # Preserve v35 approvals when no attribution has ever been appended. Once
    # a revision exists, bind every related current head, including base heads.
    if any(v['current_revision'] for v in attributions['views'].values()):
        binding['attribution_heads']=attributions['heads']
    approvals=[_decode(r) for r in c.execute('SELECT * FROM research_failure_approvals WHERE batch_id=? ORDER BY rowid',(row['id'],))]
    valid=approvals[-1] if approvals and approvals[-1]['binding_sha256']==digest(binding) else None
    return {'batch_id':row['id'],'family':family,'related_failures':records,'evidence_delta':deltas,
            'eligible':eligible,'approval':valid,'family_budget':{'limit':FAMILY_LIMIT,'used':used,'required':required,
            'available':max(0,FAMILY_LIMIT-used)},'binding_sha256':digest(binding),'research_conclusion':'INCONCLUSIVE',
            'existing_job_id':row['job_id'],'current_evidence':current,'blocked_reason':blocked_reason,
            'approval_history':approvals,'attribution_reviews':attributions['views'],
            'consumption':next((_decode(r) for r in c.execute('SELECT * FROM research_failure_consumptions WHERE batch_id=?',(row['id'],))),None),
            'scope':'LOCAL_BATCH_SAMPLE_INSUFFICIENCY_ONLY'}


def admission(c,var,batch_row):
    review=_review(c,var,batch_row)
    if review['blocked_reason']:fail(review['blocked_reason'],'当前输入不能安全复核')
    if review['family_budget']['required']>review['family_budget']['available']:
        fail('RESEARCH_FAILURE_FAMILY_BUDGET','历史失败占用保留，家族额度不足')
    if review['related_failures'] and (not review['eligible'] or not review['approval']):
        fail('RESEARCH_FAILURE_REVIEW_REQUIRED','相关失败需要新增适用证据与明确重新评价批准')
    return review


def consume(c,batch_id,job_id):
    validate_schema(c)
    # Called immediately after admission/enqueue under the same API transaction.
    row=c.execute('SELECT * FROM research_batches WHERE id=?',(batch_id,)).fetchone()
    family=_family(_manifest(row))
    if not c.execute('SELECT 1 FROM research_failure_records WHERE family=?',(family,)).fetchone():return
    approval=c.execute('SELECT * FROM research_failure_approvals WHERE batch_id=? ORDER BY rowid DESC LIMIT 1',(batch_id,)).fetchone()
    if not approval:fail('RESEARCH_FAILURE_REVIEW_REQUIRED','缺少重新评价批准')
    verified=_decode(approval)
    job=c.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
    if not job or job['kind']!='research_batch' or json.loads(job['payload']).get('batch_id')!=batch_id:
        fail('RESEARCH_FAILURE_CONSUMPTION','批准消费任务绑定不一致')
    prior=c.execute('SELECT * FROM research_failure_consumptions WHERE batch_id=?',(batch_id,)).fetchone()
    if prior:
        result=_decode(prior)
        if result['job_id']!=job_id or result['approval_id']!=verified['id']:fail('RESEARCH_FAILURE_CONSUMPTION','批准已经消费')
        return result
    value={'batch_id':batch_id,'job_id':job_id,'approval_id':verified['id'],'created_at':now()}
    c.execute('INSERT INTO research_failure_consumptions VALUES(?,?,?,?,?)',(batch_id,approval['id'],job_id,json.dumps(value),digest(value)))


class ApprovalInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    reason:str=Field(min_length=3,max_length=1000)
    confirmation:str


@router.get('/research-failures')
def failures(request:Request):
    with db(request) as c:
        validate_schema(c)
        for row in c.execute('SELECT job_id FROM research_batches WHERE job_id IS NOT NULL').fetchall():
            record_terminal(c,request.app.state.var_dir,row['job_id'])
        return {'items':[_decode(r) for r in c.execute('SELECT * FROM research_failure_records ORDER BY id')],
                'scope':'LOCAL_BATCH_SAMPLE_INSUFFICIENCY_ONLY'}


@router.get('/research-batches/{batch_id}/failure-review')
def review(batch_id:str,request:Request):
    with db(request) as c:return _review(c,request.app.state.var_dir,batches._find(c,batch_id))


@router.post('/research-batches/{batch_id}/failure-review/approve',status_code=201)
def approve(batch_id:str,body:ApprovalInput,request:Request):
    if body.confirmation!=CONFIRMATION or not body.reason.strip():fail('RESEARCH_FAILURE_CONFIRMATION','必须明确批准一次新评价并保留历史')
    key=request.headers.get('Idempotency-Key')
    if not key or len(key)>200:fail('RESEARCH_FAILURE_IDEMPOTENCY_REQUIRED','需要有界幂等键')
    actor=getattr(request.state,'actor','unknown')
    req={'batch_id':batch_id,**body.model_dump(),'actor':actor}
    with db(request) as c:
        prior=c.execute('SELECT * FROM research_failure_approvals WHERE request_key=?',(key,)).fetchone()
        if prior:
            if prior['request_sha256']!=digest(req):fail('IDEMPOTENCY_CONFLICT','同键不同批准请求')
            return _decode(prior)
        row=batches._find(c,batch_id);view=_review(c,request.app.state.var_dir,row)
        if row['job_id'] or not view['eligible']:fail('RESEARCH_FAILURE_NO_NEW_EVIDENCE','当前证据不能批准一次新评价')
        if view['family_budget']['required']>view['family_budget']['available']:fail('RESEARCH_FAILURE_FAMILY_BUDGET','批准不能增加家族额度')
        if view['approval']:return view['approval']
        value={'id':'reevaluation_'+digest({'key':key,'request':req})[:32],**req,
               'binding_sha256':view['binding_sha256'],'decision':'APPROVE_BOUNDED_REEVALUATION','created_at':now()}
        c.execute('INSERT INTO research_failure_approvals VALUES(?,?,?,?,?,?)',(value['id'],batch_id,key,digest(req),json.dumps(value,ensure_ascii=False),digest(value)))
        return value


SOURCE_SCHEMA = {
 'jobs': '''CREATE TABLE jobs(id TEXT PRIMARY KEY,kind TEXT NOT NULL,payload TEXT NOT NULL,status TEXT NOT NULL,
 created_at TEXT NOT NULL,updated_at TEXT NOT NULL,attempt INTEGER NOT NULL DEFAULT 0,
 fence INTEGER NOT NULL DEFAULT 0,worker TEXT,lease_until REAL,cancel_requested INTEGER NOT NULL DEFAULT 0,result TEXT,error TEXT)''',
 'job_events': '''CREATE TABLE job_events(seq INTEGER PRIMARY KEY AUTOINCREMENT,job_id TEXT NOT NULL REFERENCES jobs(id),at TEXT NOT NULL,event TEXT NOT NULL,detail TEXT NOT NULL)''',
 'research_batches': '''CREATE TABLE research_batches(id TEXT PRIMARY KEY,name TEXT NOT NULL,experiment_id TEXT NOT NULL REFERENCES experiments(id),status TEXT NOT NULL,config TEXT NOT NULL,manifest TEXT NOT NULL,manifest_hash TEXT NOT NULL,job_id TEXT UNIQUE,result TEXT,created_at TEXT NOT NULL,completed_at TEXT)''',
 'research_batch_budgets': '''CREATE TABLE research_batch_budgets(batch_id TEXT PRIMARY KEY REFERENCES research_batches(id),limit_attempts INTEGER NOT NULL,reserved_attempts INTEGER NOT NULL DEFAULT 0,actual_attempts INTEGER,status TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)''',
 'research_batch_config_immutable': '''CREATE TRIGGER research_batch_config_immutable BEFORE UPDATE OF config,manifest,manifest_hash,experiment_id ON research_batches BEGIN SELECT RAISE(ABORT,'research batch manifest is immutable'); END''',
 'research_batch_result_immutable': '''CREATE TRIGGER research_batch_result_immutable BEFORE UPDATE OF result ON research_batches WHEN OLD.result IS NOT NULL AND NEW.result IS NOT OLD.result BEGIN SELECT RAISE(ABORT,'research batch result is immutable'); END''',
}


def validate_source_schema(c):
    """Validate only registered batch/job source structures, not all business data."""
    import re
    def normalized(sql):
        parts=re.split(r"('(?:''|[^'])*')",sql.strip().rstrip(';'))
        return ''.join(p if i%2 else re.sub(r'\s+','',re.sub(r'\bIF\s+NOT\s+EXISTS\b','',p,flags=re.I)).lower() for i,p in enumerate(parts))
    for name,expected in SOURCE_SCHEMA.items():
        row=c.execute('SELECT sql FROM sqlite_master WHERE name=?',(name,)).fetchone()
        if not row or not row[0] or normalized(row[0])!=normalized(expected):
            fail('RESEARCH_FAILURE_SOURCE_SCHEMA','原任务或批次结构缺失或不匹配')
    observed={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name IN ('jobs','job_events','research_batches','research_batch_budgets')")}
    if observed!={'research_batch_config_immutable','research_batch_result_immutable'}:
        fail('RESEARCH_FAILURE_SOURCE_SCHEMA','原任务或批次存在未登记触发器')
    return {'status':'VALID','scope':'BATCH_AND_JOB_SOURCE_STRUCTURES_ONLY'}
