"""Published reparse difference artifacts; mappings never retarget evidence automatically."""
from __future__ import annotations
import json
import sqlite3
from collections import Counter,defaultdict
from pathlib import Path
from fastapi import APIRouter,Request
from pydantic import BaseModel,ConfigDict,Field
from .core import database,db,digest,now,uid
from .library import CATALOG,_get,actor,fail,_catalog_root
from .versioning import current_version,require_version,advance_version
from .artifact_publication import stage_json,bind_after_commit,pending_guard,verify_publication,owner_reference,register_owner
from .library_identity import role

router=APIRouter()
TABLE='library_parse_mappings'


def owner(var,record):
    with sqlite3.connect((Path(var).resolve()/CATALOG).as_uri()+'?mode=ro',uri=True) as c:
        row=c.execute('SELECT data FROM library_parse_mappings WHERE id=?',(record['owner_id'],)).fetchone()
    return 'COMMITTED' if row and owner_reference(json.loads(row[0])).get('publication_id')==record['id'] else 'ORPHAN'
register_owner('library_parse_mapping',owner)


def init_db(var):
    with database(var,CATALOG) as c:
        c.execute('CREATE TABLE IF NOT EXISTS library_parse_mappings(id TEXT PRIMARY KEY,version_id TEXT NOT NULL,data TEXT NOT NULL)')
        c.execute("CREATE TRIGGER IF NOT EXISTS library_parse_mappings_delete BEFORE DELETE ON library_parse_mappings BEGIN SELECT RAISE(ABORT,'parse mapping immutable'); END")
        c.execute("""CREATE TRIGGER IF NOT EXISTS library_parse_mappings_update BEFORE UPDATE ON library_parse_mappings
        WHEN NOT COALESCE((OLD.id=NEW.id AND OLD.version_id=NEW.version_id
        AND json_extract(OLD.data,'$.publication_intent') IS NOT NULL AND json_extract(OLD.data,'$.publication_ref') IS NULL
        AND json_extract(NEW.data,'$.publication_intent') IS NULL
        AND json_extract(OLD.data,'$.publication_intent')=json_extract(NEW.data,'$.publication_ref.publication_id')
        AND json_remove(OLD.data,'$.publication_intent')=json_remove(NEW.data,'$.publication_ref')),0)
        BEGIN SELECT RAISE(ABORT,'parse mapping immutable'); END""")


def normalized(text):return ' '.join(text.split())


def difference(old,new):
    """Exact normalized-text candidates, with all overlap ambiguity retained."""
    if len(old)>1000 or len(new)>1000:fail('PARSE_MAPPING_BUDGET','每次最多核对1000个源段',422)
    for segments in (old,new):
        if len({s['id'] for s in segments})!=len(segments):fail('PARSE_MAPPING_SEGMENT_ID','解析段落身份重复',409)
    before=[normalized(s['original']) for s in old];after=[normalized(s['original']) for s in new]
    edges=[];exact_old=set();exact_new=set()
    lookup=defaultdict(list)
    for j,text in enumerate(after):
        if text:lookup[text].append(j)
    for i,text in enumerate(before):
        for j in lookup.get(text,[]):
            edges.append(('UNCHANGED',(i,),(j,)));exact_old.add(i);exact_new.add(j)
            if len(edges)>10000:fail('PARSE_MAPPING_BUDGET','歧义候选超过10000条，需缩小核对范围',422)
    # Bound concatenations to adjacent 2..4 paragraphs. Repeated candidates are never first-match winners.
    for source,target,excluded_source,excluded_target,kind in ((before,after,exact_old,exact_new,'SPLIT'),(after,before,exact_new,exact_old,'MERGE')):
        windows=defaultdict(list)
        for start in range(len(target)):
            for size in range(2,5):
                indices=tuple(range(start,start+size))
                if start+size<=len(target):
                    windows[' '.join(target[j] for j in indices)].append(indices)
        for i,text in enumerate(source):
            if not text:continue
            for indices in windows.get(text,[]):
                edges.append((kind,(i,),indices) if kind=='SPLIT' else (kind,indices,(i,)))
                if len(edges)>10000:fail('PARSE_MAPPING_BUDGET','歧义候选超过10000条，需缩小核对范围',422)
    old_degree=Counter(i for _,left,_ in edges for i in left);new_degree=Counter(j for _,_,right in edges for j in right)
    mappings=[]
    def entry(status,left,right,reason):
        return {'status':status,'old_segment_ids':[old[i]['id'] for i in left],'new_segment_ids':[new[j]['id'] for j in right],
            'old_locations':[old[i] for i in left],'new_locations':[new[j] for j in right],'reason':reason}
    for kind,left,right in edges:
        ambiguous=any(old_degree[i]>1 for i in left) or any(new_degree[j]>1 for j in right)
        mappings.append(entry('AMBIGUOUS' if ambiguous else kind,left,right,'MULTIPLE_EXACT_CANDIDATES' if ambiguous else 'EXACT_WHITESPACE_NORMALIZED_TEXT_NOT_SEMANTIC_PROOF'))
    for i in range(len(old)):
        if i not in old_degree:mappings.append(entry('UNMAPPED',(i,),(),'OLD_SEGMENT_WITHOUT_EXACT_ALIGNMENT'))
    for j in range(len(new)):
        if j not in new_degree:mappings.append(entry('UNMAPPED',(),(j,),'NEW_SEGMENT_WITHOUT_EXACT_ALIGNMENT'))
    return mappings


def parse_source(var,identifier,version_id):
    from . import document_jobs as docs
    parsed=docs.published(var,'document_parse',identifier)
    task=docs.read_catalog(var,'document_task',parsed['task_id'])
    source=task['source'];docs.source_bytes(var,source)
    if parsed['version_id']!=version_id or task['version_id']!=version_id or parsed['source_sha256']!=source['sha256']:
        fail('PARSE_MAPPING_SOURCE','解析不属于固定原文',409)
    if source.get('id'):
        asset=docs.read_catalog(var,'document_asset',source['id']);docs.source_bytes(var,asset)
        if asset['version_id']!=version_id or asset['sha256']!=source['sha256']:fail('PARSE_MAPPING_SOURCE','解析资产不匹配',409)
    if not parsed.get('segments'):fail('PARSE_MAPPING_EMPTY','空解析不能形成段落映射',409)
    binding={'parse_id':identifier,'result_sha256':parsed['result_sha256'],'source_sha256':source['sha256'],'source_asset_id':source.get('id'),
        'parser':parsed.get('parser'),'parser_version':parsed.get('parser_version'),'task_sha256':digest(task)}
    return parsed,binding


def read(c,var,identifier):
    row=c.execute('SELECT version_id,data FROM library_parse_mappings WHERE id=?',(identifier,)).fetchone()
    if not row:fail('PARSE_MAPPING_NOT_FOUND','解析映射不存在',404)
    envelope=json.loads(row['data']);pending_guard(envelope)
    if set(envelope)!={'id','version_id','publication_ref'} or envelope['id']!=identifier or envelope['version_id']!=row['version_id']:
        fail('PARSE_MAPPING_INTEGRITY','解析映射必须引用已发布产物',409)
    manifest=verify_publication(var,envelope['publication_ref'])
    if manifest['owner_kind']!='library_parse_mapping' or manifest['owner_id']!=identifier:fail('PARSE_MAPPING_INTEGRITY','解析映射发布身份不符',409)
    value=json.loads((Path(var)/manifest['path']).read_text())
    if value.get('id')!=identifier or value.get('version_id')!=row['version_id'] or value.get('content_sha256')!=digest({k:v for k,v in value.items() if k!='content_sha256'}):
        fail('PARSE_MAPPING_INTEGRITY','解析映射摘要不符',409)
    for key in ('old','new'):
        _,binding=parse_source(var,value[key]['parse_id'],value['version_id'])
        if binding!=value[key]:fail('PARSE_MAPPING_INTEGRITY','解析映射源快照变化',409)
    return {**value,'publication_ref':envelope['publication_ref']}


class MappingInput(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    old_parse_id:str=Field(min_length=1,max_length=200)
    new_parse_id:str=Field(min_length=1,max_length=200)
    reason:str=Field(min_length=1,max_length=5000)
    expected_version:int=Field(ge=0,strict=True)


@router.post('/research-versions/{version_id}/parse-mappings',status_code=201)
def create(version_id:str,body:MappingInput,request:Request):
    role(request);var=request.app.state.var_dir
    with db(request,CATALOG) as c:
        _get(c,'research_version',version_id)
        if body.old_parse_id==body.new_parse_id:fail('PARSE_MAPPING_SAME_PARSE','必须选择两个不同已发布解析',422)
        old,before=parse_source(var,body.old_parse_id,version_id);new,after=parse_source(var,body.new_parse_id,version_id)
        if (before['source_sha256'],before['source_asset_id'])!=(after['source_sha256'],after['source_asset_id']):
            fail('PARSE_MAPPING_SOURCE','重解析映射限定同一原文字节及资产，不能替换来源',409)
        mappings=difference(old['segments'],new['segments']);scope='library_parse_mappings:'+version_id
        v=require_version(c,scope,request,body.expected_version,{'version_id':version_id,'mapping_version':current_version(c,scope)},body.model_dump(),'parse_mapping')
        value={'id':uid('pmap'),'version_id':version_id,'old':before,'new':after,'mappings':mappings,
            'counts':dict(Counter(m['status'] for m in mappings)),'created_at':now(),'created_by':actor(request),'reason':body.reason,
            'version':advance_version(c,scope,v),'algorithm':'exact-normalized-adjacent-up-to-four-v1','automatic_rebinding':False,
            'scope':'SAME_SOURCE_REPARSE_NOT_LAYOUT_OR_OCR_ACCEPTANCE'}
        value['content_sha256']=digest(value)
        reference=stage_json(var,'library_parse_mapping',value['id'],uid('manual'),value)
        c.execute('INSERT INTO library_parse_mappings VALUES(?,?,?)',(value['id'],version_id,json.dumps({'id':value['id'],'version_id':version_id,'publication_intent':reference['publication_id']})))
        bind_after_commit(var,reference['publication_id'],CATALOG)
        return {**value,'publication_ref':reference}


@router.get('/research-versions/{version_id}/parse-mappings')
def listing(version_id:str,request:Request):
    with db(request,CATALOG) as c:
        _get(c,'research_version',version_id)
        return {'items':[read(c,request.app.state.var_dir,r['id']) for r in c.execute('SELECT id FROM library_parse_mappings WHERE version_id=? ORDER BY rowid',(version_id,))],
            'version':current_version(c,'library_parse_mappings:'+version_id)}


@router.get('/parse-mappings/{identifier}')
def detail(identifier:str,request:Request):
    with db(request,CATALOG) as c:return read(c,request.app.state.var_dir,identifier)
