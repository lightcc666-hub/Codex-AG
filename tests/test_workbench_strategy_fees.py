"""API -> claimed job -> separate real Python worker -> publication -> reconstruction."""
import json,os,subprocess,sys
from apps.api import unified_replay
from test_portfolio_research import ok
from test_cont44_replay import exported


def execute_child(client,app,kind,identifier):
    path='/experiments/' if kind=='backtest' else '/research-batches/'
    ok(client,path+identifier+'/runs',{})
    job=ok(client,'/internal/jobs/claim',{'worker_id':'fee-integration-worker'},app,'research_worker')['job']
    assert job['kind']==kind
    module='quant' if kind=='backtest' else 'research_batches'
    function='execute_backtest' if kind=='backtest' else 'execute_batch'
    code=f'from apps.api.{module} import {function}; import sys,json; print(json.dumps({function}(json.loads(sys.argv[1]),sys.argv[2])))'
    proc=subprocess.run([sys.executable,'-c',code,json.dumps(job['payload']),str(app.state.var_dir)],
        capture_output=True,text=True,timeout=45,env={**os.environ,'ASHARE_VAR_DIR':str(app.state.var_dir)})
    assert proc.returncode==0,proc.stderr
    result=json.loads(proc.stdout)
    ok(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'fee-integration-worker','fence':job['fence'],'result':result},app,'research_worker')
    return client.get('/api/v1'+path+identifier+'/report').json()


def test_actual_queue_worker_report_comparison_batch_and_replay(client,app):
    data=ok(client,'/datasets/demo',{})
    new=ok(client,'/experiments',{'name':'真实进程人工税费研究','dataset_id':data['id'],'strategy':'equal_weight','fee_model':'cn_a_history_v1'})
    report=execute_child(client,app,'backtest',new['id'])
    assert report['manifest']['fee_policy']==new['manifest']['fee_policy']
    assert report['trades'] and all(t['fee_model']=='cn_a_history_v1' for t in report['trades'])
    envelope=exported(client,'RULE_BASELINE',new['id'])
    replay=unified_replay.verify(envelope,envelope['bundle_sha256'])
    assert replay['status']=='EXACT' and replay['live_authorized'] is False
    old=ok(client,'/experiments',{'name':'旧固定成本对照','dataset_id':data['id'],'strategy':'equal_weight'})
    old_report=execute_child(client,app,'backtest',old['id'])
    assert all('transfer_fee' not in t for t in old_report['trades'])
    comparison=client.get('/api/v1/experiments/compare',params={'ids':new['id']+','+old['id']}).json()
    assert comparison['comparable'] is False
    assert {'fee_model','fee_policy'} <= set(comparison['differences'])
    batch=ok(client,'/research-batches',{'name':'同税费退出比较','experiment_id':new['id'],'holding_days':[3,5],'stop_losses':['0.08'],'max_candidates':2})
    batch_report=execute_child(client,app,'research_batch',batch['id'])
    assert all(t['fee_model']=='cn_a_history_v1' for t in batch_report['baseline']['result']['trades'])
    assert all(c['status']=='SUCCEEDED' for c in batch_report['candidates'])
    for candidate in batch_report['candidates']:
        assert candidate['result']['trades']
        assert all(t['fee_model']=='cn_a_history_v1' for t in candidate['result']['trades'])
    # Immutable older report can still be queried after the new research batch.
    assert client.get('/api/v1/experiments/'+old['id']+'/report').json()==old_report
