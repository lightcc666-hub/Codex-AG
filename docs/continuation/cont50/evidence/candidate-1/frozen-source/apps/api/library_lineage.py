"""Explicit evidence lineage and human-confirmed source-change review overlays.

No source notice runs code, mutates historical approvals, or authorizes trading.
"""
from __future__ import annotations
from .admission import coordinated_mutation
import json
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from .core import database, db, digest, now, uid
from .library import CATALOG, _get, actor, fail, event, safe_url, verify_asset
from .versioning import current_version, require_version, advance_version

router=APIRouter()
TABLES=('library_experiment_links','library_source_changes','library_source_change_decisions','library_source_change_reviews')


def init_db(var):
    with database(var,CATALOG) as c:
        for table in TABLES:
            c.execute(f'CREATE TABLE IF NOT EXISTS {table}(id TEXT PRIMARY KEY,item_id TEXT NOT NULL,data TEXT NOT NULL)')
            for verb in ('UPDATE','DELETE'):
                c.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_{verb.lower()} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'library lineage immutable'); END")


def _write_role(request,owner=False):
    if actor(request) not in ({'owner'} if owner else {'owner','researcher'}):
        fail('LIBRARY_OWNER_REVIEW_REQUIRED' if owner else 'FORBIDDEN','此操作需要相应研究或独立审核角色',403)


def _read(c,table,identifier):
    if table not in TABLES: raise ValueError('invalid lineage table')
    row=c.execute(f'SELECT item_id,data FROM {table} WHERE id=?',(identifier,)).fetchone()
    if not row: fail('LIBRARY_LINEAGE_NOT_FOUND','资料关系对象不存在',404)
    obj=json.loads(row['data'])
    if (obj.get('id')!=identifier or obj.get('item_id')!=row['item_id']
            or obj.get('content_sha256')!=digest({k:v for k,v in obj.items() if k!='content_sha256'})):
        fail('LIBRARY_LINEAGE_INTEGRITY','资料关系记录摘要异常',409)
    return obj


def _all(c,table,item_id):
    return [_read(c,table,row['id']) for row in c.execute(f'SELECT id FROM {table} WHERE item_id=? ORDER BY rowid',(item_id,))]


def _store(c,table,obj):
    value={**obj,'content_sha256':digest(obj)}
    c.execute(f'INSERT INTO {table} VALUES(?,?,?)',(value['id'],value['item_id'],json.dumps(value,ensure_ascii=False)))
    return value


def resolve_evidence(c,var,item_id,version_id,evidence_id):
    """Resolve actual immutable source bytes without overwriting the version metadata."""
    from . import document_jobs as docs
    version=_get(c,'research_version',version_id)
    if version['item_id']!=item_id: fail('LIBRARY_CROSS_VERSION','证据版本不属于条目',409)
    verify_asset(Path(var),version)
    docs.require_rights(version,'local_parse')
    row=c.execute('SELECT data FROM evidence WHERE id=?',(evidence_id,)).fetchone()
    if not row: fail('LIBRARY_EVIDENCE_MISSING','原文证据不存在',409)
    evidence=json.loads(row['data'])
    if evidence.get('item_id')!=item_id or evidence.get('version_id')!=version_id:
        fail('LIBRARY_CROSS_VERSION','证据不属于条目固定版本',409)
    snapshot={'id':evidence_id,'sha256':digest(evidence),'source_sha256':evidence.get('source_sha256')}
    if evidence.get('parse_id'):
        parsed=docs.published(var,'document_parse',evidence['parse_id'])
        task=docs.read_catalog(var,'document_task',parsed['task_id'])
        source=task['source']
        docs.source_bytes(var,source)
        if source.get('id'):
            asset=docs.read_catalog(var,'document_asset',source['id'])
            docs.source_bytes(var,asset)
            if asset['version_id']!=version_id or asset['sha256']!=source['sha256']:
                fail('LIBRARY_CROSS_VERSION','解析原件绑定变化',409)
        if (parsed['version_id']!=version_id or task['version_id']!=version_id
                or parsed['source_sha256']!=source['sha256'] or evidence.get('source_sha256')!=source['sha256']
                or evidence.get('parse_result_sha256')!=parsed['result_sha256']
                or evidence.get('source_asset_id')!=source.get('id')):
            fail('LIBRARY_CROSS_VERSION','解析证据的原件或版本摘要不符',409)
        segments=parsed['segments']
        snapshot.update(parse_id=parsed['id'],parse_result_sha256=parsed['result_sha256'],
            source_asset_id=source.get('id'),version_id=version_id,anchor=evidence['anchor'],
            quote_sha256=digest(evidence['quote']))
        version={**version,'sha256':source['sha256']}
    else:
        segments=version.get('segments',[])
    segment=next((s for s in segments if s['anchor']==evidence.get('anchor')),None)
    if evidence.get('source_sha256')!=version.get('sha256') or not segment or evidence.get('quote') not in segment['original']:
        fail('LIBRARY_CROSS_VERSION','证据引文不属于固定原件',409)
    if evidence.get('translation_edition_id'):
        from .library_translations import evidence_binding
        snapshot['translation_snapshot']=evidence_binding(c,var,evidence)
    return version,snapshot


def source_eligibility(c,item_id,version_ids):
    item=_get(c,'research_item',item_id)
    reasons=[]
    if item.get('status')=='REJECTED': reasons.append({'code':'LIBRARY_SOURCE_REJECTED','item_id':item_id})
    wanted=set(version_ids)
    for notice in _all(c,'library_source_changes',item_id):
        if not wanted.intersection(notice['affected_version_ids']): continue
        decisions=change_detail(c,notice['id'])['decisions']
        if decisions and decisions[-1]['decision']=='CONFIRM_REVIEW_REQUIRED':
            reasons.append({'code':'CONFIRMED_SOURCE_CHANGE','change_id':notice['id'],'kind':notice['kind'],
                            'affected_version_ids':sorted(wanted.intersection(notice['affected_version_ids']))})
    return {'eligible':not reasons,'status':'UNDER_REVIEW' if reasons else 'NO_CONFIRMED_SOURCE_BLOCK',
            'reasons':reasons,'live_permission':False,'shadow_permission':False}


def require_source_eligible(c,item_id,version_ids):
    value=source_eligibility(c,item_id,version_ids)
    if not value['eligible']:
        fail('LIBRARY_SOURCE_REVIEW_REQUIRED','已确认来源变更或拒绝需要专项复核，禁止新的使用批准或执行',409)
    return value


def require_comparison_source_eligible(var,comparison_id):
    from . import library_governance as governance
    with database(var,CATALOG) as c:
        for table in ('library_experiment_links','library_adoptions'):
            for row in c.execute(f'SELECT id FROM {table}'):
                obj=_read(c,table,row['id']) if table in TABLES else governance._read(c,table,row['id'])
                if obj.get('comparison_id')!=comparison_id: continue
                card=governance._card(c,var,obj['integration_card_id'])
                require_source_eligible(c,card['item_id'],[card['version_id']])
                from .library_translations import require_evidence_eligible
                require_evidence_eligible(c,var,card['evidence_ids'])


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)


class ExperimentLink(Strict):
    integration_card_id:str=Field(min_length=1,max_length=200)
    comparison_id:str=Field(min_length=1,max_length=200)
    track:Literal['A_SHARE_TRANSFER']
    expected_version:int=Field(ge=0,strict=True)


@router.post('/research-items/{item_id}/experiment-links',status_code=201)
@coordinated_mutation
def create_experiment_link(item_id:str,body:ExperimentLink,request:Request):
    _write_role(request)
    from . import library_governance as governance
    from .comparison_research import _current,_history
    var=request.app.state.var_dir
    with db(request,CATALOG) as c:
        card=governance._card(c,var,body.integration_card_id)
        if card['item_id']!=item_id: fail('LIBRARY_CROSS_ITEM','接入卡不属于资料条目',409)
        require_source_eligible(c,item_id,[card['version_id']])
        from .library_translations import require_evidence_eligible
        require_evidence_eligible(c,var,card['evidence_ids'])
        manifest,config,resolved=_current(var,body.comparison_id)
        actual={'MODEL':resolved[-2]['id'],'PORTFOLIO':resolved[0]['inputs']['policy_id']}.get(card['target_module'])
        if not actual or card.get('implementation_ref')!=actual:
            fail('LIBRARY_IMPLEMENTATION_MISMATCH','卡片实现与真实比较配置不一致或暂不支持该模块',409)
        old=next((obj for obj in _all(c,'library_experiment_links',item_id)
                  if obj['integration_card_id']==card['id'] and obj['comparison_id']==body.comparison_id),None)
        if old: return old
        version=require_version(c,'experiment_links:'+item_id,request,body.expected_version,{},body.model_dump(),'experiment_link')
        attempts,_=_history(var,body.comparison_id)
        value={**body.model_dump(exclude={'expected_version'}),'id':uid('library_experiment'),'item_id':item_id,
            'version':advance_version(c,'experiment_links:'+item_id,version),'created_at':now(),'submitted_by':actor(request),
            'integration_card_sha256':card['content_sha256'],'source_version_id':card['version_id'],
            'evidence_snapshots':card['evidence_snapshots'],'comparison_manifest_sha256':manifest['content_sha256'],
            'comparison_config':manifest['content']['config'],'input_hashes':manifest['content']['input_hashes'],
            'code_identity':manifest['content']['code_identity'],'environment':manifest['content']['environment'],
            'implementation_ref':actual,'strategy_version':resolved[0]['target']['policy']['strategy_version'],
            'registration_timing':'RETROSPECTIVE_ANNOTATION' if attempts else 'BEFORE_COMPARISON_RUN',
            'method_selection_blind':False,'original_reproduction_status':'UNVERIFIED',
            'run_path':'/api/v1/portfolio-comparisons/'+body.comparison_id+'/runs',
            'scope':'REGISTERED_A_SHARE_COMPARISON_NOT_PAPER_REPRODUCTION_OR_LIVE_APPROVAL'}
        result=_store(c,'library_experiment_links',value)
        event(c,item_id,'experiment_link_created',{'experiment_link_id':result['id']})
        return result


def verify_experiment_link(c,var,obj):
    from . import library_governance as governance
    from .portfolio_research import read_object
    card=governance._card(c,var,obj['integration_card_id'])
    manifest=read_object(var,obj['comparison_id'],'comparison')
    if (card['content_sha256']!=obj['integration_card_sha256'] or manifest['content_sha256']!=obj['comparison_manifest_sha256']
            or manifest['content']['config']!=obj['comparison_config']):
        fail('LIBRARY_FROZEN_EXPERIMENT_CHANGED','冻结接入卡或实验配置变化',409)
    from .library_translations import evidence_eligibility
    current=source_eligibility(c,obj['item_id'],[obj['source_version_id']])
    current['reasons'].extend(evidence_eligibility(c,var,card['evidence_ids'])['reasons'])
    current['eligible']=not current['reasons']
    return {**obj,'current_eligibility':current}


class SourceChange(Strict):
    kind:Literal['CORRECTION','RETRACTION','LICENSE_CHANGE','SECURITY_ADVISORY','MAJOR_REVISION']
    affected_version_ids:list[str]=Field(min_length=1,max_length=100)
    notice_url:str=Field(min_length=1,max_length=4000)
    evidence_summary:str=Field(min_length=1,max_length=5000)
    replacement_version_id:str|None=Field(default=None,max_length=200)
    expected_version:int=Field(ge=0,strict=True)


class ChangeDecision(Strict):
    decision:Literal['CONFIRM_REVIEW_REQUIRED','DISMISS']
    reason:str=Field(min_length=1,max_length=5000)
    expected_version:int=Field(ge=0,strict=True)


class ChangeReview(Strict):
    object_type:Literal['CARD','COMPARISON','ADOPTION']
    object_id:str=Field(min_length=1,max_length=200)
    conclusion:Literal['NO_BEHAVIOR_CHANGE','REVALIDATION_REQUIRED']
    reason:str=Field(min_length=1,max_length=5000)
    expected_version:int=Field(ge=0,strict=True)


@router.post('/research-items/{item_id}/source-changes',status_code=201)
@coordinated_mutation
def create_source_change(item_id:str,body:SourceChange,request:Request):
    _write_role(request)
    if len(set(body.affected_version_ids))!=len(body.affected_version_ids): fail('DUPLICATE_VERSION','影响版本不得重复',422)
    notice=safe_url(body.notice_url)
    with db(request,CATALOG) as c:
        _get(c,'research_item',item_id)
        version_snapshots=[]
        for identifier in body.affected_version_ids:
            version=_get(c,'research_version',identifier)
            if version['item_id']!=item_id: fail('LIBRARY_CROSS_VERSION','影响版本必须属于当前资料',409)
            version_snapshots.append({'version_id':identifier,'version_sha256':digest(version)})
        if body.replacement_version_id:
            replacement=_get(c,'research_version',body.replacement_version_id)
            if replacement['item_id']!=item_id or body.replacement_version_id in body.affected_version_ids:
                fail('LIBRARY_CROSS_VERSION','替代版本必须是同一资料的独立新版本',409)
        version=require_version(c,'source_changes:'+item_id,request,body.expected_version,{},body.model_dump(),'source_change')
        value={**body.model_dump(exclude={'expected_version'}),'notice_url':notice,'id':uid('source_change'),'item_id':item_id,
            'version':advance_version(c,'source_changes:'+item_id,version),'version_snapshots':version_snapshots,
            'created_at':now(),'submitted_by':actor(request),'status':'UNVERIFIED_NOTICE','notice_network_verified':False,
            'automatic_trading_action':False}
        result=_store(c,'library_source_changes',value)
        event(c,item_id,'source_change_reported',{'change_id':result['id']})
        return result


def change_detail(c,identifier):
    value=_read(c,'library_source_changes',identifier)
    decisions=_all(c,'library_source_change_decisions',identifier)
    reviews=_all(c,'library_source_change_reviews',identifier)
    if any(obj.get('change_id')!=identifier or obj.get('source_change_sha256')!=value['content_sha256'] for obj in decisions+reviews):
        fail('LIBRARY_LINEAGE_INTEGRITY','专项决定或复核引用的通知摘要异常',409)
    return {**value,'decisions':decisions,'reviews':reviews,
            'effective_status':decisions[-1]['decision'] if decisions else 'UNVERIFIED_NOTICE',
            'current_version':current_version(c,'source_change_review:'+identifier)}


@router.get('/research-items/{item_id}/source-changes')
def source_changes(item_id:str,request:Request):
    with db(request,CATALOG) as c:
        _get(c,'research_item',item_id)
        return {'items':[change_detail(c,x['id']) for x in _all(c,'library_source_changes',item_id)],
                'version':current_version(c,'source_changes:'+item_id)}


@router.post('/source-changes/{identifier}/decisions',status_code=201)
@coordinated_mutation
def decide_source_change(identifier:str,body:ChangeDecision,request:Request):
    _write_role(request,owner=True)
    with db(request,CATALOG) as c:
        change=change_detail(c,identifier)
        if change['decisions']: fail('LIBRARY_DECISION_FINAL','专项核验决定不可覆盖',409)
        if change['submitted_by']==actor(request) and body.decision=='CONFIRM_REVIEW_REQUIRED':
            fail('LIBRARY_SELF_APPROVAL','通知提交角色不能自行核验确认',409)
        version=require_version(c,'source_change_review:'+identifier,request,body.expected_version,{},body.model_dump(),'source_change_decision')
        value={**body.model_dump(exclude={'expected_version'}),'id':uid('source_decision'),'item_id':identifier,
            'change_id':identifier,'source_change_sha256':change['content_sha256'],'created_at':now(),'reviewed_by':actor(request),
            'version':advance_version(c,'source_change_review:'+identifier,version),
            'authority':'MANUAL_REVIEW_NOT_AUTOMATIC_SOURCE_VERIFICATION','automatic_trading_action':False}
        result=_store(c,'library_source_change_decisions',value)
        event(c,change['item_id'],'source_change_decided',{'change_id':identifier,'decision_id':result['id']})
        return result


def _impact(c,var,change):
    from . import library_governance as governance
    versions=set(change['affected_version_ids'])
    result={key:[] for key in ('versions','assets','parses','evidence','cards','experiment_links','comparisons','adoptions','strategy_versions','translation_editions','translation_reviews','reviews')}
    result['versions']=sorted(versions)
    for table,key in (('document_asset','assets'),('document_parse','parses'),('evidence','evidence')):
        for row in c.execute(f'SELECT id,data FROM {table}'):
            obj=json.loads(row['data'])
            # parse rows are publication references: resolve only for the explicit version graph.
            if table=='document_parse':
                task=c.execute('SELECT data FROM document_task WHERE id=?',(obj.get('task_id'),)).fetchone()
                version_id=json.loads(task['data']).get('version_id') if task else None
            else: version_id=obj.get('version_id')
            if version_id in versions: result[key].append(row['id'])
    for row in c.execute('SELECT id,scope_id FROM library_translation_editions'):
        if row['scope_id'] in versions: result['translation_editions'].append(row['id'])
    for row in c.execute('SELECT id,scope_id FROM library_translation_reviews'):
        if row['scope_id'] in result['translation_editions']: result['translation_reviews'].append(row['id'])
    for row in c.execute('SELECT id,data FROM review'):
        review=json.loads(row['data'])
        if isinstance(review.get('evidence'),list) and set(review['evidence']).intersection(result['evidence']):
            result['reviews'].append(row['id'])
    for row in c.execute('SELECT id FROM library_integration_cards WHERE item_id=?',(change['item_id'],)):
        card=governance._read(c,'library_integration_cards',row['id'])
        if card['version_id'] in versions: result['cards'].append(card['id'])
    for obj in _all(c,'library_experiment_links',change['item_id']):
        if obj['integration_card_id'] in result['cards']:
            result['experiment_links'].append(obj['id']);result['comparisons'].append(obj['comparison_id'])
            result['strategy_versions'].append(obj['strategy_version'])
    for row in c.execute('SELECT id FROM library_adoptions WHERE item_id=?',(change['item_id'],)):
        adoption=governance._read(c,'library_adoptions',row['id'])
        if adoption['integration_card_id'] in result['cards']:
            result['adoptions'].append(adoption['id']);result['comparisons'].append(adoption['comparison_id'])
            result['strategy_versions'].append(adoption['strategy_version'])
    return {key:sorted(set(value)) for key,value in result.items()}


@router.get('/source-changes/{identifier}/impact')
def source_change_impact(identifier:str,request:Request):
    with db(request,CATALOG) as c:
        change=change_detail(c,identifier)
        return {'change':change,'decisions':change['decisions'],'reviews':change['reviews'],'current_version':change['current_version'],
            'affected':_impact(c,request.app.state.var_dir,change),
            'current_eligibility':source_eligibility(c,change['item_id'],change['affected_version_ids']),
            'scope':'REGISTERED_REFERENCES_ONLY_NOT_GLOBAL_DEPENDENCY_COMPLETENESS','automatic_trading_action':False}


@router.post('/source-changes/{identifier}/reviews',status_code=201)
@coordinated_mutation
def review_source_change(identifier:str,body:ChangeReview,request:Request):
    _write_role(request,owner=True)
    with db(request,CATALOG) as c:
        change=change_detail(c,identifier)
        if change['effective_status']!='CONFIRM_REVIEW_REQUIRED': fail('SOURCE_CHANGE_NOT_CONFIRMED','先完成专项来源核验',409)
        affected=_impact(c,request.app.state.var_dir,change)
        field={'CARD':'cards','COMPARISON':'comparisons','ADOPTION':'adoptions'}[body.object_type]
        if body.object_id not in affected[field]: fail('LIBRARY_UNRELATED_REVIEW','复核对象不属于实际影响链',409)
        version=require_version(c,'source_change_review:'+identifier,request,body.expected_version,{},body.model_dump(),'source_change_review')
        value={**body.model_dump(exclude={'expected_version'}),'id':uid('source_review'),'item_id':identifier,
            'change_id':identifier,'source_change_sha256':change['content_sha256'],'created_at':now(),'reviewed_by':actor(request),
            'version':advance_version(c,'source_change_review:'+identifier,version),'restores_eligibility':False,
            'next_action':'CREATE_NEW_VERSION_AND_REVALIDATE_OR_SEPARATE_AUTHORIZED_RELEASE_REVIEW'}
        result=_store(c,'library_source_change_reviews',value)
        event(c,change['item_id'],'source_impact_reviewed',{'change_id':identifier,'review_id':result['id']})
        return result


@router.get('/research-versions/{version_id}/parses')
def version_parses(version_id:str,request:Request):
    from . import document_jobs as docs
    var=request.app.state.var_dir
    with db(request,CATALOG) as c:
        version=_get(c,'research_version',version_id)
        docs.require_rights(version,'local_parse')
        ids=[row['id'] for row in c.execute("SELECT p.id FROM document_parse p JOIN document_task t ON p.task_id=t.id WHERE json_extract(t.data,'$.version_id')=?",(version_id,))]
    items=[]
    from fastapi import HTTPException
    for identifier in ids:
        try: items.append(docs.published(var,'document_parse',identifier))
        except HTTPException as exc:
            if isinstance(exc.detail,dict) and exc.detail.get('code') in {'ARTIFACT_PENDING','ARTIFACT_NOT_PUBLISHED'}: continue
            raise
    return {'items':items}


@router.get('/research-items/{item_id}/lineage')
def lineage(item_id:str,request:Request):
    from . import library_governance as governance
    var=request.app.state.var_dir
    with db(request,CATALOG) as c:
        _get(c,'research_item',item_id)
        cards=[governance._card(c,var,row['id']) for row in c.execute('SELECT id FROM library_integration_cards WHERE item_id=?',(item_id,))]
        return {'cards':cards,'experiment_links':[verify_experiment_link(c,var,obj) for obj in _all(c,'library_experiment_links',item_id)],
            'adoptions':[governance._adoption(c,var,row['id']) for row in c.execute('SELECT id FROM library_adoptions WHERE item_id=?',(item_id,))],
            'source_changes':[change_detail(c,obj['id']) for obj in _all(c,'library_source_changes',item_id)],
            'current_eligibility':source_eligibility(c,item_id,[row['id'] for row in c.execute('SELECT id FROM research_version WHERE item_id=?',(item_id,))]),
            'versions':{key:current_version(c,key+':'+item_id) for key in ('experiment_links','source_changes')}}


@router.get('/research-adoptions/{identifier}/experiment-config')
def adoption_experiment_config(identifier:str,request:Request):
    from . import library_governance as governance
    from .portfolio_research import read_object
    var=request.app.state.var_dir
    with db(request,CATALOG) as c:
        adoption=governance._adoption(c,var,identifier)
        manifest=read_object(var,adoption['comparison_id'],'comparison')
        report=read_object(var,adoption['comparison_snapshot']['report_id'],'comparison_report')
        links=[verify_experiment_link(c,var,obj) for obj in _all(c,'library_experiment_links',adoption['item_id'])
               if obj['comparison_id']==adoption['comparison_id'] and obj['integration_card_id']==adoption['integration_card_id']]
        return {'adoption_id':identifier,'comparison':manifest,'report':report,'experiment_links':links,
            'current_eligibility':adoption['current_eligibility'],
            'reproduce_path':'/api/v1/portfolio-comparisons/'+adoption['comparison_id']+'/reproduce',
            'live_permission':False,'shadow_permission':False}
