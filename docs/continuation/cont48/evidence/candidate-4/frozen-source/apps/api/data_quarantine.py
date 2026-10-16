"""Immutable whole-bar quarantine masks; original partitions remain intact."""
import copy,json,shutil
from contextvars import ContextVar
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,ConfigDict,Field,model_validator
from .core import db,database,digest,now,uid
from .artifact_publication import stage_file,pending_value,bind_after_commit
router=APIRouter()
FIELDS=['open','high','low','close','volume','amount_cny','trade_status','adjustment_factor']
REASONS=['SUSPENDED','NO_TRADES','NOT_YET_LISTED','PROVIDER_MISSING','MARKET_CLOSED','UNKNOWN_INSTRUMENT','MISSING_RULES','ADJUSTMENT_ANOMALY','UNIT_ANOMALY','MANUAL_REVIEW']
def fail(code,message,status=409):raise HTTPException(status,{'code':code,'message':message})
def init_db(var_dir):
    with database(var_dir) as c:c.execute('CREATE TABLE IF NOT EXISTS quarantine_drafts(id TEXT PRIMARY KEY,data TEXT NOT NULL)')
class Exclusion(BaseModel):
    model_config=ConfigDict(extra='forbid')
    symbols:list[str]=Field(min_length=1,max_length=1000)
    start_date:date
    end_date:date
    fields:list[Literal['open','high','low','close','volume','amount_cny','trade_status','adjustment_factor']]=Field(min_length=1)
    reason_code:Literal['SUSPENDED','NO_TRADES','NOT_YET_LISTED','PROVIDER_MISSING','MARKET_CLOSED','UNKNOWN_INSTRUMENT','MISSING_RULES','ADJUSTMENT_ANOMALY','UNIT_ANOMALY','MANUAL_REVIEW']
    reason:str=Field(min_length=1,max_length=1000)
    @model_validator(mode='after')
    def valid(self):
        if self.start_date>self.end_date or len(set(self.symbols))!=len(self.symbols) or len(set(self.fields))!=len(self.fields) or not self.reason.strip():raise ValueError('日期顺序、重复选择或空白原因无效')
        return self
class DraftInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(default='隔离研究快照',min_length=1,max_length=200)
    parent_dataset_id:str
    expected_parent_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    excluded_ranges:list[Exclusion]=Field(min_length=1,max_length=1000)
class DraftUpdate(DraftInput):expected_revision:int=Field(ge=1)
class ValidateInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_revision:int=Field(ge=1)
class PublishInput(ValidateInput):validation_hash:str=Field(pattern='^[a-f0-9]{64}$')
def canonical(ranges):
    values=[]
    for item in ranges:
        value=item.model_dump(mode='json') if isinstance(item,BaseModel) else dict(item)
        value['symbols']=sorted(value['symbols']);value['fields']=sorted(value['fields'])
        value['propagation']='WHOLE_BAR';value['classification_basis']='USER_ASSERTED_PENDING_REVIEW'
        values.append(value)
    if len({digest(v) for v in values})!=len(values):fail('DUPLICATE_EXCLUSION','重复的隔离选择',422)
    return sorted(values,key=digest)
def matches(row,selector):return row['symbol'] in selector['symbols'] and selector['start_date']<=row['date']<=selector['end_date']
def filter_rows(rows,metadata):return [row for row in rows if not any(matches(row,s) for s in metadata.get('excluded_ranges',[]))]
def summarize(rows,ranges,parent):
    eligible=filter_rows(rows,{'excluded_ranges':ranges})
    excluded=len(rows)-len(eligible);parent_excluded=len(rows)-len(filter_rows(rows,parent))
    return {'row_count':len(rows),'eligible_row_count':len(eligible),'excluded_row_count':excluded,'newly_excluded_row_count':excluded-parent_excluded,'excluded_ratio':str(Decimal(excluded)/Decimal(len(rows))),'ratio_basis':'ALL_STORED_REVISIONS','propagation':'WHOLE_BAR','fields':sorted({f for r in ranges for f in r['fields']}),'symbols':sorted({r['symbol'] for r in rows if any(matches(r,s) for s in ranges)}),'dates':sorted({r['date'] for r in rows if any(matches(r,s) for s in ranges)})}
def _draft(c,identifier):
    row=c.execute('SELECT data FROM quarantine_drafts WHERE id=?',(identifier,)).fetchone()
    if row is None:fail('QUARANTINE_DRAFT_NOT_FOUND','隔离草稿不存在',404)
    return json.loads(row[0])
def _save(c,value):c.execute('UPDATE quarantine_drafts SET data=? WHERE id=?',(json.dumps(value,ensure_ascii=False),value['id']))
def _revision(value,expected):
    if value['revision']!=expected:fail('VERSION_CONFLICT','草稿版本已变化')
def _preview(var,value):
    from .data import get_dataset_manifest,load_rows
    from .data_withdrawals import _impacts
    parent=get_dataset_manifest(var,value['parent_dataset_id'])
    if parent['sha256']!=value['expected_parent_sha256']:fail('VERSION_CONFLICT','父快照摘要不匹配')
    if len(parent.get('ancestor_dataset_ids',[]))>=32:fail('QUARANTINE_DEPTH_LIMIT','隔离派生深度最多32层',422)
    rows=load_rows(var,parent['id'],include_revisions=True,include_excluded=True)
    additions=canonical(value['excluded_ranges']);symbols={r['symbol'] for r in rows}
    for selector in additions:
        if not set(selector['symbols'])<=symbols or not any(matches(r,selector) for r in rows):fail('EXCLUSION_NO_MATCH','隔离选择包含未知证券或没有命中记录',422)
    all_ranges={digest(s):s for s in parent.get('excluded_ranges',[])+additions}
    ranges=[all_ranges[k] for k in sorted(all_ranges)]
    eligible=filter_rows(rows,{'excluded_ranges':ranges})
    if not eligible:fail('ALL_ROWS_EXCLUDED','全部记录均被隔离，不能发布可运行版本',422)
    excluded=len(rows)-len(eligible);parent_excluded=len(rows)-len(filter_rows(rows,parent))
    summary=summarize(rows,ranges,parent)
    identity={'schema':'quarantine-mask-v1','parent_dataset_id':parent['id'],'parent_sha256':parent['sha256'],'parent_content_sha256':parent['content_sha256'],'excluded_ranges':ranges}
    with database(var) as c:impact=_impacts(c,parent['id'])
    impact.update(feature_dependency='ALL_FACTORS_USING_EXCLUDED_BARS_REQUIRE_RECOMPUTATION',shadow_dates=[],shadow_coverage='UNAVAILABLE_NO_REGISTERED_SHADOW_RECORDS',automatic_rerun=False)
    session_dates=parent.get('session_dates') or sorted({r['date'] for r in rows})
    return {'status':'PASS_WITH_EXCLUSIONS','identity':identity,'summary':summary,'excluded_ranges':ranges,'session_dates':session_dates,'parent':{k:parent[k] for k in ('id','sha256','content_sha256')},'impact':impact}
@router.post('/data/quarantine-drafts',status_code=201)
def create(body:DraftInput,request:Request):
    value={'id':uid('qd'),'revision':1,'status':'DRAFT','created_at':now(),**body.model_dump(mode='json')}
    canonical(value['excluded_ranges'])
    with db(request) as c:c.execute('INSERT INTO quarantine_drafts VALUES(?,?)',(value['id'],json.dumps(value,ensure_ascii=False)))
    return value
@router.get('/data/quarantine-drafts')
def list_drafts(request:Request):
    with db(request) as c:return {'items':[json.loads(r[0]) for r in c.execute('SELECT data FROM quarantine_drafts ORDER BY id')]}
@router.get('/data/quarantine-drafts/{draft_id}')
def get_draft(draft_id:str,request:Request):
    with db(request) as c:return _draft(c,draft_id)
@router.put('/data/quarantine-drafts/{draft_id}')
def update(draft_id:str,body:DraftUpdate,request:Request):
    with db(request) as c:
        old=_draft(c,draft_id);_revision(old,body.expected_revision)
        if old.get('published_dataset_id'):fail('DRAFT_PUBLISHED','已发布草稿不可修改，请新建草稿')
        value={k:v for k,v in old.items() if k in ('id','created_at')}
        value.update(body.model_dump(mode='json',exclude={'expected_revision'}),revision=old['revision']+1,status='DRAFT')
        canonical(value['excluded_ranges']);_save(c,value);return value
@router.post('/data/quarantine-drafts/{draft_id}/validate')
def validate(draft_id:str,body:ValidateInput,request:Request):
    with db(request) as c:
        value=_draft(c,draft_id);_revision(value,body.expected_revision)
        if value.get('published_dataset_id'):return value
        value['status']='VALIDATING';_save(c,value)
        try:
            preview=_preview(request.app.state.var_dir,value)
            # Dependency impact is current contextual output, not part of immutable validation identity.
            token=digest({'revision':value['revision'],'identity':preview['identity'],'summary':preview['summary'],'session_dates':preview['session_dates']})
            value.pop('validation_error',None)
            value.update(status=preview['status'],validation_hash=token,preview=preview)
        except HTTPException as exc:
            value.pop('preview',None)
            value.update(status='BLOCKED',validation_error=exc.detail,validation_hash=None)
        _save(c,value);return value
@router.post('/data/snapshots/{draft_id}/publish',status_code=201)
def publish(draft_id:str,body:PublishInput,request:Request):
    from .data import get_dataset_manifest,load_rows
    var=request.app.state.var_dir
    with db(request) as c:
        value=_draft(c,draft_id);_revision(value,body.expected_revision)
        if value.get('validation_hash')!=body.validation_hash:fail('VALIDATION_CONFLICT','需要有效的当前草稿校验结果')
        preview=_preview(var,value)
        token=digest({'revision':value['revision'],'identity':preview['identity'],'summary':preview['summary'],'session_dates':preview['session_dates']})
        if token!=body.validation_hash:fail('VALIDATION_CONFLICT','校验后输入已变化')
        content_sha=digest(preview['identity']);identifier='ds_'+content_sha[:24]
        existing=c.execute('SELECT metadata FROM datasets WHERE id=?',(identifier,)).fetchone()
        if existing:
            result=get_dataset_manifest(var,identifier);value.update(published_dataset_id=identifier);_save(c,value);return {**result,'duplicate':True}
        parent=get_dataset_manifest(var,value['parent_dataset_id'])
        source=Path(var)/parent['path']
        def check(path):
            import hashlib
            if hashlib.sha256(path.read_bytes()).hexdigest()!=parent['sha256']:fail('DATASET_INTEGRITY','暂存分区与父快照不一致')
        ref=stage_file(var,'dataset',identifier,draft_id,lambda path:shutil.copyfile(source,path),check,f'datasets/{identifier}.parquet',provenance={'kind':'QUARANTINE_DERIVATION','parent_dataset_id':parent['id']})
        result=copy.deepcopy(parent)
        result.update(id=identifier,name=value['name'],created_at=now(),status='PASS_WITH_EXCLUSIONS',content_sha256=content_sha,path=ref['path'],sha256=ref['sha256'],publication_ref=ref,publication_status='PUBLISHED',quarantine_identity=preview['identity'],parent_dataset_id=parent['id'],ancestor_dataset_ids=[parent['id']]+parent.get('ancestor_dataset_ids',[]),excluded_ranges=preview['excluded_ranges'],session_dates=preview['session_dates'],eligible_row_count=preview['summary']['eligible_row_count'],excluded_row_count=preview['summary']['excluded_row_count'],quarantine_summary=preview['summary'])
        result['manifest'].update(snapshot_id=identifier,parent_dataset_id=parent['id'],excluded_ranges=preview['excluded_ranges'],session_dates=preview['session_dates'],status='PASS_WITH_EXCLUSIONS',quality_report_id=identifier)
        result['quality_report']={**parent['quality_report'],'status':'PASS_WITH_EXCLUSIONS','excluded_ranges':preview['excluded_ranges'],'summary':preview['summary'],'classification_basis':'USER_ASSERTED_PENDING_REVIEW','parent_quality_report_id':parent['id']}
        c.execute('INSERT INTO datasets VALUES(?,?,?,?,?,?,?,?,?)',(identifier,result['name'],result['source'],int(result['synthetic']),result['status'],result['row_count'],result['created_at'],content_sha,json.dumps(pending_value(result),ensure_ascii=False)))
        bind_after_commit(var,ref['publication_id']);value.update(status='PASS_WITH_EXCLUSIONS',published_dataset_id=identifier);_save(c,value)
    return {**get_dataset_manifest(var,identifier),'duplicate':False}
@router.get('/data/snapshots/{dataset_id}/comparison')
def comparison(dataset_id:str,request:Request):
    from .data import get_dataset_manifest
    from .data_withdrawals import _impacts,impact_overlay
    meta=get_dataset_manifest(request.app.state.var_dir,dataset_id,allow_withdrawn=True)
    if not meta.get('quarantine_identity'):fail('NOT_DERIVED_SNAPSHOT','该快照不是隔离派生版本',422)
    with db(request) as c:impact=_impacts(c,meta['parent_dataset_id'])
    return impact_overlay(request.app.state.var_dir,{'dataset_id':dataset_id,'parent':meta['quarantine_identity'],'summary':meta['quarantine_summary'],'excluded_ranges':meta['excluded_ranges'],'impact':{**impact,'automatic_rerun':False,'shadow_coverage':'UNAVAILABLE_NO_REGISTERED_SHADOW_RECORDS','shadow_dates':[]}},[dataset_id])
_VERIFYING=ContextVar("quarantine_verifying",default=())
_VERIFIED=ContextVar("quarantine_verified",default=None)
def verify_derivation(var,metadata):
    stack=_VERIFYING.get();cache=_VERIFIED.get();cache_token=None
    if cache is None:
        cache={};cache_token=_VERIFIED.set(cache)
    token=None
    try:
        key=(str(Path(var).resolve()),metadata['id'],digest(metadata))
        if key in cache:return
        if metadata['id'] in stack or len(stack)>=32:fail('QUARANTINE_INTEGRITY','隔离父链循环或超过32层上限')
        token=_VERIFYING.set(stack+(metadata['id'],))
        _verify_derivation(var,metadata);cache[key]=True
    finally:
        if token is not None:_VERIFYING.reset(token)
        if cache_token is not None:_VERIFIED.reset(cache_token)

def _verify_derivation(var,metadata):
    """Check the full ancestor chain and immutable semantic identity before any trusted read."""
    from .data import get_dataset_manifest,load_rows
    identity=metadata.get('quarantine_identity')
    if not identity:return
    if digest(identity)!=metadata['content_sha256'] or metadata['id']!='ds_'+digest(identity)[:24] or metadata.get('excluded_ranges')!=identity['excluded_ranges']:fail('QUARANTINE_INTEGRITY','隔离清单身份不一致')
    parent=get_dataset_manifest(var,identity['parent_dataset_id'],allow_withdrawn=True)
    if parent['sha256']!=identity['parent_sha256'] or parent['content_sha256']!=identity['parent_content_sha256'] or metadata['sha256']!=parent['sha256']:fail('QUARANTINE_INTEGRITY','隔离父快照身份不一致')
    rows=load_rows(var,parent['id'],include_revisions=True,allow_withdrawn=True,include_excluded=True)
    expected_dates=parent.get('session_dates') or sorted({r['date'] for r in rows})
    if metadata.get('session_dates')!=expected_dates or metadata.get('ancestor_dataset_ids')!=[parent['id']]+parent.get('ancestor_dataset_ids',[]):fail('QUARANTINE_INTEGRITY','隔离版本原始日期轴或祖先不一致')
    eligible=len(filter_rows(rows,metadata));excluded=len(rows)-eligible
    if metadata.get('eligible_row_count')!=eligible or metadata.get('row_count')!=len(rows) or metadata.get('excluded_row_count')!=excluded or metadata.get('quarantine_summary',{}).get('excluded_ratio')!=str(Decimal(excluded)/Decimal(len(rows))):fail('QUARANTINE_INTEGRITY','隔离版本有效行计数或比例不一致')
    if metadata.get('parent_dataset_id')!=parent['id'] or metadata['manifest'].get('excluded_ranges')!=identity['excluded_ranges'] or metadata['quality_report'].get('excluded_ranges')!=identity['excluded_ranges']:fail('QUARANTINE_INTEGRITY','隔离版本重复清单字段不一致')
    if not {digest(r) for r in parent.get('excluded_ranges',[])}<={digest(r) for r in identity['excluded_ranges']}:fail('QUARANTINE_INTEGRITY','派生版本不能移除父隔离事实')

    expected_summary=summarize(rows,identity['excluded_ranges'],parent)
    expected_quality={**parent['quality_report'],'status':'PASS_WITH_EXCLUSIONS','excluded_ranges':identity['excluded_ranges'],'summary':expected_summary,'classification_basis':'USER_ASSERTED_PENDING_REVIEW','parent_quality_report_id':parent['id']}
    expected_manifest={**parent['manifest'],'snapshot_id':metadata['id'],'parent_dataset_id':parent['id'],'excluded_ranges':identity['excluded_ranges'],'session_dates':expected_dates,'status':'PASS_WITH_EXCLUSIONS','quality_report_id':metadata['id']}
    if metadata.get('quarantine_summary')!=expected_summary or metadata.get('quality_report')!=expected_quality or metadata.get('manifest')!=expected_manifest or metadata.get('status')!='PASS_WITH_EXCLUSIONS':fail('QUARANTINE_INTEGRITY','隔离完整摘要、质量状态或清单不一致')
    for field in ('source','license','synthetic','schema_version','normalization_lineage','reference_version_id','reference_provenance','contains_revisions','start_date','end_date','symbols'):
        if metadata.get(field)!=parent.get(field):fail('QUARANTINE_INTEGRITY','隔离版本不能替换父来源或时间范围')
    if canonical(identity['excluded_ranges'])!=identity['excluded_ranges']:fail('QUARANTINE_INTEGRITY','隔离范围未规范化')
