"""Versioned evidence intake and bounded research-use adoption, not trading approval."""
from __future__ import annotations
from .admission import coordinated_mutation
import json
from pathlib import Path
from typing import Annotated, Literal
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from .core import database, db, digest, now, uid
from .library import CATALOG, _get, verify_asset, actor, fail, event
from .versioning import current_version, require_version, advance_version

router = APIRouter()
Text = Annotated[str, Field(min_length=1, max_length=5000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')
    @field_validator('*', mode='after')
    @classmethod
    def nonblank(cls, value):
        if isinstance(value, str) and not value.strip():raise ValueError('blank text not allowed')
        return value


class IntegrationCard(Strict):
    version_id: Text
    target_module: Literal['FACTOR','FEATURE','MODEL','PORTFOLIO','EXIT','ORCHESTRATION','RETRIEVER']
    implementation_ref: Text | None = None
    input_data: Text
    availability_constraints: Text
    output_type: Text
    difference_from_current: Text
    extra_dependencies: Text
    compute_cost: Text
    expected_effect: Text
    failure_conditions: Text
    rollback_target: Text
    original_method: Text
    adaptation_hypotheses: Text
    evidence_ids: list[str] = Field(min_length=1, max_length=100)
    expected_version: int = Field(ge=0, strict=True)
    @field_validator('evidence_ids')
    @classmethod
    def unique(cls,v):
        if len(set(v))!=len(v) or any(not s.strip() for s in v):raise ValueError('unique evidence identities required')
        return v


class AdoptionInput(Strict):
    integration_card_id: Text
    comparison_id: Text
    strategy_version: Text
    requested_scope: Literal['RESEARCH','SHADOW','LIVE']
    evidence_level: Literal['E0','E1','E2','E3','E4','E5']
    result_status: Literal['RESEARCH_ONLY','NEGATIVE','INCONCLUSIVE']
    resource_cost: Text
    compatibility: Text
    risks: Text
    rollback_target: Text
    expected_version: int = Field(ge=0, strict=True)


class DecisionInput(Strict):
    decision: Literal['APPROVE','REJECT']
    reason: Text
    expected_version: int = Field(ge=0, strict=True)


def init_db(var):
    with database(var,CATALOG) as c:
        for table in ('library_integration_cards','library_adoptions','library_adoption_decisions'):
            c.execute(f'CREATE TABLE IF NOT EXISTS {table}(id TEXT PRIMARY KEY,item_id TEXT NOT NULL,data TEXT NOT NULL)')
            for verb in ('UPDATE','DELETE'):
                c.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_{verb.lower()} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'library governance immutable'); END")


def _store(c,table,value):
    value={**value,'content_sha256':digest(value)}
    c.execute(f'INSERT INTO {table} VALUES(?,?,?)',(value['id'],value['item_id'],json.dumps(value,ensure_ascii=False)))
    return value


def _read(c,table,identifier):
    row=c.execute(f'SELECT data FROM {table} WHERE id=?',(identifier,)).fetchone()
    if not row:fail('LIBRARY_GOVERNANCE_NOT_FOUND','治理对象不存在',404)
    value=json.loads(row[0])
    if value.get('content_sha256')!=digest({k:v for k,v in value.items() if k!='content_sha256'}):fail('LIBRARY_GOVERNANCE_INTEGRITY','治理对象摘要异常',409)
    return value


def _evidence(c,var,item_id,version_id,ids):
    from .library_lineage import resolve_evidence
    result=[];version=None
    for identifier in ids:
        resolved,snapshot=resolve_evidence(c,var,item_id,version_id,identifier)
        if version is not None and resolved['sha256']!=version['sha256']:
            fail('LIBRARY_CROSS_VERSION','接入卡不能混用不同原件字节的证据',409)
        version=resolved;result.append(snapshot)
    if version is None:fail('LIBRARY_EVIDENCE_MISSING','接入卡必须有固定证据',409)
    return version,result


def _card(c,var,identifier):
    card=_read(c,'library_integration_cards',identifier)
    version,evidence=_evidence(c,var,card['item_id'],card['version_id'],card['evidence_ids'])
    if evidence!=card['evidence_snapshots'] or version['sha256']!=card['source_version_sha256']:fail('LIBRARY_FROZEN_EVIDENCE_CHANGED','接入卡冻结证据变化',409)
    return card


@router.get('/research-items/{item_id}/integration-cards')
def cards(item_id:str,request:Request):
    with db(request,CATALOG) as c:
        _get(c,'research_item',item_id)
        return {'items':[_card(c,request.app.state.var_dir,r[0]) for r in c.execute('SELECT id FROM library_integration_cards WHERE item_id=? ORDER BY rowid',(item_id,))], 'version':current_version(c,'integration:'+item_id)}


@router.post('/research-items/{item_id}/integration-cards',status_code=201)
@coordinated_mutation
def create_card(item_id:str,body:IntegrationCard,request:Request):
    with db(request,CATALOG) as c:
        _get(c,'research_item',item_id)
        v=require_version(c,'integration:'+item_id,request,body.expected_version,{},body.model_dump(),'integration_card')
        version,evidence=_evidence(c,request.app.state.var_dir,item_id,body.version_id,body.evidence_ids)
        from .library_lineage import require_source_eligible
        require_source_eligible(c,item_id,[body.version_id])
        from .library_translations import require_evidence_eligible
        require_evidence_eligible(c,request.app.state.var_dir,body.evidence_ids)
        value={**body.model_dump(exclude={'expected_version'}),'id':uid('intake'),'item_id':item_id,'version':advance_version(c,'integration:'+item_id,v),
               'source_version_sha256':version['sha256'],'evidence_snapshots':evidence,'created_at':now(),'submitted_by':actor(request)}
        stored=_store(c,'library_integration_cards',value);event(c,item_id,'integration_card_created',{'card_id':stored['id']})
        return stored


def _comparison(var,identifier,card,strategy_version):
    from .comparison_research import _current, _report
    manifest,config,resolved=_current(var,identifier)
    report=_report(var,identifier)
    target=resolved[0]; model=resolved[-2]
    if target['target']['policy']['strategy_version']!=strategy_version:fail('LIBRARY_STRATEGY_MISMATCH','比较与声明策略版本不同',409)
    actual={'MODEL':model['id'],'PORTFOLIO':target['inputs']['policy_id']}.get(card['target_module'])
    binding=bool(actual and card['implementation_ref'])
    if binding and actual!=card['implementation_ref']:fail('LIBRARY_IMPLEMENTATION_MISMATCH','接入卡实现版本未用于该实际比较',409)
    return {'comparison_id':identifier,'manifest_sha256':manifest['content_sha256'],'report_id':report['id'],
            'report_sha256':report['content_sha256'],'strategy_version':strategy_version,'implementation_ref':actual,
            'actual_decision':report['content'].get('comparison',{}).get('decision','INCONCLUSIVE'),
            'market':manifest['content']['common_conditions']['market'],'historical_claim':config.historical_claim,
            'supported_implementation_binding':binding,'authority':'ACTUALLY_PUBLISHED_COMPARISON'},binding


def _frozen_comparison(var,snapshot,card):
    from .portfolio_research import read_object
    manifest=read_object(var,snapshot['comparison_id'],'comparison')
    report=read_object(var,snapshot['report_id'],'comparison_report')
    if (manifest['content_sha256']!=snapshot['manifest_sha256'] or report['content_sha256']!=snapshot['report_sha256']
            or report['content'].get('comparison_id')!=manifest['id'] or report['content'].get('manifest_hash')!=manifest['content_sha256']):
        fail('LIBRARY_ADOPTION_REFERENCE_CHANGED','采用申请固定配置或历史报告摘要异常',409)
    content=manifest['content']
    actual={'MODEL':content['model_diagnostics']['model_id'],'PORTFOLIO':content['target_bindings']['policy_id']}.get(card['target_module'])
    observed={'comparison_id':manifest['id'],'manifest_sha256':manifest['content_sha256'],
        'report_id':report['id'],'report_sha256':report['content_sha256'],
        'strategy_version':content['common_conditions']['portfolio_policy']['strategy_version'],
        'implementation_ref':actual,'actual_decision':report['content'].get('comparison',{}).get('decision','INCONCLUSIVE'),
        'market':content['common_conditions']['market'],'historical_claim':content['config']['historical_claim'],
        'supported_implementation_binding':bool(actual and card['implementation_ref']),
        'authority':'ACTUALLY_PUBLISHED_COMPARISON'}
    if observed!=snapshot or actual and card.get('implementation_ref') and actual!=card['implementation_ref']:
        fail('LIBRARY_ADOPTION_REFERENCE_CHANGED','冻结比较与原接入卡不一致',409)
    return manifest


def _adoption(c,var,identifier):
    from .library_lineage import source_eligibility
    from .comparison_research import _current
    from fastapi import HTTPException
    item=_read(c,'library_adoptions',identifier)
    card=_card(c,var,item['integration_card_id'])
    _frozen_comparison(var,item['comparison_snapshot'],card)
    current_item=_get(c,'research_item',item['item_id'])
    if item['integration_card_sha256']!=card['content_sha256']:
        fail('LIBRARY_ADOPTION_REFERENCE_CHANGED','采用申请的冻结接入卡变化',409)
    eligibility=source_eligibility(c,item['item_id'],[card['version_id']])
    from .library_translations import evidence_eligibility
    eligibility['reasons'].extend(evidence_eligibility(c,var,card['evidence_ids'])['reasons'])
    if item['evidence_level'] not in current_item['achieved_evidence_levels']:
        eligibility['reasons'].append({'code':'LIBRARY_EVIDENCE_LEVEL_CHANGED'})
    try: _current(var,item['comparison_id'])
    except HTTPException as exc:
        code=exc.detail.get('code','COMPARISON_NOT_CURRENT') if isinstance(exc.detail,dict) else 'COMPARISON_NOT_CURRENT'
        if code not in {'COMPARISON_CODE_ENVIRONMENT_CHANGED','COMPARISON_INPUT_CHANGED','DATASET_REVOKED',
                        'CORPORATE_ACTION_REVIEW_REQUIRED','MODEL_DATASET_REVOKED','DATASET_WITHDRAWN'}: raise
        eligibility['reasons'].append({'code':code})
    eligibility['eligible']=not eligibility['reasons']
    eligibility['status']='UNDER_REVIEW' if eligibility['reasons'] else 'NO_CONFIRMED_SOURCE_BLOCK'
    decisions=[_read(c,'library_adoption_decisions',r[0]) for r in c.execute('SELECT id FROM library_adoption_decisions WHERE item_id=? ORDER BY rowid',(identifier,))]
    effective=('APPROVED_RESEARCH_ONLY' if decisions[-1]['decision']=='APPROVE' else 'REJECTED') if decisions else item['status']
    if current_item.get('status')=='REJECTED' and effective=='APPROVED_RESEARCH_ONLY':
        effective='SOURCE_REJECTED_REVIEW_REQUIRED'
    elif not eligibility['eligible'] and effective=='APPROVED_RESEARCH_ONLY':
        effective='SOURCE_REVIEW_REQUIRED'
    return {**item,'decisions':decisions,'current_version':current_version(c,'adoption_decision:'+identifier),
            'source_current_status':current_item.get('status'),'effective_status':effective,
            'current_eligibility':eligibility,'historical_report_preserved':True}


@router.post('/research-items/{item_id}/adoptions',status_code=201)
@coordinated_mutation
def create_adoption(item_id:str,body:AdoptionInput,request:Request):
    var=request.app.state.var_dir
    with db(request,CATALOG) as c:
        source=_get(c,'research_item',item_id);card=_card(c,var,body.integration_card_id)
        if card['item_id']!=item_id:fail('LIBRARY_CROSS_ITEM','接入卡不属于当前条目',409)
        from .library_lineage import require_source_eligible
        require_source_eligible(c,item_id,[card['version_id']])
        from .library_translations import require_evidence_eligible
        require_evidence_eligible(c,var,card['evidence_ids'])
        if body.evidence_level not in source['achieved_evidence_levels']:fail('LIBRARY_EVIDENCE_LEVEL_UNATTAINED','不能自行提升证据等级',409)
        version=require_version(c,'adoptions:'+item_id,request,body.expected_version,{},body.model_dump(),'adoption_request')
        comparison,supported=_comparison(var,body.comparison_id,card,body.strategy_version)
        blocked=[]
        if body.requested_scope!='RESEARCH':blocked.append('SHADOW_AND_LIVE_NOT_AUTHORIZED')
        if not supported:blocked.append('NO_SUPPORTED_IMPLEMENTATION_COMPARISON_BINDING')
        if card['target_module']=='RETRIEVER':blocked.append('ENGINEERING_COMPARISON_ENTITY_UNAVAILABLE')
        value={**body.model_dump(exclude={'expected_version'}),'id':uid('adoption'),'item_id':item_id,
               'version':advance_version(c,'adoptions:'+item_id,version),'integration_card_sha256':card['content_sha256'],
               'target_module':card['target_module'],'candidate_version_id':card['version_id'],'comparison_snapshot':comparison,
               'status':'BLOCKED' if blocked else 'REQUESTED','blocked_reasons':blocked,'submitted_by':actor(request),'created_at':now(),
               'scope_limit':'BOUNDED_RESEARCH_USE_NOT_PAPER_CAUSAL_REPRODUCTION_OR_STRATEGY_QUALIFICATION',
               'live_permission':False,'shadow_permission':False,'independence_scope':'ROLE_SEPARATION_NOT_PROOF_OF_DISTINCT_HUMANS'}
        stored=_store(c,'library_adoptions',value);event(c,item_id,'adoption_requested',{'adoption_id':stored['id'],'status':stored['status']})
        return stored


@router.get('/research-items/{item_id}/adoptions')
def adoptions(item_id:str,request:Request):
    with db(request,CATALOG) as c:
        _get(c,'research_item',item_id)
        return {'items':[_adoption(c,request.app.state.var_dir,r[0]) for r in c.execute('SELECT id FROM library_adoptions WHERE item_id=? ORDER BY rowid',(item_id,))], 'version':current_version(c,'adoptions:'+item_id)}


@router.get('/research-adoptions/{identifier}')
def get_adoption(identifier:str,request:Request):
    with db(request,CATALOG) as c:return _adoption(c,request.app.state.var_dir,identifier)


@router.post('/research-adoptions/{identifier}/decisions',status_code=201)
@coordinated_mutation
def decide(identifier:str,body:DecisionInput,request:Request):
    if actor(request)!='owner':fail('LIBRARY_OWNER_REVIEW_REQUIRED','仅owner可审核采用申请',403)
    with db(request,CATALOG) as c:
        item=_adoption(c,request.app.state.var_dir,identifier)
        version=require_version(c,'adoption_decision:'+identifier,request,body.expected_version,{},body.model_dump(),'adoption_decision')
        if item['decisions']:fail('LIBRARY_DECISION_FINAL','既有决定不可改写',409)
        if body.decision=='APPROVE':
            card=_card(c,request.app.state.var_dir,item['integration_card_id'])
            if item['submitted_by']==actor(request) or card['submitted_by']==actor(request):fail('LIBRARY_SELF_APPROVAL','接入卡或申请提交角色不能自行批准',409)
            if _get(c,'research_item',item['item_id']).get('status')=='REJECTED':fail('LIBRARY_SOURCE_REJECTED','资料候选已明确拒绝，不可批准研究采用',409)
            if not item['current_eligibility']['eligible']:fail('LIBRARY_SOURCE_REVIEW_REQUIRED','当前来源或实验资格需要重新复核',409)
            observed,_=_comparison(request.app.state.var_dir,item['comparison_id'],card,item['strategy_version'])
            if observed!=item['comparison_snapshot']:fail('LIBRARY_ADOPTION_REFERENCE_CHANGED','批准前比较结果变化，须新申请',409)
            if item['status']=='BLOCKED' or item['requested_scope']!='RESEARCH' or item['result_status']!='RESEARCH_ONLY':fail('LIBRARY_ADOPTION_BLOCKED','仅合格的研究用途申请可批准',409)
        value={'id':uid('adoption_decision'),'item_id':identifier,'adoption_id':identifier,**body.model_dump(exclude={'expected_version'}),
               'version':advance_version(c,'adoption_decision:'+identifier,version),'reviewed_by':actor(request),'created_at':now(),
               'application_sha256':item['content_sha256'],'live_permission':False,'shadow_permission':False}
        stored=_store(c,'library_adoption_decisions',value);event(c,item['item_id'],'adoption_decided',{'adoption_id':identifier,'decision_id':stored['id']})
        return stored
