"""Run-before-result identity for existing bounded prediction diagnostics only."""
from __future__ import annotations
import copy
import hashlib
import time
from datetime import datetime
from pathlib import Path
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer
from .core import digest, now
from .prediction_diagnostics import PredictionDiagnosticSpec, evaluate_prediction_diagnostics

VERSION='pre-run-prediction-protocol-v1'
EVALUATION_VERSION='frozen-prediction-evaluation-v1'
SEMANTICS='PRE_RUN_FROZEN_NOT_HISTORICAL_BLIND'

class Proposal(BaseModel):
    model_config=ConfigDict(extra='forbid')
    question:str=Field(min_length=1,max_length=2000)
    hypothesis:str=Field(min_length=1,max_length=2000)
    primary_diagnostic:Literal['IC','RANK_IC','GROUP_STABILITY','MISSING_RATE']
    diagnostic_spec:PredictionDiagnosticSpec
    evaluation_cutoff:datetime
    @field_validator('question','hypothesis')
    @classmethod
    def meaningful(cls,v):
        if not v.strip():raise ValueError('Meaningful text required')
        return v
    @field_validator('evaluation_cutoff')
    @classmethod
    def aware(cls,v):
        if v.tzinfo is None or v.utcoffset() is None:raise ValueError('Aware diagnostic cutoff required')
        return v

class ProtocolInput(BaseModel):
    prediction_protocol:Proposal|None=None
    expected_preview_sha256:str|None=Field(default=None,pattern=r'^[a-f0-9]{64}$',exclude=True)
    @model_serializer(mode='wrap')
    def legacy_serialization(self,handler):
        result=handler(self)
        if self.prediction_protocol is None:result.pop('prediction_protocol',None)
        return result

def fail(code):raise HTTPException(409,{'code':code,'message':'运行前预测诊断协议或固定身份不一致'})
def code_identity():
    base=Path(__file__).parent
    names=('prediction_protocol.py','prediction_diagnostics.py','models.py','walkforward_research.py','research_training_replay.py','unified_replay.py')
    return {n:hashlib.sha256((base/n).read_bytes()).hexdigest() for n in names}

def preview(body,family,input_identity,budget):
    if body.prediction_protocol is None:fail('PREDICTION_PROTOCOL_REQUIRED')
    if body.expected_preview_sha256 is not None:fail('PREVIEW_MUST_NOT_INCLUDE_EXPECTED_HASH')
    scope={'MODEL':'TEST','WALKFORWARD':'DEVELOPMENT_OOS'}[family]
    value={'family':family,'scope':scope,'proposal':body.prediction_protocol.model_dump(mode='json'),
           'input_identity':{**input_identity,'requested_config_sha256':digest(body.model_dump(mode='json')),'protocol_code':code_identity()},
           'budget':budget,'semantics':SEMANTICS,'blind_status':'NOT_ESTABLISHED',
           'warnings':['HISTORICAL_EXPOSURE_NOT_RESET','NO_CALIBRATED_SIGNIFICANCE_OR_PROMOTION','MARKET_PERMISSION_UNKNOWN']}
    return {'status':'PREVIEW_ONLY',**value,'expected_preview_sha256':digest(value)}

def prepare(body,family,input_identity,budget):
    if body.prediction_protocol is None:
        if body.expected_preview_sha256 is not None:fail('PREDICTION_PROTOCOL_REQUIRED')
        return None
    expected=body.expected_preview_sha256
    value=preview(body.model_copy(update={'expected_preview_sha256':None}),family,input_identity,budget)
    if expected!=value['expected_preview_sha256']:fail('PREDICTION_PREVIEW_CHANGED')
    return value

def freeze(preview_value,config,actor):
    if preview_value is None:return None
    stamp=now()
    value={k:copy.deepcopy(v) for k,v in preview_value.items() if k not in ('status','expected_preview_sha256')}
    value.update(version=VERSION,created_at=stamp,frozen_at=stamp,actor=actor,
                 configuration_sha256=digest(config),cutoff_policy='FIXED_DECLARED_HISTORICAL_CUTOFF')
    return {**value,'protocol_sha256':digest(value)}

def verify(protocol,config=None):
    if not isinstance(protocol,dict) or protocol.get('version')!=VERSION:fail('PREDICTION_PROTOCOL_VERSION')
    if digest({k:v for k,v in protocol.items() if k!='protocol_sha256'})!=protocol.get('protocol_sha256'):fail('PREDICTION_PROTOCOL_INTEGRITY')
    if protocol.get('semantics')!=SEMANTICS or protocol.get('blind_status')!='NOT_ESTABLISHED':fail('PREDICTION_PROTOCOL_AUTHORITY')
    if protocol.get('scope')!={'MODEL':'TEST','WALKFORWARD':'DEVELOPMENT_OOS'}.get(protocol.get('family')):fail('PREDICTION_PROTOCOL_SCOPE')
    if protocol['input_identity']['protocol_code']!=code_identity():fail('PREDICTION_PROTOCOL_CODE_CHANGED')
    if config is not None and (digest(config)!=protocol['configuration_sha256'] or config.get('prediction_protocol')!=protocol['proposal']):fail('PREDICTION_PROTOCOL_CONFIGURATION')
    Proposal.model_validate(protocol['proposal'])
    return protocol

def binding(protocol,payload):
    expected=protocol['protocol_sha256'] if protocol else None
    if payload.get('prediction_protocol_sha256')!=expected:fail('PREDICTION_PROTOCOL_JOB_BINDING')

def evaluate(protocol,rows,sessions,exclusions,subject_id,run_id,deadline):
    verify(protocol)
    if time.monotonic()>deadline:raise TimeoutError('PREDICTION_PROTOCOL_TIME_BUDGET')
    proposal=Proposal.model_validate(protocol['proposal'])
    population={'rows':rows,'expected_sessions':sessions,'exclusion_coverage':exclusions}
    population_hash=digest(population)
    diagnostic=evaluate_prediction_diagnostics(rows,proposal.diagnostic_spec,evaluation_cutoff=proposal.evaluation_cutoff.isoformat(),
        expected_sessions=sessions,source={'family':protocol['family'],'source_id':subject_id,'inputs_sha256':population_hash},
        sample_scope='TEST' if protocol['family']=='MODEL' else 'OOS',label_definition='MODEL_LOG_RETURN_BEFORE_TRADING_COSTS',deadline=deadline)
    if time.monotonic()>deadline:raise TimeoutError('PREDICTION_PROTOCOL_TIME_BUDGET')
    return {'version':EVALUATION_VERSION,'protocol_sha256':protocol['protocol_sha256'],'subject_id':subject_id,'run_id':run_id,
            'scope':protocol['scope'],'evaluation_cutoff':proposal.evaluation_cutoff.isoformat(),'population_sha256':population_hash,
            'diagnostics':diagnostic,'exclusion_coverage':copy.deepcopy(exclusions),'status':'COMPUTED',
            'research_decision':'INCONCLUSIVE','live_authorized':False}

def model_evaluation(protocol,splits,dates,split_protocol,excluded,parameters,subject_id,run_id,deadline,*,label_audit=None):
    from .models import predict_values
    samples=splits['test'];scores=predict_values(parameters,[p['x'] for p in samples]) if samples else []
    rows=[{**p,'sample_id':p.get('sample_id',digest({'date':p['date'],'symbol':p['symbol'],'scope':'TEST'})),
           'score':str(float(score)),'label':str(p['label']),'split':'TEST'} for p,score in zip(samples,scores)]
    partition=split_protocol['partitions']['test']
    sessions=[d for d in dates if partition['start_date']<=d<=partition['end_date']]
    exclusions={'feature_exclusions':excluded,'label_stage':label_audit,'population_definition':'FEATURE_READY_CANDIDATES_BY_PARTITION_NOT_ALL_MARKET_SECURITIES','test_feature_candidates':sum(r['partition']=='test' for r in label_audit or [])}
    return evaluate(protocol,rows,sessions,exclusions,subject_id,run_id,deadline)

def wf_evaluation(protocol,training,plan,axis,subject_id,run_id,deadline):
    rows=[{**p,'fold_id':fold['fold_id'],'split':'OOS'} for fold in training['folds'] for p in fold.get('predictions',[])]
    sessions=[d for d in axis if any(str(f.test.start)<=d<=str(f.test.end) for f in plan.folds)]
    excluded=[{k:f.get(k) for k in ('fold_id','partitions','embargo_exclusions','insufficient_partitions')} for f in training['folds']]
    return evaluate(protocol,rows,sessions,excluded,subject_id,run_id,deadline)
