"""Explicit import of fenced, published search hits. No network or source execution."""
from __future__ import annotations
import json
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from .core import db, database, digest, now, uid
from .library import CATALOG, _get, import_item, ResearchImport, normalize_identity, fail, actor
from .connectors import SearchInput, enqueue_search
from .jobs import decode
from .admission import coordinated_mutation

router = APIRouter()
POLICY = 'selected-search-import-v1'

class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')
class Selection(Strict):
    record_ids: list[str] = Field(min_length=1, max_length=50)
    result_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
class Continue(Strict):
    pass

def init_db(var):
    with database(var) as c:
        c.execute('CREATE TABLE IF NOT EXISTS library_retrieval_runs(id TEXT PRIMARY KEY,data TEXT NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS library_search_continuations(search_id TEXT PRIMARY KEY,data TEXT NOT NULL)')
    with database(var,CATALOG) as c:
        c.execute('CREATE TABLE IF NOT EXISTS library_search_imports(id TEXT PRIMARY KEY,search_id TEXT NOT NULL,record_id TEXT NOT NULL,data TEXT NOT NULL,UNIQUE(search_id,record_id))')
        c.execute('CREATE TABLE IF NOT EXISTS library_imported_source_records(identity TEXT PRIMARY KEY,source_record_id TEXT NOT NULL,item_id TEXT NOT NULL)')
        for verb in ('UPDATE','DELETE'):
            c.execute(f"CREATE TRIGGER IF NOT EXISTS library_search_imports_{verb} BEFORE {verb} ON library_search_imports BEGIN SELECT RAISE(ABORT,'search import retained'); END")

def _published(request, search_id):
    with db(request) as c:
        row=c.execute('SELECT * FROM connector_search_results WHERE id=?',(search_id,)).fetchone()
        if not row:fail('SEARCH_NOT_FOUND','检索结果尚未发布',404)
        jobs=c.execute("SELECT * FROM jobs WHERE kind='literature_search' AND json_extract(payload,'$.search_id')=?",(search_id,)).fetchall()
        if len(jobs)!=1:fail('SEARCH_PUBLICATION_UNVERIFIED','缺少唯一的原始任务发布依据',409)
        job=decode(jobs[0],request.app.state.var_dir)
        result=json.loads(row['result']); payload=job['payload']
        if job['status'] not in ('SUCCEEDED','FAILED') or not isinstance(job['result'],dict):
            fail('SEARCH_PUBLICATION_UNVERIFIED','任务尚未提交可用检索结果',409)
        if (job['result']!=result or payload.get('search_id')!=search_id or result.get('search_id')!=search_id
            or result.get('request_hash')!=digest(payload.get('request')) or row['payload_hash']!=result['request_hash']
            or result.get('source')!=payload['request'].get('source')):
            fail('SEARCH_INTEGRITY','检索结果与任务请求或发布产物不一致',409)
        if job['status']=='FAILED' and (result.get('status')=='COMPLETED' or not result.get('items')):
            fail('SEARCH_NO_USABLE_RESULTS','失败任务没有已提交的部分结果',409)
        return result,job

def _record_id(record):return digest(record)

def _receipts(c,search_id):
    return [json.loads(r[0]) for r in c.execute('SELECT data FROM library_search_imports WHERE search_id=? ORDER BY rowid',(search_id,))]

@router.get('/connectors/searches/{search_id}/selection')
def selection(search_id:str,request:Request):
    result,job=_published(request,search_id)
    from .library_identity import conflict_view
    with db(request,CATALOG) as c:
        imports=[{**r,'adjudication':conflict_view(c,r)} if r.get('candidate_item_ids') else r for r in _receipts(c,search_id)]
    prior={x['record_id']:x for x in imports}
    return {'search_id':search_id,'result_sha256':digest(result),'result':result,'job_id':job['id'],'job_status':job['status'],
        'request':job['payload']['request'],'publication_scope':'FENCED_TERMINAL_RESULT','imports':imports,
        'items':[{'record_id':_record_id(r),'record':r,'imported':prior.get(_record_id(r))} for r in result['items']]}

def _identities(record):
    values=[record['external_id']]
    identifiers=record.get('identifiers',{})
    if identifiers.get('doi'):values.append('doi:'+identifiers['doi'])
    if identifiers.get('arxiv'):values.append('arxiv:'+identifiers['arxiv'])
    return list(dict.fromkeys(normalize_identity(x,record['source_url'])[0] for x in values))

@router.post('/connectors/searches/{search_id}/imports')
@coordinated_mutation
def import_selected(search_id:str,body:Selection,request:Request):
    result,job=_published(request,search_id)
    if digest(result)!=body.result_sha256:fail('SEARCH_SNAPSHOT_CONFLICT','检索快照摘要不一致',409)
    if len(set(body.record_ids))!=len(body.record_ids):fail('DUPLICATE_SELECTION','重复选择结果',422)
    records={_record_id(r):(i,r) for i,r in enumerate(result['items'])}
    if any(x not in records for x in body.record_ids):fail('SEARCH_RECORD_NOT_FOUND','选择不属于服务端检索结果',409)
    output=[]
    with db(request,CATALOG) as c:
        for rid in body.record_ids:
            old=c.execute('SELECT data FROM library_search_imports WHERE search_id=? AND record_id=?',(search_id,rid)).fetchone()
            if old:
                saved=json.loads(old[0])
                from .library_identity import conflict_view
                extra={'adjudication':conflict_view(c,saved)} if saved.get('candidate_item_ids') else {}
                output.append({**saved,**extra,'status':'CONFLICT_REVIEW' if saved['status']=='CONFLICT_REVIEW' else 'DUPLICATE','replayed':True});continue
            index,record=records[rid]; identities=_identities(record)
            targets={r[0] for identity in identities for r in c.execute('SELECT item_id FROM external_identifier WHERE identity=?',(identity,))}
            if len(targets)>1:
                receipt={'id':uid('simport'),'search_id':search_id,'record_id':rid,'search_snapshot_sha256':digest(result),'status':'CONFLICT_REVIEW','item_id':None,'source_record_id':None,'version_id':None,'candidate_item_ids':sorted(targets),'identities':identities,'reason':'标识指向多个作品，等待人工核对','policy_version':POLICY,'actor':actor(request),'created_at':now(),'evidence_mode':result['evidence_mode']}
                c.execute('INSERT INTO library_search_imports VALUES(?,?,?,?)',(receipt['id'],search_id,rid,json.dumps(receipt,ensure_ascii=False)))
                output.append(receipt);continue
            source_identity=digest({'source':record['source'],'external_id':record['external_id'],'version':record.get('version'),'raw_sha256':record['source_record']['raw_sha256']})
            prior=c.execute('SELECT * FROM library_imported_source_records WHERE identity=?',(source_identity,)).fetchone()
            if prior:
                item_id=prior['item_id'];srid=prior['source_record_id'];duplicate=True;conflict=False
                stored=json.loads(c.execute('SELECT data FROM source_record WHERE id=?',(srid,)).fetchone()[0])
                conflict=stored.get('status')=='CONFLICT_REVIEW'
            else:
                external=record['external_id']
                if targets:external=_get(c,'research_item',next(iter(targets)))['external_id']
                args={'title':record['title'],'kind':record['kind'],'source_url':record['source_url'],'external_id':external,
                      'abstract':record.get('abstract') or '', 'license':record.get('license') or 'UNKNOWN','authors':record.get('authors') or []}
                published=str(record.get('published_at') or '')
                if published[:4].isdigit() and 1800<=int(published[:4])<=2100:args['year']=int(published[:4])
                try:validated=ResearchImport.model_validate(args)
                except ValidationError:fail('NORMALIZED_METADATA_INVALID','来源元数据超出资料库字段约束，未导入；完整检索记录保留供人工核对',422)
                item=import_item(validated,request);item_id=item['id'];duplicate=item['duplicate'];conflict=item['metadata_conflict']
                # Original metadata retained; conflicts require review, never overwrite display fields.
                if duplicate and ((item.get('authors') and args['authors'] and item['authors']!=args['authors']) or (item.get('year') and args.get('year') and item['year']!=args['year'])):conflict=True
                sr=c.execute('SELECT id,data FROM source_record WHERE item_id=? ORDER BY rowid DESC LIMIT 1',(item_id,)).fetchone();srid=sr['id'];stored=json.loads(sr['data'])
                stored.update(id=srid,source=record['source'],external_id=record['external_id'],source_version=record.get('version'),status='CONFLICT_REVIEW' if conflict else 'MATCHED',connector_record=record)
                stored['connector_provenance']={'search_id':search_id,'search_snapshot_sha256':digest(result),'record_sha256':rid,'record_index':index,'external_id':record['external_id'],'source':record['source'],'source_version':record.get('version'),'request_hash':result['request_hash'],'request_evidence_id':record['source_record'].get('request_evidence_id'),'evidence_mode':result['evidence_mode'],'publication_scope':'FENCED_TERMINAL_RESULT','job_id':job['id'],'job_status':job['status']}
                c.execute('UPDATE source_record SET data=? WHERE id=?',(json.dumps(stored,ensure_ascii=False),srid))
                c.execute('INSERT INTO library_imported_source_records VALUES(?,?,?)',(source_identity,srid,item_id))
                for identity in identities:c.execute('INSERT OR IGNORE INTO external_identifier VALUES(?,?)',(identity,item_id))
            version_id=None;version=record.get('version')
            if version:
                row=c.execute('SELECT id FROM research_version WHERE item_id=? AND version=?',(item_id,version)).fetchone()
                if row:version_id=row[0]
                else:
                    version_id=uid('rv');stamp=now()
                    value={'id':version_id,'item_id':item_id,'version':version,'source_record_id':srid,'source_url':record['source_url'],'license':record.get('license','UNKNOWN'),'rights':record['rights'],'sha256':None,'content':'','asset_status':'NOT_REQUESTED','parse_status':'NOT_STARTED','created_at':stamp,'origin':'CONNECTOR_METADATA_ONLY'}
                    c.execute('INSERT INTO research_version VALUES(?,?,?,?,?)',(version_id,item_id,version,stamp,json.dumps(value,ensure_ascii=False)))
            receipt={'id':uid('simport'),'search_id':search_id,'record_id':rid,'search_snapshot_sha256':digest(result),'item_id':item_id,'source_record_id':srid,'version_id':version_id,'status':'CONFLICT_REVIEW' if conflict else 'DUPLICATE' if duplicate else 'IMPORTED','policy_version':POLICY,'actor':actor(request),'created_at':now(),'evidence_mode':result['evidence_mode']}
            c.execute('INSERT INTO library_search_imports VALUES(?,?,?,?)',(receipt['id'],search_id,rid,json.dumps(receipt,ensure_ascii=False)))
            output.append(receipt)
    return {'items':output,'summary':{s:sum(x['status']==s for x in output) for s in ('IMPORTED','DUPLICATE','CONFLICT_REVIEW')},'scope':'METADATA_ONLY_NOT_ADOPTION'}

@router.post('/connectors/searches/{search_id}/continue',status_code=202)
def continue_search(search_id:str,body:Continue,request:Request):
    result,job=_published(request,search_id)
    if not result.get('next_cursor'):fail('SEARCH_EXHAUSTED','当前检索没有下一页游标',409)
    with db(request) as c:
        old=c.execute('SELECT data FROM library_search_continuations WHERE search_id=?',(search_id,)).fetchone()
        if old:
            from .jobs import get_job
            saved=json.loads(old[0]);return {**saved,**get_job(saved['job_id'],request)}
        submitted=enqueue_search(SearchInput.model_validate({**job['payload']['request'],'cursor':result['next_cursor']}),request)
        value={**submitted,'previous_search_id':search_id}
        c.execute('INSERT INTO library_search_continuations VALUES(?,?)',(search_id,json.dumps(value,ensure_ascii=False)))
        return value

def create_retrieval(body,request):
    if len(set(body.source_ids))!=len(body.source_ids):fail('DUPLICATE_SOURCE','来源重复',422)
    # Validation before effects; one bounded query per source, each has its own retained status.
    try:
        requests=[SearchInput(source=s,query=body.query,max_requests=body.max_requests,max_results=body.max_items) for s in body.source_ids]
    except ValidationError:
        fail('INVALID_SEARCH_INPUT','检索参数不符合来源契约',422)
    from fastapi import HTTPException
    with db(request) as c:
        searches=[]
        for query in requests:
            try:
                result=enqueue_search(query,request)
                searches.append({'source':query.source,'job_id':result['job_id'],'search_id':result['search_id'],'status':result['status']})
            except HTTPException as exc:
                if exc.status_code not in (409,):raise
                searches.append({'source':query.source,'job_id':None,'search_id':None,'status':'BLOCKED','error':exc.detail})
        value={'id':uid('rr'),'created_at':now(),'request':body.model_dump(),'searches':searches,'status':'QUEUED' if any(x['job_id'] for x in searches) else 'BLOCKED','coverage':'EXPLICIT_SOURCES_ONLY','max_items_per_source':min(body.max_items,50)}
        c.execute('INSERT INTO library_retrieval_runs VALUES(?,?)',(value['id'],json.dumps(value,ensure_ascii=False)))
        return value

def _run(c,value,var):
    children=[]
    for child in value['searches']:
        child=dict(child)
        if child['job_id']:
            row=c.execute('SELECT * FROM jobs WHERE id=?',(child['job_id'],)).fetchone()
            if row:
                job=decode(row,var);child.update(status=job['status'],error=job['error'],result=job['result'])
        children.append(child)
    states=[x['status'] for x in children]
    status='COMPLETED' if states and all(s=='SUCCEEDED' for s in states) else 'PARTIAL' if any(s=='SUCCEEDED' for s in states) else 'RUNNING' if any(s in ('QUEUED','RUNNING') for s in states) else 'BLOCKED_OR_FAILED'
    return {**value,'searches':children,'status':status}

def list_retrieval(request):
    with db(request) as c:items=[_run(c,json.loads(r[0]),request.app.state.var_dir) for r in c.execute('SELECT data FROM library_retrieval_runs ORDER BY rowid DESC LIMIT 100')]
    with db(request,CATALOG) as c:legacy=[json.loads(r[0]) for r in c.execute('SELECT data FROM retrieval_run ORDER BY created_at DESC LIMIT 100')]
    return {'items':items+legacy}

@router.get('/retrieval-runs/{run_id}')
def get_retrieval(run_id:str,request:Request):
    with db(request) as c:
        row=c.execute('SELECT data FROM library_retrieval_runs WHERE id=?',(run_id,)).fetchone()
        if not row:fail('RETRIEVAL_NOT_FOUND','检索运行不存在',404)
        return _run(c,json.loads(row[0]),request.app.state.var_dir)
