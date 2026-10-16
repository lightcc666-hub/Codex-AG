"""Immutable causal research views and append-only source eligibility decisions."""
from __future__ import annotations
from .admission import coordinated_mutation
import hashlib
import json
from pathlib import Path
from fastapi import APIRouter, Request, Query, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from .core import database, digest, now
from .portfolio_research import read_object, store_object, _list
from .research_adjustments import AdjustmentView, build_adjustment_context

router = APIRouter()

def fail(code, message, status=409):
    raise HTTPException(status, {'code': code, 'message': message})

def init_db(var):
    with database(var) as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS research_action_source_events(
          source_id TEXT NOT NULL, version INTEGER NOT NULL, payload TEXT NOT NULL,
          sha256 TEXT NOT NULL, PRIMARY KEY(source_id,version));
        CREATE TRIGGER IF NOT EXISTS research_source_event_update BEFORE UPDATE ON research_action_source_events
          BEGIN SELECT RAISE(ABORT,'research source history immutable'); END;
        CREATE TRIGGER IF NOT EXISTS research_source_event_delete BEFORE DELETE ON research_action_source_events
          BEGIN SELECT RAISE(ABORT,'research source history immutable'); END;''')

def transform_identity():
    return digest({name: hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest()
                   for name in ('research_adjustments.py','research_views.py','portfolio_actions.py')})

def source_status(var, identifier):
    obj = read_object(var, identifier, 'actions')
    with database(var) as c:
        records = c.execute('SELECT * FROM research_action_source_events WHERE source_id=? ORDER BY version',(identifier,)).fetchall()
    state, previous, events = 'ACTIVE', None, []
    for ordinal, row in enumerate(records, 1):
        event = json.loads(row['payload'])
        if (row['version'] != ordinal or digest(event) != row['sha256'] or
            event.get('source_id') != identifier or event.get('version') != ordinal or
            event.get('source_sha256') != obj['content_sha256'] or event.get('previous_sha256') != previous or
            event.get('status') != ('WITHDRAWN' if state == 'ACTIVE' else 'ACTIVE')):
            fail('RESEARCH_SOURCE_HISTORY_INTEGRITY','公司行为来源状态链不完整或被更改')
        state, previous = event['status'], row['sha256']
        events.append({**event, 'sha256': previous})
    return {'status':state,'version':len(events),'ever_withdrawn':bool(events),
            'new_runs_allowed':state=='ACTIVE','events':events,
            'provenance':'SYNTHETIC_IMPORTER_ASSERTED_NOT_PROVIDER_VERIFIED'}

def assert_action_source_active(var, identifier):
    status=source_status(var,identifier)
    if status['status']!='ACTIVE':
        fail('RESEARCH_ACTION_SOURCE_WITHDRAWN','公司行为来源已撤回；历史版本保留，禁止新执行')
    return status

class SourceDecision(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    expected_version:int=Field(ge=0,strict=True)
    reason:str=Field(min_length=1,max_length=1000)

@coordinated_mutation
def _decision(var, identifier, body, target):
    with database(var) as c:
        obj=read_object(var,identifier,'actions');state=source_status(var,identifier)
        if obj['content_sha256']!=body.expected_sha256 or state['version']!=body.expected_version:
            fail('RESEARCH_SOURCE_STALE_DECISION','来源版本或状态已变化；刷新后重新审核')
        if state['status']==target:fail('RESEARCH_SOURCE_INVALID_TRANSITION','来源已经处于请求状态')
        event={'source_id':identifier,'source_sha256':obj['content_sha256'],'version':state['version']+1,
               'status':target,'reason':body.reason,'created_at':now(),
               'previous_sha256':state['events'][-1]['sha256'] if state['events'] else None}
        c.execute('INSERT INTO research_action_source_events VALUES(?,?,?,?)',
                  (identifier,event['version'],json.dumps(event,ensure_ascii=False),digest(event)))
    return {'source_id':identifier,'source_review':source_status(var,identifier)}

@router.post('/portfolio-actions/{identifier}/withdraw')
@coordinated_mutation
def withdraw(identifier:str,body:SourceDecision,request:Request):
    return _decision(request.app.state.var_dir,identifier,body,'WITHDRAWN')

@router.post('/portfolio-actions/{identifier}/restore')
@coordinated_mutation
def restore(identifier:str,body:SourceDecision,request:Request):
    return _decision(request.app.state.var_dir,identifier,body,'ACTIVE')

class ResearchViewCreate(AdjustmentView):
    dataset_id:str=Field(pattern=r'^ds_[0-9a-f]{24}$')

def _dataset(var, identifier, allow_withdrawn=False):
    from .data import get_dataset_manifest, load_rows
    from .data_withdrawals import assert_dataset_active
    from .reference_data import get_reference
    if not allow_withdrawn: assert_dataset_active(var,identifier)
    meta=get_dataset_manifest(var,identifier,allow_withdrawn=allow_withdrawn)
    if not meta['synthetic']:fail('RESEARCH_VIEW_SYNTHETIC_ONLY','当前调整契约仅完成合成输入验证，不允许冒充真实来源')
    if meta['row_count']>20000:fail('RESEARCH_VIEW_ROW_BUDGET','研究视图最多两万行')
    if meta.get('contains_revisions'):fail('RESEARCH_VIEW_ROW_REVISIONS','研究模型尚未支持行情多修订快照')
    if not meta.get('reference_version_id'):fail('RESEARCH_VIEW_REFERENCE_REQUIRED','研究调整必须绑定完整声明日历和证券版本')
    reference=get_reference(var,meta['reference_version_id'])
    rows=load_rows(var,identifier,allow_withdrawn=allow_withdrawn)
    if not rows:fail('RESEARCH_VIEW_EMPTY','研究视图没有行情输入')
    start,end=min(r['date'] for r in rows),max(r['date'] for r in rows)
    axes={exchange:[d['date'] for d in reference['calendar'] if d['exchange']==exchange and d['is_open'] and start<=d['date']<=end] for exchange in ('SH','SZ')}
    axes={key:sorted(value) for key,value in axes.items()}
    if axes['SH']!=axes['SZ']:fail('RESEARCH_VIEW_EXCHANGE_AXIS','当前调整模型不支持沪深不同的开放会话轴')
    axis=axes['SH']
    if any(r['date'] not in axis for r in rows):fail('RESEARCH_VIEW_SESSION_AXIS','行情与冻结开放日轴不一致')
    return meta,reference,axis

def _sources(var,spec,allow_withdrawn=False):
    values={}
    for ref in spec.action_versions:
        obj=read_object(var,ref.version_id,'actions')
        if obj['content_sha256']!=ref.version_sha256:fail('ADJUSTMENT_VERSION_INTEGRITY','公司行为来源摘要不匹配')
        if not allow_withdrawn:assert_action_source_active(var,ref.version_id)
        else:source_status(var,ref.version_id)
        values[ref.version_id]=obj['content']
    return values

@router.post('/research-adjustment-versions',status_code=201)
@coordinated_mutation
def create_view(body:ResearchViewCreate,request:Request):
    var=request.app.state.var_dir
    spec=AdjustmentView.model_validate(body.model_dump(exclude={'dataset_id'}))
    meta,reference,axis=_dataset(var,body.dataset_id)
    sources=_sources(var,spec)
    build_adjustment_context(spec,sources,reference)
    content={'spec':spec.model_dump(mode='json'),'dataset_id':body.dataset_id,
             'dataset_sha256':meta['content_sha256'],'reference_id':reference['id'],
             'reference_sha256':reference['content_sha256'],'transform_sha256':transform_identity()}
    return store_object(var,'research_view',content)

def load_view_context(var,identifier,dataset_id,allow_withdrawn=False):
    obj=read_object(var,identifier,'research_view');content=obj['content']
    if content['dataset_id']!=dataset_id:fail('RESEARCH_VIEW_DATASET_MISMATCH','研究视图不属于请求的数据快照')
    if content['transform_sha256']!=transform_identity():fail('RESEARCH_VIEW_CODE_CHANGED','研究调整代码已变化；旧视图保持不变，请创建新版本')
    meta,reference,axis=_dataset(var,dataset_id,allow_withdrawn)
    if content['dataset_sha256']!=meta['content_sha256'] or content['reference_id']!=reference['id'] or content['reference_sha256']!=reference['content_sha256']:
        fail('RESEARCH_VIEW_INPUT_CHANGED','研究视图固定输入身份不一致')
    spec=AdjustmentView.model_validate(content['spec']);sources=_sources(var,spec,allow_withdrawn)
    snapshot={'id':identifier,'content_sha256':obj['content_sha256'],'method':spec.method,
              'dataset_id':dataset_id,'dataset_sha256':content['dataset_sha256'],
              'reference_id':content['reference_id'],'reference_sha256':content['reference_sha256'],
              'transform_sha256':content['transform_sha256'],'action_versions':content['spec']['action_versions'],
              'feature_return_type':'GROSS_ENTITLEMENT_REINVESTED_CHAIN',
              'label_return_type':'BUY_HOLD_GROSS_CASH_RETAINED',
              'execution_price_basis':'RAW','provenance':'SYNTHETIC_IMPORTER_ASSERTED_NOT_PROVIDER_VERIFIED'}
    return {'snapshot':snapshot,'context':build_adjustment_context(spec,sources,reference),
            'session_dates':axis,'action_versions':sources}

@router.get('/research-adjustment-versions')
def views(request:Request,limit:int=Query(100,ge=1,le=200)):
    return _list(request.app.state.var_dir,'research_view',limit)

@router.get('/research-adjustment-versions/{identifier}')
def view(identifier:str,request:Request):
    result=read_object(request.app.state.var_dir,identifier,'research_view')
    result['source_review']={r['version_id']:source_status(request.app.state.var_dir,r['version_id']) for r in result['content']['spec']['action_versions']}
    return result

@router.get('/research-adjustment-sources')
def sources(request:Request,limit:int=Query(100,ge=1,le=200)):
    items=_list(request.app.state.var_dir,'actions',limit)['items']
    return {'items':[{**obj,'action_hashes':{a['action_id']:digest(a) for a in obj['content']['actions']},
                       'source_review':source_status(request.app.state.var_dir,obj['id'])} for obj in items]}


def research_source_overlay(var_dir, value, snapshots):
    """Current eligibility is separate from immutable numerical evidence."""
    identifiers=sorted({ref['version_id'] for snapshot in snapshots if snapshot
                        for ref in snapshot['action_versions']})
    if not identifiers:return dict(value)
    states={identifier:source_status(var_dir,identifier) for identifier in identifiers}
    allowed=all(state['new_runs_allowed'] for state in states.values())
    ever=any(state['ever_withdrawn'] for state in states.values())
    return {**value,'action_source_review':{'sources':states,'new_runs_allowed':allowed,
            'ever_withdrawn':ever,'reassessment_status':'REVIEW_REQUIRED_SOURCE_HISTORY' if ever else 'NO_RECORDED_WITHDRAWAL',
            'historical_content_preserved':True},'action_sources_new_runs_allowed':allowed}
