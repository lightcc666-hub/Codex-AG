"""Reconstruction starts with training rows, never accepted uploaded coefficients."""
import copy
import json
import os
import subprocess
import sys
from pathlib import Path
import pytest
from apps.api.core import digest
from apps.api import research_training_replay as replay
from tests.test_cont15_independent import golden
from tests.test_reference_data import reference_payload


def dated_golden():
    from datetime import date,timedelta
    rows,config,plan,axis=golden();days=[];day=date(2025,1,1)
    while len(days)<len(axis):
        if day.weekday()<5:days.append(day.isoformat())
        day+=timedelta(days=1)
    mapping=dict(zip(axis,days))
    def remap(value):
        if isinstance(value,str) and value[:10] in mapping:return mapping[value[:10]]+value[10:]
        if isinstance(value,list):return [remap(v) for v in value]
        if isinstance(value,dict):return {k:remap(v) for k,v in value.items()}
        return value
    return remap(rows),config,remap(plan),days


def replay_inputs():
    rows,config,plan,axis=dated_golden()
    ref=reference_payload({'rows':rows})
    return {'rows':[r for r in rows if r['date']<=plan['folds'][-1]['test']['end']],
        'model_config':config.model_dump(mode='json'),'plan':plan,'session_dates':axis,'reference':ref,
        'adjustment_context':None,'uncertainty':{'method':'PAIRED_CIRCULAR_MOVING_BLOCK','block_length':2,'repetitions':50,'seed':7,'confidence':'0.95','minimum_sessions':20},
        'portfolio':None,'metrics':None,'stress':None,'max_seconds':30}


def envelope(inputs=None):
    inputs=inputs or replay_inputs()
    return replay.freeze_training_bundle(inputs,replay.reconstruct_development(inputs),identity={'code':'same'},environment={'lock':'same'},provenance={'synthetic':True})


def run(value,**extra):
    return replay.replay_training_bundle(value,expected_sha256=value['bundle_sha256'],current_identity={'code':'same'},current_environment={'lock':'same'},**extra)


def resign(value):value['bundle_sha256']=digest(value['bundle']);return value


def test_retraining_really_executes_and_keeps_hand_counted_samples(monkeypatch):
    value=envelope();original=replay.run_walkforward;calls=[]
    def trained(*args,**kwargs):calls.append(args[0]);return original(*args,**kwargs)
    monkeypatch.setattr(replay,'run_walkforward',trained)
    result=run(value)
    assert result['status']=='EXACT' and result['development_training_reconstructed'] is True
    assert len(calls)==1 and len(calls[0])==92
    folds=value['bundle']['expected']['training']['folds']
    assert [f['partitions']['train']['count'] for f in folds]==[20,52]
    assert all(f['parameters'] is not None for f in folds)
    assert value['bundle']['expected']['training']['final_holdout']['labels_read'] is False


def test_input_originals_and_replay_results_are_deterministic():
    inputs=replay_inputs();before=copy.deepcopy(inputs)
    assert replay.reconstruct_development(inputs)==replay.reconstruct_development(inputs)
    assert inputs==before


def test_external_sha_is_required_even_if_all_internal_hashes_replaced():
    value=envelope();anchor=value['bundle_sha256'];value['bundle']['inputs']['rows'][0]['open']='123'
    value['bundle']['input_sha256']=digest(value['bundle']['inputs']);resign(value)
    result=replay.replay_training_bundle(value,expected_sha256=anchor,current_identity={'code':'same'},current_environment={'lock':'same'})
    assert result['difference_category']=='BUNDLE_INTEGRITY_ERROR'


def test_changed_training_coefficient_is_exact_logic_difference_not_tolerated():
    value=envelope();value['bundle']['expected']['training']['folds'][0]['parameters']['coefficients'][0]+=1e-12
    value['bundle']['expected_sha256']=digest(value['bundle']['expected']);resign(value)
    result=run(value)
    assert result['status']=='DIFFERENT' and result['difference_category']=='SUBSTANTIVE_LOGIC_DIFFERENCE'
    assert result['differences'][0]['reason']=='MODEL_NUMERIC_DIFFERENCE'


@pytest.mark.parametrize('part,category',[('inputs','DATA_REVISION_DIFFERENCE'),('expected','EXPECTED_RESULT_INTEGRITY_ERROR')])
def test_internal_section_revision_is_distinguished(part,category):
    value=envelope();value['bundle'][part]['unexpected']='modified';resign(value)
    assert run(value)['difference_category']==category


@pytest.mark.parametrize('key',['code_identity','environment'])
def test_environment_mismatch_never_runs_training(monkeypatch,key):
    value=envelope();value['bundle'][key]={'changed':True};resign(value)
    monkeypatch.setattr(replay,'run_walkforward',lambda *a,**k:pytest.fail('must not train'))
    assert run(value)['difference_category']=='RESOURCE_OR_ENVIRONMENT_DIFFERENCE'


@pytest.mark.parametrize('mutation',['final_rows','duplicate_rows','hidden_model','unbounded_time','non_synthetic'])
def test_unsupported_inputs_rejected(mutation):
    value=envelope();inputs=value['bundle']['inputs']
    if mutation=='final_rows':inputs['rows'].append({**inputs['rows'][-1],'date':inputs['plan']['final_holdout']['start']})
    elif mutation=='duplicate_rows':inputs['rows'].append(copy.deepcopy(inputs['rows'][0]))
    elif mutation=='hidden_model':inputs['final_model']={'coefficients':[999]}
    elif mutation=='unbounded_time':inputs['max_seconds']=121
    else:inputs['reference']['synthetic']=False
    value['bundle']['input_sha256']=digest(inputs);resign(value)
    assert run(value)['status']=='REJECTED'


def full_inputs():
    dev=replay_inputs();final=copy.deepcopy(dev);rows,_,_,axis=dated_golden()
    final['rows']=[r for r in rows if r['date']>=axis[48]]
    return {'development':dev,'final':final}


def test_full_reconstruction_final_uses_retrained_last_fold_not_expected_model(monkeypatch):
    inputs=full_inputs();expected=replay.reconstruct_experiment(inputs)
    value=replay.freeze_experiment_bundle(inputs,expected,identity={'code':'same'},environment={'lock':'same'},provenance={'explicit_final_read':True})
    seen=[];original=replay.evaluate_final_holdout
    def final(*args,**kwargs):seen.append(copy.deepcopy(args[4]));return original(*args,**kwargs)
    monkeypatch.setattr(replay,'evaluate_final_holdout',final)
    result=run(value)
    assert result['status']=='EXACT' and result['numerical_experiment_reconstructed'] is True
    assert seen[0]['fold_id']=='F2' and seen[0]==expected['development']['training']['final_model']
    assert expected['final']['training']['model_sha256']==seen[0]['model_sha256']
    assert expected['final']['training']['refit_performed'] is False
    assert expected['final']['training']['partition']['count']==16


def test_full_replay_rejects_changed_final_selection_protocol():
    inputs=full_inputs();inputs['final']['model_config']['candidate_alphas']=[999.]
    with pytest.raises(ValueError,match='FINAL_REGISTERED_PROTOCOL_MISMATCH'):replay.reconstruct_experiment(inputs)


def test_resource_exception_is_not_logic_failure(monkeypatch):
    value=envelope();monkeypatch.setattr(replay,'run_walkforward',lambda *a,**k:(_ for _ in ()).throw(MemoryError()))
    assert run(value)['difference_category']=='RESOURCE_OR_ENVIRONMENT_DIFFERENCE'


def test_cli_empty_cwd_requires_no_original_database(tmp_path):
    from apps.api.walkforward_research import code_identity,environment
    inputs=replay_inputs();value=replay.freeze_training_bundle(inputs,replay.reconstruct_development(inputs),identity=code_identity(),environment=environment(),provenance={'synthetic':True})
    source=tmp_path/'bundle.json';source.write_text(json.dumps(value));output=tmp_path/'result.json'
    root=Path(__file__).resolve().parents[1];empty=tmp_path/'empty';empty.mkdir();env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'must-not-be-created')}
    process=subprocess.run([sys.executable,str(root/'scripts/replay-training-bundle.py'),str(source),'--expected-sha256',value['bundle_sha256'],'--output',str(output)],cwd=empty,env=env,capture_output=True,text=True,timeout=60)
    assert process.returncode==0,process.stderr
    assert json.loads(output.read_text())['status']=='EXACT'
    assert not (tmp_path/'must-not-be-created').exists() and list(empty.iterdir())==[]
