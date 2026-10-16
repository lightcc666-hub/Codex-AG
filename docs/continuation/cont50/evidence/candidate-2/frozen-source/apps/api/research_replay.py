"""Offline replay of synthetic frozen predictions into exact portfolio ledgers.

An externally retained bundle SHA256 is mandatory: an internal hash is not an
origin certificate. No database, credentials, model training or network is used.
"""
from __future__ import annotations
import copy
import time
from .core import digest
from .walkforward_portfolio_engine import simulate_walkforward_portfolio
from .research_stress import run_stress_matrix

SCOPE='PORTFOLIO_LEDGER_REPLAY_FROM_FROZEN_PREDICTIONS'

def freeze_bundle(inputs,expected,*,identity,environment,provenance):
    value={'schema_version':'synthetic-ledger-replay-v1','scope':SCOPE,
        'synthetic':True,'fully_reproducible':False,'whole_experiment_reconstructed':False,
        'inputs':copy.deepcopy(inputs),'input_sha256':digest(inputs),'expected':copy.deepcopy(expected),
        'expected_sha256':digest(expected),'code_identity':identity,'environment':environment,
        'provenance':provenance,'tolerances':{'cash_cents':0,'integer_shares':0,'unique_fills':0,'all_other_fields':'EXACT'},
        'limitations':['SYNTHETIC_ONLY','FROZEN_PREDICTIONS_NOT_MODEL_TRAINING_REPLAY','NO_AUTHORITY_FOR_REAL_DATA_EXPORT',
                      'FIXED_FORECAST_EXECUTION_SENSITIVITY_NOT_RETRAINED_MARKET_SCENARIO','NO_STRATEGY_OR_LIVE_ACCEPTANCE']}
    return {'bundle':value,'bundle_sha256':digest(value)}

def _replay_bundle(envelope,*,expected_sha256,current_identity,current_environment):
    value=envelope.get('bundle',{})
    base={'scope':SCOPE,'whole_experiment_reconstructed':False,'live_authorized':False,'research_decision':'INCONCLUSIVE'}
    def outcome(status,category,**extra):return {**base,'status':status,'difference_category':category,**extra}
    if not expected_sha256 or digest(value)!=expected_sha256 or envelope.get('bundle_sha256')!=expected_sha256:
        return outcome('REJECTED','BUNDLE_INTEGRITY_ERROR')
    if value.get('schema_version')!='synthetic-ledger-replay-v1' or value.get('scope')!=SCOPE or value.get('synthetic') is not True:
        return outcome('REJECTED','UNSUPPORTED_SCOPE')
    if value.get('tolerances')!={'cash_cents':0,'integer_shares':0,'unique_fills':0,'all_other_fields':'EXACT'}:
        return outcome('REJECTED','UNREGISTERED_TOLERANCE')
    if digest(value['inputs'])!=value['input_sha256']:
        return outcome('REJECTED','DATA_REVISION_DIFFERENCE')
    if digest(value['expected'])!=value['expected_sha256']:
        return outcome('REJECTED','EXPECTED_RESULT_INTEGRITY_ERROR')
    if value['code_identity']!=current_identity:
        return outcome('NOT_RUN','RESOURCE_OR_ENVIRONMENT_DIFFERENCE',reason='CODE_VERSION_DIFFERS_NO_LOGIC_EQUIVALENCE_CLAIM')
    if value['environment']!=current_environment:
        return outcome('NOT_RUN','RESOURCE_OR_ENVIRONMENT_DIFFERENCE',reason='ENVIRONMENT_OR_LOCK_DIFFERS')
    args=copy.deepcopy(value['inputs']);stress=args.pop('stress',None)
    if len(args.get('rows',[]))>20000 or len(args.get('batches',[]))>60:
        return outcome('REJECTED','RESOURCE_OR_ENVIRONMENT_DIFFERENCE',reason='REPLAY_INPUT_BUDGET')
    deadline=time.monotonic()+120
    try:
        arms={name:simulate_walkforward_portfolio(**args,control_mode=mode,deadline=deadline)
              for name,mode in [('candidate','CANDIDATE'),('equal_weight','EQUAL_WEIGHT'),('cash','CASH')]}
        actual={'arms':arms}
        if stress is not None:actual['stress']=run_stress_matrix(**args,spec=stress,deadline=deadline)
    except Exception as exc:
        from fastapi import HTTPException
        if isinstance(exc,HTTPException):
            code=exc.detail.get('code','') if isinstance(exc.detail,dict) else ''
            if 'TIMEOUT' in code or 'BUDGET' in code:
                return outcome('NOT_RUN','RESOURCE_OR_ENVIRONMENT_DIFFERENCE',reason=code)
            return outcome('FAILED','SUBSTANTIVE_LOGIC_DIFFERENCE',reason='REPLAY_ENGINE_REJECTION',detail=exc.detail)
        raise
    differing=[name for name in sorted(set(actual)|set(value['expected'])) if actual.get(name)!=value['expected'].get(name)]
    if differing:return outcome('DIFFERENT','SUBSTANTIVE_LOGIC_DIFFERENCE',differing_sections=differing,actual_sha256=digest(actual),expected_sha256=value['expected_sha256'])
    return outcome('EXACT','NO_DIFFERENCE',actual_sha256=digest(actual),expected_sha256=value['expected_sha256'],
        checks={name:{'ledger_events':len(a['report']['ledger']),'unique_fills':len({f['fill_id'] for f in a['report']['fills']}),'nav_points':len(a['report']['nav']),'evaluation_status':a['evaluation']['status']} for name,a in arms.items()})


def replay_bundle(envelope,*,expected_sha256,current_identity,current_environment):
    try:
        return _replay_bundle(envelope,expected_sha256=expected_sha256,current_identity=current_identity,current_environment=current_environment)
    except (KeyError,TypeError,ValueError,AttributeError):
        return {'scope':SCOPE,'whole_experiment_reconstructed':False,'live_authorized':False,'research_decision':'INCONCLUSIVE',
                'status':'REJECTED','difference_category':'MALFORMED_BUNDLE','reason':'MISSING_OR_INVALID_FROZEN_INPUT'}
