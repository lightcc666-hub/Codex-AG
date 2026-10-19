"""Read-only exports of already published synthetic research, never new FINAL runs."""
from __future__ import annotations
from typing import Literal
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from .core import database,digest
from .portfolio_research import read_object
from . import unified_replay as replay

router=APIRouter()
Family=Literal['RULE_BASELINE','MODEL','PORTFOLIO','COMPARISON','WALKFORWARD','PERIOD_REPORT']


def fail(code,message,status=409):raise HTTPException(status,{'code':code,'message':message})


def synthetic(meta):
    if meta.get('synthetic') is not True or meta.get('contains_revisions'):fail('RECONSTRUCTION_SYNTHETIC_ONLY','仅支持明确合成且无修订的已发表研究',403)


def dataset(var,identifier):
    from .data import get_dataset_manifest
    from .data_withdrawals import assert_dataset_active
    assert_dataset_active(var,identifier);meta=get_dataset_manifest(var,identifier);synthetic(meta)
    if meta['row_count']>20000:fail('RECONSTRUCTION_ROW_BUDGET','输入超过两万行',413)
    return meta


@router.get('/reconstruction/capabilities')
def capabilities():
    return {'schema_version':replay.SCHEMA,'families':[{'family':key,'label':value[0],'scopes':['DEVELOPMENT','FULL'] if key=='WALKFORWARD' else ['DEVELOPMENT'],
        'numerical_scope':value[1],'limitations':replay.LIMITATIONS} for key,value in replay.FAMILIES.items()],
        'max_bundle_bytes':replay.LIMIT,'synthetic_only':True,'whole_experiment_reconstructed':False}


class VerifyInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    envelope:dict
    expected_sha256:str=Field(pattern='^[a-f0-9]{64}$')


@router.post('/reconstruction/verify')
def verify(body:VerifyInput):return replay.verify(body.envelope,body.expected_sha256)


def export_inputs(family,identifier,scope,request):
    var=request.app.state.var_dir
    if scope!='DEVELOPMENT' and not (family=='WALKFORWARD' and scope=='FULL'):fail('RECONSTRUCTION_SCOPE','此家族不支持指定范围',422)
    if family=='RULE_BASELINE':
        from . import quant as q
        from .experiment_comparison import _experiment,_report
        from .data import load_rows
        with database(var) as c:
            exp=_experiment(c,identifier);report,state=_report(c,exp)
        if state!='READY' or exp['status']!='COMPLETED':fail('RECONSTRUCTION_PUBLISHED_REQUIRED','仅允许已完成且完整的发表报告')
        meta=dataset(var,exp['dataset_id'])
        if meta['sha256']!=exp['manifest']['data_hash']:fail('RECONSTRUCTION_SOURCE_CHANGED','数据与登记清单不一致')
        current=q._source_identity()
        if any(current[k]!=exp['manifest'][k] for k in ('code_sha256','dependency_lock_sha256','environment_hash')):fail('RECONSTRUCTION_SOURCE_CHANGED','旧实验代码环境不符，保留历史并显式新建')
        inputs={'rows':load_rows(var,exp['dataset_id'],include_revisions=True),'config':exp['config'],'session_dates':meta.get('session_dates'),'synthetic':True}
        expected={'strategy':{key:report[key] for key in replay.RULE_KEYS},'cash':report['cash_baseline'],'equal_weight':report['equal_weight_baseline']}
        return inputs,expected
    if family=='MODEL':
        from . import models as m
        result=m._detail(var,identifier);artifact=m.verify_model_report_identity(var,result)
        meta=dataset(var,result['config']['dataset_id'])
        if result['environment']!=m._model_identity(result.get('feature_set_snapshot')) or meta['sha256']!=result['data']['sha256']:fail('RECONSTRUCTION_SOURCE_CHANGED','模型代码或数据身份变化')
        research=m._training_view(var,result);context=None;reference=None
        if research:
            from .reference_data import get_reference
            reference=get_reference(var,research['snapshot']['reference_id']);synthetic(reference)
            if any(item.get('synthetic') is not True for item in research['action_versions'].values()):fail('RECONSTRUCTION_SYNTHETIC_ONLY','调整权益必须是合成夹具',403)
            context={'view':research['context'].spec.model_dump(mode='json'),'action_versions':research['action_versions']}
        rows,_=m._validated_rows(var,meta['id'],adjusted=research is not None)
        inputs={'rows':rows,'config':result['config'],'session_dates':research['session_dates'] if research else meta.get('session_dates'),
            'adjustment_context':context,'reference':reference,'synthetic':True}
        expected={key:result[key] for key in replay.MODEL_KEYS}
        if result['config'].get('feature_set_version_id'):
            inputs['feature_set_snapshot']=m._feature_snapshot(var,result,allow_withdrawn=True)
            expected['feature_set_snapshot']=artifact['feature_set_snapshot']
        if result.get('prediction_protocol'):
            inputs['prediction_protocol']=result['prediction_protocol']
            inputs['prediction_binding']={'subject_id':result['id'],'run_id':result['job_id']}
            expected['prediction_evaluation']=result['prediction_evaluation']
        expected.update({key:artifact[key] for key in ('parameters','training_sample_sha256','feature_schema_sha256','feature_order')})
        return inputs,expected
    if family=='PORTFOLIO':
        from .portfolio_research import _execution_inputs,report as published_report
        target,rows,reference,rules,actions,flows=_execution_inputs(var,identifier,allow_feature_withdrawn=True)
        published=published_report(identifier,request)['content']
        for key in ('dataset_id','training_dataset_id'):dataset(var,target['inputs'][key])
        synthetic(reference)
        for item in (actions,flows):
            if item is not None:synthetic(item)
        return {'target':target,'rows':rows,'reference':reference,'rules':rules,'actions':actions,'flows':flows,'end_date':published['end_date'],'synthetic':True},published['report']
    if family=='COMPARISON':
        from .comparison_research import _current,_report
        obj,config,resolved=_current(var,identifier,allow_feature_withdrawn=True);target,rows,reference,rules,actions,flows,batch,lineage,model,benchmark=resolved
        from .library_lineage import require_comparison_source_eligible
        require_comparison_source_eligible(var,identifier)
        published=_report(var,identifier)['content']
        if config.execution_stress:
            from .comparison_research import validate_complete_stress
            validate_complete_stress(published.get('execution_stress'))
        if published['status']!='COMPLETED' or any(a['status']!='COMPLETED' for a in published['arms']):fail('RECONSTRUCTION_PUBLISHED_REQUIRED','全部登记分支须已完成；失败历史保留')
        for key in ('dataset_id','training_dataset_id'):dataset(var,target['inputs'][key])
        for item in (reference,actions,flows):synthetic(item)
        if benchmark:synthetic(benchmark['content'])
        feature_replay={}
        if model['config'].get('feature_set_version_id'):
            from .data import load_rows,get_dataset_manifest
            training_inputs,training_expected=export_inputs('MODEL',batch['model_id'],'DEVELOPMENT',request)
            prediction_meta=get_dataset_manifest(var,batch['snapshot_id'])
            feature_replay['feature_set_model_replay']={'training_inputs':training_inputs,'training_expected':training_expected,
                'prediction_rows':load_rows(var,batch['snapshot_id'],as_of=batch['decision_time']),
                'prediction_sessions':prediction_meta.get('session_dates'),
                'feature_lineage':lineage['features']}
        return {**feature_replay,'target':target,'rows':rows,'reference':reference,'rules':rules,'actions':actions,'flows':flows,'batch':batch,
            'config':config.model_dump(mode='json'),'benchmark':benchmark['content'] if benchmark else None,'synthetic':True}, {**{'arms':published['arms'],'comparison':published['comparison']},**({'execution_stress':published['execution_stress']} if config.execution_stress else {})}
    if family=='WALKFORWARD':
        from .walkforward_research import training_replay_bundle,_report
        _report(var,identifier,'DEVELOPMENT')
        if scope=='FULL':_report(var,identifier,'FINAL')
        envelope=training_replay_bundle(identifier,request,scope=scope)
        return {'envelope':envelope}, {'expected_sha256':envelope['bundle']['expected_sha256']}
    if family=='PERIOD_REPORT':
        from .research_report_governance import report_bundle
        envelope=report_bundle(identifier,request)
        return {'envelope':envelope}, {'expected_sha256':envelope['bundle']['report']['content_sha256']}
    fail('RECONSTRUCTION_FAMILY','不支持此家族',422)


@router.get('/reconstruction/{family}/{identifier}/bundle')
def export(family:Family,identifier:str,request:Request,scope:Literal['DEVELOPMENT','FULL']='DEVELOPMENT'):
    inputs,expected=export_inputs(family,identifier,scope,request)
    from .governance_reconstruction import export_governance
    snapshot=export_governance(request.app.state.var_dir,family,identifier,scope)
    try:return replay.freeze(family,identifier,scope,inputs,expected,snapshot)
    except ValueError:fail('RECONSTRUCTION_BUDGET','重建包超过大小或结构预算',413)
