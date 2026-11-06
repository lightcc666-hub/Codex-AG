"""Independent causal perturbations using wholly synthetic declared-session data."""
from copy import deepcopy
import math
from apps.api.walkforward_engine import run_walkforward,build_samples,WalkForwardPlan
from apps.api.walkforward_predictions import build_oos_batches
from tests.test_walkforward_engine import fixture


def test_label_hand_oracle_and_late_label_purge():
    rows,config,plan,axis=fixture();symbol=rows[0]['symbol']
    keyed={(r['symbol'],r['date']):r for r in rows}
    first=keyed[symbol,axis[11]];last=keyed[symbol,axis[12]]
    first['open']='10';last['open']='12'
    built=build_samples(rows,config,axis,feature_start=axis[0],feature_end=axis[59])
    sample=next(s for s in built['samples'] if s['symbol']==symbol and s['date']==axis[10])
    assert abs(sample['label']-math.log(1.2))<1e-12
    last['available_at']=axis[25]+'T16:00:00+08:00'
    result=run_walkforward(rows,config,plan,axis)
    excluded=next(e for e in result['folds'][0]['partitions']['train']['exclusions'] if e.get('symbol')==symbol and e['date']==axis[10])
    assert 'LABEL_NOT_MATURE_AT_CUTOFF' in excluded['reason_codes']
    later=next(s for s in result['folds'][1]['partitions']['train']['samples'] if s['symbol']==symbol and s['date']==axis[10])
    assert abs(later['label']-math.log(1.2))<1e-12


def test_oos_end_predictions_exist_without_labels_and_do_not_use_future_rows():
    rows,config,raw_plan,axis=fixture();plan=WalkForwardPlan.model_validate(raw_plan)
    training=run_walkforward(rows,config,plan,axis)
    baseline=build_oos_batches(rows,config,plan,axis,training,'DEVELOPMENT')
    terminal=next(b for b in baseline if b['date']==axis[59])
    assert len(terminal['rows'])==3 and terminal['labels_used_for_inference'] is False
    assert all(p['date']<axis[58] for p in training['folds'][1]['predictions'])
    changed=deepcopy(rows)
    for r in changed:
        if r['date']>axis[59]:r.update(open='99999',close='0.0001',high='99999',low='0.0001',available_at='2099-01-01T00:00:00+08:00')
    assert build_oos_batches(changed,config,plan,axis,training,'DEVELOPMENT')==baseline


def test_first_fold_prediction_unaffected_by_later_test_outcomes():
    rows,config,raw_plan,axis=fixture();plan=WalkForwardPlan.model_validate(raw_plan)
    before=run_walkforward(rows,config,plan,axis)
    before_batches=build_oos_batches(rows,config,plan,axis,before,'DEVELOPMENT')
    changed=deepcopy(rows)
    for r in changed:
        if axis[39]<=r['date']<=axis[47]:
            for k in ('open','high','low','close'):r[k]=str(float(r[k])*7)
    after=run_walkforward(changed,config,plan,axis)
    assert before['folds'][0]['parameters']==after['folds'][0]['parameters']
    after_batches=build_oos_batches(changed,config,plan,axis,after,'DEVELOPMENT')
    assert next(b for b in before_batches if b['date']==axis[38])==next(b for b in after_batches if b['date']==axis[38])


def test_removed_future_prices_cannot_remove_past_oos_predictions():
    rows,config,raw_plan,axis=fixture();plan=WalkForwardPlan.model_validate(raw_plan)
    trained=run_walkforward(rows,config,plan,axis)
    baseline=build_oos_batches(rows,config,plan,axis,trained,'DEVELOPMENT')
    truncated=[r for r in rows if r['date']<=axis[38]]
    result=build_oos_batches(truncated,config,plan,axis,trained,'DEVELOPMENT')
    assert next(b for b in result if b['date']==axis[38])==next(b for b in baseline if b['date']==axis[38])


def test_coverage_counts_ignore_preexisting_audit_and_conserve_candidates():
    from apps.api import models
    from tests.test_training_label_coverage import fixture as coverage_fixture
    dates,samples,observed,config=coverage_fixture()
    observed.pop(('missing_loser',dates[4]))
    samples.extend([{'symbol':'boundary','date':dates[11],'date_index':11,'x':[0.]},
                    {'symbol':'embargo','date':dates[12],'date_index':12,'x':[0.]},
                    {'symbol':'validation_missing','date':dates[14],'date_index':14,'x':[0.]}])
    previous={'partition':'train','status':'LABELLED','reason':None,'symbol':'prior','date':dates[1]}
    audit=[previous.copy()]
    splits,protocol=models.labelled_splits(samples,dates,observed,config,audit=audit)
    coverage=protocol['label_coverage'];train=coverage['partitions']['train']
    assert train['feature_ready_candidates']==3 and train['labelled']==1
    assert train['boundary_purged']==1 and train['unavailable_labels']==1
    assert train['label_coverage_ratio']==.5
    assert coverage['outside_partition_candidates']==1
    assert coverage['partitions']['validation']['boundary_purged']==1
    assert coverage['partitions']['validation']['label_coverage_ratio'] is None
    assert coverage['partitions']['test']['label_coverage_ratio'] is None
    for name,counts in coverage['partitions'].items():
        assert counts['feature_ready_candidates']==counts['boundary_purged']+counts['labelled']+counts['unavailable_labels']
        assert counts['labelled']==len(splits[name])
    assert audit[0]==previous and len(audit)==5
    plain,summary=models.labelled_splits(samples,dates,observed,config)
    assert plain==splits and summary==protocol


def test_legacy_report_ui_never_claims_full_coverage():
    import subprocess
    from pathlib import Path
    script=r'''
const fs=require('fs'),ts=require('./node_modules/typescript'),Module=require('module'),React=require('react'),{renderToStaticMarkup}=require('react-dom/server'),assert=require('assert/strict');
const source=fs.readFileSync('src/ModelLabelCoverage.tsx','utf8');
const code=ts.transpileModule(source,{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const mod=new Module(process.cwd()+'/coverage-review.cjs');mod.filename=process.cwd()+'/coverage-review.cjs';mod.paths=module.paths;mod.require=n=>n==='./ui'?{Info:p=>React.createElement('p',{},p.children),Table:()=>null,JsonDetails:()=>null}:require(n);mod._compile(code,mod.filename);
const html=renderToStaticMarkup(React.createElement(mod.exports.ModelLabelCoverage,{featureExclusions:{nontrading:1}}));
for(const text of ['旧报告未记录','不能补称覆盖完整','不把未知回报补为零','不是全市场','即使100%'])assert.ok(html.includes(text),text);
assert.ok(!html.includes('<script'));
'''
    result=subprocess.run(['node','-e',script],cwd=Path(__file__).resolve().parents[1]/'apps/web',capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stdout+result.stderr
