"""Immutable bilingual editions; review records are role attestations, not human goldens."""
from __future__ import annotations
from .admission import coordinated_mutation
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from .core import database, db, digest, now, uid
from .library import CATALOG, _get, actor, fail, verify_asset, translation_quality, event
from .versioning import current_version, require_version, advance_version
from .artifact_publication import stage_json, bind_after_commit, pending_guard, verify_publication, owner_reference, register_owner
from .library import _catalog_root

router=APIRouter()
TABLES=('library_translation_editions','library_translation_reviews','library_translation_withdrawals')


def init_db(var):
    with database(var,CATALOG) as c:
        for table in TABLES:
            c.execute(f'CREATE TABLE IF NOT EXISTS {table}(id TEXT PRIMARY KEY,scope_id TEXT NOT NULL,data TEXT NOT NULL)')
            for verb in (('DELETE',) if table == TABLES[0] else ('UPDATE','DELETE')):
                c.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_{verb.lower()} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'translation history immutable'); END")


        c.execute('DROP TRIGGER IF EXISTS library_translation_editions_update')
        c.execute("""CREATE TRIGGER library_translation_editions_update BEFORE UPDATE ON library_translation_editions
        WHEN NOT COALESCE((OLD.id=NEW.id AND OLD.scope_id=NEW.scope_id
          AND json_extract(OLD.data,'$.publication_intent') IS NOT NULL
          AND json_extract(OLD.data,'$.publication_ref') IS NULL
          AND json_extract(NEW.data,'$.publication_intent') IS NULL
          AND json_extract(OLD.data,'$.publication_intent')=json_extract(NEW.data,'$.publication_ref.publication_id')
          AND json_remove(OLD.data,'$.publication_intent')=json_remove(NEW.data,'$.publication_ref')),0)
        BEGIN SELECT RAISE(ABORT,'translation history immutable'); END""")


def _publication_owner(var,record):
    with sqlite3.connect((Path(var).resolve()/CATALOG).as_uri()+'?mode=ro',uri=True) as c:
        row=c.execute('SELECT data FROM library_translation_editions WHERE id=?',(record['owner_id'],)).fetchone()
    return 'COMMITTED' if row and owner_reference(json.loads(row[0])).get('publication_id')==record['id'] else 'ORPHAN'


register_owner('library_translation_edition',_publication_owner)


def _role(request):
    if actor(request) not in {'owner','researcher'}: fail('FORBIDDEN','仅研究者或所有者可以写译文记录',403)


def _read(c,table,identifier):
    if table not in TABLES: raise ValueError('invalid translation table')
    row=c.execute(f'SELECT scope_id,data FROM {table} WHERE id=?',(identifier,)).fetchone()
    if not row: fail('TRANSLATION_NOT_FOUND','译文版次或声明不存在',404)
    value=json.loads(row['data'])
    reference=None
    if table==TABLES[0]:
        pending_guard(value)
        if set(value)!={'id','scope_id','publication_ref'} or value['id']!=identifier or value['scope_id']!=row['scope_id']:
            fail('TRANSLATION_INTEGRITY','译文版次必须引用已发布文件',409)
        reference=value['publication_ref']
        manifest=verify_publication(_catalog_root(c),reference)
        if manifest['owner_kind']!='library_translation_edition' or manifest['owner_id']!=identifier:
            fail('TRANSLATION_INTEGRITY','译文发布所有者不符',409)
        value=json.loads((_catalog_root(c)/manifest['path']).read_text())
    if (value.get('id')!=identifier or value.get('scope_id')!=row['scope_id']
            or value.get('content_sha256')!=digest({k:v for k,v in value.items() if k!='content_sha256'})):
        fail('TRANSLATION_INTEGRITY','译文历史摘要异常',409)
    return {**value, **({'publication_ref':reference} if reference else {})}


def _all(c,table,scope):
    return [_read(c,table,row['id']) for row in c.execute(f'SELECT id FROM {table} WHERE scope_id=? ORDER BY rowid',(scope,))]


def _store(c,table,value):
    value={**value,'content_sha256':digest(value)}
    persisted=value
    if table==TABLES[0]:
        var=_catalog_root(c)
        reference=stage_json(var,'library_translation_edition',value['id'],uid('manual'),value)
        persisted={'id':value['id'],'scope_id':value['scope_id'],'publication_intent':reference['publication_id']}
        bind_after_commit(var,reference['publication_id'],CATALOG)
        value={**value,'publication_ref':reference}
    c.execute(f'INSERT INTO {table} VALUES(?,?,?)',(value['id'],value['scope_id'],json.dumps(persisted,ensure_ascii=False)))
    return value


def text_sha(value): return hashlib.sha256(value.encode()).hexdigest()


def _source(c,var,version_id,parse_id):
    from . import document_jobs as docs
    version=_get(c,'research_version',version_id)
    docs.require_rights(version,'local_parse','translate')
    verify_asset(Path(var),version)
    binding={'version_id':version_id,'parse_id':parse_id,'parse_result_sha256':None,'source_asset_id':None,'source_sha256':version.get('sha256')}
    if parse_id:
        parsed=docs.published(var,'document_parse',parse_id)
        task=docs.read_catalog(var,'document_task',parsed['task_id'])
        if parsed['version_id']!=version_id or task['version_id']!=version_id:
            fail('TRANSLATION_SOURCE_MISMATCH','解析不属于此固定原文版本',409)
        docs.source_bytes(var,task['source'])
        if task['source'].get('id'):
            asset=docs.read_catalog(var,'document_asset',task['source']['id'])
            docs.source_bytes(var,asset)
            if asset['version_id']!=version_id or asset['sha256']!=parsed['source_sha256']:
                fail('TRANSLATION_SOURCE_MISMATCH','解析资产版本或摘要不符',409)
        raw=parsed['segments']
        binding.update(parse_result_sha256=parsed['result_sha256'],source_asset_id=task['source'].get('id'),source_sha256=parsed['source_sha256'])
    else:
        raw=version.get('segments',[])
    if not raw or not binding['source_sha256']:
        fail('TRANSLATION_SOURCE_UNAVAILABLE','缺少可靠原文段落，不能补写译文',409)
    segments=[]
    for order,value in enumerate(raw):
        anchor=value['anchor']
        segments.append({'source_segment_id':anchor,'anchor':anchor,'original':value['original'],
            'original_sha256':text_sha(value['original']),'page':value.get('page'),'order':value.get('order',order),
            'bbox':value.get('bbox'),'formula_uncertain':value.get('formula_uncertain',False)})
    if len({s['source_segment_id'] for s in segments})!=len(segments):
        fail('TRANSLATION_SOURCE_MISMATCH','源段落身份重复',409)
    binding['segment_map_sha256']=digest(segments)
    return version,binding,segments


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)


class SegmentInput(Strict):
    source_segment_id:str=Field(min_length=1,max_length=300)
    translation:str=Field(min_length=1,max_length=20000)


class EditionInput(Strict):
    parse_id:str|None=None
    parent_edition_id:str|None=None
    origin:Literal['MANUAL_ENTRY','ASSISTANT_DRAFT','SYNTHETIC_FIXTURE']
    segments:list[SegmentInput]=Field(min_length=1,max_length=50)
    terminology_version:str=Field(min_length=1,max_length=100)
    reason:str=Field(min_length=1,max_length=5000)
    change_kind:Literal['INITIAL','WORDING_ONLY','SEMANTIC_CORRECTION']
    expected_version:int=Field(ge=0,strict=True)


class MachineInput(Strict):
    translation_id:str=Field(min_length=1,max_length=200)
    reason:str=Field(min_length=1,max_length=5000)
    expected_version:int=Field(ge=0,strict=True)


class ReviewInput(Strict):
    decision:Literal['ACCEPT','NEEDS_REVISION','SEMANTIC_ERROR']
    reason:str=Field(min_length=1,max_length=5000)
    expected_version:int=Field(ge=0,strict=True)


class WithdrawalInput(Strict):
    reason:str=Field(min_length=1,max_length=5000)
    expected_version:int=Field(ge=0,strict=True)


def _view(c,var,identifier,*,candidate=None):
    edition=candidate if candidate is not None else _read(c,TABLES[0],identifier)
    _,binding,source=_source(c,var,edition['version_id'],edition['parse_id'])
    if binding!=edition['source_binding']:
        fail('TRANSLATION_SOURCE_MISMATCH','固定原文或解析摘要已变化',409)
    translated={s['source_segment_id']:s for s in edition['segments']}
    segments=[]
    for original in source:
        content=translated.get(original['source_segment_id'])
        segments.append({**original,**(content or {'translation':None,'translation_sha256':None,'issues':[], 'status':'UNTRANSLATED'})})
    reviews=_all(c,TABLES[1],identifier);withdrawals=_all(c,TABLES[2],identifier)
    for record in reviews+withdrawals:
        if record['edition_sha256']!=edition['content_sha256']:
            fail('TRANSLATION_INTEGRITY','审核或撤回引用版次摘要异常',409)
    from .library_lineage import source_eligibility
    reasons=list(source_eligibility(c,edition['item_id'],[edition['version_id']])['reasons'])
    if any(s['issues'] for s in edition['segments']): reasons.append({'code':'TRANSLATION_QA_FAILED','edition_id':identifier})
    if withdrawals: reasons.append({'code':'TRANSLATION_WITHDRAWN','edition_id':identifier,'withdrawal_id':withdrawals[-1]['id']})
    if any(r['decision']=='SEMANTIC_ERROR' for r in reviews): reasons.append({'code':'TRANSLATION_SEMANTIC_ERROR','edition_id':identifier})
    family=[_read(c,TABLES[0],r['id']) for r in c.execute('SELECT id FROM library_translation_editions WHERE scope_id=? AND id!=?',(edition['version_id'],identifier))]
    children=[e for e in family if e.get('parent_edition_id')==identifier and e['change_kind']=='SEMANTIC_CORRECTION']
    ancestor=edition
    visited={identifier}
    for _ in range(128):
        if ancestor['change_kind']!='WORDING_ONLY' or not ancestor.get('parent_edition_id'): break
        parent_id=ancestor['parent_edition_id']
        if parent_id in visited: fail('TRANSLATION_INTEGRITY','译文先祖循环',409)
        visited.add(parent_id)
        ancestor=_read(c,TABLES[0],parent_id)
        if ancestor['version_id']!=edition['version_id'] or ancestor['source_binding']!=edition['source_binding']:
            fail('TRANSLATION_INTEGRITY','译文先祖来源不符',409)
        parent_reviews=_all(c,TABLES[1],parent_id)
        if any(r['edition_sha256']!=ancestor['content_sha256'] for r in parent_reviews):
            fail('TRANSLATION_INTEGRITY','先祖审核摘要不符',409)
        if any(r['decision']=='SEMANTIC_ERROR' for r in parent_reviews) or any(e.get('parent_edition_id')==parent_id and e['change_kind']=='SEMANTIC_CORRECTION' for e in family):
            reasons.append({'code':'TRANSLATION_ANCESTOR_SEMANTIC_ERROR','edition_id':identifier,'ancestor_edition_id':parent_id})
    else: fail('TRANSLATION_ANCESTRY_BUDGET','译文继承超过128层，需显式复核',409)
    if children: reasons.append({'code':'TRANSLATION_SEMANTIC_CORRECTION','edition_id':identifier,'corrected_by':[e['id'] for e in children]})
    accepted=reviews[-1] if reviews and reviews[-1]['decision']=='ACCEPT' and reviews[-1]['independence']=='INDEPENDENT_ROLE' else None
    if not accepted: reasons.append({'code':'TRANSLATION_INDEPENDENT_ATTESTATION_REQUIRED','edition_id':identifier})
    return {**edition,'segments':segments,'reviews':reviews,'withdrawals':withdrawals,
        'review_version':current_version(c,'translation_review:'+identifier),
        'coverage':{'source_segments':len(source),'translated_segments':len(translated),
            'fraction':len(translated)/len(source),'scope':'AVAILABLE_SOURCE_SEGMENTS_NOT_DOCUMENT_LAYOUT_COMPLETENESS'},
        'current_eligibility':{'eligible':not reasons,'reasons':reasons},
        'accepted_review':accepted,'status':'REVIEW_ATTESTED' if not reasons else 'QA_FAILED' if any(s['issues'] for s in edition['segments']) else 'REVIEW_REQUIRED',
        'official_translation':False,'human_semantic_goldens_verified':False}


def _create(c,var,version_id,body,request,provenance=None):
    parent=_view(c,var,body.parent_edition_id) if body.parent_edition_id else None
    if (parent is None)!=(body.change_kind=='INITIAL'):
        fail('TRANSLATION_PARENT_REQUIRED','初版与修订必须明确前版关系',422)
    if parent and (parent['version_id']!=version_id or parent['parse_id']!=body.parse_id):
        fail('TRANSLATION_SOURCE_MISMATCH','修订必须保持同一原文和解析版本',409)
    if parent and body.change_kind=='WORDING_ONLY' and not parent['current_eligibility']['eligible']:
        fail('TRANSLATION_CORRECTION_REQUIRED','失效或未通过审核的版次不得用措辞修订取得资格',409)
    version,binding,source=_source(c,var,version_id,body.parse_id)
    index={s['source_segment_id']:s for s in source}
    if len({s.source_segment_id for s in body.segments})!=len(body.segments) or any(s.source_segment_id not in index for s in body.segments):
        fail('TRANSLATION_SOURCE_MISMATCH','译段身份重复或不属于固定原文',422)
    selected={s['source_segment_id']:s for s in parent['segments'] if s['translation'] is not None} if parent else {}
    for supplied in body.segments:
        original=index[supplied.source_segment_id]
        issues=translation_quality(original['original'],supplied.translation)
        selected[supplied.source_segment_id]={'source_segment_id':supplied.source_segment_id,
            'translation':supplied.translation,'translation_sha256':text_sha(supplied.translation),
            'original_sha256':original['original_sha256'],'issues':issues,'status':'QA_FAILED' if issues else 'NEEDS_REVIEW'}
    if len(selected)>50: fail('TRANSLATION_SEGMENT_BUDGET','版次最多50个译段，未译源段仍保留分母',422)
    if body.change_kind=='WORDING_ONLY' and any(s['issues'] for s in selected.values()):
        fail('TRANSLATION_WORDING_QA','措辞修订存在机械语义阻断，须明确重大更正',409)
    version_no=require_version(c,'translation_editions:'+version_id,request,body.expected_version,{},body.model_dump(),'translation_edition')
    origin=provenance['origin'] if provenance else body.origin
    value={'id':uid('ted'),'scope_id':version_id,'version_id':version_id,'parse_id':body.parse_id,
        'item_id':version['item_id'],'source_sha256':binding['source_sha256'],'source_asset_id':binding['source_asset_id'],
        'source_binding':binding,'parent_edition_id':body.parent_edition_id,'origin':origin,
        'provenance':provenance or {'origin':body.origin,'verification':'USER_DECLARED','provider':None,'model':None,
            'prompt_version':None,'parameters':None,'started_at':None,'finished_at':None,'cost':None,'external_calls':0},
        'segments':[{k:v for k,v in s.items() if k in {'source_segment_id','translation','translation_sha256','original_sha256','issues','status'}} for s in selected.values()],
        'terminology_version':body.terminology_version,'reason':body.reason,'change_kind':body.change_kind,
        'created_at':now(),'created_by':actor(request),'edition_number':advance_version(c,'translation_editions:'+version_id,version_no),
        'review_scope':'ROLE_ATTESTATION_NOT_HUMAN_GOLDEN','qa_version':'numeric-formula-negation-v1'}
    stored=_store(c,TABLES[0],value)
    event(c,version['item_id'],'translation_edition_created',{'edition_id':stored['id'],'parent_edition_id':body.parent_edition_id,'change_kind':body.change_kind})
    return _view(c,var,stored['id'],candidate=stored)


@router.post('/research-versions/{version_id}/translation-editions',status_code=201)
@coordinated_mutation
def create_edition(version_id:str,body:EditionInput,request:Request):
    _role(request)
    with db(request,CATALOG) as c:return _create(c,request.app.state.var_dir,version_id,body,request)


@router.post('/research-versions/{version_id}/translation-editions/from-machine',status_code=201)
@coordinated_mutation
def from_machine(version_id:str,body:MachineInput,request:Request):
    _role(request)
    from . import document_jobs as docs
    var=request.app.state.var_dir
    machine=docs.published(var,'document_translation',body.translation_id)
    task=docs.read_catalog(var,'document_task',machine['task_id'])
    if machine['version_id']!=version_id or task['version_id']!=version_id or machine['parse_id']!=task['parse_id']:
        fail('TRANSLATION_SOURCE_MISMATCH','机器译文与固定原文解析不一致',409)
    scope=machine.get('transport_scope','UNVERIFIED_TRANSPORT')
    origin='MACHINE_PUBLISHED' if scope=='PROVIDER_REQUEST' else 'SYNTHETIC_FIXTURE' if scope=='SYNTHETIC_FIXTURE' else 'UNVERIFIED_TRANSPORT'
    provenance={'origin':origin,'verification':'PUBLISHED_WORKER_ARTIFACT','translation_id':machine['id'],
        'translation_result_sha256':machine['result_sha256'],'transport_scope':scope,'provider':machine.get('provider'),
        'model':machine.get('model'),'prompt_version':machine.get('prompt_version'),'parameters':task.get('provider_config'),
        'started_at':machine.get('started_at'),'finished_at':machine.get('finished_at'),'cost':machine.get('actual_cost'),
        'cost_status':machine.get('cost_status'),'human_reviewed':False}
    # Exclude credential refs/endpoints from edition display and exported metadata.
    provenance['parameters']={'temperature':0,'max_output_tokens':task['max_output_tokens']}
    parsed=docs.published(var,'document_parse',machine['parse_id'])
    anchors={s['id']:s['anchor'] for s in parsed['segments']}
    if len(anchors)!=len(parsed['segments']) or any(s['id'] not in anchors for s in machine['segments']):
        fail('TRANSLATION_SOURCE_MISMATCH','机器译文段落与固定解析映射不符',409)
    raw={'parse_id':machine['parse_id'],'origin':'SYNTHETIC_FIXTURE','segments':[{'source_segment_id':anchors[s['id']],'translation':s['translation']} for s in machine['segments']],
         'terminology_version':task.get('terminology_version','UNRECORDED'),'reason':body.reason,'change_kind':'INITIAL','expected_version':body.expected_version}
    with db(request,CATALOG) as c:return _create(c,var,version_id,EditionInput.model_validate(raw),request,provenance)


@router.get('/research-versions/{version_id}/translation-editions')
def editions(version_id:str,request:Request):
    with db(request,CATALOG) as c:
        _get(c,'research_version',version_id)
        return {'items':[_view(c,request.app.state.var_dir,v['id']) for v in _all(c,TABLES[0],version_id)],
                'version':current_version(c,'translation_editions:'+version_id)}


@router.get('/translation-editions/{identifier}')
def edition(identifier:str,request:Request):
    with db(request,CATALOG) as c:return _view(c,request.app.state.var_dir,identifier)


@router.post('/translation-editions/{identifier}/reviews',status_code=201)
@coordinated_mutation
def review(identifier:str,body:ReviewInput,request:Request):
    _role(request)
    with db(request,CATALOG) as c:
        edition=_view(c,request.app.state.var_dir,identifier)
        if body.decision=='ACCEPT' and any(s['issues'] for s in edition['segments']):
            fail('TRANSLATION_QA_FAILED','机械阻断未修复，不能声明接受',409)
        version=require_version(c,'translation_review:'+identifier,request,body.expected_version,{},body.model_dump(),'translation_review')
        record={**body.model_dump(exclude={'expected_version'}),'id':uid('ter'),'scope_id':identifier,'edition_id':identifier,
            'edition_sha256':edition['content_sha256'],'created_at':now(),'reviewed_by':actor(request),
            'independence':'SELF_REVIEW' if actor(request)==edition['created_by'] else 'INDEPENDENT_ROLE',
            'review_scope':'ROLE_ATTESTATION_NOT_HUMAN_GOLDEN','human_semantic_goldens_verified':False,
            'version':advance_version(c,'translation_review:'+identifier,version)}
        result=_store(c,TABLES[1],record);event(c,edition['item_id'],'translation_review_recorded',{'edition_id':identifier,'review_id':result['id']})
        return result


@router.post('/translation-editions/{identifier}/withdrawals',status_code=201)
@coordinated_mutation
def withdraw(identifier:str,body:WithdrawalInput,request:Request):
    _role(request)
    with db(request,CATALOG) as c:
        edition=_view(c,request.app.state.var_dir,identifier)
        version=require_version(c,'translation_review:'+identifier,request,body.expected_version,{},body.model_dump(),'translation_withdrawal')
        value={**body.model_dump(exclude={'expected_version'}),'id':uid('tew'),'scope_id':identifier,'edition_id':identifier,
            'edition_sha256':edition['content_sha256'],'created_at':now(),'withdrawn_by':actor(request),
            'version':advance_version(c,'translation_review:'+identifier,version)}
        result=_store(c,TABLES[2],value);event(c,edition['item_id'],'translation_withdrawn',{'edition_id':identifier,'withdrawal_id':result['id']})
        return result


def evidence_binding(c,var,evidence,require_eligible=False):
    identifier=evidence.get('translation_edition_id')
    if not identifier:return None
    edition=_view(c,var,identifier)
    segment=next((s for s in edition['segments'] if s['source_segment_id']==evidence.get('translation_segment_id')),None)
    if (edition['version_id']!=evidence['version_id'] or edition['parse_id']!=evidence.get('parse_id')
            or edition['source_sha256']!=evidence['source_sha256'] or not segment or segment['translation'] is None
            or segment['anchor']!=evidence['anchor'] or evidence['quote'] not in segment['original']
            or not evidence.get('translated_quote') or evidence['translated_quote'] not in segment['translation']):
        fail('TRANSLATION_EVIDENCE_MISMATCH','证据原文、译段与冻结译文版次不一致',409)
    frozen=evidence.get('translation_snapshot')
    if frozen:
        review=_read(c,TABLES[1],frozen['review_id'])
        expected={'edition_id':identifier,'edition_sha256':edition['content_sha256'],
            'segment_id':segment['source_segment_id'],'translation_sha256':segment['translation_sha256'],
            'review_id':review['id'],'review_sha256':review['content_sha256']}
        if (frozen!=expected or review['edition_id']!=identifier or review['decision']!='ACCEPT'
                or review['independence']!='INDEPENDENT_ROLE' or review['edition_sha256']!=edition['content_sha256']):
            fail('TRANSLATION_EVIDENCE_MISMATCH','冻结译文审核快照异常',409)
    else:
        review=edition['accepted_review']
        if not review:fail('TRANSLATION_REVIEW_REQUIRED','译文证据须先完成独立角色审核声明',409)
        expected={'edition_id':identifier,'edition_sha256':edition['content_sha256'],
            'segment_id':segment['source_segment_id'],'translation_sha256':segment['translation_sha256'],
            'review_id':review['id'],'review_sha256':review['content_sha256']}
    if require_eligible and not edition['current_eligibility']['eligible']:
        fail('TRANSLATION_REVIEW_REQUIRED','译文已失效或待复核，禁止新的证据采用',409)
    return expected


def evidence_eligibility(c,var,ids):
    reasons=[]
    for identifier in ids:
        row=c.execute('SELECT data FROM evidence WHERE id=?',(identifier,)).fetchone()
        if not row:fail('LIBRARY_EVIDENCE_MISSING','依赖证据缺失',409)
        evidence=json.loads(row['data'])
        if evidence.get('translation_edition_id'):
            evidence_binding(c,var,evidence)
            edition=_view(c,var,evidence['translation_edition_id'])
            reasons.extend(edition['current_eligibility']['reasons'])
    return {'eligible':not reasons,'reasons':reasons}


def require_evidence_eligible(c,var,ids):
    value=evidence_eligibility(c,var,ids)
    if not value['eligible']:fail('TRANSLATION_REVIEW_REQUIRED','所引用译文需要重新审核；历史事实保留',409)
    return value


def evidence_overlay(c,var,value):
    if not value.get('translation_edition_id'):return value
    eligibility=evidence_eligibility(c,var,[value['id']])
    return {**value,'current_eligibility':eligibility,'effective_status':'CURRENT' if eligibility['eligible'] else 'TRANSLATION_REVIEW_REQUIRED'}


def review_overlay(c,var,value):
    ids=value.get('evidence') if isinstance(value.get('evidence'),list) else []
    linked=bool(value.get('translation_snapshots'))
    for identifier in ids:
        row=c.execute('SELECT data FROM evidence WHERE id=?',(identifier,)).fetchone()
        if row and json.loads(row['data']).get('translation_edition_id'):
            linked=True
            break
    # Historical and original-only reviews retain their exact stored read shape.
    # Eligibility projections describe only an actually registered translation dependency.
    if not linked:return value
    eligibility=evidence_eligibility(c,var,ids)
    return {**value,'current_eligibility':eligibility,'effective_status':value.get('status') if eligibility['eligible'] else 'TRANSLATION_REVIEW_REQUIRED',
            'unstructured_score_evidence_linkage':'UNKNOWN_NOT_INFERRED'}


def comparison_translation_overlay(var,comparison_id):
    from . import library_governance as governance, library_lineage as lineage
    corrections=[]
    with database(var,CATALOG) as c:
        for table in ('library_experiment_links','library_adoptions'):
            for row in c.execute(f'SELECT id FROM {table}'):
                value=lineage._read(c,table,row['id']) if table=='library_experiment_links' else governance._read(c,table,row['id'])
                if value['comparison_id']!=comparison_id:continue
                card=governance._read(c,'library_integration_cards',value['integration_card_id'])
                status=evidence_eligibility(c,var,card['evidence_ids'])
                corrections.extend(status['reasons'])
    return {'comparison_id':comparison_id,'corrections':corrections,'historical_report_preserved':True,
            'current_eligibility':{'eligible':not corrections,'reasons':corrections}}


@router.get('/translation-editions/{identifier}/impact')
def impact(identifier:str,request:Request):
    from . import library_governance as governance, library_lineage as lineage
    var=request.app.state.var_dir
    with db(request,CATALOG) as c:
        edition=_view(c,var,identifier)
        impacted_editions={identifier}
        for row in c.execute('SELECT id FROM library_translation_editions WHERE scope_id=?',(edition['version_id'],)):
            if row['id']==identifier:continue
            descendant=_view(c,var,row['id'])
            if any(reason.get('ancestor_edition_id')==identifier for reason in descendant['current_eligibility']['reasons']):
                impacted_editions.add(row['id'])
        affected={k:[] for k in ('evidence','reviews','cards','experiment_links','comparisons','adoptions')}
        affected['translation_editions']=sorted(impacted_editions)
        for row in c.execute('SELECT id,data FROM evidence'):
            if json.loads(row['data']).get('translation_edition_id') in impacted_editions:affected['evidence'].append(row['id'])
        for row in c.execute('SELECT id,data FROM review'):
            value=json.loads(row['data'])
            if isinstance(value.get('evidence'),list) and set(value['evidence']).intersection(affected['evidence']):affected['reviews'].append(row['id'])
        for row in c.execute('SELECT id FROM library_integration_cards'):
            card=governance._read(c,'library_integration_cards',row['id'])
            if set(card['evidence_ids']).intersection(affected['evidence']):affected['cards'].append(card['id'])
        for table,key in (('library_experiment_links','experiment_links'),('library_adoptions','adoptions')):
            for row in c.execute(f'SELECT id FROM {table}'):
                obj=lineage._read(c,table,row['id']) if table=='library_experiment_links' else governance._read(c,table,row['id'])
                if obj['integration_card_id'] in affected['cards']:
                    affected[key].append(obj['id']);affected['comparisons'].append(obj['comparison_id'])
        return {'edition':edition,'affected':{k:sorted(set(v)) for k,v in affected.items()},
                'current_eligibility':edition['current_eligibility'],
                'limitations':['UNREGISTERED_FREE_TEXT_SCORE_LINKAGE_UNKNOWN','ROLE_ATTESTATIONS_NOT_HUMAN_SEMANTIC_GOLDENS'],
                'historical_reports_preserved':True}
