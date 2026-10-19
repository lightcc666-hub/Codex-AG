"""Whitelisted, database-free reconstruction of existing research families only."""
from __future__ import annotations
import hashlib,json,platform,time,math,re
from pathlib import Path
from importlib.metadata import version
from fastapi import HTTPException
from .core import digest

SCHEMA='unified-reconstruction-v1'
LIMIT=16*1024*1024
FAMILIES={
 'RULE_BASELINE':('规则基线','RULE_SIMULATION_AND_FIXED_CONTROLS'),
 'MODEL':('模型实验','MODEL_FEATURE_SPLIT_SELECTION_AND_DIAGNOSTICS'),
 'PORTFOLIO':('单组合','PORTFOLIO_FROM_FROZEN_PREDICTION_TARGET_NOT_RETRAINING'),
 'COMPARISON':('五臂对照','FIVE_ARMS_FROM_FROZEN_PREDICTIONS_NOT_RETRAINING'),
 'WALKFORWARD':('滚动实验','REGISTERED_TRAINING_FORECAST_LEDGER'),
 'PERIOD_REPORT':('内部周期报告','DEVELOPMENT_TRAINING_AND_PERIOD_REPORT')}
RULE_KEYS=('metrics','equity_curve','trades','blocked_events','predictions','target_portfolios','pending_intents')
MODEL_KEYS=('split_protocol','excluded_samples','candidates','selected_alpha','training','validation','test','baseline')
LIMITATIONS=['SYNTHETIC_ONLY','EXTERNAL_TRUSTED_SHA256_REQUIRED','NO_NEW_APPROVAL_OR_HOLDOUT_RESET','NO_REAL_MARKET_OR_LIVE_ACCEPTANCE']


def identity():
    root=Path(__file__).resolve().parents[2]
    files=sorted({p for folder in ('apps/api','packages') for p in (root/folder).rglob('*.py')})
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def environment():
    root=Path(__file__).resolve().parents[2]
    return {'python':platform.python_version(),'packages':{name:version(name) for name in ('numpy','pydantic','pyarrow','fastapi')},
        'locks':{name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in ('requirements.lock','apps/web/pnpm-lock.yaml')}}


def bounded(value):
    if len(json.dumps(value,ensure_ascii=False,allow_nan=False).encode())>LIMIT:raise ValueError('BUNDLE_SIZE_LIMIT')
    def visit(node,depth=0):
        if depth>100:raise ValueError('BUNDLE_DEPTH_LIMIT')
        if isinstance(node,dict):
            for key,item in node.items():
                if key=='rows' and isinstance(item,list) and len(item)>20000:raise ValueError('ROW_BUDGET')
                visit(item,depth+1)
        elif isinstance(node,list):
            if len(node)>100000:raise ValueError('ARRAY_BUDGET')
            for item in node:visit(item,depth+1)
    visit(value)


def model_compute(inputs):
    from . import models as m
    from .research_training_replay import _adjustment_context
    body=m.ModelExperiment.model_validate(inputs['config']);deadline=time.monotonic()+body.max_seconds
    context=_adjustment_context(inputs['adjustment_context'],inputs['reference']) if inputs['adjustment_context'] else None
    snapshot=inputs.get('feature_set_snapshot')
    if bool(body.feature_set_version_id)!=bool(snapshot): raise ValueError('FEATURE_SET_SNAPSHOT_REQUIRED')
    records,dates,observed,excluded=m.feature_rows(inputs['rows'],body,deadline,session_dates=inputs['session_dates'],adjustment_context=context,**({'feature_set_snapshot':snapshot} if snapshot else {}))
    label_audit=[] if inputs.get('prediction_protocol') else None
    splits,protocol=m.labelled_splits(records,dates,observed,body,context,audit=label_audit)
    chosen,candidates=m.train_select({'train':splits['train'],'validation':splits['validation']},body,deadline)
    params=chosen['parameters'];baseline={'mean':params['mean'],'scale':params['scale'],'coefficients':[0.]*len(m._feature_order(body,snapshot)),'intercept':params['intercept']}
    result={'split_protocol':protocol,'excluded_samples':excluded,'candidates':candidates,'selected_alpha':chosen['alpha'],
        'training':m.metrics(splits['train'],params),'validation':chosen['validation'],'test':m.metrics(splits['test'],params),
        'baseline':{'type':'training_mean_return','validation':m.metrics(splits['validation'],baseline),'test':m.metrics(splits['test'],baseline)},
        'parameters':params,'training_sample_sha256':digest(splits['train']),
        'feature_schema_sha256':m._feature_schema(body,snapshot),'feature_order':m._feature_order(body,snapshot)}
    if snapshot: result['feature_set_snapshot']=snapshot
    if inputs.get('prediction_protocol'):
        from . import prediction_protocol as pp
        binding=inputs['prediction_binding'];pp.verify(inputs['prediction_protocol'],inputs['config'])
        result['prediction_evaluation']=pp.model_evaluation(inputs['prediction_protocol'],splits,dates,protocol,excluded,params,binding['subject_id'],binding['run_id'],deadline,label_audit=label_audit)
    elif inputs['config'].get('prediction_protocol'):
        raise ValueError('FROZEN_PREDICTION_PROTOCOL_REQUIRED')
    return result


def reconstruct_feature_prediction(inputs):
    """Refit from raw training data, then reconstruct features, scores and target."""
    from . import models as m
    from .portfolio_engine import build_target
    from datetime import datetime
    branch=inputs['feature_set_model_replay']
    trained=model_compute(branch['training_inputs'])
    if trained!=branch['training_expected']: raise ValueError('FEATURE_SET_TRAINING_REPLAY_DIFFERENT')
    config=m.ModelExperiment.model_validate(branch['training_inputs']['config'])
    snapshot=branch['training_inputs']['feature_set_snapshot'];batch=inputs['batch']
    cutoff=datetime.fromisoformat(batch['decision_time'])
    information=max((trained['split_protocol']['partitions'][name]['maximum_label_available_at'] for name in ('train','validation')),key=datetime.fromisoformat)
    if batch.get('model_information_available_at')!=information or cutoff<datetime.fromisoformat(information):
        raise ValueError('MODEL_NOT_AVAILABLE_AT_DECISION')
    axis=branch['prediction_sessions']
    if axis is not None: axis=[d for d in axis if d<=cutoff.astimezone(m.SHANGHAI).date().isoformat()]
    records,dates,observed,_=m.feature_rows(branch['prediction_rows'],config,time.monotonic()+config.max_seconds,
        session_dates=axis,decision_cutoff=cutoff,feature_set_snapshot=snapshot)
    records=[r for r in records if dates and r['date']==dates[-1]]
    model={'parameters':trained['parameters'],'feature_set_snapshot':snapshot,'feature_order':trained['feature_order'],
        'feature_schema_sha256':trained['feature_schema_sha256']}
    lineage=m.prediction_feature_lineage(records,dates,observed,config,model)
    scores=m.predict_values(trained['parameters'],[r['x'] for r in records]).tolist() if records else []
    if len(scores)!=len(batch['rows']) or batch['feature_set_id']!=snapshot['schema_hash']: raise ValueError('FEATURE_SET_PREDICTION_SHAPE')
    for i,(sample,score,feature,output) in enumerate(zip(records,scores,lineage,batch['rows'])):
        feature['prediction_id']=batch['batch_id']+':'+str(i)
        if feature!=branch['feature_lineage'][i] or score!=output['score'] or output['instrument_id']!=sample['instrument_id'] or output['date']!=sample['date'] or output.get('symbol')!=sample['symbol'] or output.get('prediction_id')!=feature['prediction_id'] or output['feature_available_at']!=sample['feature_available_at']:
            raise ValueError('FEATURE_SET_PREDICTION_REPLAY_DIFFERENT')
    target=inputs['target']['target']
    rebuilt=build_target(batch,target['policy'],target['account'],inputs['rows'],inputs['reference'],inputs['rules'],
        action_version=inputs['actions'],flow_version=inputs['flows'])
    if rebuilt!=target: raise ValueError('FEATURE_SET_TARGET_REPLAY_DIFFERENT')


def compute(family,inputs):
    if inputs.get('synthetic') is not True:raise ValueError('SYNTHETIC_INPUT_REQUIRED')
    bounded(inputs)
    for key in ('reference','actions','flows'):
        if inputs.get(key) is not None and inputs[key].get('synthetic') is not True:raise ValueError('SYNTHETIC_INPUT_REQUIRED')
    if family=='RULE_BASELINE':
        from .quant import simulate,ExperimentInput
        ExperimentInput.model_validate(inputs['config'])
        own=simulate(inputs['rows'],inputs['config'],True,inputs['session_dates'])
        controls={name:simulate(inputs['rows'],{**inputs['config'],'strategy':name},True,inputs['session_dates']) for name in ('cash','equal_weight')}
        return {'strategy':own,**{name:{'metrics':value['metrics'],'equity_curve':value['equity_curve']} for name,value in controls.items()}}
    if family=='MODEL':return model_compute(inputs)
    if family=='PORTFOLIO':
        from .portfolio_engine import simulate_target
        from .portfolio_evaluation import evaluate_portfolio
        from .portfolio_transaction_metrics import transaction_metrics
        value=inputs['target'];report=simulate_target(value['target'],inputs['rows'],inputs['reference'],inputs['rules'],inputs['end_date'],action_version=inputs['actions'],flow_version=inputs['flows'])
        evaluation=evaluate_portfolio(report,flow_version=inputs['flows']);report['evaluation']=evaluation
        if inputs['actions'] is not None:
            report['metrics'].update(total_return=evaluation['total_return'],max_drawdown=evaluation['max_drawdown'],net_pnl_cny=evaluation['cashflow_adjusted_pnl_cny'],cashflow_method=evaluation['cashflow_method'])
            report['strict_valuation_eligible']=evaluation['strict_drawdown_eligible'];points={p['date']:p for p in evaluation['unit_nav_points']}
            for point in report['nav']:point.update({k:points[point['date']][k] for k in ('unit_nav','daily_return','drawdown')})
        report['transaction_metrics']=transaction_metrics(report,inputs['rows'],value['target']['policy'],inputs['flows'],engine_sha256=value['engine_sha256'],input_hashes=value['input_hashes'])
        return report
    if family=='COMPARISON':
        if 'feature_set_model_replay' in inputs: reconstruct_feature_prediction(inputs)
        from .comparison_engine import compare_targets
        from .comparison_evaluation import evaluate_comparison,BootstrapSpec
        from .comparison_research import ComparisonInput
        config=ComparisonInput.model_validate(inputs['config']).model_dump(mode='json')
        if config.get('execution_stress'):
            from .comparison_stress import run_comparison_stress
            matrix=run_comparison_stress(inputs['target']['target'],inputs['batch'],inputs['rows'],inputs['reference'],inputs['rules'],config['end_date'],config['exit_policies'],
                action_version=inputs['actions'],flow_version=inputs['flows'],uncertainty=BootstrapSpec.model_validate(config['uncertainty']),
                benchmark=inputs['benchmark'],metrics_spec=config.get('metrics'),spec=config['execution_stress'],deadline=time.monotonic()+config['max_seconds'])
            return {'arms':matrix['cases'][0]['arms'],'comparison':matrix['cases'][0]['comparison'],'execution_stress':matrix}
        arms=compare_targets(inputs['target']['target'],inputs['batch'],inputs['rows'],inputs['reference'],inputs['rules'],config['end_date'],config['exit_policies'],action_version=inputs['actions'],flow_version=inputs['flows'],deadline=time.monotonic()+config['max_seconds'])
        arms,evaluation=evaluate_comparison(arms,inputs['rows'],inputs['flows'],BootstrapSpec.model_validate(config['uncertainty']),inputs['benchmark'],metrics_spec=config.get('metrics'))
        return {'arms':arms,'comparison':evaluation}
    raise ValueError('UNSUPPORTED_DIRECT_FAMILY')


def freeze(family,identifier,scope,inputs,expected,governance_snapshot):
    value={'schema_version':SCHEMA,'family':family,'identifier':identifier,'scope':scope,'synthetic':True,
        'numerical_scope':FAMILIES[family][1],'inputs':inputs,'inputs_sha256':digest(inputs),
        'expected':expected,'expected_sha256':digest(expected),'governance_snapshot':governance_snapshot,
        'governance_sha256':digest(governance_snapshot),'identity':identity(),'environment':environment(),
        'whole_experiment_reconstructed':False,'limitations':LIMITATIONS}
    if family=='COMPARISON' and inputs.get('feature_set_model_replay'):
        value['numerical_scope']='MODEL_FEATURE_TRAINING_PREDICTION_TARGET_AND_FIVE_ARM_LEDGER'
    # Preserve Python numeric JSON tokens across JavaScript parse/stringify.
    # The external SHA still authenticates the exact canonical payload.
    canonical=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',', ':'),allow_nan=False)
    result={'bundle':value,'bundle_sha256':digest(value),'canonical_bundle_json':canonical};bounded(result);return result


def difference_category(family,expected,actual):
    """Classification only: a floating-point difference NEVER becomes an exact pass."""
    if family!='MODEL':return 'SUBSTANTIVE_LOGIC_DIFFERENCE'
    allowed=re.compile(r'/(parameters/(mean|scale|coefficients)/[0-9]+|parameters/intercept|(training|validation|test|baseline/(validation|test)|candidates/[0-9]+/validation)/(mse|mae|correlation))$')
    def minor(left,right,path=''):
        if type(left) is not type(right):return False
        if isinstance(left,dict):return left.keys()==right.keys() and all(minor(left[k],right[k],path+'/'+k) for k in left)
        if isinstance(left,list):return len(left)==len(right) and all(minor(a,b,path+'/'+str(i)) for i,(a,b) in enumerate(zip(left,right)))
        if left==right:return True
        return type(left) is float and bool(allowed.fullmatch(path)) and math.isfinite(left) and math.isfinite(right) and abs(left-right)<=1e-10*max(1.,abs(left),abs(right))
    return 'NUMERICAL_DIFFERENCE' if minor(expected,actual) else 'SUBSTANTIVE_LOGIC_DIFFERENCE'


def subject_matches(v):
    family=v['family'];snap=v['governance_snapshot'];subject=snap['subject'];obj=snap['subject_object'];inputs=v['inputs']
    if (subject['family'],subject['identifier'],subject['scope'])!=(family,v['identifier'],v['scope']):return False
    if family=='RULE_BASELINE':return obj['facts']['manifest']['config']==inputs['config'] and obj['facts']['manifest']['synthetic'] is True
    if family=='MODEL':
        if obj['facts']['config_hash']!=digest(inputs['config']):return False
        protocol=obj['facts'].get('prediction_protocol')
        if protocol is not None:
            return inputs.get('prediction_protocol')==protocol and inputs.get('prediction_binding')=={'subject_id':v['identifier'],'run_id':obj['facts']['prediction_job_id']}
        return not inputs.get('prediction_protocol') and not inputs['config'].get('prediction_protocol')
    if family=='PORTFOLIO':return obj['content']==inputs['target']
    if family=='COMPARISON':
        if obj['content']['config']!=inputs['config'] or obj['content']['input_hashes']['target']!=digest(inputs['target']): return False
        snapshot=obj['content']['common_conditions'].get('feature_set_snapshot')
        branch=inputs.get('feature_set_model_replay')
        if bool(snapshot)!=bool(branch): return False
        if snapshot:
            if branch['training_inputs'].get('feature_set_snapshot')!=snapshot or branch['training_inputs']['config'].get('feature_set_version_id')!=snapshot['version_id']: return False
            if v.get('numerical_scope')!='MODEL_FEATURE_TRAINING_PREDICTION_TARGET_AND_FIVE_ARM_LEDGER': return False
        return True
    inner=inputs['envelope']['bundle']
    if family=='WALKFORWARD':
        numerical_inputs=inner['inputs']['development'] if v['scope']=='FULL' else inner['inputs']
        protocol=obj['content'].get('prediction_protocol')
        if protocol is not None:
            if numerical_inputs.get('prediction_protocol')!=protocol:return False
            binding=numerical_inputs.get('prediction_binding',{})
            if binding.get('config')!=obj['content']['config'] or binding.get('subject_id')!=v['identifier']:return False
            jobs=snap['facts']['jobs']
            if not any(j['id']==binding.get('run_id') and j['payload'].get('phase')=='DEVELOPMENT' for j in jobs):return False
        elif numerical_inputs.get('prediction_protocol'):return False
        return inner['provenance']['plan_id']==v['identifier'] and inner['provenance']['scope']==v['scope'] and v['expected']=={'expected_sha256':inner['expected_sha256']}
    return all(inner['report'][key]==obj[key] for key in ('id','kind','content_sha256','content')) and v['expected']=={'expected_sha256':obj['content_sha256']}


def transport_equivalent(left,right):
    """Only JSON number formatting may vary in the browser-facing mirror."""
    if type(left) in (int,float) and type(right) in (int,float):
        return math.isfinite(left) and math.isfinite(right) and left==right
    if type(left) is not type(right):return False
    if isinstance(left,dict):return left.keys()==right.keys() and all(transport_equivalent(left[k],right[k]) for k in left)
    if isinstance(left,list):return len(left)==len(right) and all(transport_equivalent(a,b) for a,b in zip(left,right))
    return left==right


def verify(envelope,expected_sha256):
    base={'schema_version':SCHEMA,'family':None,'scope':None,'whole_experiment_reconstructed':False,
        'live_authorized':False,'research_decision':'INCONCLUSIVE','limitations':LIMITATIONS,
        'numerical':{'status':'NOT_RUN'},'governance':{'status':'NOT_RUN'}}
    def outcome(status,category,**extra):return {**base,'status':status,'difference_category':category,**extra}
    try:
        bounded(envelope);v=envelope['bundle']
        if 'canonical_bundle_json' in envelope:
            raw=envelope['canonical_bundle_json']
            if not isinstance(raw,str):return outcome('REJECTED','BUNDLE_INTEGRITY_ERROR')
            restored=json.loads(raw,parse_constant=lambda _: (_ for _ in ()).throw(ValueError('NONFINITE_JSON')))
            if hashlib.sha256(raw.encode('utf-8')).hexdigest()!=expected_sha256 or not transport_equivalent(v,restored):return outcome('REJECTED','BUNDLE_INTEGRITY_ERROR')
            v=restored
        if not expected_sha256 or digest(v)!=expected_sha256 or envelope.get('bundle_sha256')!=expected_sha256:return outcome('REJECTED','BUNDLE_INTEGRITY_ERROR')
        family=v['family'];scope=v['scope'];base.update(family=family,scope=scope)
        if v['schema_version']!=SCHEMA or family not in FAMILIES or v['synthetic'] is not True or scope not in (('DEVELOPMENT','FULL') if family=='WALKFORWARD' else ('DEVELOPMENT',)):
            return outcome('REJECTED','UNSUPPORTED_SCOPE')
        if v['identity']!=identity() or v['environment']!=environment():return outcome('NOT_RUN','RESOURCE_OR_ENVIRONMENT_DIFFERENCE')
        if digest(v['inputs'])!=v['inputs_sha256']:return outcome('REJECTED','DATA_REVISION_DIFFERENCE')
        if digest(v['expected'])!=v['expected_sha256']:return outcome('REJECTED','EXPECTED_RESULT_INTEGRITY_ERROR')
        if digest(v['governance_snapshot'])!=v['governance_sha256']:return outcome('REJECTED','GOVERNANCE_INTEGRITY_ERROR')
        from .governance_reconstruction import verify_governance
        governance=verify_governance(v['governance_snapshot']);base['governance']=governance
        if governance.get('status')!='VERIFIED':return outcome('REJECTED','GOVERNANCE_INTEGRITY_ERROR')
        if not subject_matches(v):return outcome('REJECTED','GOVERNANCE_NUMERICAL_SUBJECT_MISMATCH')
        if family=='WALKFORWARD':
            from .walkforward_research import code_identity,environment as wf_environment
            from .research_training_replay import replay_training_bundle
            training=v['inputs']['envelope'];wanted='DEVELOPMENT_AND_FINAL' if scope=='FULL' else 'DEVELOPMENT'
            if training['bundle']['phase']!=wanted:return outcome('REJECTED','INNER_SCOPE_MISMATCH')
            numerical=replay_training_bundle(training,expected_sha256=training['bundle_sha256'],current_identity=code_identity(),current_environment=wf_environment())
        elif family=='PERIOD_REPORT':
            from .walkforward_research import code_identity,environment as wf_environment
            from .research_report_governance import identity as report_identity
            from .research_report_replay import replay_report_bundle
            report=v['inputs']['envelope']
            numerical=replay_report_bundle(report,expected_sha256=report['bundle_sha256'],current_identity={'report':report_identity(),'training':code_identity()},current_environment=wf_environment())
        else:
            actual=compute(family,v['inputs']);from .research_training_replay import _differences
            differences=_differences(v['expected'],actual)
            numerical={'status':'EXACT' if not differences else 'DIFFERENT','difference_category':'NO_DIFFERENCE' if not differences else difference_category(family,v['expected'],actual),
                'actual_sha256':digest(actual),'expected_sha256':v['expected_sha256'],'differences':differences,'path_limit':20}
        base['numerical']=numerical
        if numerical['status']!='EXACT':return outcome(numerical['status'],numerical.get('difference_category','SUBSTANTIVE_LOGIC_DIFFERENCE'))
        if governance.get('status') not in ('EXACT','VERIFIED','VALID'):return outcome('NOT_RUN','GOVERNANCE_NOT_VERIFIED')
        return outcome('EXACT','NO_DIFFERENCE')
    except HTTPException as exc:
        return outcome('REJECTED','RECONSTRUCTION_REJECTED',reason=exc.detail.get('code','INVALID_INPUT') if isinstance(exc.detail,dict) else 'INVALID_INPUT')
    except (KeyError,TypeError,ValueError,AttributeError,ArithmeticError,RecursionError):return outcome('REJECTED','MALFORMED_OR_UNSUPPORTED_BUNDLE')
    except (MemoryError,TimeoutError):return outcome('NOT_RUN','RESOURCE_OR_ENVIRONMENT_DIFFERENCE')
