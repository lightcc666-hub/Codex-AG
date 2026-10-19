"""Immutable, bounded prediction-to-portfolio research. Never an execution gateway."""
from __future__ import annotations
import json,sqlite3,hashlib
from pathlib import Path
from datetime import date,datetime
from fastapi import APIRouter,Request,HTTPException,Query
from pydantic import BaseModel,ConfigDict
from .core import database,db,digest,now,require_running
from .admission import coordinated_mutation
from . import artifact_publication as ap
from .portfolio_engine import PortfolioPolicy,AccountSnapshot,Rules,build_target,simulate_target
from .portfolio_actions import ActionVersion,FlowVersion
from .portfolio_evaluation import evaluate_portfolio
router=APIRouter()

def fail(code,message,status=409):raise HTTPException(status,{'code':code,'message':message})
def engine_identity():
    return digest({n:hashlib.sha256((Path(__file__).parent/n).read_bytes()).hexdigest() for n in ('portfolio_engine.py','portfolio_actions.py','portfolio_evaluation.py','portfolio_research.py','research_views.py','research_adjustments.py','portfolio_transaction_metrics.py','comparison_evaluation.py')})
def init_db(var_dir):
    with database(var_dir) as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS portfolio_objects(id TEXT PRIMARY KEY,kind TEXT NOT NULL,created_at TEXT NOT NULL,sha256 TEXT NOT NULL,data TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS portfolio_object_identity BEFORE UPDATE OF id,kind,created_at,sha256 ON portfolio_objects BEGIN SELECT RAISE(ABORT,'portfolio identity immutable'); END;
        CREATE TRIGGER IF NOT EXISTS portfolio_object_delete BEFORE DELETE ON portfolio_objects BEGIN SELECT RAISE(ABORT,'portfolio history immutable'); END;
        CREATE TABLE IF NOT EXISTS portfolio_dependencies(target_id TEXT NOT NULL,dataset_id TEXT NOT NULL,PRIMARY KEY(target_id,dataset_id));
        CREATE TRIGGER IF NOT EXISTS portfolio_dependency_update BEFORE UPDATE ON portfolio_dependencies BEGIN SELECT RAISE(ABORT,'portfolio dependency immutable'); END;
        CREATE TRIGGER IF NOT EXISTS portfolio_dependency_delete BEFORE DELETE ON portfolio_dependencies BEGIN SELECT RAISE(ABORT,'portfolio dependency immutable'); END;
        CREATE TABLE IF NOT EXISTS portfolio_runs(job_id TEXT PRIMARY KEY,target_id TEXT NOT NULL,report_id TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS portfolio_run_update BEFORE UPDATE ON portfolio_runs BEGIN SELECT RAISE(ABORT,'portfolio run immutable'); END;
        CREATE TRIGGER IF NOT EXISTS portfolio_run_delete BEFORE DELETE ON portfolio_runs BEGIN SELECT RAISE(ABORT,'portfolio run immutable'); END;''')
def _owner(var,record):
    with sqlite3.connect((Path(var)/'business.sqlite').resolve().as_uri()+'?mode=ro',uri=True) as c:
        row=c.execute('SELECT data FROM portfolio_objects WHERE id=?',(record['owner_id'],)).fetchone()
    return 'COMMITTED' if row and ap.owner_reference(json.loads(row[0])).get('publication_id')==record['id'] else 'ORPHAN'
ap.register_owner('portfolio_object',_owner)

def read_object(var,identifier,kind=None):
    with database(var) as c:row=c.execute('SELECT * FROM portfolio_objects WHERE id=?',(identifier,)).fetchone()
    if row is None or kind and row['kind']!=kind:fail('PORTFOLIO_OBJECT_NOT_FOUND','组合研究版本不存在',404)
    stored=json.loads(row['data']);ap.pending_guard(stored)
    if set(stored)!={'publication_ref'}:fail('PORTFOLIO_REFERENCE_INVALID','组合正式引用缺失或含额外内容')
    manifest=ap.verify_publication(var,stored['publication_ref'])
    if manifest['owner_kind']!='portfolio_object' or manifest['owner_id']!=identifier:fail('PORTFOLIO_REFERENCE_INVALID','组合产物所属对象不一致')
    value=json.loads((Path(var)/manifest['path']).read_text())
    if digest(value)!=row['sha256'] or identifier!='pf_'+row['kind']+'_'+row['sha256'][:24]:fail('PORTFOLIO_INTEGRITY','组合版本内容与身份不符')
    return {'id':identifier,'kind':row['kind'],'created_at':row['created_at'],'content_sha256':row['sha256'],'content':value,'publication_ref':stored['publication_ref']}

def store_object(var,kind,content,task_id=None):
    checksum=digest(content);identifier='pf_'+kind+'_'+checksum[:24]
    with database(var) as c:
        existing=c.execute('SELECT id FROM portfolio_objects WHERE id=?',(identifier,)).fetchone()
        if existing:return read_object(var,identifier,kind)
        reference=ap.stage_json(var,'portfolio_object',identifier,task_id or identifier,content)
        c.execute('INSERT INTO portfolio_objects VALUES(?,?,?,?,?)',(identifier,kind,now(),checksum,json.dumps({'publication_intent':reference['publication_id']})))
        ap.bind_after_commit(var,reference['publication_id'])
    # During a job publisher's outer transaction, activation awaits that outer commit.
    return {'id':identifier,'kind':kind,'content_sha256':checksum,'content':content,'publication_ref':reference}

def _list(var,kind,limit):
    with database(var) as c:ids=[r[0] for r in c.execute('SELECT id FROM portfolio_objects WHERE kind=? ORDER BY created_at DESC,id LIMIT ?',(kind,limit))]
    return {'items':[read_object(var,i,kind) for i in ids]}

@router.post('/portfolio-policies',status_code=201)
def create_policy(body:PortfolioPolicy,request:Request):return store_object(request.app.state.var_dir,'policy',body.model_dump(mode='json'))
@router.get('/portfolio-policies')
def policies(request:Request,limit:int=Query(100,ge=1,le=200)):return _list(request.app.state.var_dir,'policy',limit)
@router.get('/portfolio-policies/{identifier}')
def policy(identifier:str,request:Request):return read_object(request.app.state.var_dir,identifier,'policy')
@router.post('/portfolio-rules',status_code=201)
def create_rules(body:Rules,request:Request):return store_object(request.app.state.var_dir,'rules',body.model_dump(mode='json'))
@router.get('/portfolio-rules')
def rules(request:Request,limit:int=Query(100,ge=1,le=200)):return _list(request.app.state.var_dir,'rules',limit)
@router.get('/portfolio-rules/{identifier}')
def rule(identifier:str,request:Request):return read_object(request.app.state.var_dir,identifier,'rules')
@router.post('/research-account-snapshots',status_code=201)
def create_account(body:AccountSnapshot,request:Request):return store_object(request.app.state.var_dir,'account',body.model_dump(mode='json'))
@router.get('/research-account-snapshots')
def accounts(request:Request,limit:int=Query(100,ge=1,le=200)):return _list(request.app.state.var_dir,'account',limit)
@router.get('/research-account-snapshots/{identifier}')
def account(identifier:str,request:Request):return read_object(request.app.state.var_dir,identifier,'account')

@router.post('/portfolio-actions',status_code=201)
def create_actions(body:ActionVersion,request:Request):return store_object(request.app.state.var_dir,'actions',body.model_dump(mode='json'))
@router.get('/portfolio-actions')
def action_versions(request:Request,limit:int=Query(100,ge=1,le=200)):return _list(request.app.state.var_dir,'actions',limit)
@router.get('/portfolio-actions/{identifier}')
def action_version(identifier:str,request:Request):return read_object(request.app.state.var_dir,identifier,'actions')
@router.post('/portfolio-flows',status_code=201)
def create_flows(body:FlowVersion,request:Request):return store_object(request.app.state.var_dir,'flows',body.model_dump(mode='json'))
@router.get('/portfolio-flows')
def flow_versions(request:Request,limit:int=Query(100,ge=1,le=200)):return _list(request.app.state.var_dir,'flows',limit)
@router.get('/portfolio-flows/{identifier}')
def flow_version(identifier:str,request:Request):return read_object(request.app.state.var_dir,identifier,'flows')

class TargetInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    prediction_batch_id:str
    policy_id:str
    account_snapshot_id:str
    rules_id:str
    action_version_id:str|None=None
    flow_version_id:str|None=None
class RunInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    end_date:date

def _inputs(var,body,*,allow_feature_withdrawn=False):
    from .prediction_lineage import read_prediction
    from .data import get_dataset_manifest,load_rows
    from .reference_data import get_reference
    from .data_withdrawals import assert_dataset_active
    if (body.action_version_id is None)!=(body.flow_version_id is None):fail('ACTION_FLOW_PAIR_REQUIRED','公司行为与模拟资金流版本必须成对绑定',422)
    prediction,pref=read_prediction(var,body.prediction_batch_id);batch=prediction['batch'];lineage=prediction['lineage']
    from .models import _detail, _feature_snapshot
    prediction_model=_detail(var,batch['model_id'])
    if prediction_model['config'].get('feature_set_version_id'):
        _feature_snapshot(var,prediction_model,allow_withdrawn=allow_feature_withdrawn)
    if not batch.get('decision_time') or not batch.get('rows'):fail('PORTFOLIO_PREDICTIONS_MISSING','预测没有可用决策时点或记录',422)
    for identifier in {batch['snapshot_id'],lineage['training_dataset_id']}:assert_dataset_active(var,identifier)
    meta=get_dataset_manifest(var,batch['snapshot_id'])
    if meta['row_count']>20000:fail('PORTFOLIO_RESOURCE_LIMIT','组合研究最多读取两万条原始记录')
    if meta.get('contains_revisions'):fail('PORTFOLIO_REVISION_UNSUPPORTED','组合研究需要无多修订歧义的固定快照')
    reference_id=meta.get('reference_version_id')
    if not reference_id or batch.get('reference_version_id')!=reference_id:fail('PORTFOLIO_REFERENCE_REQUIRED','组合研究必须绑定完整日历与证券版本，不猜测节假日或板块')
    reference=get_reference(var,reference_id)
    values=[read_object(var,identifier,kind) for identifier,kind in [(body.policy_id,'policy'),(body.account_snapshot_id,'account'),(body.rules_id,'rules')]]
    rows=load_rows(var,meta['id'])
    bindings={**body.model_dump(),'dataset_id':meta['id'],'training_dataset_id':lineage['training_dataset_id'],'reference_id':reference_id}
    hashes={'prediction':pref['sha256'],'dataset':meta['sha256'],'dataset_content':meta['content_sha256'],'reference':digest(reference),**{v['kind']:v['content_sha256'] for v in values}}
    from .research_views import load_view_context,assert_action_source_active
    view_snapshot=batch.get('research_view_snapshot')
    if view_snapshot:
        loaded=load_view_context(var,view_snapshot['id'],batch['snapshot_id'])
        if loaded['snapshot']!=view_snapshot:fail('PORTFOLIO_RESEARCH_VIEW_CHANGED','预测的研究视图身份不一致')
        allowed={r['version_id'] for r in view_snapshot['action_versions']}
        if body.action_version_id not in allowed:fail('PORTFOLIO_ACTION_VIEW_MISMATCH','研究调整预测必须绑定同一视图的显式公司行为版本',422)
        # Multiple revisions may be present for PIT features; execution needs one
        # complete unambiguous current source, never a blend of economic terms.
        latest={}
        for factor in loaded['context'].spec.factors:
            if factor.known_at <= datetime.fromisoformat(batch['decision_time']):
                if factor.action_id not in latest or factor.revision>latest[factor.action_id].revision:latest[factor.action_id]=factor
        chosen=read_object(var,body.action_version_id,'actions')['content']
        chosen_hashes={a['action_id']:digest(a) for a in chosen['actions']}
        if any(chosen_hashes.get(key)!=factor.action_sha256 for key,factor in latest.items()):
            fail('PORTFOLIO_ACTION_REVISION_MISMATCH','执行公司行为版本与预测时点已知修订不一致',422)
        hashes['research_view']=view_snapshot['content_sha256']
        bindings['research_view_id']=view_snapshot['id']
    training_view=lineage.get('research_view_snapshot') or lineage.get('training_research_view_snapshot')
    if training_view:
        load_view_context(var,training_view['id'],lineage['training_dataset_id'])
        bindings['training_research_view_id']=training_view['id']
        hashes['training_research_view']=training_view['content_sha256']
    actions=flows=None
    if body.action_version_id is not None:
        assert_action_source_active(var,body.action_version_id)
        actions=read_object(var,body.action_version_id,'actions');flows=read_object(var,body.flow_version_id,'flows')
        hashes.update(actions=actions['content_sha256'],flows=flows['content_sha256'])
    return batch,values[0]['content'],values[1]['content'],rows,reference,values[2]['content'],bindings,hashes,actions['content'] if actions else None,flows['content'] if flows else None

@router.post('/portfolios/targets',status_code=201)
@coordinated_mutation
def create_target(body:TargetInput,request:Request):
    var=request.app.state.var_dir;require_running(var)
    batch,policy,account,rows,ref,rules,bindings,hashes,actions,flows=_inputs(var,body)
    try:target=build_target(batch,policy,account,rows,ref,rules,action_version=actions,flow_version=flows)
    except (ValueError,KeyError,TypeError):fail('PORTFOLIO_INPUT_INVALID','输入不符合组合研究的价格精度、时间或字段契约',422)
    value={'target':target,'inputs':bindings,'input_hashes':hashes,'engine_sha256':engine_identity(),'mode':'research','trading_authorized':False}
    with db(request) as c:
        result=store_object(var,'target',value)
        for identifier in {bindings['dataset_id'],bindings['training_dataset_id']}:c.execute('INSERT OR IGNORE INTO portfolio_dependencies VALUES(?,?)',(result['id'],identifier))
    return result
@router.get('/portfolios/targets')
def targets(request:Request,limit:int=Query(100,ge=1,le=200)):return _list(request.app.state.var_dir,'target',limit)
@router.get('/portfolios/targets/{identifier}')
def target(identifier:str,request:Request):
    from .data_withdrawals import impact_overlay
    result=read_object(request.app.state.var_dir,identifier,'target');inputs=result['content']['inputs']
    return action_review_overlay(request.app.state.var_dir,impact_overlay(request.app.state.var_dir,result,[inputs['dataset_id'],inputs['training_dataset_id']]),inputs)

def _execution_inputs(var,identifier,*,allow_feature_withdrawn=False):
    value=read_object(var,identifier,'target')['content']
    if value['engine_sha256']!=engine_identity():fail('PORTFOLIO_CODE_CHANGED','组合引擎已变化，请显式创建新目标，不改写旧版本')
    body=TargetInput(**{k:value['inputs'].get(k) for k in TargetInput.model_fields})
    batch,policy,account,rows,ref,rules,bindings,hashes,actions,flows=_inputs(var,body,allow_feature_withdrawn=allow_feature_withdrawn)
    if bindings!=value['inputs'] or hashes!=value['input_hashes']:fail('PORTFOLIO_INPUT_CHANGED','目标依赖身份已变化')
    return value,rows,ref,rules,actions,flows
@router.post('/portfolios/targets/{identifier}/runs',status_code=202)
@coordinated_mutation
def run(identifier:str,body:RunInput,request:Request):
    from .jobs import enqueue
    var=request.app.state.var_dir;require_running(var)
    _execution_inputs(var,identifier)
    with db(request) as c:
        payload={'target_id':identifier,'end_date':body.end_date.isoformat(),'engine_sha256':engine_identity()}
        # Same frozen target/window has one durable job; HTTP retry cache expiry cannot duplicate it.
        existing=c.execute("SELECT id FROM jobs WHERE kind='portfolio_simulation' AND payload=? ORDER BY created_at LIMIT 1",(json.dumps(payload,ensure_ascii=False),)).fetchone()
        if existing:
            from .jobs import get_job
            job=get_job(existing[0],request)
        else:
            if c.execute("SELECT COUNT(*) FROM jobs WHERE kind='portfolio_simulation' AND status IN ('QUEUED','RUNNING','CANCEL_REQUESTED')").fetchone()[0]>=2:fail('PORTFOLIO_RESOURCE_LIMIT','同时最多两个组合研究任务')
            job=enqueue(request,'portfolio_simulation',payload)
    return {**job,'job_id':job['id'],'target_id':identifier}

def execute_portfolio(payload,var):
    require_running(var)
    if payload.get('engine_sha256')!=engine_identity():fail('PORTFOLIO_CODE_CHANGED','队列中的组合计算代码已变化')
    value,rows,ref,rules,actions,flows=_execution_inputs(var,payload['target_id'])
    try:
        report=simulate_target(value['target'],rows,ref,rules,payload['end_date'],action_version=actions,flow_version=flows)
        evaluation=evaluate_portfolio(report,flow_version=flows)
        report['evaluation']=evaluation
        if actions is not None:
            report['metrics'].update(total_return=evaluation['total_return'],max_drawdown=evaluation['max_drawdown'],net_pnl_cny=evaluation['cashflow_adjusted_pnl_cny'],cashflow_method=evaluation['cashflow_method'])
            report['strict_valuation_eligible']=evaluation['strict_drawdown_eligible']
            values={p['date']:p for p in evaluation['unit_nav_points']}
            for point in report['nav']:
                point.update({key:values[point['date']][key] for key in ('unit_nav','daily_return','drawdown')})
        from .portfolio_transaction_metrics import transaction_metrics
        report['transaction_metrics']=transaction_metrics(report,rows,value['target']['policy'],flows,
            engine_sha256=value['engine_sha256'],input_hashes=value['input_hashes'])
    except (ValueError,KeyError,TypeError):fail('PORTFOLIO_INPUT_INVALID','模拟输入不符合冻结价格精度、时间或字段契约',422)
    return {'target_id':payload['target_id'],'end_date':payload['end_date'],'inputs':value['inputs'],'input_hashes':value['input_hashes'],'engine_sha256':value['engine_sha256'],'report':report,'mode':'research','trading_authorized':False,'evidence_decision':'INSUFFICIENT_EVIDENCE','limitations':['合成输入的软件正确性不证明实际市场策略表现','规则等权使用排名，不把预测分数当作可成交收益','仅版本化受限公司行为和收盘时点模拟资金流；未提供真实资金转移、完整Q19统计评价或市场总收益基准' if actions is not None else '旧研究路径未提供公司行为覆盖及资金流估值契约，严格评价不可用']}

def publish_portfolio(payload,result,var):
    # Deterministic independent replay at the publisher rejects fabricated worker cash/NAV.
    expected=execute_portfolio(payload,var)
    if digest(expected)!=digest(result):fail('PORTFOLIO_RESULT_MISMATCH','worker账本与固定输入重放不一致，拒绝发表')
    with database(var) as c:
        job=c.execute("SELECT id FROM jobs WHERE kind='portfolio_simulation' AND payload=? AND status='RUNNING'",(json.dumps(payload,ensure_ascii=False),)).fetchone()
        if not job:fail('PORTFOLIO_JOB_REQUIRED','组合报告必须由当前运行任务发表')
        stored=store_object(var,'report',expected,job[0])
        c.execute('INSERT INTO portfolio_runs VALUES(?,?,?,?)',(job[0],payload['target_id'],stored['id'],now()))
    return stored

@router.get('/portfolios/targets/{identifier}/report')
def report(identifier:str,request:Request):
    from .data_withdrawals import impact_overlay
    value=read_object(request.app.state.var_dir,identifier,'target')['content']
    with db(request) as c:
        row=c.execute('SELECT report_id FROM portfolio_runs WHERE target_id=? ORDER BY created_at DESC,job_id DESC LIMIT 1',(identifier,)).fetchone()
    result=read_object(request.app.state.var_dir,row[0],'report') if row else None
    if result is None:fail('PORTFOLIO_REPORT_NOT_READY','组合模拟尚未完成',409)
    return action_review_overlay(request.app.state.var_dir,impact_overlay(request.app.state.var_dir,result,[value['inputs']['dataset_id'],value['inputs']['training_dataset_id']]),value['inputs'])


def action_review_overlay(var,result,inputs):
    from .research_views import source_status
    identifiers=set()
    if inputs.get('action_version_id'):identifiers.add(inputs['action_version_id'])
    for key in ('research_view_id','training_research_view_id'):
        if inputs.get(key):
            view=read_object(var,inputs[key],'research_view')
            identifiers.update(r['version_id'] for r in view['content']['spec']['action_versions'])
    if identifiers:
        statuses={identifier:source_status(var,identifier) for identifier in sorted(identifiers)}
        result={**result,'action_source_review':{'sources':statuses,
            'new_runs_allowed':all(v['new_runs_allowed'] for v in statuses.values()),
            'ever_withdrawn':any(v['ever_withdrawn'] for v in statuses.values())}}
    return result
