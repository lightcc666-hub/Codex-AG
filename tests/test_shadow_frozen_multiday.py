"""Six real API sessions on a small, self-authored synthetic data set.

No market access, backups or rehydration of lost supervisor authority. A clean
worker failure is deliberately injected once while its supervisor stays alive.
"""
from concurrent.futures import ThreadPoolExecutor
import json
from datetime import timedelta
import sys
import time
import uuid

import pytest
from apps.api import shadow_inputs as inputs, shadow_runtime as runtime, shadow_engine, shadow_sessions
from apps.api.core import database, digest
from tests.test_shadow_frozen_session import managed
from tests import test_shadow_explicit_retry as retry
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok, post
from tests.test_shadow_inputs import table_counts

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Linux live managed synthetic sessions only')


def test_six_sessions_gaps_explicit_retry_frozen_replay_and_idempotence(managed,monkeypatch,tmp_path):
    client,app,f=managed
    samples=[]
    def note(stage):
        with database(app.state.var_dir) as c:
            rows=c.execute('SELECT id,trade_date,status,fence,content FROM shadow_daily_runs ORDER BY trade_date').fetchall()
            s=runtime.strategy(c,f['strategy']['id']);history=runtime.check_history(c,f['account']['id'])
            latest=s['state']['engine_result'] if s['state'] else None
            samples.append({'stage':stage,'elapsed_seconds':time.monotonic()-started,
                'days':[{'id':r['id'],'date':r['trade_date'],'status':r['status'],'fence':r['fence'],
                         'ref':json.loads(r['content']).get('decision_input_ref')} for r in rows],
                'tables':table_counts(app.state.var_dir),'event_head':history['event_head_sha256'],
                'state_sha256':latest['state_sha256'] if latest else None,
                'ledger_sha256':digest(latest['canonical_ledger']) if latest else None})
        # Small append-only progress evidence survives any later assertion failure.
        with (tmp_path/'journey.jsonl').open('a') as h:h.write(json.dumps(samples[-1],ensure_ascii=False)+'\n')
    started=time.monotonic()
    first=daily(client,f,62);assert first.status_code==200,first.text
    second=daily(client,f,63);assert second.status_code==200,second.text
    prefix=second.json()['result']['canonical_ledger'];assert prefix
    note('two_decision_days')
    report=ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][63]})
    assert client.get('/api/v1/shadow-reports/'+report['id']).json()==report
    recover_path='/api/v1/shadow-strategies/'+f['strategy']['id']+'/recover'
    recovery={'through_date':f['dates'][64],'reason':'self-authored synthetic missing session; no replay trade'}
    recovery_headers={'Idempotency-Key':str(uuid.uuid4())}
    gap=client.post(recover_path,json=recovery,headers=recovery_headers)
    assert gap.status_code==200,gap.text
    gap_day=gap.json()['items'][0]
    assert gap_day['status']=='RECONCILED_MISSING' and gap_day['input_operation']=='gap'
    assert gap_day['actual_decision_at'] is None
    assert gap_day['result']['canonical_fills']==second.json()['result']['canonical_fills']
    assert gap_day['result']['canonical_ledger'][:len(prefix)]==prefix
    assert client.post(recover_path,json=recovery,headers=recovery_headers).json()==gap.json()
    note('first_gap')

    run,old=retry.fail_day(managed,monkeypatch,tmp_path,65)
    p=retry.preview(client,run);assert p['input_capture']=='FROZEN_V1'
    note('known_failed_after_gap')
    retry_path='/api/v1/shadow-runs/'+run+'/retry';body=retry.body(p)
    retry_headers={'Idempotency-Key':str(uuid.uuid4())}
    result=client.post(retry_path,json=body,headers=retry_headers)
    assert result.status_code==200,result.text
    retried=result.json();assert retried['status']=='COMPLETED' and retried['fence']==2
    assert old.state=='CLOSED' and old.child.poll() is not None
    assert retried['result']['canonical_ledger'][:len(gap_day['result']['canonical_ledger'])]==gap_day['result']['canonical_ledger']
    assert post(client,'/shadow-runs/'+run+'/retry',body).status_code==409
    note('explicit_retry_committed')

    # Both simultaneous HTTP requests share one later server instant.
    # Do not mutate the fixture clock independently inside worker threads.
    f['clock'][0]+=timedelta(seconds=1)
    request={'strategy_version':f['strategy']['id'],'trade_date':f['dates'][66]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies=list(pool.map(lambda _:post(client,'/shadow-runs',request),range(2)))
    assert all(r.status_code==200 for r in replies),[r.text for r in replies]
    assert replies[0].json()['id']==replies[1].json()['id']
    assert all(r.json()['fence']==1 and r.json()['status'] in ('RUNNING','COMPLETED') for r in replies)
    assert any(r.json()['status']=='COMPLETED' for r in replies)
    records=client.get('/api/v1/daily-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
    fourth=next(v for v in records if v['id']==replies[0].json()['id'])
    assert fourth['status']=='COMPLETED' and fourth['fence']==1
    note('concurrent_duplicate_day')
    last_recovery={'through_date':f['dates'][67],'reason':'second synthetic missing session'}
    last=post(client,recover_path.removeprefix('/api/v1'),last_recovery)
    assert last.status_code==200,last.text
    last_day=last.json()['items'][0]
    assert last_day['result']['canonical_fills']==fourth['result']['canonical_fills']
    assert last_day['result']['canonical_ledger'][:len(fourth['result']['canonical_ledger'])]==fourth['result']['canonical_ledger']
    note('six_sessions')

    # Old HTTP acknowledgements must remain immutable and must not consume anew.
    assert client.post(retry_path,json=body,headers=retry_headers).json()==retried
    assert client.post(recover_path,json=recovery,headers=recovery_headers).json()==gap.json()
    repeated=post(client,recover_path.removeprefix('/api/v1'),last_recovery)
    assert repeated.status_code==200 and repeated.json()['status']=='NO_MISSING_SESSIONS'
    assert repeated.json()['items']==[]
    assert table_counts(app.state.var_dir)==(6,7,6)
    proof=[]
    with database(app.state.var_dir) as c:
        rows=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall()
        assert len(rows)==6 and len({r['trade_date'] for r in rows})==6
        assert [r['status'] for r in rows]==['COMPLETED','COMPLETED','RECONCILED_MISSING','COMPLETED','COMPLETED','RECONCILED_MISSING']
        assert [r['fence'] for r in rows]==[1,1,1,2,1,1]
        s=runtime.strategy(c,f['strategy']['id'])
        for row in rows:
            inputs.verify_existing(c,s,row)
            payload,envelope=inputs.for_run(c,s,row)
            operation=inputs.operation_of(row)
            function=shadow_engine.advance_shadow if operation=='advance' else shadow_engine.recover_missing_session
            replay=function(**payload)
            persisted=json.loads(row['content'])
            assert inputs.public_result(replay)==persisted['result']
            assert replay['effective_forward_days']==0 and replay['reconciliation']['status']=='EXACT'
            assert persisted['valid_forward_observation'] is False and persisted['real_forward_verified'] is False
            assert payload['session_date']==row['trade_date'] and envelope['fence']==row['fence']
            if operation=='gap':assert replay['actual_decision_at'] is None and replay['new_batch']['rows']==[]
            proof.append({'date':row['trade_date'],'operation':operation,'fence':row['fence'],
                'input_ref':persisted['decision_input_ref'],'payload_sha256':digest(inputs.encode(payload)),
                'replayed_state_sha256':replay['state_sha256'],'exact_public_result':True})
        attempts=c.execute(f'SELECT ref,blob_sha,envelope FROM {inputs.BINDINGS} WHERE run_id=? ORDER BY fence',(run,)).fetchall()
        assert len(attempts)==2 and attempts[0]['blob_sha']==attempts[1]['blob_sha']
        assert inputs.decode(attempts[1]['envelope'])['source_ref']==attempts[0]['ref']
        kinds=dict(c.execute('SELECT kind,count(*) FROM shadow_events GROUP BY kind'))
        assert kinds['DAILY_RUN_COMMITTED']==4 and kinds['GAP_RECOVERY_COMMITTED']==2
        assert kinds['SYNTHETIC_RETRY_AUTHORIZED']==1
        final=s['state']['engine_result'];fills=final['canonical_fills']
        assert fills and len(fills)==len({v['fill_id'] for v in fills})
        assert final['business_date']==f['dates'][67]
        runtime.check_history(c,f['account']['id'])
    review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
    assert review['content']['effective_real_observation_days']==0
    last_report=ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][67]})
    assert client.get('/api/v1/shadow-reports/'+last_report['id']).json()==last_report
    health=client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health')
    assert health.status_code==200 and health.json()['integrity']['status']=='VERIFIED',health.text
    assert health.json()['effective_forward_days']==0 and not health.json()['live_enabled']
    status=client.get('/api/v1/shadow-runs/'+last_day['id']+'/supervisor')
    assert status.status_code==200,status.text
    assert status.json()['anchor']['status']=='RECONCILED_MISSING'
    note('reports_review_supervisor_verified')
    (tmp_path/'journey-summary.json').write_text(json.dumps({'sessions':6,'gaps':2,'explicit_retries':1,
        'concurrent_response_statuses':[r.json()['status'] for r in replies],
        'unique_fills':len(fills),'tables':table_counts(app.state.var_dir),'replayed_inputs':proof,
        'real_forward_days':0,'live_enabled':False,'review_id':review['id'],'report_id':last_report['id'],
        'elapsed_seconds':time.monotonic()-started,'arbitrary_crash_recovery':False},ensure_ascii=False,indent=2)+'\n')
