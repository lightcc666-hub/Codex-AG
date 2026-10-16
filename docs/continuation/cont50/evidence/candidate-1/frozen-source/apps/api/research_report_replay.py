"""Bounded synthetic DEVELOPMENT training and frozen internal-report reconstruction."""
import copy
import json
from fastapi import HTTPException
from .core import digest
from .research_training_replay import replay_training_bundle,SCOPE

LIMIT=16*1024*1024
SCHEMA='research-report-training-replay-v1'


def freeze_report_bundle(training_envelope,report):
    training=training_envelope['bundle'];content=report['content']
    if training.get('synthetic') is not True or training.get('scope')!=SCOPE or training.get('phase')!='DEVELOPMENT':
        raise ValueError('DEVELOPMENT_SYNTHETIC_TRAINING_REQUIRED')
    value={'schema_version':SCHEMA,'synthetic':True,'phase':'DEVELOPMENT','training_envelope':copy.deepcopy(training_envelope),
        'report':copy.deepcopy(report),'policy':copy.deepcopy(content['policy']),'report_input':copy.deepcopy(content['report_input']),
        'source':copy.deepcopy(content['source']),'identity':copy.deepcopy(content['source']['identity']),
        'environment':copy.deepcopy(training['environment']),'whole_experiment_reconstructed':False,
        'limitations':['FINAL_NOT_READ_OR_RECONSTRUCTED','GOVERNANCE_HISTORY_AND_RESEARCH_ADMISSION_NOT_RECONSTRUCTED',
                      'SYNTHETIC_ONLY_NOT_REAL_MARKET_ACCEPTANCE','ORIGIN_REQUIRES_EXTERNALLY_RETAINED_SHA256']}
    result={'bundle':value,'bundle_sha256':digest(value)}
    if len(json.dumps(result,ensure_ascii=False).encode())>LIMIT:
        from fastapi import HTTPException
        raise HTTPException(413,{'code':'REPORT_BUNDLE_BUDGET','message':'报告训练重建包超过16MiB'})
    return result


def replay_report_bundle(envelope,*,expected_sha256,current_identity,current_environment):
    base={'scope':'DEVELOPMENT_TRAINING_AND_INTERNAL_PERIOD_REPORT','whole_experiment_reconstructed':False,
          'live_authorized':False,'research_decision':'INCONCLUSIVE',
          'not_reconstructed':['FINAL','GOVERNANCE_HISTORY','RESEARCH_ADMISSION']}
    def outcome(status,category,**extra):return {**base,'status':status,'difference_category':category,**extra}
    try:
        if len(json.dumps(envelope,ensure_ascii=False).encode())>LIMIT:return outcome('REJECTED','RESOURCE_OR_ENVIRONMENT_DIFFERENCE',reason='REPORT_BUNDLE_BUDGET')
        value=envelope['bundle']
        if not expected_sha256 or digest(value)!=expected_sha256 or envelope.get('bundle_sha256')!=expected_sha256:
            return outcome('REJECTED','BUNDLE_INTEGRITY_ERROR')
        if value['schema_version']!=SCHEMA or value['synthetic'] is not True or value['phase']!='DEVELOPMENT':
            return outcome('REJECTED','UNSUPPORTED_SCOPE')
        if value['identity']!=current_identity['report'] or value['environment']!=current_environment:
            return outcome('NOT_RUN','RESOURCE_OR_ENVIRONMENT_DIFFERENCE',reason='REPORT_CODE_OR_ENVIRONMENT_CHANGED')
        original=value['report']['content'];source=value['source'];training=value['training_envelope'];frozen=training['bundle']
        if (value['report']['content_sha256']!=digest(original) or source!=original['source']
            or value['policy']!=original['policy'] or value['report_input']!=original['report_input']
            or source['identity']!=value['identity'] or frozen['scope']!=SCOPE or frozen['phase']!='DEVELOPMENT'
            or frozen['provenance']['development_report_sha256']!=source['development_report_sha256']
            or frozen['provenance']['plan_id']!=source['plan_id'] or source['plan_id']!=value['report_input']['plan_id']
            or source['expected_sessions']!=[day for day in frozen['inputs']['session_dates'] if frozen['inputs']['plan']['folds'][0]['test']['start']<day<=frozen['inputs']['plan']['folds'][-1]['test']['end']]
            or digest(value['policy'])!=source['policy_sha256']
            or digest(frozen['inputs']['portfolio']['flow_version'])!=source['flow_sha256']):
            return outcome('REJECTED','REPORT_SOURCE_BINDING_ERROR')
        # EXACT here means actual fresh model fitting, forecasts, ledger and all
        # expected sections were recomputed and compared by the existing engine.
        verified=replay_training_bundle(training,expected_sha256=training['bundle_sha256'],
                    current_identity=current_identity['training'],current_environment=current_environment)
        if verified['status']!='EXACT':return {**verified,**base,'training_replay':verified}
        from .research_report_governance import build_research_report
        if 'analysis_context' in source:
            reference=source['analysis_context'].get('benchmark')
            if reference is not None and digest(reference['content'])!=reference['content_sha256']:return outcome('REJECTED','REPORT_BENCHMARK_BINDING_ERROR')
            from .report_analysis import prediction_context
            wanted=prediction_context(frozen['expected']['training'],original['interval_end'],value['policy']['valuation_cutoff'])
            if wanted!=source['analysis_context'].get('predictions'):return outcome('REJECTED','REPORT_PREDICTION_BINDING_ERROR')
        equivalent=frozen['expected']
        built=build_research_report(equivalent['arms'],value['policy'],value['report_input'],source,frozen['inputs']['portfolio']['flow_version'])
        actual=built.get('content')
        checks={key:{'status':'MATCH' if key in original and actual is not None and key in actual and digest(original[key])==digest(actual[key]) else 'DIFFERENT' if key in original and actual is not None and key in actual else 'UNKNOWN',
                     'expected_sha256':digest(original[key]) if key in original else None,
                     'actual_sha256':digest(actual[key]) if actual is not None and key in actual else None}
                for key in ('source','policy','daily_records','total_return','attribution','analysis','selected_return_view')}
        exact=actual is not None and digest(actual)==digest(original)
        return outcome('EXACT' if exact else 'DIFFERENT','NO_DIFFERENCE' if exact else 'SUBSTANTIVE_LOGIC_DIFFERENCE',
            training_replay=verified,checks=checks,expected_sha256=digest(original),actual_sha256=digest(actual),
            reconstruction_basis='FRESH_TRAINING_EXACT_VERIFICATION_THEN_EQUIVALENT_VERIFIED_OUTPUT_REPORT_BUILD',
            development_training_reconstructed=True)
    except HTTPException as exc:
        code=exc.detail.get('code','REPORT_RECONSTRUCTION_REJECTED') if isinstance(exc.detail,dict) else 'REPORT_RECONSTRUCTION_REJECTED'
        return outcome('REJECTED','REPORT_RECONSTRUCTION_INTEGRITY_ERROR',reason=code)
    except (KeyError,TypeError,ValueError,AttributeError):return outcome('REJECTED','MALFORMED_BUNDLE')
