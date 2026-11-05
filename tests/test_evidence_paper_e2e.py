"""Isolated actual synthetic ingestion -> evidence -> paper -> cold restart.

BACKFILL only; clocks and self-authored empty action coverage are test fixtures.
No production admission wrapper is introduced by this integration test.
"""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal

import pytest
from apps.api import data_continuity as paging, shadow_runtime as runtime
from apps.api.core import database, digest
from apps.api.data import load_rows, get_dataset_manifest, aware
from apps.api.synthetic_evidence_flow import run_synthetic_flow
from apps.api.paper_recovery_bundle import export_bundle, replay_bundle
from tests.test_shadow_runtime import prepare_shadow, daily
from test_cont50_data_continuity import post, ok, plan_run, accept_all
from test_shadow_window_readiness import fixture as window_fixture


def prepare_chain(client, app, monkeypatch):
    f = prepare_shadow(client, app, monkeypatch)
    manifest = get_dataset_manifest(app.state.var_dir, f['data']['id'])
    rows = load_rows(app.state.var_dir, f['data']['id'])
    source = ok(post(client, '/data/source-versions', {
        'source_id':'evidence-paper-fixture','version':'1','mode':'SYNTHETIC_PAGED',
        'source':'self-authored-fixture','license':'synthetic-engineering-only','synthetic':True,
        'reference_version_id':manifest['reference_version_id'],
        'units':{'volume':'shares','amount':'CNY','price':'CNY_PER_SHARE'},
        'expires_at':'2099-01-01T00:00:00Z'}))
    from apps.api.data import DailyBar
    raw = []
    for row in rows:
        item = {k:v for k,v in row.items() if k in DailyBar.model_fields and v is not None and k != 'amount_cny'}
        item['amount'] = str(Decimal(row['close'])*row['volume'])
        raw.append(item)
    run, contents, _ = plan_run(client, source, [raw])
    receipt = accept_all(client, run, contents)[0]
    cutoff = (aware(receipt['received_at'])+timedelta(seconds=1)).isoformat()
    w = window_fixture(4)
    days = f['dates'][62:66]
    w['protocol'].update(start_date=days[0],frozen_at='2024-01-01T00:00:00+08:00')
    w['calendar'].update(coverage_start=days[0],coverage_end=days[-1])
    start,end = map(date.fromisoformat,(days[0],days[-1]))
    w['calendar']['sessions'] = [{'date':(start+timedelta(days=i)).isoformat(),
        'exchange':ex,'is_open':(start+timedelta(days=i)).isoformat() in days,
        'available_at':w['protocol']['frozen_at']} for i in range((end-start).days+1) for ex in ('SH','SZ')]
    for r,day in zip(w['records'],days):
        r.update(business_date=day,mode='BACKFILL',received_at=cutoff,recorded_at=cutoff,
                 decision_at=cutoff,finalized_at=cutoff)
    symbols=manifest['symbols']
    actions={'schema_version':'shadow-action-declarations-v1','source_id':source['id'],
        'source_event_id':'self-authored-empty-coverage','symbols':[s.replace('.','') for s in symbols],'versions':[]}
    return f, source, run, cutoff, symbols, actions, w


def bind_and_publish(client, app, prepared):
    f,source,run,cutoff,symbols,actions,w = prepared
    flow = run_synthetic_flow(app.state.var_dir,run['id'],symbols=symbols,actions=actions,window=w,as_of=cutoff)
    # This is an explicit test-side prerequisite, not a new runtime authorization.
    if not flow['flow_completed'] or any(d['errors'] for d in flow['daily_evidence']):
        raise ValueError('SYNTHETIC_EVIDENCE_GATE_FAILED')
    assert flow['window']['hypothetical_qualifying_days']==0
    assert flow['effective_real_observation_days']==0
    with database(app.state.var_dir) as c:
        frozen=runtime.strategy(c,f['strategy']['id'])['content']
        assert frozen['action_version']['actions']==[]  # Never pretend dynamic actions entered frozen engine.
    published=ok(post(client,f'/data/paged-runs/{run["id"]}/publish'))
    snapshot=get_dataset_manifest(app.state.var_dir,published['dataset_id'])
    loaded=load_rows(app.state.var_dir,published['dataset_id'])
    lineage=snapshot['paged_ingestion_lineage']
    assert lineage['source_version_id']==source['id']
    # Validate published lineage with the existing persisted receipt verifier.
    paging.verify_dataset_lineage(app.state.var_dir,snapshot)
    receipts=paging.collect_receipts(app.state.var_dir,paging.get_run(app.state.var_dir,run['id']))
    assert lineage['receipts_sha256']==digest(receipts)
    from apps.api.reference_data import get_reference
    pages=[json.loads(paging.blob(app.state.var_dir,r['normalized_blob_sha256'])) for r in receipts]
    rebuilt=paging.build_rows(source,get_reference(app.state.var_dir,source['spec']['reference_version_id']),
        paging.get_run(app.state.var_dir,run['id']),pages,[])
    assert rebuilt==loaded
    for day in flow['daily_evidence']:
        assert day['evidence_sha256'] and day['action_selection']['selected_versions']==[]
        for item in day['market_bindings']:
            b=item['receipt_binding']
            assert b['page_receipt_sha256']==digest(receipts[b['page_sequence']])
            actual=next(r for r in loaded if r['symbol']==b['symbol'] and r['date']==b['business_date'])
            raw_row=json.loads(paging.blob(app.state.var_dir,b['normalized_blob_sha256']))[b['normalized_row_index']]
            assert digest(raw_row)==b['normalized_row_sha256']
            # Full published rows already matched receipt rebuild plus registered reference above.
            assert actual['symbol']==raw_row['symbol'] and actual['date']==raw_row['date']
    f['clock'][0]=aware(cutoff)+timedelta(seconds=1)
    observation=ok(post(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':published['dataset_id']}))
    assert observation['snapshot_sha256']==snapshot['content_sha256']
    return flow,published,snapshot


CHILD = '''
import json, sys
from pathlib import Path
from apps.api import shadow_runtime as runtime
from apps.api.core import database
var,strategy,day,out,simulated_time = sys.argv[1:]
from datetime import datetime
runtime.clock=lambda:datetime.fromisoformat(simulated_time)
result=runtime.advance(Path(var),strategy,day,actor='ISOLATED_SYNTHETIC_RESTART_TEST')
with database(Path(var)) as c:
    saved=runtime.strategy(c,strategy)
    health=runtime.check_history(c,saved['account_id'])
Path(out).write_text(json.dumps({'result':result,'health':health}))
'''


def cold_advance(app, f, index, output):
    env={k:v for k,v in os.environ.items() if not k.startswith('ASHARE_')}
    env['ASHARE_VAR_DIR']=str(output.parent/'must-not-create-default-runtime')
    ran=subprocess.run([sys.executable,'-c',CHILD,str(app.state.var_dir),f['strategy']['id'],f['dates'][index],str(output),(f['clock'][0]+timedelta(seconds=1)).isoformat()],
        cwd=Path(__file__).resolve().parents[1],env=env,capture_output=True,text=True,timeout=60)
    assert ran.returncode==0,ran.stderr
    assert not (output.parent/'must-not-create-default-runtime').exists()
    return json.loads(output.read_text())


def test_evidence_decision_ledger_restart_recovery_and_exact_replay(client,app,monkeypatch,tmp_path):
    p=prepare_chain(client,app,monkeypatch);f=p[0]
    flow,published,snapshot=bind_and_publish(client,app,p)
    first=daily(client,f,62);assert first.status_code==200,first.text
    second=daily(client,f,63);assert second.status_code==200,second.text
    for r in (first.json(),second.json()):
        assert r['status']=='COMPLETED' and r['snapshot_id']==published['dataset_id']
        assert r['snapshot_sha256']==snapshot['content_sha256']
    assert second.json()['result']['canonical_fills']
    before=second.json()['result']['canonical_ledger']
    # New interpreter loads durable state; day64 is recovered as missing, not traded.
    cold=cold_advance(app,f,65,tmp_path/'cold.json')['result']
    assert cold['status']=='COMPLETED' and cold['reconciliation']['status']=='EXACT'
    assert cold['snapshot_id']==published['dataset_id']
    assert cold['result']['canonical_ledger'][:len(before)]==before
    replay=cold_advance(app,f,65,tmp_path/'duplicate.json')['result']
    assert replay==cold
    runs=client.get('/api/v1/daily-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
    assert len(runs)==4 and len({r['trade_date'] for r in runs})==4
    missing=next(r for r in runs if r['trade_date']==f['dates'][64])
    assert missing['status']=='RECONCILED_MISSING' and missing['actual_decision_at'] is None
    assert not any(fill['date']==f['dates'][64] for fill in cold['result']['canonical_fills'])
    with database(app.state.var_dir) as c:
        commits=c.execute("SELECT data FROM shadow_events WHERE account_id=? AND kind IN ('DAILY_RUN_COMMITTED','GAP_RECOVERY_COMMITTED')",(f['account']['id'],)).fetchall()
        assert len(commits)==4 and len({json.loads(r[0])['run_id'] for r in commits})==4
    ok(post(client,'/shadow-accounts/'+f['account']['id']+'/pause',{'reason':'synthetic end-to-end verification complete'}))
    packet=export_bundle(app.state.var_dir,f['strategy']['id'])
    checked=replay_bundle(packet,expected_sha256=packet['bundle_sha256'])
    assert checked['status']=='EXACT' and len(checked['verified_steps'])==4
    assert checked['account_state_sha256']==digest(cold['result']['account_state'])
    assert checked['canonical_ledger_sha256']==digest(cold['result']['canonical_ledger'])
    evidence={'scope':'ISOLATED_SYNTHETIC_BACKFILL_ONLY','flow_sha256':digest(flow),
        'receipts_sha256':snapshot['paged_ingestion_lineage']['receipts_sha256'],
        'snapshot_id':published['dataset_id'],'snapshot_sha256':snapshot['content_sha256'],
        'daily_runs':[{'id':r['id'],'date':r['trade_date'],'status':r['status']} for r in runs],
        'recovery':checked,'real_observation_days':0,'live_permission':False}
    (tmp_path/'e2e-evidence.json').write_text(json.dumps(evidence,indent=2))


@pytest.mark.parametrize('failure',['corrupt','withdraw'])
def test_failed_evidence_cannot_start_paper_in_harness(client,app,monkeypatch,failure):
    p=prepare_chain(client,app,monkeypatch)
    if failure=='withdraw':
        ok(post(client,f'/data/source-versions/{p[1]["id"]}/withdraw',{'expected_event_id':None,'reason':'synthetic test'}))
    else:
        receipt=paging.receipt(app.state.var_dir,p[2]['id'],0)
        (app.state.var_dir/'raw_inputs'/(receipt['raw_sha256']+'.bin')).write_bytes(b'corrupt')
    with pytest.raises(ValueError,match='SYNTHETIC_EVIDENCE_GATE_FAILED'):
        bind_and_publish(client,app,p)
    assert client.get('/api/v1/daily-runs',params={'strategy_version':p[0]['strategy']['id']}).json()['items']==[]


def test_engine_failure_then_cold_retry_keeps_one_decision(client,app,monkeypatch,tmp_path):
    p=prepare_chain(client,app,monkeypatch);f=p[0]
    bind_and_publish(client,app,p)
    from apps.api import shadow_engine
    with monkeypatch.context() as patch:
        def failed(*args,**kwargs): raise ValueError('INJECTED_SYNTHETIC_ENGINE_FAILURE')
        patch.setattr(shadow_engine,'advance_shadow',failed)
        assert daily(client,f,62).status_code==500
    rows=client.get('/api/v1/daily-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
    assert len(rows)==1 and rows[0]['status']=='FAILED'
    with database(app.state.var_dir) as c:
        assert runtime.strategy(c,f['strategy']['id'])['state'] is None
        assert c.execute("SELECT count(*) FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'",(f['account']['id'],)).fetchone()[0]==0
    completed=cold_advance(app,f,62,tmp_path/'retry.json')['result']
    assert completed['status']=='COMPLETED' and completed['fence']==2
    assert completed['id']==rows[0]['id'] and completed['decision_id']==rows[0]['decision_id']
    duplicate=cold_advance(app,f,62,tmp_path/'repeat.json')['result']
    assert duplicate==completed
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT count(*) FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'",(f['account']['id'],)).fetchone()[0]==1


@pytest.mark.parametrize('failure',['withdraw','state_corruption'])
def test_after_publish_fault_blocks_next_day_without_new_commit(client,app,monkeypatch,failure):
    p=prepare_chain(client,app,monkeypatch);f=p[0]
    bind_and_publish(client,app,p)
    assert daily(client,f,62).json()['status']=='COMPLETED'
    if failure=='withdraw':
        ok(post(client,f'/data/source-versions/{p[1]["id"]}/withdraw',{'expected_event_id':None,'reason':'synthetic postpublish fault'}))
    else:
        with database(app.state.var_dir) as c:
            state=runtime.strategy(c,f['strategy']['id'])['state']
            state['engine_result']['account_state']['cash_cents']+=1
            c.execute('UPDATE shadow_strategies SET state=? WHERE id=?',(json.dumps(state),f['strategy']['id']))
    result=daily(client,f,63)
    assert result.status_code==409,result.text
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT count(*) FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'",(f['account']['id'],)).fetchone()[0]==1
