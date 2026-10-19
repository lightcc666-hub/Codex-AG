"""Offline development reconstruction starting from frozen synthetic training rows.

Training, selection, forecasts and ledger evaluation are rerun. Database events,
research admission gates are outside this numerical scope. Full replay also
reconstructs the explicitly accessed final phase from the newly trained model.
"""
from __future__ import annotations
import copy
import time
from fastapi import HTTPException
from .core import digest
from .models import ModelExperiment
from .walkforward_engine import WalkForwardPlan,run_walkforward,evaluate_final_holdout
from .walkforward_predictions import build_oos_batches
from .walkforward_portfolio_engine import simulate_walkforward_portfolio
from .comparison_evaluation import BootstrapSpec
from .research_metrics import evaluate_research_metrics
from .research_stress import run_stress_matrix

SCOPE='DEVELOPMENT_TRAINING_FORECAST_AND_LEDGER_REPLAY'
SCHEMA='synthetic-training-replay-v1'
TOLERANCES={'cash_cents':0,'integer_shares':0,'unique_fills':0,'model_numeric':0,'all_other_fields':'EXACT'}
TRAINING_KEYS=('schema_version','plan','folds','final_model','final_holdout','development_input_sha256',
    'minimum_embargo_sessions','embargo_method','label_convention','causal_reuse_policy','reference_gate',
    'status','evidence_decision','costs_included','comparison','coverage')


def expected_from_report(report):
    value={'training':{key:copy.deepcopy(report[key]) for key in TRAINING_KEYS}}
    if report.get('portfolio') is not None:
        portfolio=report['portfolio']
        value.update(prediction_batches=copy.deepcopy(portfolio['prediction_batches']),arms=copy.deepcopy(portfolio['arms']),
            metrics_by_arm=copy.deepcopy(portfolio['comparison']['metrics_by_arm']))
        if 'stress' in portfolio:value['stress']=copy.deepcopy(portfolio['stress'])
    if report.get('prediction_evaluation') is not None:value['prediction_evaluation']=copy.deepcopy(report['prediction_evaluation'])
    return value


def _adjustment_context(raw,reference):
    if raw is None:return None
    if not isinstance(raw,dict) or set(raw)!={'view','action_versions'}:raise ValueError('FROZEN_ADJUSTMENT_SOURCES_REQUIRED')
    if not isinstance(raw['action_versions'],dict) or any(v.get('synthetic') is not True for v in raw['action_versions'].values()):raise ValueError('SYNTHETIC_ADJUSTMENT_SOURCES_REQUIRED')
    from .research_adjustments import build_adjustment_context
    return build_adjustment_context(raw['view'],raw['action_versions'],reference)


def reject_feature_set(config):
    if getattr(config, 'feature_set_version_id', None): raise ValueError('FEATURE_SET_UNSUPPORTED_WALKFORWARD')


def reconstruct_development(inputs):
    """No stored coefficients or stored predictions are accepted as fit inputs."""
    required={'rows','model_config','plan','session_dates','reference','adjustment_context','uncertainty','portfolio','metrics','stress','max_seconds'}
    if 'prediction_protocol' in inputs:required|={'prediction_protocol','prediction_binding'}
    if set(inputs)!=required:raise ValueError('TRAINING_INPUT_KEYS_MISMATCH')
    if type(inputs['max_seconds']) is not int or not 1<=inputs['max_seconds']<=120:raise ValueError('REPLAY_TIME_BUDGET')
    rows=copy.deepcopy(inputs['rows']);axis=copy.deepcopy(inputs['session_dates'])
    if not isinstance(rows,list) or not 1<=len(rows)<=20000 or not isinstance(axis,list) or len(axis)>10000:raise ValueError('REPLAY_INPUT_BUDGET')
    config=ModelExperiment.model_validate(inputs['model_config']);reject_feature_set(config);plan=WalkForwardPlan.model_validate(inputs['plan'])
    end=str(plan.folds[-1].test.end)
    if any(r['date']>end for r in rows):raise ValueError('DEVELOPMENT_ROWS_INCLUDE_OUT_OF_SCOPE_DATES')
    if len({(r['symbol'],r['date']) for r in rows})!=len(rows):raise ValueError('REVISED_ROWS_UNSUPPORTED')
    reference=inputs['reference'];context=_adjustment_context(inputs['adjustment_context'],reference)
    if not isinstance(reference,dict) or reference.get('synthetic') is not True:raise ValueError('SYNTHETIC_REFERENCE_REQUIRED')
    deadline=time.monotonic()+inputs['max_seconds']
    trained=run_walkforward(rows,config,plan,axis,context,deadline,reference=reference)
    # The shared diagnostic helper is pure: no application startup/database access.
    from .walkforward_research import _comparison
    trained['comparison']=_comparison(trained,BootstrapSpec.model_validate(inputs['uncertainty']))
    trained['coverage']={'folds':len(trained['folds']),'completed_folds':sum(f['status']=='COMPLETED' for f in trained['folds']),
        'maximum_semantically_read_date':max((r['date'] for r in rows),default=None),'final_labels_read':False}
    trained['final_holdout']['status']='SEALED_FOR_SELECTION'
    result=_portfolio_sections(inputs,trained,rows,config,plan,axis,reference,context,end,deadline,'DEVELOPMENT')
    if inputs.get('prediction_protocol'):
        from . import prediction_protocol as pp
        binding=inputs['prediction_binding'];pp.verify(inputs['prediction_protocol'],binding['config'])
        result['prediction_evaluation']=pp.wf_evaluation(inputs['prediction_protocol'],trained,plan,axis,binding['subject_id'],binding['run_id'],deadline)
    return result

def _portfolio_sections(inputs,trained,rows,config,plan,axis,reference,context,end,deadline,phase,final_model=None):
    actual={'training':trained}
    p=inputs['portfolio']
    if p is not None:
        if set(p)!={'policy','account','rules','action_version','flow_version','schedule_policy','exit_policy','protocol_sha256'}:raise ValueError('PORTFOLIO_INPUT_KEYS_MISMATCH')
        if any(p[k].get('synthetic') is not True for k in ('action_version','flow_version')):raise ValueError('SYNTHETIC_ACTION_FLOW_REQUIRED')
        batches=build_oos_batches(rows,config,plan,axis,trained,phase,final_model=final_model,adjustment_context=context,reference=reference,deadline=deadline)
        args={k:p[k] for k in ('policy','account','rules','action_version','flow_version','schedule_policy','exit_policy')}
        args.update(batches=batches,rows=rows,reference=reference,end_date=end)
        arms={name:simulate_walkforward_portfolio(**args,control_mode=mode,deadline=deadline) for name,mode in
              (('candidate','CANDIDATE'),('equal_weight','EQUAL_WEIGHT'),('cash','CASH'))}
        control=arms['equal_weight']['evaluation'];points=control['unit_nav_points'] if control['status']=='EXACT' else None
        metrics={name:{**evaluate_research_metrics(arm['evaluation'],inputs['metrics'],points),
            'benchmark_kind':'TRADABLE_SAME_UNIVERSE_EQUAL_WEIGHT_AFTER_COST','benchmark_status':control['status'],
            'market_index_information_ratio':None,'market_index_reason':'NO_FIXED_AUTHORIZED_TOTAL_RETURN_BENCHMARK'} for name,arm in arms.items()}
        actual.update(prediction_batches=batches,arms=arms,metrics_by_arm=metrics)
        if inputs['stress'] is not None:actual['stress']=run_stress_matrix(**args,spec=inputs['stress'],deadline=deadline)
        if phase=='DEVELOPMENT':trained['comparison']['tradable_comparison']={'status':'COMPLETED','report_field':'portfolio','protocol_sha256':p['protocol_sha256']}
    elif inputs['metrics'] is not None or inputs['stress'] is not None:raise ValueError('PORTFOLIO_REQUIRED_FOR_METRICS_OR_STRESS')
    if time.monotonic()>deadline:raise TimeoutError('REPLAY_TIME_BUDGET')
    return actual


def freeze_training_bundle(inputs,expected,*,identity,environment,provenance):
    value={'schema_version':SCHEMA,'scope':SCOPE,'phase':'DEVELOPMENT','synthetic':True,
        'inputs':copy.deepcopy(inputs),'input_sha256':digest(inputs),'expected':copy.deepcopy(expected),'expected_sha256':digest(expected),
        'code_identity':copy.deepcopy(identity),'environment':copy.deepcopy(environment),'provenance':copy.deepcopy(provenance),
        'tolerances':dict(TOLERANCES),'whole_experiment_reconstructed':False,
        'limitations':['FINAL_HOLDOUT_NOT_RECONSTRUCTED','GOVERNANCE_HISTORY_AND_RESEARCH_GATE_NOT_REPLAYED',
            'SYNTHETIC_SOFTWARE_ONLY_NO_REAL_DATA_OR_PROFITABILITY_ACCEPTANCE','ORIGIN_REQUIRES_EXTERNALLY_RETAINED_SHA256']}
    return {'bundle':value,'bundle_sha256':digest(value)}


FULL_SCOPE='FULL_REGISTERED_EXPERIMENT_TRAINING_AND_LEDGER_REPLAY'
FINAL_KEYS=('schema_version','stage','model_sha256','partition','predictions','model_metrics','train_mean_metrics',
            'status','evidence_decision','selection_performed','refit_performed','costs_included','uncertainty')

def expected_from_final_report(report):
    value={'training':{key:copy.deepcopy(report[key]) for key in FINAL_KEYS}}
    if report.get('portfolio') is not None:
        portfolio=report['portfolio']
        value.update(prediction_batches=copy.deepcopy(portfolio['prediction_batches']),arms=copy.deepcopy(portfolio['arms']),
            metrics_by_arm=copy.deepcopy(portfolio['comparison']['metrics_by_arm']))
        if 'stress' in portfolio:value['stress']=copy.deepcopy(portfolio['stress'])
    return value


def reconstruct_experiment(inputs):
    if set(inputs)!={'development','final'}:raise ValueError('FULL_REPLAY_PHASES_REQUIRED')
    dev,final=inputs['development'],inputs['final']
    if set(dev)-{'prediction_protocol','prediction_binding'}!=set(final):raise ValueError('FINAL_INPUT_KEYS_MISMATCH')
    # Only the data-access window and the independently registered initial cash
    # account change between phases. Selection cannot be altered after final access.
    for key in ('model_config','plan','session_dates','reference','adjustment_context','uncertainty','metrics','stress'):
        if digest(dev[key])!=digest(final[key]):raise ValueError('FINAL_REGISTERED_PROTOCOL_MISMATCH')
    if (dev['portfolio'] is None)!=(final['portfolio'] is None):raise ValueError('FINAL_PORTFOLIO_PROTOCOL_MISMATCH')
    if dev['portfolio'] is not None:
        if {k:v for k,v in dev['portfolio'].items() if k!='account'}!={k:v for k,v in final['portfolio'].items() if k!='account'}:
            raise ValueError('FINAL_PORTFOLIO_PROTOCOL_MISMATCH')
    development=reconstruct_development(dev)
    model=development['training']['final_model']
    if model is None:raise ValueError('NO_RETRAINED_MODEL_FOR_FINAL_EVALUATION')
    config=ModelExperiment.model_validate(final['model_config']);reject_feature_set(config);plan=WalkForwardPlan.model_validate(final['plan'])
    axis=final['session_dates'];rows=copy.deepcopy(final['rows']);end=str(plan.final_holdout.end)
    start=axis[max(0,axis.index(str(plan.final_holdout.start))-config.lookback)]
    if not isinstance(rows,list) or not 1<=len(rows)<=20000:raise ValueError('FINAL_ROW_BUDGET')
    if any(not start<=r['date']<=end for r in rows):raise ValueError('FINAL_ROWS_INCLUDE_OUT_OF_SCOPE_DATES')
    if len({(r['symbol'],r['date']) for r in rows})!=len(rows):raise ValueError('REVISED_ROWS_UNSUPPORTED')
    if type(final['max_seconds']) is not int or not 1<=final['max_seconds']<=120:raise ValueError('FINAL_TIME_BUDGET')
    deadline=time.monotonic()+final['max_seconds'];reference=final['reference'];context=_adjustment_context(final['adjustment_context'],reference)
    evaluated=evaluate_final_holdout(rows,config,plan,axis,model,evaluation_cutoff=plan.final_evaluation_cutoff,
        adjustment_context=context,deadline=deadline,reference=reference)
    from .walkforward_research import _uncertainty
    evaluated['uncertainty']=_uncertainty(evaluated['predictions'],model['parameters']['intercept'],BootstrapSpec.model_validate(final['uncertainty']))
    result=_portfolio_sections(final,evaluated,rows,config,plan,axis,reference,context,end,deadline,'FINAL',model)
    return {'development':development,'final':result}


def freeze_experiment_bundle(inputs,expected,*,identity,environment,provenance):
    result=freeze_training_bundle(inputs,expected,identity=identity,environment=environment,provenance=provenance)
    value=result['bundle'];value.update(scope=FULL_SCOPE,phase='DEVELOPMENT_AND_FINAL')
    value['limitations']=['GOVERNANCE_HISTORY_AND_RESEARCH_GATE_NOT_REPLAYED','FINAL_ACCESS_ALREADY_OCCURRED_BEFORE_EXPORT',
        'SYNTHETIC_SOFTWARE_ONLY_NO_REAL_DATA_OR_PROFITABILITY_ACCEPTANCE','ORIGIN_REQUIRES_EXTERNALLY_RETAINED_SHA256']
    result['bundle_sha256']=digest(value)
    return result


def _differences(expected,actual,path='',limit=20):
    """Bounded path diagnostics; no tolerance and no large dataset dumps."""
    if type(expected) is not type(actual):return [path+':TYPE']
    if isinstance(expected,dict):
        result=[]
        for key in sorted(set(expected)|set(actual)):
            current=path+'/'+str(key)
            result.extend([current+':KEY'] if key not in expected or key not in actual else _differences(expected[key],actual[key],current,limit-len(result)))
            if len(result)>=limit:break
        return result
    if isinstance(expected,list):
        if len(expected)!=len(actual):return [path+':LENGTH']
        result=[]
        for i,(left,right) in enumerate(zip(expected,actual)):
            result.extend(_differences(left,right,path+'/'+str(i),limit-len(result)))
            if len(result)>=limit:break
        return result
    return [] if expected==actual else [path+':VALUE']


def replay_training_bundle(envelope,*,expected_sha256,current_identity,current_environment):
    base={'scope':SCOPE,'phase':'DEVELOPMENT','whole_experiment_reconstructed':False,'live_authorized':False,'research_decision':'INCONCLUSIVE'}
    def outcome(status,category,**extra):return {**base,'status':status,'difference_category':category,**extra}
    try:
        value=envelope['bundle']
        if not expected_sha256 or digest(value)!=expected_sha256 or envelope.get('bundle_sha256')!=expected_sha256:return outcome('REJECTED','BUNDLE_INTEGRITY_ERROR')
        full=value.get('scope')==FULL_SCOPE
        if value.get('scope') not in (SCOPE,FULL_SCOPE) or value.get('schema_version')!=SCHEMA or value.get('phase')!=('DEVELOPMENT_AND_FINAL' if full else 'DEVELOPMENT') or value.get('synthetic') is not True:return outcome('REJECTED','UNSUPPORTED_SCOPE')
        base.update(scope=value['scope'],phase=value['phase'])
        if value.get('tolerances')!=TOLERANCES:return outcome('REJECTED','UNREGISTERED_TOLERANCE')
        if digest(value['inputs'])!=value['input_sha256']:return outcome('REJECTED','DATA_REVISION_DIFFERENCE')
        if digest(value['expected'])!=value['expected_sha256']:return outcome('REJECTED','EXPECTED_RESULT_INTEGRITY_ERROR')
        if value['code_identity']!=current_identity:return outcome('NOT_RUN','RESOURCE_OR_ENVIRONMENT_DIFFERENCE',reason='CODE_VERSION_DIFFERS')
        if value['environment']!=current_environment:return outcome('NOT_RUN','RESOURCE_OR_ENVIRONMENT_DIFFERENCE',reason='ENVIRONMENT_OR_LOCK_DIFFERS')
        actual=(reconstruct_experiment if full else reconstruct_development)(value['inputs']);expected=value['expected']
        compared_actual={phase+'/'+section:v for phase,parts in actual.items() for section,v in parts.items()} if full else actual
        compared_expected={phase+'/'+section:v for phase,parts in expected.items() for section,v in parts.items()} if full else expected
        sections=[key for key in sorted(set(compared_actual)|set(compared_expected)) if digest(compared_actual.get(key))!=digest(compared_expected.get(key))]
        if sections:
            reasons=[]
            for section in sections:
                reason={'training':'MODEL_OR_TRAINING_DIFFERENCE','prediction_batches':'PREDICTION_DIFFERENCE','arms':'LEDGER_DIFFERENCE','metrics_by_arm':'METRIC_DIFFERENCE','stress':'STRESS_LEDGER_DIFFERENCE'}.get(section.split('/')[-1],'REPORT_STRUCTURE_DIFFERENCE')
                paths=_differences(compared_expected.get(section),compared_actual.get(section))
                if section.split('/')[-1]=='training' and any('/parameters/' in path or '/selected_alpha' in path for path in paths):reason='MODEL_NUMERIC_DIFFERENCE'
                reasons.append({'section':section,'reason':reason,'paths':paths,'path_limit':20})
            return outcome('DIFFERENT','SUBSTANTIVE_LOGIC_DIFFERENCE',differences=reasons,actual_sha256=digest(actual),expected_sha256=value['expected_sha256'])
        def checks(part):
            trained=part['training']
            return {'folds':len(trained.get('folds',[])),'fitted_folds':sum(f['parameters'] is not None for f in trained.get('folds',[])),
                'forecast_batches':len(part.get('prediction_batches',[])),
                'arms':{name:{'ledger_events':len(a['report']['ledger']),'unique_fills':len({f['fill_id'] for f in a['report']['fills']}),'nav_points':len(a['report']['nav'])} for name,a in part.get('arms',{}).items()}}
        return outcome('EXACT','NO_DIFFERENCE',actual_sha256=digest(actual),expected_sha256=value['expected_sha256'],
            development_training_reconstructed=True,final_from_retrained_model_reconstructed=full,
            numerical_experiment_reconstructed=full,
            checks={phase:checks(part) for phase,part in actual.items()} if full else checks(actual))
    except (MemoryError,TimeoutError):return outcome('NOT_RUN','RESOURCE_OR_ENVIRONMENT_DIFFERENCE',reason='REPLAY_RESOURCE_BUDGET')
    except HTTPException as exc:
        code=exc.detail.get('code','') if isinstance(exc.detail,dict) else ''
        if 'BUDGET' in code or 'TIMEOUT' in code:return outcome('NOT_RUN','RESOURCE_OR_ENVIRONMENT_DIFFERENCE',reason=code)
        return outcome('FAILED','SUBSTANTIVE_LOGIC_DIFFERENCE',reason='REPLAY_ENGINE_REJECTION',detail=exc.detail)
    except (KeyError,TypeError,ValueError,AttributeError):return outcome('REJECTED','MALFORMED_BUNDLE',reason='MISSING_OR_INVALID_FROZEN_INPUT')
