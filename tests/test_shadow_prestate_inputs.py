"""Synthetic managed API reference archive: no market / Windows validation."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from apps.api import shadow_prestate_inputs as archive, shadow_prestate_compute as prestate
from apps.api import shadow_segmented_result as segments, shadow_compute as compute
from apps.api import shadow_inputs as inputs, shadow_runtime as runtime, shadow_engine as engine
from apps.api import shadow_packed_inputs as shared
from apps.api.core import database,digest
from tests.test_shadow_compute_wire import managed as base
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok,post
from tests.test_shadow_segmented_result import large_fixture_worker
from tests import test_shadow_prestate_compute as prior_tests

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='managed Linux synthetic only')

@pytest.fixture
def managed(base):
    client,app,f=base
    f['config'].update(compute_mode=prestate.MODE,compute_transport='JSON_V1',input_capture=archive.CONTRACT,
        input_lineage='OFF',packed_archive_check='OFF',result_archive_check='OFF',result_storage=segments.CONTRACT)
    f['strategy']=ok(client,'/shadow-strategies',f['config'])
    ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    return base


def test_two_large_results_actual_worker_bytes_reports_restart(managed,monkeypatch,tmp_path):
    client,app,f=managed;large_fixture_worker(monkeypatch)
    full={};calls=[];prepare=prestate.prepare;execute=compute.execute
    def capture(s,row,fence,data,operation,payload,envelope):
        value=prepare(s,row,fence,data,operation,payload,envelope);full[row['id']]=copy.deepcopy(payload);return value
    def compare(operation,payload,binding,started,**kw):
        expected=engine.advance_shadow(**full[binding['run_id']])
        expected['SELF_AUTHORED_OUTPUT_BOUNDARY']=[str(i)+':'+('x'*112000) for i in range(20)]
        expected['state_sha256']=digest({k:v for k,v in expected.items() if k!='state_sha256'})
        result,evidence=execute(operation,payload,binding,started,**kw)
        raw=segments.encode(result);assert raw==segments.encode(expected)
        compact=inputs.encode({'input':{k:v for k,v in payload.items() if k not in prestate.ALIASES},'binding':binding})
        assert len(raw)>inputs.MAX_BYTES and len(compact)<=inputs.MAX_BYTES
        assert evidence['root_exited'] and evidence['pid']!=os.getpid() and not evidence['recovery_allowed']
        assert binding['prestate']['original_call_sha256']==digest(full[binding['run_id']])
        calls.append({'run':binding['run_id'],'result_bytes':len(raw),'result_sha':digest(raw),'compute_bytes':len(compact),'binding':binding})
        return result,evidence
    monkeypatch.setattr(prestate,'prepare',capture);monkeypatch.setattr(compute,'execute',compare)
    first=daily(client,f,62);assert first.status_code==200,first.text
    with ThreadPoolExecutor(max_workers=2) as pool:replies=list(pool.map(lambda _:daily(client,f,63),range(2)))
    assert all(r.status_code==200 for r in replies),[r.text for r in replies]
    assert replies[0].json()==replies[1].json() and len(calls)==2
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id']);cap=shared.shared_capacity(c)
        assert cap['used_bindings']==2 and cap['segmented_result']['records']==2
        assert cap['charged_content_bytes']==cap['prestate_reference']['charged_content_bytes']+cap['segmented_result']['charged_content_bytes']
        for call in calls:
            row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(call['run'],)).fetchone()
            assert digest(segments.encode(segments.load(c,s,row)))==call['result_sha']
            restored,env=archive.for_run(c,s,row)
            assert digest(restored)==digest(full[row['id']])
            assert env['contract']==archive.CONTRACT
        runtime.check_history(c,s['account_id'])
    assert calls[1]['binding']['prestate']['full_parent_sha256']==calls[0]['result_sha']
    body={'strategy_version':s['id'],'period':'DAILY','period_date':f['dates'][63]};key={'Idempotency-Key':str(uuid.uuid4())}
    report=client.post('/api/v1/shadow-reports',json=body,headers=key);assert report.status_code==201,report.text
    assert client.get('/api/v1/shadow-reports/'+report.json()['id']).json()==report.json()
    assert client.post('/api/v1/shadow-reports',json=body,headers=key).json()==report.json()
    assert ok(client,'/shadow-reviews',{'strategy_version':s['id']})['content']['effective_real_observation_days']==0
    client.__exit__(None,None,None);managed.owner.close()
    script='''import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from apps.api.workbench_writer import RuntimeWriter
from apps.api.main import create_app
from apps.api.core import database,digest
from apps.api import shadow_runtime as rt,shadow_segmented_result as seg,shadow_prestate_inputs as ref
from fastapi.testclient import TestClient
with RuntimeWriter(Path(sys.argv[2])):
 app=create_app(Path(sys.argv[2]))
 with TestClient(app) as c:
  c.headers['Authorization']='Bearer '+app.state.tokens['owner']
  expected=json.loads(sys.argv[4]);rows=c.get('/api/v1/daily-runs');assert rows.status_code==200,rows.text
  with database(app.state.var_dir) as db:
   s=rt.strategy(db,sys.argv[3]);rt.check_history(db,s['account_id'])
   for item in expected:
    row=db.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(item['run'],)).fetchone()
    raw=seg.encode(seg.load(db,s,row));assert digest(raw)==item['result_sha'] and len(raw)==item['result_bytes']
    ref.for_run(db,s,row)
  print(json.dumps({'new_process_two_commits':True,'real_days':0}))
'''
    child=subprocess.run([sys.executable,'-I','-B','-c',script,str(Path(__file__).resolve().parents[1]),str(app.state.var_dir),s['id'],json.dumps(calls)],text=True,capture_output=True,timeout=45)
    (tmp_path/'restart.log').write_text(child.stdout+child.stderr);assert child.returncode==0,child.stdout+child.stderr
    (tmp_path/'two-results.json').write_text(json.dumps({'calls':calls,'capacity':cap,'real_days':0,'scope':'SELF_AUTHORED_AUDIT_PADDING_NOT_60_DAY_TRACE'},indent=2))

@pytest.mark.parametrize('fault',['withdraw','pause','fence','binding','kill_before_go','publication'])
def test_actual_worker_faults_preserve_prior_and_unknown_running(managed,monkeypatch,fault,tmp_path):
    # Reuse the original actual worker fault sequence, dispatch its assertions
    # to this new archive; no production guard or execution is mocked away.
    monkeypatch.setattr(prior_tests,'packed',archive)
    prior_tests.test_actual_worker_fault_keeps_unpublished_task_unresolved(managed,monkeypatch,fault,tmp_path)


def test_gap_duplicate_lost_response_and_shared_capacity(managed,monkeypatch,tmp_path):
    monkeypatch.setattr(prior_tests,'packed',archive)
    # Original journey asserts a v4 named capacity field. Use its actual flow
    # here with v7 metering, without adapting API responses to old expectations.
    client,app,f=managed;full={};prepare=prestate.prepare;execute=compute.execute;calls=[]
    def capture(s,row,fence,data,op,payload,envelope):
        full[row['id']]=copy.deepcopy(payload);return prepare(s,row,fence,data,op,payload,envelope)
    def compare(op,payload,binding,started,**kw):
        golden=(engine.advance_shadow if op=='advance' else engine.recover_missing_session)(**full[binding['run_id']])
        value,evidence=execute(op,payload,binding,started,**kw)
        assert segments.encode(golden)==segments.encode(value);calls.append(op);return value,evidence
    monkeypatch.setattr(prestate,'prepare',capture);monkeypatch.setattr(compute,'execute',compare)
    assert daily(client,f,62).status_code==200
    with ThreadPoolExecutor(max_workers=2) as pool:r=list(pool.map(lambda _:daily(client,f,64),range(2)))
    assert all(x.status_code==200 for x in r) and r[0].json()==r[1].json()
    assert calls==['advance','gap','advance']
    checkpoint=runtime.checkpoint_session
    monkeypatch.setattr(runtime,'checkpoint_session',lambda *a:(_ for _ in ()).throw(HTTPException(503,'self authored response loss')))
    lost=daily(client,f,65);assert lost.status_code==409,lost.text
    monkeypatch.setattr(runtime,'checkpoint_session',checkpoint)
    assert daily(client,f,65).status_code==200 and len(calls)==4
    with database(app.state.var_dir) as c:
        cap=shared.shared_capacity(c);runtime.check_history(c,f['account']['id'])
        assert cap['used_bindings']==4 and cap['prestate_reference']['committed_runs']==4
    (tmp_path/'journey.json').write_text(json.dumps({'calls':calls,'capacity':cap},indent=2))


@pytest.mark.parametrize('fault',['missing_block','corrupt_block','foreign_account','wrong_fence','earlier_head'])
def test_result_corruption_keeps_api_reports_closed(managed,monkeypatch,fault):
    from tests import test_shadow_segmented_result as old
    monkeypatch.setattr(old,'packed',archive)
    old.test_stored_corruption_blocks_detail_health_report_cache_and_new_run(managed,fault)


@pytest.mark.parametrize('fault',['projection','foreign_account','foreign_strategy','fence','cycle','uncommitted','earlier','input_stream','input_bomb','input_trailing','ancestor','read_budget','nodes','deadline','reference_budget'])
def test_reference_content_and_resource_fail_closed(managed,monkeypatch,fault):
    import zlib
    from apps.api import shadow_parent_chain as chain
    client,app,f=managed
    first=daily(client,f,62);second=daily(client,f,63)
    assert first.status_code==second.status_code==200
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(second.json()['id'],)).fetchone()
        scope=inputs.scope(runtime.strategy(c,f['strategy']['id']),row,row['fence'])
        key=json.loads(row['content'])['decision_input_ref']
        item=c.execute(f'SELECT d.* FROM {archive.DOCS} d JOIN {archive.BINDINGS} b ON d.account=b.account AND d.sha=b.doc_sha WHERE b.ref=?',(key,)).fetchone()
        doc=inputs.decode(zlib.decompress(item['packed']))
        if fault in ('projection','foreign_account','foreign_strategy','fence','cycle','uncommitted','earlier'):
            mutated=copy.deepcopy(doc)
            if fault=='projection':mutated['input']['previous']['business_date']='2000-01-01'
            elif fault=='foreign_account':mutated['parent']['account_id']='self-authored-foreign'
            elif fault=='foreign_strategy':mutated['parent']['strategy_id']='self-authored-foreign'
            elif fault=='fence':mutated['parent']['fence']+=1
            elif fault=='cycle':mutated['parent']['run_id']=row['id']
            elif fault=='uncommitted':c.execute("UPDATE shadow_daily_runs SET status='RUNNING' WHERE id=?",(first.json()['id'],))
            else:
                # Same valid parent referenced for a later session is disallowed
                # by the worker/chain adjacency check, even with new hashes.
                mutated['input']['session_date']=f['dates'][64]
                mutated['provenance']['trade_date']=f['dates'][64]
            inputs.encode(mutated)  # Well-formed canonical hostile document.
            if fault=='earlier':
                # Isolated semantic validation uses actual valid parent, then
                # prepares a binding with internally recomputed document SHA.
                original_payload=archive._arguments(c,doc)
                original_payload['session_date']=f['dates'][64]
                mutated['provenance']['reserved_input_sha256']=inputs.reserved_hash(original_payload)
                payload=archive._arguments(c,mutated)
                bound=json.loads(row['content']);env={**scope,**mutated['provenance'],'contract':archive.CONTRACT,'payload_sha256':digest(inputs.encode(mutated)),
                    'parent_chain':{'contract':archive.CONTRACT,'parent':mutated['parent']}}
                bound['input_sha256']=inputs.reserved_hash(payload);bound['decision_input_ref']=archive.PREFIX+env['payload_sha256'];env['reserved_input_sha256']=bound['input_sha256']
                fake=dict(row);fake['trade_date']=f['dates'][64]
                with pytest.raises(HTTPException) as failure:prestate.prepare(runtime.strategy(c,f['strategy']['id']),fake,row['fence'],bound,'advance',payload,env)
                assert failure.value.detail['code']=='SHADOW_INPUT_PRESTATE_NEXT_DAY'
            else:
                with pytest.raises(HTTPException):archive._arguments(c,mutated)
            # No mutation of existing production data; the only persisted
            # uncommitted counterexample remains in this disposable test DB.
            return
        if fault in ('read_budget','nodes','deadline'):
            b=chain.Budget()
            if fault=='read_budget':b.bytes=chain.MAX_READ_BYTES
            elif fault=='nodes':b.nodes=chain.MAX_NODES
            else:b.started-=chain.SECONDS+1
            with pytest.raises(HTTPException):archive.read(c,key,scope,budget=b)
            return
        if fault=='reference_budget':
            monkeypatch.setattr(chain,'MAX_REFERENCES',1)
        else:
            target=item
            if fault=='ancestor':target=c.execute(f'SELECT * FROM {archive.DOCS} WHERE sha!=?',(item['sha'],)).fetchone()
            packed_value=b'bad zlib'
            if fault=='input_bomb':packed_value=zlib.compress(b'x'*(inputs.MAX_BYTES+1))
            elif fault=='input_trailing':packed_value=item['packed']+b'extra'
            c.execute(f'DROP TRIGGER {archive.DOCS}_no_update')
            c.execute(f'UPDATE {archive.DOCS} SET packed=? WHERE account=? AND sha=?',(packed_value,target['account'],target['sha']))
            c.execute(archive.DDL[archive.DOCS+'_no_update'])
    # Actual API must reject current or older damaged evidence, no fallback to
    # result_ref / a completed receipt, and no third committed result.
    reply=client.get('/api/v1/daily-runs/'+row['id']);assert reply.status_code==409,reply.text
    assert daily(client,f,64).status_code==409
    with database(app.state.var_dir) as c:assert c.execute(f'SELECT count(*) FROM {segments.RECORDS}').fetchone()[0]==2


def test_old_writers_charge_new_input_and_result_and_permissions(managed,monkeypatch):
    from tests import test_shadow_segmented_result as old
    old.test_old_writers_charge_new_storage_and_new_scope_rejects_incompatible_options(managed,monkeypatch)
    client,_,f=managed
    for change in ({'result_storage':segments.INLINE},{'compute_mode':'SUBPROCESS_SYNTHETIC'}):
        assert post(client,'/shadow-strategies',{**f['config'],**change}).status_code==422


@pytest.mark.parametrize('point',['after_store','after_commit'])
def test_actual_process_exit_atomicity(managed,monkeypatch,tmp_path,point):
    from tests import test_shadow_segmented_result as old
    # Same process-crash/restart script; only replace its archive import to
    # inspect the new real table. The actual independent processes still run.
    run=subprocess.run
    def adapt(argv,*a,**kw):
        argv=list(argv)
        if '-c' in argv:
            i=argv.index('-c')+1
            argv[i]=argv[i].replace('shadow_unique_packed as packed','shadow_prestate_inputs as packed')
        return run(argv,*a,**kw)
    monkeypatch.setattr(subprocess,'run',adapt)
    old.test_process_exit_atomicity_and_new_process_read_or_refusal(managed,tmp_path,point)


@pytest.mark.parametrize('kind',['bytes','nodes','depth'])
def test_compact_document_budget_rolls_back_reservation(managed,monkeypatch,kind):
    client,app,f=managed;store=archive.store
    def oversized(c,doc):
        value='x'*inputs.MAX_BYTES
        if kind=='nodes':value=[0]*inputs.MAX_NODES
        if kind=='depth':
            value=0
            for _ in range(inputs.MAX_DEPTH+1):value=[value]
        altered=copy.deepcopy(doc);altered['input']['new_rows'][0]['SELF_AUTHORED_BOUNDARY']=value
        return store(c,altered)
    monkeypatch.setattr(archive,'store',oversized)
    monkeypatch.setattr(compute,'execute',lambda *a,**kw:pytest.fail('no worker for overbudget reservation'))
    with database(app.state.var_dir) as c:before=shared.shared_capacity(c)
    reply=daily(client,f,62)
    assert reply.status_code==409 and reply.json()['error']['code']=='SHADOW_INPUT_BUDGET',reply.text
    with database(app.state.var_dir) as c:
        assert shared.shared_capacity(c)==before
        assert c.execute(f'SELECT count(*) FROM {archive.BINDINGS}').fetchone()[0]==0
        assert c.execute(f'SELECT count(*) FROM {segments.RECORDS}').fetchone()[0]==0
