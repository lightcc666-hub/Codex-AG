"""Independent workbench fee propagation; synthetic isolated API only."""
import json
import pytest
from apps.api import quant
from apps.api.core import database,digest
from apps.api.unified_replay import compute
from apps.api.data import load_rows,get_dataset_manifest
from test_research_config import post,raw,draft,publish
from test_cont38_comparison import preview,compare

def make(client,**kw):
    ds=post(client,'/api/v1/datasets/demo',{}).json()
    def exp(**config):
        r=post(client,'/api/v1/experiments',{'name':'fee independent','dataset_id':ds['id'],**config})
        assert r.status_code==201,r.text
        return r.json()
    return ds,exp


def test_old_published_raw_version_stays_byte_stable_and_runnable(client,app):
    original=raw();original.pop('fee_model');original.pop('transfer_fee_treatment')
    version=publish(client,draft(client,original));before=json.dumps(version,sort_keys=True)
    ds=post(client,'/api/v1/datasets/demo',{}).json()
    r=post(client,'/api/v1/experiments',{'name':'old published','dataset_id':ds['id'],'configuration_version_id':version['id']})
    assert r.status_code==201,r.text
    result=quant.execute_backtest({'experiment_id':r.json()['id']},app.state.var_dir)
    assert result['manifest']['fee_policy']['version']=='legacy_fixed_v1'
    assert all('transfer_fee' not in t for t in result['trades'])
    assert json.dumps(client.get('/api/v1/research-configs/versions/'+version['id']).json(),sort_keys=True)==before


def test_cross_cost_comparison_and_explicit_pair(client,app):
    ds,create=make(client);a=create(fee_model='cn_a_history_v1');b=create()
    c=compare(client,(a,b));fields={f['field']:f['status'] for f in c['comparison_fields']}
    assert fields['fee_model']==fields['fee_policy']=='DIFFERENT' and not c['comparable']
    p=preview(client,(a,b))
    assert all(p[k]['effective_config']['fee_model']=='cn_a_history_v1' for k in ('baseline','candidate'))
    response=post(client,'/api/v1/experiments/reevaluations',{k:p[k] for k in ('baseline_id','candidate_id','baseline_manifest_hash','candidate_manifest_hash','preview_hash')})
    assert response.status_code==201,response.text
    assert all(response.json()[k]['manifest']['fee_policy']==a['manifest']['fee_policy'] for k in ('baseline','candidate'))


def test_legacy_frozen_experiment_can_preview_pair(client,app):
    ds,create=make(client);a=create();b=create()
    # Model the exact pre-addition stored shape, with correctly bound digest.
    with database(app.state.var_dir) as c:
        c.execute("DROP TRIGGER experiment_config_immutable") # isolated pre-upgrade fixture
        for e in (a,b):
            config=dict(e['config']);config.pop('fee_model');config.pop('transfer_fee_treatment')
            manifest=dict(e['manifest']);manifest['config']=config;manifest.pop('fee_policy')
            c.execute('UPDATE experiments SET config=?,manifest=?,manifest_hash=? WHERE id=?',(json.dumps(config),json.dumps(manifest),digest(manifest),e['id']))
    p=preview(client,(a,b))
    assert p['baseline']['effective_config']['fee_model']=='legacy_fixed_v1'


def test_workbench_and_unified_reconstruction_exact_same_new_fees(client,app):
    ds,create=make(client);e=create(fee_model='cn_a_history_v1',strategy='equal_weight')
    result=quant.execute_backtest({'experiment_id':e['id']},app.state.var_dir)
    replay=compute('RULE_BASELINE',{'synthetic':True,'rows':load_rows(app.state.var_dir,ds['id'],include_revisions=True),'config':e['config'],'session_dates':get_dataset_manifest(app.state.var_dir,ds['id']).get('session_dates')})
    for key in ('trades','metrics','equity_curve'):assert replay['strategy'][key]==result[key]
    assert replay['cash']==result['cash_baseline'] and replay['equal_weight']==result['equal_weight_baseline']
    assert result['trades'] and all(t['fee_model']=='cn_a_history_v1' for t in result['trades'])


def test_rehashed_changed_fee_manifest_cannot_execute(client,app):
    ds,create=make(client);e=create(fee_model='cn_a_history_v1');m=e['manifest'];m['fee_policy']['coverage_through']='2099-01-01'
    with database(app.state.var_dir) as c:
        c.execute('DROP TRIGGER experiment_config_immutable') # isolated adversarial corruption
        c.execute('UPDATE experiments SET manifest=?,manifest_hash=? WHERE id=?',(json.dumps(m),digest(m),e['id']))
    with pytest.raises(ValueError,match='FEE_POLICY_CHANGED'):quant.execute_backtest({'experiment_id':e['id']},app.state.var_dir)


def test_auto_policy_cash_coverage_rejects_future_and_conflict():
    from test_independent_history_trust import cfg,rows
    config=cfg(strategy='cash',stamp_tax='.0005');config.update(fee_model='cn_a_history_v1')
    bars=rows(1);bars[0].update(date='2026-11-09',available_at='2026-11-09T16:00:00+08:00')
    with pytest.raises(ValueError,match='FEE_DATE_UNSUPPORTED'):quant.simulate(bars,config,True,['2026-11-09'])
    with pytest.raises(ValueError,match='FEE_CONFIG_CONFLICT'):quant.ExperimentInput(name='bad',dataset_id='bad',fee_model='cn_a_history_v1',stamp_tax='.001')


def test_batch_inherits_new_fee_policy_and_keeps_baseline_costs(client,app):
    from apps.api.research_batches import execute_batch
    ds,create=make(client);e=create(fee_model='cn_a_history_v1',strategy='equal_weight')
    r=post(client,'/api/v1/research-batches',{'name':'fee propagation','experiment_id':e['id'],'holding_days':[3,5],'stop_losses':['0.05'],'max_candidates':2})
    assert r.status_code==201,r.text
    batch=r.json();assert batch['manifest']['baseline_manifest']['fee_policy']==e['manifest']['fee_policy']
    job=post(client,'/api/v1/research-batches/'+batch['id']+'/runs',{})
    assert job.status_code==202,job.text
    result=execute_batch(job.json()['payload'],app.state.var_dir)
    assert result['counts']['SUCCEEDED']==2
    for candidate in result['candidates']:
        assert candidate['result']['trades']
        assert all(t['fee_model']=='cn_a_history_v1' for t in candidate['result']['trades'])


def test_missing_original_parameter_still_prevents_paired_defaulting(client,app):
    ds,create=make(client);a=create();b=create();config=dict(a['config']);config.pop('minimum_commission')
    manifest=dict(a['manifest']);manifest['config']=config
    with database(app.state.var_dir) as c:
        c.execute('DROP TRIGGER experiment_config_immutable')
        c.execute('UPDATE experiments SET config=?,manifest=?,manifest_hash=? WHERE id=?',(json.dumps(config),json.dumps(manifest),digest(manifest),a['id']))
    r=client.get('/api/v1/experiments/reevaluation-preview',params={'baseline_id':a['id'],'candidate_id':b['id']})
    assert r.status_code==409 and r.json()['error']['code']=='REEVALUATION_UNKNOWN_CONFIGURATION'
