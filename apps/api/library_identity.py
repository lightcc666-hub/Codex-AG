"""Explicit metadata adjudication and reversible grouping; fixed identities never redirect."""
from __future__ import annotations
import json
from typing import Literal
from fastapi import APIRouter,Request
from pydantic import BaseModel,ConfigDict,Field
from .core import database,db,digest,now,uid
from .library import CATALOG,_get,actor,fail,event
from .versioning import current_version,require_version,advance_version

router=APIRouter()
TABLES=('library_field_decisions','library_identity_relations','library_identity_undos','library_import_decisions')
FIELDS=('title','authors','year','license','external_id','abstract')
RULES={'title':'ORIGINAL_PUBLISHER_PREFERRED_WHEN_VERIFIED','authors':'ORIGINAL_AUTHORSHIP_METADATA_REQUIRES_REVIEW',
 'year':'PUBLICATION_DATE_SEMANTICS_REVIEW_REQUIRED','license':'SOURCE_AND_SCOPE_SPECIFIC_NOT_GLOBAL_RIGHTS_OVERRIDE',
 'external_id':'REGISTRAR_OR_PUBLISHER_PREFERRED_NO_ALIAS_REWRITE','abstract':'ORIGINAL_PUBLISHER_PREFERRED_WHEN_VERIFIED'}
RELATION_SCOPE='library_identity_relations'


def init_db(var, *, bootstrap=False):
    with database(var,CATALOG) as c:
        # Existing authority must never be silently reconstructed at startup.
        if not bootstrap:
            return
        for table in TABLES:
            c.execute(f'CREATE TABLE IF NOT EXISTS {table}(id TEXT PRIMARY KEY,item_id TEXT NOT NULL,data TEXT NOT NULL)')
            for verb in ('UPDATE','DELETE'):
                c.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_{verb.lower()} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'identity decisions immutable'); END")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS library_identity_undo_once ON library_identity_undos(json_extract(data,'$.relation_id'))")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS library_import_decision_once ON library_import_decisions(json_extract(data,'$.receipt_id'))")
        from .library_index_health import apply_schema
        apply_schema(c)


def role(request,owner=False):
    if actor(request) not in ({'owner'} if owner else {'owner','researcher'}):fail('FORBIDDEN','此操作需要相应资料研究或所有者角色',403)


def read(c,table,identifier):
    if table not in TABLES:raise ValueError('identity table')
    row=c.execute(f'SELECT item_id,data FROM {table} WHERE id=?',(identifier,)).fetchone()
    if not row:fail('IDENTITY_RECORD_NOT_FOUND','身份裁决记录不存在',404)
    value=json.loads(row['data'])
    if value.get('id')!=identifier or value.get('item_id')!=row['item_id'] or value.get('content_sha256')!=digest({k:v for k,v in value.items() if k!='content_sha256'}):
        fail('IDENTITY_INTEGRITY','身份裁决摘要异常',409)
    return value


def records(c,table,item_id=None):
    rows=c.execute(f'SELECT id FROM {table}'+(' WHERE item_id=?' if item_id else '')+' ORDER BY rowid',(item_id,) if item_id else ())
    return [read(c,table,r['id']) for r in rows]


def store(c,table,value):
    result={**value,'content_sha256':digest(value)}
    c.execute(f'INSERT INTO {table} VALUES(?,?,?)',(result['id'],result['item_id'],json.dumps(result,ensure_ascii=False)))
    return result


def sources(c,item_id):
    return [{'id':r['id'],'fetched_at':r['created_at'],'data':json.loads(r['data'])} for r in c.execute('SELECT id,created_at,data FROM source_record WHERE item_id=? ORDER BY rowid',(item_id,))]


def fields(c,item_id):
    item=_get(c,'research_item',item_id);result={}
    decisions=records(c,TABLES[0],item_id)
    for field in FIELDS:
        candidates=[]
        for source in sources(c,item_id):
            raw=source['data'];value=raw.get(field)
            if value in (None,'',[]):continue
            candidate={'source_record_id':source['id'],'source_record_sha256':digest(raw),'field':field,'value':value,
                'source':raw.get('source','USER_PROVIDED_METADATA'),'fetched_at':source['fetched_at'],
                'basis':'RETAINED_SOURCE_RECORD_NOT_INDEPENDENT_FACT_VERIFICATION'}
            candidates.append({'candidate_id':digest(candidate),**candidate})
        latest=next((v for v in reversed(decisions) if v['field']==field),None)
        selected=latest['selection'] if latest else {'value':item.get(field),'basis':'ORIGINAL_IMPORT_UNADJUDICATED','source_record_id':None}
        if latest and latest['selection'] is not None:
            if latest['selection'] not in candidates:fail('IDENTITY_SOURCE_CHANGED','已裁决来源字段快照变化',409)
        result[field]={'candidates':candidates,'selected':selected,'decision':latest,'rule':RULES[field]}
    return result


class Strict(BaseModel):model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
class FieldDecision(Strict):
    field:Literal['title','authors','year','license','external_id','abstract']
    candidate_id:str|None=None
    reason:str=Field(min_length=1,max_length=5000)
    expected_version:int=Field(ge=0,strict=True)
class Relation(Strict):
    other_item_id:str=Field(min_length=1,max_length=200)
    kind:Literal['SAME_WORK','IS_VERSION_OF','PUBLISHED_AS','CORRECTS','RETRACTS','REPRODUCES']
    evidence_source_record_ids:list[str]=Field(min_length=1,max_length=100)
    reason:str=Field(min_length=1,max_length=5000)
    expected_version:int=Field(ge=0,strict=True)
class Undo(Strict):
    reason:str=Field(min_length=1,max_length=5000)
    expected_version:int=Field(ge=0,strict=True)
class ConflictDecision(Undo):target_item_id:str=Field(min_length=1,max_length=200)



def group_projection(c,relation):
    from .library_lineage import source_eligibility
    members=[]
    for item_id in (relation['item_id'],relation['other_item_id']):
        references={}
        for table,key in (('source_record','source_record_ids'),('research_version','version_ids'),('evidence','evidence_ids'),
                          ('library_integration_cards','integration_card_ids'),('library_adoptions','adoption_ids')):
            references[key]=[r[0] for r in c.execute(f'SELECT id FROM {table} WHERE item_id=? ORDER BY rowid',(item_id,))]
        references['translation_edition_ids']=[r[0] for version_id in references['version_ids'] for r in c.execute('SELECT id FROM library_translation_editions WHERE scope_id=?',(version_id,))]
        members.append({'item_id':item_id,**references,'current_eligibility':source_eligibility(c,item_id,references['version_ids'])})
    return {'relation_id':relation['id'],'member_item_ids':[m['item_id'] for m in members],'display_item_id':relation['item_id'],
        'display_fields':{key:value['selected'] for key,value in fields(c,relation['item_id']).items()},'members':members,
        'scope':'LOGICAL_PAIR_GROUP_ALL_REFERENCES_KEEP_ORIGINAL_OWNER','rights_inherited':False,'approvals_inherited':False}


def relation_view(c,identifier):
    from .library_lineage import source_eligibility
    value=read(c,TABLES[1],identifier)
    for snapshot in value['source_snapshots']:
        row=c.execute('SELECT item_id,data FROM source_record WHERE id=?',(snapshot['source_record_id'],)).fetchone()
        if not row or row['item_id']!=snapshot['item_id'] or digest(json.loads(row['data']))!=snapshot['sha256']:
            fail('IDENTITY_SOURCE_CHANGED','关系依据的原始来源快照变化',409)
    undos=[r for r in records(c,TABLES[2],value['item_id']) if r['relation_id']==identifier]
    if undos and undos[0]['relation_sha256']!=value['content_sha256']:fail('IDENTITY_INTEGRITY','撤销引用摘要不符',409)
    reasons=[]
    for item_id in (value['item_id'],value['other_item_id']):
        versions=[r[0] for r in c.execute('SELECT id FROM research_version WHERE item_id=?',(item_id,))]
        reasons.extend(source_eligibility(c,item_id,versions)['reasons'])
    return {**value,'status':'UNDONE' if undos else 'ACTIVE','undo':undos[0] if undos else None,
        'original_references_preserved':True,'current_eligibility':{'eligible':not reasons and not undos,'reasons':reasons},
        'approval_transfer_allowed':False,'identity_redirect':False,
        'group':group_projection(c,value) if not undos and value['kind']=='SAME_WORK' else None}


def dependency_snapshot(c,item_ids):
    result=[]
    for table in ('research_version','evidence','review','library_integration_cards','library_adoptions','library_experiment_links'):
        for row in c.execute(f'SELECT id,item_id,data FROM {table}'):
            if row['item_id'] in item_ids:result.append({'table':table,'id':row['id'],'item_id':row['item_id'],'sha256':digest(json.loads(row['data']))})
    return result


@router.get('/research-items/{item_id}/identity')
def identity(item_id:str,request:Request):
    from .library_lineage import source_eligibility
    with db(request,CATALOG) as c:
        _get(c,'research_item',item_id)
        versions=[r[0] for r in c.execute('SELECT id FROM research_version WHERE item_id=?',(item_id,))]
        related=[relation_view(c,r['id']) for r in records(c,TABLES[1]) if item_id in (r['item_id'],r['other_item_id'])]
        return {'item_id':item_id,'version':current_version(c,'library_fields:'+item_id),'relation_version':current_version(c,RELATION_SCOPE),
            'fields':fields(c,item_id),'relations':related,'group':next((r['group'] for r in related if r.get('group')),None),'history':records(c,TABLES[0],item_id),
            'current_eligibility':source_eligibility(c,item_id,versions),'scope':'DISPLAY_GROUPING_ONLY_FIXED_IDS_AND_APPROVALS_UNCHANGED'}


@router.post('/research-items/{item_id}/field-decisions',status_code=201)
def choose_field(item_id:str,body:FieldDecision,request:Request):
    role(request)
    with db(request,CATALOG) as c:
        field_view=fields(c,item_id)[body.field]
        candidates=field_view['candidates']
        selected=next((v for v in candidates if v['candidate_id']==body.candidate_id),None)
        if body.candidate_id and selected is None:fail('IDENTITY_CANDIDATE_CHANGED','字段候选不存在或摘要过期',409)
        scope='library_fields:'+item_id
        v=require_version(c,scope,request,body.expected_version,{'field':body.field,'candidate_id':(field_view['selected'] or {}).get('candidate_id'),'item_id':item_id},body.model_dump(),'field_decision')
        value=store(c,TABLES[0],{'id':uid('fld'),'item_id':item_id,'field':body.field,'selection':selected,
            'reason':body.reason,'created_by':actor(request),'created_at':now(),'rule_version':'field-provenance-v1',
            'version':advance_version(c,scope,v),'rights_override':False})
        event(c,item_id,'field_adjudicated',{'decision_id':value['id']});return value


@router.post('/research-items/{item_id}/identity-relations',status_code=201)
def create_relation(item_id:str,body:Relation,request:Request):
    role(request,True)
    with db(request,CATALOG) as c:
        _get(c,'research_item',item_id);_get(c,'research_item',body.other_item_id)
        if item_id==body.other_item_id:fail('IDENTITY_SELF_RELATION','不能归并自身',422)
        if len(set(body.evidence_source_record_ids))!=len(body.evidence_source_record_ids):fail('IDENTITY_DUPLICATE_EVIDENCE','重复来源证据',422)
        pair={item_id,body.other_item_id};source_snapshots=[];covered=set()
        for identifier in body.evidence_source_record_ids:
            row=c.execute('SELECT item_id,data FROM source_record WHERE id=?',(identifier,)).fetchone()
            if not row or row['item_id'] not in pair:fail('IDENTITY_SOURCE_MISMATCH','来源证据不属于此作品关系',409)
            source_snapshots.append({'source_record_id':identifier,'item_id':row['item_id'],'sha256':digest(json.loads(row['data']))});covered.add(row['item_id'])
        if body.kind=='SAME_WORK' and covered!=pair:fail('IDENTITY_TWO_SIDED_EVIDENCE','归并需双方保留来源证据',409)
        for old in records(c,TABLES[1]):
            if relation_view(c,old['id'])['status']!='ACTIVE':continue
            oldpair={old['item_id'],old['other_item_id']}
            if oldpair==pair and ((body.kind=='SAME_WORK' and old['kind'] in {'CORRECTS','RETRACTS','REPRODUCES'}) or (old['kind']=='SAME_WORK' and body.kind in {'CORRECTS','RETRACTS','REPRODUCES'})):
                fail('IDENTITY_DISTINCT_WORK_RELATION','更正、撤稿、复现作品必须保持独立，先复核现有关系',409)
            if oldpair==pair and old['kind']==body.kind:fail('IDENTITY_RELATION_EXISTS','已有生效关系',409)
            if body.kind==old['kind']=='SAME_WORK' and oldpair.intersection(pair):fail('IDENTITY_GROUP_CONFLICT','先撤销现有二元归并再重新裁决',409)
        v=require_version(c,RELATION_SCOPE,request,body.expected_version,{'item_id':item_id,'other_item_id':body.other_item_id,'relation_version':current_version(c,RELATION_SCOPE)},body.model_dump(),'identity_relation')
        value=store(c,TABLES[1],{'id':uid('rel'),'item_id':item_id,'other_item_id':body.other_item_id,'kind':body.kind,
            'reason':body.reason,'source_snapshots':source_snapshots,'dependent_snapshot':dependency_snapshot(c,pair),
            'created_by':actor(request),'created_at':now(),'rule_version':'explicit-pair-grouping-v1',
            'version':advance_version(c,RELATION_SCOPE,v),'decision_scope':'ROLE_ATTESTATION_NOT_AUTOMATED_IDENTITY_PROOF'})
        event(c,item_id,'identity_relation_created',{'relation_id':value['id']});return relation_view(c,value['id'])


@router.get('/identity-relations/{identifier}')
def get_relation(identifier:str,request:Request):
    with db(request,CATALOG) as c:return relation_view(c,identifier)


@router.post('/identity-relations/{identifier}/undo',status_code=201)
def undo_relation(identifier:str,body:Undo,request:Request):
    role(request,True)
    with db(request,CATALOG) as c:
        relation=relation_view(c,identifier)
        if relation['status']=='UNDONE':fail('IDENTITY_ALREADY_UNDONE','归并关系已撤销',409)
        v=require_version(c,RELATION_SCOPE,request,body.expected_version,{'relation_id':identifier,'status':relation['status'],'relation_version':current_version(c,RELATION_SCOPE)},body.model_dump(),'identity_undo')
        result=store(c,TABLES[2],{'id':uid('undo'),'item_id':relation['item_id'],'relation_id':identifier,'relation_sha256':relation['content_sha256'],
            'reason':body.reason,'created_at':now(),'created_by':actor(request),'version':advance_version(c,RELATION_SCOPE,v)})
        event(c,relation['item_id'],'identity_relation_undone',{'undo_id':result['id']});return result


def conflict_view(c,receipt):
    decisions=[v for v in records(c,TABLES[3]) if v['receipt_id']==receipt['id']]
    if decisions:
        decision=decisions[0]
        row=c.execute('SELECT item_id,data FROM source_record WHERE id=?',(decision['source_record_id'],)).fetchone()
        if decision['receipt_sha256']!=digest(receipt) or not row or row['item_id']!=decision['item_id'] or digest(json.loads(row['data']))!=decision['source_record_sha256']:
            fail('IDENTITY_INTEGRITY','检索冲突回执或裁决来源变化',409)
    return {'receipt':receipt,'decision':decisions[0] if decisions else None,'current_status':'ADJUDICATED' if decisions else receipt['status']}


def receipt_read(c,identifier):
    row=c.execute('SELECT data FROM library_search_imports WHERE id=?',(identifier,)).fetchone()
    if not row:fail('IDENTITY_CONFLICT_NOT_FOUND','导入冲突不存在',404)
    return json.loads(row['data'])


@router.get('/research-import-conflicts/{identifier}')
def get_conflict(identifier:str,request:Request):
    with db(request,CATALOG) as c:return conflict_view(c,receipt_read(c,identifier))


@router.post('/research-import-conflicts/{identifier}/decisions',status_code=201)
def decide_conflict(identifier:str,body:ConflictDecision,request:Request):
    role(request,True)
    from .library_retrieval import _published,_record_id
    with db(request,CATALOG) as c:
        from .library_index_health import require_healthy,validate_catalog_schema
        validate_catalog_schema(c,require_receipts=False)
        require_healthy(c)
        receipt=receipt_read(c,identifier)
        if receipt['status']!='CONFLICT_REVIEW' or body.target_item_id not in receipt.get('candidate_item_ids',[]):
            fail('IDENTITY_CONFLICT_TARGET','必须选择冻结冲突中的候选作品',409)
        if conflict_view(c,receipt)['decision']:fail('IDENTITY_CONFLICT_DECIDED','冲突已裁决',409)
        result,job=_published(request,receipt['search_id'])
        if digest(result)!=receipt['search_snapshot_sha256']:fail('IDENTITY_INTEGRITY','原始检索快照变化',409)
        record=next((r for r in result['items'] if _record_id(r)==receipt['record_id']),None)
        if record is None:fail('IDENTITY_INTEGRITY','原始检索记录缺失',409)
        target=_get(c,'research_item',body.target_item_id)
        if target['kind']!=record['kind']:fail('IDENTITY_CONFLICT_KIND','作品类型不同不能用冲突裁决绑定',409)
        scope='library_import_decision:'+identifier
        v=require_version(c,scope,request,body.expected_version,{'receipt_id':identifier,'status':receipt['status']},body.model_dump(),'import_decision')
        srid=uid('sr');stamp=now()
        source={**record,'id':srid,'connector_record':record,'status':'MANUALLY_ADJUDICATED','actor':actor(request),
            'connector_provenance':{'search_id':receipt['search_id'],'search_snapshot_sha256':digest(result),'record_sha256':receipt['record_id'],
                'job_id':job['id'],'evidence_mode':result['evidence_mode'],'publication_scope':'FENCED_TERMINAL_RESULT'}}
        c.execute('INSERT INTO source_record VALUES(?,?,?,?)',(srid,body.target_item_id,stamp,json.dumps(source,ensure_ascii=False)))
        return store(c,TABLES[3],{'id':uid('iad'),'item_id':body.target_item_id,'receipt_id':identifier,'receipt_sha256':digest(receipt),
            'source_record_id':srid,'source_record_sha256':digest(source),'reason':body.reason,'created_at':stamp,'created_by':actor(request),
            'version':advance_version(c,scope,v),'alias_ownership_changed':False,'original_receipt_preserved':True})
