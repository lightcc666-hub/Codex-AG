"""Append-only governance of explicitly registered research versions, never execution authority."""
from __future__ import annotations
from .admission import coordinated_mutation
import json
import hashlib
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException, Request, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from .core import database, digest, now, require_running
from .change_impact_core import canonical_digest as normalized_digest
from .portfolio_research import read_object, store_object

router = APIRouter()
SCHEMA = 'research-strategy-history-v1'
SCOPE = 'NEW_REGISTERED_RESEARCH_VERSION_ONLY'
MAX_ROWS = 10000
MAX_BYTES = 16 * 1024 * 1024
Family = Literal['RULE_BASELINE','MODEL','PORTFOLIO','COMPARISON','WALKFORWARD','PERIOD_REPORT']
Action = Literal['REQUESTED','RESEARCH_USE_APPROVED','REJECTED','SUSPENDED','RETIRED']
KINDS = {'PORTFOLIO':'target','COMPARISON':'comparison','WALKFORWARD':'wf_plan','PERIOD_REPORT':'research_period_report'}
VERSION_KIND = 'research_strategy_version'
EVENT_KIND = 'research_strategy_event'
TRANSITIONS = {None:{'REQUESTED'}, 'REQUESTED':{'RESEARCH_USE_APPROVED','REJECTED'},
    'RESEARCH_USE_APPROVED':{'SUSPENDED','RETIRED'}, 'REJECTED':{'REQUESTED','RETIRED'},
    'SUSPENDED':{'REQUESTED','RETIRED'}, 'RETIRED':{'REQUESTED'}}
COMPONENTS = ('data','features','model','portfolio','exit','risk','cost','frequency','code','dependencies')


def fail(code, message='研究版本治理校验未通过', status=409):
    raise HTTPException(status, {'code':code,'message':message})


def bounded(value):
    if len(json.dumps(value,ensure_ascii=False,allow_nan=False).encode()) > MAX_BYTES:
        fail('STRATEGY_GOVERNANCE_BYTE_LIMIT',status=413)
    return value


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')
class SourceInput(Strict):
    family: Family
    source_id: str = Field(min_length=1,max_length=180,pattern=r'^[A-Za-z0-9_.-]+$')
    component_scope: Literal['DEVELOPMENT'] = 'DEVELOPMENT'
    parent_version_id: str | None = Field(default=None,max_length=180,pattern=r'^pf_research_strategy_version_[a-f0-9]{24}$')
class RegisterInput(SourceInput):
    expected_source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
class ChangeScopeObject(Strict):
    object: dict
    action: Literal['DEVELOPMENT_RESEARCH_USE']
class ChangeScope(Strict):
    change_id: str = Field(min_length=1,max_length=180)
    plan_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    objects_actions: list[ChangeScopeObject] = Field(min_length=1,max_length=128)
class EventInput(Strict):
    action: Action
    change_control_scope: ChangeScope | None = None
    expected_head_sha256: str | None = Field(default=None,pattern=r'^[a-f0-9]{64}$')
    reason: str = Field(min_length=3,max_length=2000)
    @field_validator('reason')
    @classmethod
    def nonempty(cls, value):
        if len(value.strip()) < 3: raise ValueError('meaningful reason required')
        return value
class VerifyInput(Strict):
    snapshot: dict
    expected_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    canonical_snapshot_json: str | None = Field(default=None,max_length=MAX_BYTES)


def _owner(request):
    actor = getattr(request.state,'actor',None)
    if actor != 'owner': fail('STRATEGY_GOVERNANCE_OWNER_REQUIRED',status=403)
    return actor


def _key(request):
    key = request.headers.get('Idempotency-Key','')
    if not 1 <= len(key) <= 200 or not key.strip(): fail('IDEMPOTENCY_KEY_REQUIRED',status=400)
    return key


def _source(var, family, identifier, *, resolution_version=2):
    """Stable registration identity only: never read numeric FINAL results or start work."""
    if type(resolution_version) is not int or resolution_version not in (1,2,3): raise ValueError('COMPONENT_RESOLUTION_VERSION')
    if family in KINDS:
        obj = read_object(var,identifier,KINDS[family])
        return {'family':family,'source_id':identifier,'source_sha256':obj['content_sha256'],'content':obj['content']}
    with database(var) as c:
        if family == 'RULE_BASELINE':
            row = c.execute('SELECT manifest,manifest_hash FROM experiments WHERE id=?',(identifier,)).fetchone()
            if row is None: fail('STRATEGY_SOURCE_NOT_FOUND',status=404)
            content = json.loads(row['manifest'])
            if digest(content) != row['manifest_hash']: fail('STRATEGY_SOURCE_INTEGRITY')
            sha = row['manifest_hash']
        elif family == 'MODEL':
            row = c.execute('SELECT metadata,config_hash FROM model_experiments WHERE id=?',(identifier,)).fetchone()
            if row is None: fail('STRATEGY_SOURCE_NOT_FOUND',status=404)
            meta = json.loads(row['metadata'])
            if meta['id'] != identifier or digest(meta['config']) != row['config_hash']: fail('STRATEGY_SOURCE_INTEGRITY')
            # Training changes status/results; the registered input version does not change.
            content = {k:meta.get(k) for k in ('config','configuration_snapshot','environment','data','research_view_snapshot')}
            if resolution_version==3 and meta.get('feature_set_snapshot') is not None:
                from .feature_sets import validate_snapshot
                validate_snapshot(meta['feature_set_snapshot'])
                content['feature_set_snapshot']=meta['feature_set_snapshot']
            sha = digest(content)
        else: fail('STRATEGY_SOURCE_FAMILY',status=422)
    return {'family':family,'source_id':identifier,'source_sha256':sha,'content':content}


def _components(source, resolved_plan=None, resolved_rules=None, resolved_model=None, *, resolution_version=1):
    if type(resolution_version) is not int or resolution_version not in (1,2,3):raise ValueError("COMPONENT_RESOLUTION_VERSION")
    if resolution_version==3:
        from .change_control_resolver import normalized_components
        return normalized_components(source,resolved_plan,resolved_rules,resolved_model,resolution_version=3)
    if source['family']=='PERIOD_REPORT' and resolved_plan is not None:
        return _components(resolved_plan,resolution_version=resolution_version)
    c = source['content']; family = source['family']
    values = {k:None for k in COMPONENTS}
    if family == 'RULE_BASELINE':
        values.update(data=c.get('dataset_manifest'),features=c.get('feature'),model=c.get('model'),
            portfolio=c.get('portfolio'),exit=c.get('exit_policy'),risk={'fill_model':c.get('fill_model'),'config':c.get('config')},cost=c.get('costs'),
            frequency=c.get('frequency'),code=c.get('code_sha256'),dependencies=c.get('dependency_lock_sha256'))
    elif family == 'MODEL':
        values.update(data=c.get('data'),features=(c.get('config') or {}).get('factors'),model=c.get('config'),
                      code=c.get('environment'),dependencies=(c.get('environment') or {}).get('dependency_lock_sha256'))
    elif family in {'PORTFOLIO','COMPARISON'}:
        common=c.get('common_conditions',{}); target=c.get('target',{}); model=(resolved_model or {}).get('content',{})
        policy=common.get('portfolio_policy') if family=='COMPARISON' else target.get('policy')
        values.update(data=c.get('input_hashes'),features=(model.get('config') or {}).get('factors'),model=resolved_model,
            portfolio=policy,risk={'policy':policy,'rules':resolved_rules} if policy and resolved_rules else None,
            cost={'policy':policy,'rules':resolved_rules} if policy and resolved_rules else None,
            frequency=common.get('frequency') if family=='COMPARISON' else (policy or {}).get('fill_model'),
            code=c.get('code_identity') if family=='COMPARISON' else c.get('engine_sha256'),
            dependencies=c.get('environment') if family=='COMPARISON' else model.get('environment'))
        if family=='PORTFOLIO' and resolution_version==2:
            values['exit']={'scope':'FIXED_TARGET_SIMULATION_NOT_WHOLE_STRATEGY','candidate_policy':'NONE','basis':'portfolio_research.execute_portfolio passes no exit_policy'}
        if family=='COMPARISON':
            values['exit']={'scope':'FIVE_ARM_COMPARISON_NOT_ONE_STRATEGY', 'candidate_policy': 'NONE',
                'declared_exit_policies':c.get('config',{}).get('exit_policies'),'arm_ids':common.get('arm_ids')}
    else:
        values.update(data=c.get('input_hashes'),model=c.get('model_config'),code=c.get('code_identity'),
                      dependencies=c.get('environment'))
        if family == 'WALKFORWARD' and c.get('portfolio_protocol'):
            protocol=c['portfolio_protocol']; objects=protocol.get('objects',{})
            values.update(features=(c.get('model_config') or {}).get('factors'), portfolio=objects.get('policy'),
                risk={'policy':objects.get('policy'),'rules':objects.get('rules')},
                cost={'policy':objects.get('policy'),'rules':objects.get('rules')},
                exit=protocol.get('spec',{}).get('exit_policy'),frequency=c.get('frequency'))
    return {k:{'status':'RESOLVED' if v is not None else 'UNKNOWN','value':v} for k,v in values.items()}


def _dataset_ids(source):
    found=set()
    def walk(value):
        if isinstance(value,dict):
            for key,item in value.items():
                if key in {'dataset_id','training_dataset_id'} and isinstance(item,str):found.add(item)
                walk(item)
        elif isinstance(value,list):
            for item in value:walk(item)
    walk(source['content'])
    data=source['content'].get('data')
    if isinstance(data,dict) and isinstance(data.get('id'),str):found.add(data['id'])
    return sorted(found)


def preview_value(var, body:SourceInput, *, resolution_version=2):
    source = _source(var,body.family,body.source_id,resolution_version=resolution_version)
    resolved_plan=_source(var,'WALKFORWARD',source['content']['report_input']['plan_id'],resolution_version=resolution_version) if body.family=='PERIOD_REPORT' else None
    if resolved_plan and source['content']['source'].get('plan_sha256')!=resolved_plan['source_sha256']:fail('STRATEGY_REPORT_PLAN_CHANGED')
    resolved_rules=resolved_model=None
    if body.family in {'PORTFOLIO','COMPARISON'}:
        c=source['content']; bindings=c['inputs'] if body.family=='PORTFOLIO' else c['target_bindings']
        resolved_rules=read_object(var,bindings['rules_id'],'rules')
        if resolved_rules['content_sha256']!=c['input_hashes']['rules']:fail('STRATEGY_RULES_BINDING')
        with database(var) as db:
            row=db.execute('SELECT model_id,prediction_dataset_id,training_dataset_id FROM prediction_batches WHERE id=?',(bindings['prediction_batch_id'],)).fetchone()
        if row is None or row['prediction_dataset_id']!=bindings['dataset_id'] or row['training_dataset_id']!=bindings['training_dataset_id']:fail('STRATEGY_PREDICTION_BINDING')
        resolved_model=_source(var,'MODEL',row['model_id'],resolution_version=resolution_version)
        if body.family=='COMPARISON' and c['model_diagnostics']['model_id']!=row['model_id']:fail('STRATEGY_MODEL_BINDING')
    parent = read_object(var,body.parent_version_id,VERSION_KIND) if body.parent_version_id else None
    if parent and parent['content']['manifest']['family'] != body.family: fail('STRATEGY_PARENT_FAMILY')
    manifest = {'schema_version':SCHEMA,'family':body.family,'source_id':body.source_id,
        'source_sha256':source['source_sha256'],'source':source,'component_scope':body.component_scope,
        'component_resolution_version':resolution_version,'components':_components(source,resolved_plan,resolved_rules,resolved_model,resolution_version=resolution_version),'resolved_plan':resolved_plan,
        'resolved_rules':resolved_rules,'resolved_model':resolved_model,
        'dataset_ids':sorted(set(_dataset_ids(source)+(_dataset_ids(resolved_plan) if resolved_plan else []))),
        'parent_version_id':body.parent_version_id,'parent_sha256':parent['content_sha256'] if parent else None,
        'usage_scope':SCOPE,'whole_strategy_manifest':False,'live_authorized':False,'promotion_authorized':False}
    bounded(manifest)
    return {'manifest':manifest,'manifest_sha256':digest(manifest),'source_sha256':source['source_sha256']}


def _objects(var,kind):
    with database(var) as c:
        ids=[r[0] for r in c.execute('SELECT id FROM portfolio_objects WHERE kind=? ORDER BY created_at,id LIMIT ?',(kind,MAX_ROWS+1))]
    if len(ids)>MAX_ROWS:fail('STRATEGY_GOVERNANCE_ROW_LIMIT',status=413)
    return [read_object(var,i,kind) for i in ids]


def _all(var):
    versions = _objects(var,VERSION_KIND); events = _objects(var,EVENT_KIND)
    if len(versions)+len(events)>MAX_ROWS:fail('STRATEGY_GOVERNANCE_ROW_LIMIT',status=413)
    ids={v['id'] for v in versions}
    # Inspect every routed event before filtering; a hidden/orphan subject is not ignored.
    if any(e['content'].get('version_id') not in ids for e in events):fail('STRATEGY_HISTORY_ORPHAN')
    bounded({'versions':versions,'events':events})
    try:
        for version in versions:
            chain=sorted([e for e in events if e['content']['version_id']==version['id']],key=lambda e:e['content'].get('sequence',-1))
            _derive(version,chain)
    except (ValueError,KeyError,TypeError):fail('STRATEGY_HISTORY_INTEGRITY')
    return versions,events


def _check_object(obj,kind):
    if obj['kind']!=kind or digest(obj['content'])!=obj['content_sha256'] or obj['id']!='pf_'+kind+'_'+obj['content_sha256'][:24]:raise ValueError('OBJECT_HASH_OR_IDENTITY')


def _derive(version,events):
    _check_object(version,VERSION_KIND)
    reg=version['content']; manifest=reg['manifest']; source=manifest['source']
    SourceInput.model_validate({k:manifest[k] for k in ('family','source_id','component_scope','parent_version_id')})
    if manifest['schema_version']!=SCHEMA or manifest['usage_scope']!=SCOPE:raise ValueError('MANIFEST_SCOPE')
    if manifest['live_authorized'] is not False or manifest['promotion_authorized'] is not False or manifest['whole_strategy_manifest'] is not False:raise ValueError('AUTHORITY_EXPANSION')
    if manifest['source_sha256']!=digest(source['content']) or source['source_sha256']!=manifest['source_sha256'] or (source['family'],source['source_id'])!=(manifest['family'],manifest['source_id']):raise ValueError('SOURCE_BINDING')
    resolved=manifest['resolved_plan']
    if source['family']=='PERIOD_REPORT':
        if not isinstance(resolved,dict) or resolved['family']!='WALKFORWARD' or resolved['source_id']!=source['content']['report_input']['plan_id'] or resolved['source_sha256']!=digest(resolved['content']) or source['content']['source']['plan_sha256']!=resolved['source_sha256']:raise ValueError('REPORT_PLAN_BINDING')
    elif resolved is not None:raise ValueError('UNEXPECTED_PLAN')
    ids=sorted(set(_dataset_ids(source)+(_dataset_ids(resolved) if resolved else [])))
    rules=manifest['resolved_rules'];model=manifest['resolved_model']
    if source['family'] in {'PORTFOLIO','COMPARISON'}:
        c=source['content']; bindings=c['inputs'] if source['family']=='PORTFOLIO' else c['target_bindings']
        _check_object(rules,'rules')
        if rules['id']!=bindings['rules_id'] or rules['content_sha256']!=c['input_hashes']['rules']:raise ValueError('RULES_BINDING')
        if model['family']!='MODEL' or digest(model['content'])!=model['source_sha256'] or model['content']['config']['dataset_id']!=bindings['training_dataset_id']:raise ValueError('MODEL_BINDING')
        if source['family']=='COMPARISON' and model['source_id']!=c['model_diagnostics']['model_id']:raise ValueError('COMPARISON_MODEL_BINDING')
    elif rules is not None or model is not None:raise ValueError('UNEXPECTED_COMPONENTS')
    if manifest['components']!=_components(source,resolved,rules,model,resolution_version=manifest.get('component_resolution_version',1)) or manifest['dataset_ids']!=ids:raise ValueError('COMPONENT_BINDING')
    if reg['actor']!='owner' or not reg['idempotency_key'] or reg['request'] != RegisterInput.model_validate(reg['request']).model_dump(mode='json'):raise ValueError('REGISTRATION_ACTOR_OR_REQUEST')
    if any(reg['request'][k]!=manifest[k] for k in ('family','source_id','component_scope','parent_version_id')) or reg['request']['expected_source_sha256']!=manifest['source_sha256']:raise ValueError('REGISTRATION_BINDING')
    binding=reg.get('change_control_binding')
    if binding is not None:
        if ChangeScope.model_validate(binding).model_dump(mode='json')!=binding or manifest.get('component_resolution_version')!=3 or not manifest['parent_version_id']:raise ValueError('CHANGE_REGISTRATION_BINDING')
        if len(binding['objects_actions'])!=1:raise ValueError('CHANGE_OBJECT_SCOPE')
        obj=binding['objects_actions'][0]['object']
        projection={'subject_id':manifest['parent_version_id'],'type':manifest['family'],'id':manifest['source_id'],'component_resolution_version':3,'components':manifest['components']}
        if obj!={'type':manifest['family'],'id':manifest['source_id'],'sha256':normalized_digest(projection)}:raise ValueError('CHANGE_SOURCE_SCOPE')
    previous=None;state=None;keys=set()
    for seq,event in enumerate(events,1):
        _check_object(event,EVENT_KIND); e=event['content']; request=EventInput.model_validate(e['request'])
        if type(e['sequence']) is not int or e['sequence']!=seq or e['previous_sha256']!=previous or request.expected_head_sha256!=previous:raise ValueError('CHAIN_SEQUENCE_OR_HEAD')
        if e['version_id']!=version['id'] or e['version_sha256']!=version['content_sha256']:raise ValueError('CHAIN_SUBJECT')
        if e['actor']!='owner' or not e['idempotency_key'] or e['idempotency_key'] in keys:raise ValueError('CHAIN_ACTOR_OR_KEY')
        if request.action not in TRANSITIONS[state]:raise ValueError('STATE_TRANSITION')
        if datetime.fromisoformat(e['created_at']).utcoffset() is None:raise ValueError('TIMEZONE_REQUIRED')
        scope=e['request'].get('change_control_scope');validation=e.get('change_scope_validation')
        if scope is not None:
            if scope!=binding or request.action not in {'RESEARCH_USE_APPROVED','SUSPENDED','RETIRED'}:raise ValueError('CHANGE_EVENT_SCOPE')
            if not isinstance(validation,dict) or validation.get('status')!='VERIFIED_CHANGE_SCOPE' or any(validation.get(k)!=v for k,v in binding.items()) or validation.get('live_authorized') is not False or validation.get('promotion_authorized') is not False or not isinstance(validation.get('evidence_sha256'),str) or len(validation['evidence_sha256'])!=64:raise ValueError('CHANGE_SCOPE_VALIDATION')
        elif validation is not None or (binding is not None and request.action=='RESEARCH_USE_APPROVED'):raise ValueError('CHANGE_SCOPE_REQUIRED')
        eligibility=e['source_eligibility_at_decision']
        if eligibility['status'] not in {'BLOCKED','UNKNOWN','RESOLVED_LOCAL_INPUTS'} or (request.action=='RESEARCH_USE_APPROVED' and eligibility['status']=='BLOCKED'):raise ValueError('DECISION_SOURCE_BLOCKED')
        if e['prior_state']!=state or e['state']!=request.action or e['live_authorized'] is not False or e['promotion_authorized'] is not False:raise ValueError('STATE_PROJECTION')
        keys.add(e['idempotency_key']);state=request.action;previous=event['content_sha256']
    return {'historical_state':state or 'REGISTERED','head_sha256':previous,'event_count':len(events)}


def history_value(var,identifier):
    versions,events=_all(var)
    version=next((v for v in versions if v['id']==identifier),None)
    if version is None:fail('STRATEGY_VERSION_NOT_FOUND',status=404)
    history=sorted([e for e in events if e['content']['version_id']==identifier],key=lambda e:e['content'].get('sequence',-1))
    try: derived=_derive(version,history)
    except (ValueError,KeyError,TypeError):fail('STRATEGY_HISTORY_INTEGRITY')
    return {'version':version,'events':history,**derived}


def source_eligibility(var,manifest):
    from .data_withdrawals import dataset_dependencies,withdrawal_status
    try:
        current=_source(var,manifest['family'],manifest['source_id'],resolution_version=manifest.get('component_resolution_version',1))
        if current['source_sha256']!=manifest['source_sha256']:return {'status':'BLOCKED','reason':'SOURCE_CHANGED'}
        if manifest['resolved_rules'] is not None:
            obj=read_object(var,manifest['resolved_rules']['id'],'rules')
            if obj['content_sha256']!=manifest['resolved_rules']['content_sha256']:return {'status':'BLOCKED','reason':'RULES_CHANGED'}
        if manifest['resolved_model'] is not None:
            model=manifest['resolved_model'];actual=_source(var,'MODEL',model['source_id'],resolution_version=manifest.get('component_resolution_version',1))
            if actual!=model:return {'status':'BLOCKED','reason':'MODEL_CHANGED'}
        if manifest['family']=='COMPARISON':
            from .library_lineage import require_comparison_source_eligible
            try:require_comparison_source_eligible(var,manifest['source_id'])
            except HTTPException as exc:
                code=exc.detail.get('code','') if isinstance(exc.detail,dict) else ''
                if any(word in code for word in ('WITHDRAW','REVOK','INELIGIBLE','REVIEW_REQUIRED','NOT_ELIGIBLE')):return {'status':'BLOCKED','reason':'LIBRARY_SOURCE_NOT_ELIGIBLE'}
                raise
        if manifest.get('component_resolution_version')==3:
            from .feature_sets import load_snapshot
            for src in (manifest['source'],manifest.get('resolved_model')):
                if src and src['content'].get('feature_set_snapshot'):
                    feature=src['content']['feature_set_snapshot']
                    identifier=src['content'].get('config',{}).get('feature_set_version_id')
                    if not identifier or load_snapshot(var,identifier)!=feature:
                        return {'status':'BLOCKED','reason':'FEATURE_SET_CHANGED_OR_WITHDRAWN'}
        dependencies=set()
        for identifier in manifest['dataset_ids']:dependencies.update(dataset_dependencies(var,identifier))
        if not dependencies:return {'status':'UNKNOWN','reason':'DEPENDENCIES_UNRESOLVED'}
        from .data import get_dataset_manifest
        metas={i:get_dataset_manifest(var,i,allow_withdrawn=True) for i in sorted(dependencies)}
        source=manifest['resolved_plan'] or manifest['source'];content=source['content']
        expected=content.get('data_hash') if source['family']=='RULE_BASELINE' else content.get('input_hashes',{}).get('dataset_file')
        primary=content.get('dataset_id') or content.get('config',{}).get('dataset_id')
        if expected and primary and metas[primary]['sha256']!=expected:return {'status':'BLOCKED','reason':'DATASET_IDENTITY_CHANGED'}
        from .research_views import source_status
        action_ids=set()
        def actions(value):
            if isinstance(value,dict):
                for key,item in value.items():
                    if key=='action_version_id' and isinstance(item,str):action_ids.add(item)
                    actions(item)
            elif isinstance(value,list):
                for item in value:actions(item)
        actions(content)
        action_states={i:source_status(var,i) for i in sorted(action_ids)}
        if any(not v['new_runs_allowed'] for v in action_states.values()):return {'status':'BLOCKED','reason':'ACTION_SOURCE_WITHDRAWN','action_states':action_states}
        states={i:withdrawal_status(var,i) for i in sorted(dependencies)}
        if any(v['withdrawn'] for v in states.values()):return {'status':'BLOCKED','reason':'SOURCE_WITHDRAWN','dataset_states':states}
        if any(v['status']=='UNKNOWN' for v in manifest['components'].values()):return {'status':'UNKNOWN','reason':'COMPONENTS_UNRESOLVED','dataset_states':states}
        return {'status':'RESOLVED_LOCAL_INPUTS','reason':'NO_CURRENT_DATASET_WITHDRAWAL','dataset_states':states}
    except (HTTPException,ValueError,KeyError,TypeError,sqlite3.Error):
        return {'status':'UNKNOWN','reason':'SOURCE_OR_DEPENDENCY_UNRESOLVED'}


def usage_eligibility(var,identifier):
    history=history_value(var,identifier);source=source_eligibility(var,history['version']['content']['manifest'])
    state=history['historical_state']
    status='APPROVED_CURRENT' if state=='RESEARCH_USE_APPROVED' and source['status']=='RESOLVED_LOCAL_INPUTS' else 'UNKNOWN' if state=='RESEARCH_USE_APPROVED' and source['status']=='UNKNOWN' else 'BLOCKED'
    value={'status':status,'scope':SCOPE,'historical_state':state,'source_eligibility':source,
        'external_qualification':'UNKNOWN','existing_workers_governed':False,'live_authorized':False,'promotion_authorized':False,
        'head_sha256':history['head_sha256']}
    approved=next((e for e in reversed(history['events']) if e['content']['state']=='RESEARCH_USE_APPROVED'),None)
    scope=approved['content']['request'].get('change_control_scope') if approved else None
    binding=history['version']['content'].get('change_control_binding')
    if binding is not None and scope!=binding:value['status']='BLOCKED'
    if scope is not None:
        from .change_control import scoped_usage
        current=scoped_usage(var,identifier,scope)
        value.update(change_control_scope=scope,change_scope_eligibility=current)
        if current.get('status')!='APPROVED_CURRENT':value['status']='BLOCKED'
    return value


def require_usage_eligible(var,identifier,*,object_ref=None,action=None):
    value=usage_eligibility(var,identifier)
    if value['status']!='APPROVED_CURRENT':fail('STRATEGY_RESEARCH_USE_NOT_ELIGIBLE')
    scope=value.get('change_control_scope')
    if scope is not None and {'object':object_ref,'action':action} not in scope['objects_actions']:
        fail('STRATEGY_CHANGE_SCOPE_ACTION_DENIED')
    return value


@coordinated_mutation
def register_version(var,body:RegisterInput,key,actor,*,resolution_version=2,change_control_binding=None):
    if actor!='owner':fail('STRATEGY_GOVERNANCE_OWNER_REQUIRED',status=403)
    require_running(var)
    if not isinstance(key,str) or not 1<=len(key)<=200 or not key.strip():fail('IDEMPOTENCY_KEY_REQUIRED',status=400)
    request=body.model_dump(mode='json')
    with database(var):
        versions,_=_all(var)
        old=next((v for v in versions if v['content']['idempotency_key']==key),None)
        if old:
            if old['content']['request']!=request or old['content']['actor']!=actor or old['content']['manifest'].get('component_resolution_version',1) not in ({1,2} if resolution_version==2 else {resolution_version}) or old['content'].get('change_control_binding')!=change_control_binding:fail('STRATEGY_IDEMPOTENCY_CONFLICT')
            return old
        preview=preview_value(var,body) if resolution_version==2 else preview_value(var,body,resolution_version=resolution_version)
        if body.expected_source_sha256!=preview['source_sha256']:fail('STRATEGY_SOURCE_CHANGED')
        content={'manifest':preview['manifest'],'request':request,'idempotency_key':key,'actor':actor,'created_at':now()}
        if change_control_binding is not None:
            binding=ChangeScope.model_validate(change_control_binding).model_dump(mode='json')
            if resolution_version!=3 or binding!=change_control_binding:fail('STRATEGY_CHANGE_SCOPE_MISMATCH')
            from .change_control import validate_registration_scope
            validate_registration_scope(var,preview['manifest'],binding)
            content['change_control_binding']=binding
        result=store_object(var,VERSION_KIND,content)
    return result


@coordinated_mutation
def append_event(var,identifier,body:EventInput,key,actor):
    if actor!='owner':fail('STRATEGY_GOVERNANCE_OWNER_REQUIRED',status=403)
    require_running(var)
    if not isinstance(key,str) or not 1<=len(key)<=200 or not key.strip():fail('IDEMPOTENCY_KEY_REQUIRED',status=400)
    request=body.model_dump(mode='json')
    if request.get('change_control_scope') is None:request.pop('change_control_scope',None)
    with database(var):
        h=history_value(var,identifier)
        old=next((e for e in h['events'] if e['content']['idempotency_key']==key),None)
        if old:
            if old['content']['request']!=request or old['content']['actor']!=actor:fail('STRATEGY_IDEMPOTENCY_CONFLICT')
            return {'event':old,'head_sha256':old['content_sha256'],'historical_state':old['content']['state'],'idempotent_replay':True}
        if body.expected_head_sha256!=h['head_sha256']:fail('STRATEGY_HEAD_CHANGED')
        prior=None if h['historical_state']=='REGISTERED' else h['historical_state']
        if body.action not in TRANSITIONS[prior]:fail('STRATEGY_TRANSITION_INVALID')
        eligibility=source_eligibility(var,h['version']['content']['manifest'])
        if body.action=='RESEARCH_USE_APPROVED' and eligibility['status']=='BLOCKED':fail('STRATEGY_SOURCE_BLOCKED')
        binding=h['version']['content'].get('change_control_binding')
        supplied_scope=request.get('change_control_scope')
        if supplied_scope is not None and supplied_scope!=binding:fail('STRATEGY_CHANGE_SCOPE_MISMATCH')
        if binding is not None and body.action=='RESEARCH_USE_APPROVED' and supplied_scope!=binding:fail('STRATEGY_CHANGE_SCOPE_REQUIRED')
        scope_validation=None
        if body.change_control_scope is not None:
            scope=body.change_control_scope.model_dump(mode='json')
            if body.action=='RESEARCH_USE_APPROVED':
                from .change_control import validate_governance_scope
                scope_validation=validate_governance_scope(var,identifier,scope)
            else:
                approved=next((e for e in reversed(h['events']) if e['content']['state']=='RESEARCH_USE_APPROVED'),None)
                if body.action not in ('SUSPENDED','RETIRED') or not approved or approved['content']['request'].get('change_control_scope')!=scope:fail('STRATEGY_CHANGE_SCOPE_MISMATCH')
                scope_validation=approved['content'].get('change_scope_validation')
        content={'version_id':identifier,'version_sha256':h['version']['content_sha256'],'sequence':len(h['events'])+1,
            'previous_sha256':h['head_sha256'],'prior_state':prior,'state':body.action,'request':request,
            'idempotency_key':key,'actor':actor,'created_at':now(),'source_eligibility_at_decision':eligibility,
            'live_authorized':False,'promotion_authorized':False}
        if scope_validation is not None:content['change_scope_validation']=scope_validation
        event=store_object(var,EVENT_KIND,content)
    return {'event':event,'head_sha256':event['content_sha256'],'historical_state':body.action,'idempotent_replay':False}


def export_strategy_history(var,identifier):
    h=history_value(var,identifier);parents=[];parent=h['version']['content']['manifest']['parent_version_id'];seen={identifier}
    while parent:
        if parent in seen or len(parents)>=100:fail('STRATEGY_PARENT_INTEGRITY')
        seen.add(parent);obj=read_object(var,parent,VERSION_KIND);parents.append(obj);parent=obj['content']['manifest']['parent_version_id']
    snapshot={'schema_version':SCHEMA,'version':h['version'],'events':h['events'],'parents':parents,
        'head_sha256':h['head_sha256'],'event_count':len(h['events']),'historical_state':h['historical_state'],
        'legacy_platform_review':'UNRESOLVED_NOT_MIGRATED','usage_scope':SCOPE}
    bounded(snapshot)
    canonical=json.dumps(snapshot,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    return bounded({'snapshot':snapshot,'sha256':digest(snapshot),'canonical_snapshot_json':canonical,
        'trusted_anchor_requirement':'RETAIN_SHA_INDEPENDENTLY_FROM_BUNDLE'})


def verify_strategy_history(snapshot,expected_sha256=None,*,canonical_snapshot_json=None):
    result={'status':'REJECTED','live_authorized':False,'promotion_authorized':False,'current_eligibility':'UNKNOWN',
        'external_qualification':'UNKNOWN','scope':SCOPE,'origin_verified':False,'historical_facts_only':True}
    try:
        bounded(snapshot)
        if canonical_snapshot_json is not None:
            from .unified_replay import transport_equivalent
            raw=canonical_snapshot_json
            if not isinstance(raw,str) or not expected_sha256:raise ValueError('CANONICAL_ANCHOR_REQUIRED')
            bounded({'snapshot':snapshot,'canonical_snapshot_json':raw})
            restored=json.loads(raw,parse_constant=lambda _: (_ for _ in ()).throw(ValueError('NONFINITE_JSON')))
            if hashlib.sha256(raw.encode('utf-8')).hexdigest()!=expected_sha256 or digest(restored)!=expected_sha256 or not transport_equivalent(restored,snapshot):raise ValueError('CANONICAL_OR_MIRROR_MISMATCH')
            snapshot=restored
        if expected_sha256 is not None and (len(expected_sha256)!=64 or digest(snapshot)!=expected_sha256):raise ValueError('EXTERNAL_SHA_MISMATCH')
        if snapshot['schema_version']!=SCHEMA or snapshot['usage_scope']!=SCOPE or snapshot['legacy_platform_review']!='UNRESOLVED_NOT_MIGRATED':raise ValueError('SNAPSHOT_SCOPE')
        if len(snapshot['events'])+len(snapshot['parents'])+1>MAX_ROWS:raise ValueError('ROW_BUDGET')
        derived=_derive(snapshot['version'],snapshot['events'])
        for key in ('head_sha256','event_count','historical_state'):
            if snapshot[key]!=derived[key]:raise ValueError('HEAD_OR_COUNT_PROJECTION')
        current=snapshot['version'];seen={current['id']}
        for parent in snapshot['parents']:
            _derive(parent,[]);m=current['content']['manifest']
            if parent['id'] in seen or (m['parent_version_id'],m['parent_sha256'])!=(parent['id'],parent['content_sha256']) or m['family']!=parent['content']['manifest']['family']:raise ValueError('PARENT_BINDING')
            seen.add(parent['id']);current=parent
        if current['content']['manifest']['parent_version_id'] is not None or current['content']['manifest']['parent_sha256'] is not None:raise ValueError('PARENT_MISSING')
        return {**result,'status':'VERIFIED','derived':derived,'checks':['OBJECT_IDENTITY','COMPONENT_SOURCE_BINDING','FULL_SUBJECT_CHAIN','PARENT_CHAIN','STATE_TRANSITIONS'],
            'external_anchor_matched':expected_sha256 is not None,'limitations':['INDEPENDENT_TRUSTED_SHA_REQUIRED_FOR_ORIGIN','NO_NEW_APPROVAL','OFF_SYSTEM_HISTORY_NOT_PROVEN','CURRENT_SOURCE_ELIGIBILITY_NOT_REEVALUATED']}
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError,OverflowError,HTTPException):return {**result,'reason':'STRATEGY_HISTORY_INVALID'}


@router.post('/research-strategy-versions/preview')
@coordinated_mutation
def preview(body:SourceInput,request:Request):return preview_value(request.app.state.var_dir,body)
@router.post('/research-strategy-versions/verify')
def verify(body:VerifyInput):return verify_strategy_history(body.snapshot,body.expected_sha256,canonical_snapshot_json=body.canonical_snapshot_json)
@router.post('/research-strategy-versions',status_code=201)
@coordinated_mutation
def register(body:RegisterInput,request:Request):return register_version(request.app.state.var_dir,body,_key(request),_owner(request))
@router.get('/research-strategy-versions')
def versions(request:Request,limit:int=Query(100,ge=1,le=200)):
    return {'items':list(reversed(_objects(request.app.state.var_dir,VERSION_KIND)))[0:limit],'scope':SCOPE}
@router.get('/research-strategy-versions/{identifier}')
def detail(identifier:str,request:Request):
    var=request.app.state.var_dir
    return {'version':read_object(var,identifier,VERSION_KIND),'history':history_value(var,identifier),'usage_eligibility':usage_eligibility(var,identifier)}
@router.post('/research-strategy-versions/{identifier}/events',status_code=201)
@coordinated_mutation
def event(identifier:str,body:EventInput,request:Request):return append_event(request.app.state.var_dir,identifier,body,_key(request),_owner(request))
@router.get('/research-strategy-versions/{identifier}/history/export')
def export(identifier:str,request:Request):return export_strategy_history(request.app.state.var_dir,identifier)
@router.get('/research-strategy-versions/{identifier}/usage-eligibility')
def eligibility(identifier:str,request:Request):return usage_eligibility(request.app.state.var_dir,identifier)
