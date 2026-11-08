"""Managed synthetic unique input -> actual API, original engine and ledger."""
from concurrent.futures import ThreadPoolExecutor
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import pytest
from fastapi import HTTPException
from apps.api import shadow_unique_inputs as unique, shadow_inputs as inputs, shadow_packed_inputs as packed
from apps.api import shadow_runtime as runtime, shadow_engine as engine
from apps.api.core import database, digest
from tests.test_shadow_compute_wire import managed as base
from tests.test_shadow_runtime import daily, prepare_shadow
from tests.test_portfolio_research import ok, post

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='managed Linux synthetic unique inputs')


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def opt(client,f):
    f['config'].update(input_capture=unique.CONTRACT,compute_mode='IN_PROCESS',compute_transport='JSON_V1',input_lineage='OFF')
    f['strategy']=ok(client,'/shadow-strategies',f['config'])
    ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    return f


@pytest.fixture
def managed(base):
    client,app,f=base; opt(client,f); return base


def counts(app):
    with database(app.state.var_dir) as c:
        return tuple(c.execute(f'SELECT count(*) FROM {name}').fetchone()[0] for name in (unique.BINDINGS,unique.COMMITS))


def test_actual_api_gap_concurrency_reports_and_export(managed,monkeypatch,tmp_path):
    client,app,f=managed; saved=[]; consumed=[]; original=inputs.freeze; compute=engine.advance_shadow
    def frozen(c,s,row,fence,data,payload,**kw):
        saved.append(canonical(payload));ref=original(c,s,row,fence,data,payload,**kw)
        if 'new_rows' in payload: payload['new_rows'][0]['close']='9999.00'
        return ref
    def checked(**kw):
        consumed.append(canonical(kw));result=compute(**kw)
        assert canonical(result)==canonical(compute(**copy.deepcopy(kw)))
        return result
    with monkeypatch.context() as patch:
        patch.setattr(inputs,'freeze',frozen);patch.setattr(engine,'advance_shadow',checked)
        assert daily(client,f,62).status_code==200
        with ThreadPoolExecutor(max_workers=2) as pool: replies=list(pool.map(lambda _:daily(client,f,64),range(2)))
    assert all(r.status_code==200 for r in replies),[r.text for r in replies]
    assert replies[0].json()==replies[1].json() and counts(app)==(3,3)
    assert consumed==[saved[0],saved[2]]
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id']);rows=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall()
        for row,raw in zip(rows,saved):
            payload,envelope=inputs.for_run(c,s,row);assert canonical(payload)==raw
            ref=json.loads(row['content'])['decision_input_ref'];assert ref.startswith(unique.PREFIX)
            for field in ('account_id','strategy_id','run_id','fence','operation'):
                wrong=inputs.scope(s,row,row['fence'],inputs.operation_of(row));wrong[field]=99 if field=='fence' else 'wrong'
                with pytest.raises(HTTPException):unique.read(c,ref,wrong)
            with pytest.raises(HTTPException):inputs.read(c,ref,inputs.scope(s,row,row['fence']))
        quota=packed.shared_capacity(c);assert quota['used_bindings']==3 and quota['unique_v1']['committed_runs']==3
        assert quota['unique_v1']['reserved_receipt_bytes']==quota['unique_v1']['stored_receipt_bytes']
        runtime.check_history(c,s['account_id'])
    reports=[]
    for path,body in [('/shadow-reports',{'strategy_version':s['id'],'period':'DAILY','period_date':f['dates'][64]}),('/shadow-reviews',{'strategy_version':s['id']})]:
        key={'Idempotency-Key':str(uuid.uuid4())};r=client.post('/api/v1'+path,json=body,headers=key);assert r.status_code==201,r.text
        assert r.json()['content']['frozen_input_contract']==unique.CONTRACT
        assert client.post('/api/v1'+path,json=body,headers=key).json()==r.json()
        reports.append(r.json())
    assert reports[-1]['content']['effective_real_observation_days']==0
    from apps.api.paper_recovery_bundle import export_bundle,replay_bundle
    ok(client,'/shadow-accounts/'+f['account']['id']+'/pause',{'reason':'自制合成账本导出核验'})
    bundle=export_bundle(app.state.var_dir,s['id']);replay=replay_bundle(bundle,expected_sha256=bundle['bundle_sha256'])
    assert replay['status']=='EXACT' and replay['effective_real_observation_days']==0
    (tmp_path/'journey.json').write_text(json.dumps({'quota':quota,'real_days':0,'commits':3,'export_replay':replay['status']},indent=2))


def test_new_mode_permissions_platform_and_no_account_downgrade(managed,client,app,monkeypatch):
    c,a,f=managed
    for role in ('viewer','researcher','library_worker','evaluator'):
        assert post(c,'/shadow-strategies',f['config'],a,role).status_code==403
    for extra in ({'compute_mode':'SESSION_SYNTHETIC'},{'compute_mode':'SUBPROCESS_SYNTHETIC'},
                  {'compute_transport':'FROZEN_PACKED_WIRE_V1'},{'input_lineage':'COMMITTED_PARENT_V1'},{'packed_archive_check':'DUAL_WRITE_V1'}):
        assert post(c,'/shadow-strategies',{**f['config'],**extra}).status_code==422
    with monkeypatch.context() as patch:
        from types import SimpleNamespace
        patch.setattr(unique,'sys',SimpleNamespace(platform='win32'))
        assert post(c,'/shadow-strategies',f['config']).status_code==409
    other=prepare_shadow(client,app,monkeypatch)
    denied=post(client,'/shadow-strategies',{**other['config'],'input_capture':unique.CONTRACT})
    assert denied.status_code==409 and denied.json()['error']['code']=='SHADOW_INPUT_MANAGED_BACKFILL_REQUIRED'
    assert daily(c,f,62).status_code==200
    for contract in ('NONE',inputs.CONTRACT,packed.CONTRACT,unique.CONTRACT):
        r=post(c,'/shadow-strategies',{**f['config'],'input_capture':contract})
        assert r.status_code==409 and r.json()['error']['code']=='SHADOW_INPUT_UNIQUE_NEW_ACCOUNT_REQUIRED'


@pytest.mark.parametrize('phase',['reservation','publication','byte_budget','response_loss','oversize_result'])
def test_atomic_faults_charge_failed_attempts_and_keep_retries_explicit(managed,monkeypatch,phase,tmp_path):
    client,app,f=managed;assert daily(client,f,62).status_code==200
    with database(app.state.var_dir) as c:before=runtime.strategy(c,f['strategy']['id'])['state']
    with monkeypatch.context() as patch:
        if phase in ('reservation','publication'):
            name='store' if phase=='reservation' else 'commit';original=getattr(unique,name)
            def bad(*a):original(*a);raise OSError('self-authored rollback')
            patch.setattr(unique,name,bad)
        elif phase=='byte_budget':patch.setattr(unique,'MAX_STORED_BYTES',1)
        elif phase=='response_loss':patch.setattr(runtime,'checkpoint_session',lambda *a:(_ for _ in ()).throw(OSError('lost response')))
        else:
            original=engine.advance_shadow
            def huge(**kw):
                result=original(**kw);result['self_authored_padding']='x'*inputs.MAX_BYTES
                result['state_sha256']=digest({k:v for k,v in result.items() if k!='state_sha256'});return result
            patch.setattr(engine,'advance_shadow',huge)
        r=daily(client,f,63);assert r.status_code in (409,500),r.text
        (tmp_path/'original-fault.json').write_text(json.dumps(r.json(),indent=2))
    failed_attempt=phase in ('publication','oversize_result')
    assert counts(app)==((2,2) if phase=='response_loss' else (2,1) if failed_attempt else (1,1))
    with database(app.state.var_dir) as c:
        if phase!='response_loss':assert runtime.strategy(c,f['strategy']['id'])['state']==before
        runtime.check_history(c,f['account']['id'])
    done=daily(client,f,63);assert done.status_code==200,done.text
    assert done.json()['fence']==(2 if failed_attempt else 1)
    assert counts(app)==((3,2) if failed_attempt else (2,2))


@pytest.mark.parametrize('contract',[inputs.CONTRACT,packed.CONTRACT])
def test_old_and_new_compete_for_same_last_byte_and_reserved_plans(managed,monkeypatch,contract):
    client,app,f=managed;a=ok(client,'/shadow-accounts',{'name':'isolated other contract','mode':'BACKFILL','initial_cash':'100000'})
    body={**f['config'],'account_id':a['id'],'input_capture':contract}
    with monkeypatch.context() as patch:
        patch.setattr(unique,'MAX_BINDINGS',11)
        assert post(client,'/shadow-strategies',body).json()['error']['code']=='SHADOW_INPUT_SHARED_PLAN_BUDGET'
    other=ok(client,'/shadow-strategies',body);ok(client,'/shadow-observations',{'strategy_version':other['id'],'snapshot_id':f['data']['id']})
    ids=[f['strategy']['id'],other['id']];measured={};original=inputs.freeze
    def measure(c,s,*a,**kw):
        ref=original(c,s,*a,**kw);measured[s['id']]=packed.shared_capacity(c)['charged_content_bytes'];raise OSError('bounded trial rollback')
    with monkeypatch.context() as patch:
        patch.setattr(inputs,'freeze',measure)
        for sid in ids:assert post(client,'/shadow-runs',{'strategy_version':sid,'trade_date':f['dates'][62]}).status_code==500
    assert counts(app)==(0,0) and len(measured)==2
    with monkeypatch.context() as patch:
        patch.setattr(unique,'MAX_STORED_BYTES',max(measured.values()))
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies=list(pool.map(lambda sid:post(client,'/shadow-runs',{'strategy_version':sid,'trade_date':f['dates'][62]}),ids))
    assert sorted(r.status_code for r in replies)==[200,409],[r.text for r in replies]
    with database(app.state.var_dir) as c:
        quota=packed.shared_capacity(c);assert quota['used_bindings']==1 and quota['pending_first_attempts']==11


def test_current_source_withdrawal_at_publication_rejects(managed,monkeypatch):
    client,app,f=managed;assert daily(client,f,62).status_code==200
    original=engine.advance_shadow
    def withdrawn(**kw):
        result=original(**kw)
        from types import SimpleNamespace
        from apps.api.data import get_dataset_manifest
        from apps.api.data_withdrawals import withdraw,Withdrawal
        meta=get_dataset_manifest(app.state.var_dir,f['data']['id'])
        withdraw(f['data']['id'],Withdrawal(expected_sha256=meta['sha256'],reason='self-authored withdrawal'),SimpleNamespace(app=app,state=SimpleNamespace(actor='owner')))
        return result
    monkeypatch.setattr(engine,'advance_shadow',withdrawn)
    assert daily(client,f,63).status_code==409 and counts(app)==(2,1)
    assert daily(client,f,63).status_code==409 and counts(app)==(2,1)


@pytest.mark.parametrize('fault',['document','receipt','parent_state','parent_scope','mapping'])
def test_changed_persistent_evidence_blocks_cached_runs_and_reports(managed,fault):
    client,app,f=managed;assert daily(client,f,62).status_code==200;assert daily(client,f,63).status_code==200
    report=ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][63]})
    with database(app.state.var_dir) as c:
        rows=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall();row=rows[0] if fault in ('document','receipt') else rows[1]
        data=json.loads(row['content']);ref=data['decision_input_ref']
        if fault=='receipt':
            table=unique.COMMITS;trigger=table+'_no_update';c.execute('DROP TRIGGER '+trigger)
            c.execute(f'UPDATE {table} SET content=? WHERE run_id=?',(b'{}',row['id']));c.execute(unique.DDL[trigger])
        else:
            binding=c.execute(f'SELECT * FROM {unique.BINDINGS} WHERE ref=?',(ref,)).fetchone()
            raw=c.execute(f'SELECT content FROM {unique.DOCS} WHERE account=? AND sha=?',(binding['account'],binding['doc_sha'])).fetchone()[0]
            doc=json.loads(raw)
            if fault=='document':raw=b'{}'
            else:
                if fault=='parent_state':doc['input']['previous']['accepted_rows'][0]['close']='999'
                elif fault=='parent_scope':doc['parent']['account_id']='foreign'
                else:doc['mapping']='foreign'
                raw=inputs.encode(doc)
            # Deliberate corruption of this NEW test database only; restore DDL.
            trigger=unique.DOCS+'_no_update';c.execute('DROP TRIGGER '+trigger)
            c.execute(f'UPDATE {unique.DOCS} SET content=? WHERE account=? AND sha=?',(raw,binding['account'],binding['doc_sha']));c.execute(unique.DDL[trigger])
    assert client.get('/api/v1/daily-runs/'+row['id']).status_code==409
    assert client.get('/api/v1/shadow-reports/'+report['id']).status_code==409
    assert daily(client,f,64).status_code==409 and counts(app)==(2,2)


@pytest.mark.parametrize('abrupt',[False,True])
def test_new_process_continuation_or_unknown_refusal(managed,tmp_path,abrupt):
    client,app,f=managed;assert daily(client,f,62).status_code==200
    client.__exit__(None,None,None);managed.owner.close()
    code='''import sys,os,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from apps.api.workbench_writer import RuntimeWriter
from apps.api.main import create_app
from apps.api import shadow_engine,shadow_runtime,shadow_unique_inputs,shadow_inputs
from apps.api.core import database
from fastapi.testclient import TestClient
var=Path(sys.argv[2]);mode=sys.argv[5]
with RuntimeWriter(var):
 app=create_app(var)
 with TestClient(app) as c:
  c.headers['Authorization']='Bearer '+app.state.tokens['owner']
  if mode=='crash':shadow_engine.advance_shadow=lambda **kw:os._exit(73)
  r=c.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[3],'trade_date':sys.argv[4]},headers={'Idempotency-Key':'unique-new-process-'+mode})
  assert r.status_code==200,r.text
  if mode=='unknown':
   assert r.json()['status']=='RUNNING'
   denied=c.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[3],'trade_date':sys.argv[6]},headers={'Idempotency-Key':'unique-next-day'})
   assert denied.status_code==409,denied.text
   preview=c.get('/api/v1/shadow-runs/'+r.json()['id']+'/recovery-preview')
   assert preview.status_code==409 or preview.json().get('status')!='READY_FOR_EXPLICIT_RETRY'
  else:assert r.json()['status']=='COMPLETED' and r.json()['result']['effective_forward_days']==0
  with database(var) as db:
   assert db.execute('SELECT count(*) FROM shadow_unique_bindings_v1').fetchone()[0]==2
   assert db.execute('SELECT count(*) FROM shadow_unique_commits_v1').fetchone()[0]==(1 if mode=='unknown' else 2)
   shadow_runtime.check_history(db,shadow_runtime.strategy(db,sys.argv[3])['account_id'])
  print('UNIQUE_NORMAL_CONTINUATION' if mode=='continue' else 'UNIQUE_UNKNOWN_REMAINS_BLOCKED')
'''
    args=[sys.executable,'-I','-B','-c',code,str(Path(__file__).resolve().parents[1]),str(app.state.var_dir),f['strategy']['id'],f['dates'][63]]
    if abrupt:
        crashed=subprocess.run(args+['crash',f['dates'][64]],capture_output=True,text=True,timeout=30)
        (tmp_path/'crash.log').write_text(crashed.stdout+crashed.stderr);assert crashed.returncode==73,crashed.stderr
    r=subprocess.run(args+['unknown' if abrupt else 'continue',f['dates'][64]],capture_output=True,text=True,timeout=30)
    (tmp_path/'restart.log').write_text(r.stdout+r.stderr);assert r.returncode==0,r.stdout+r.stderr


def test_large_document_actual_api_reports_and_first_day_refusal(base,monkeypatch,tmp_path):
    client,app,unused=base
    path=Path(__file__).resolve().parents[1]/'docs/continuation/packed-input-scale-20261108/measure_scale.py'
    spec=importlib.util.spec_from_file_location('unique_api_scale',path);scale=importlib.util.module_from_spec(spec);spec.loader.exec_module(scale)
    from tests import test_walkforward_portfolio_research as prep
    original=prep.demo_payload
    with monkeypatch.context() as patch:
        patch.setattr(prep,'demo_payload',lambda:scale.generated(original,3,500,True))
        f=prepare_shadow(client,app,patch)
    monkeypatch.setattr(runtime,'clock',lambda:f['clock'][0])
    with database(app.state.var_dir) as c:
        policy=copy.deepcopy(runtime.strategy(c,f['strategy']['id'])['content']['policy'])
    policy.update(id='unique-large-top-one',top_n=1,max_weight='1',cash_buffer='0.1')
    policy=ok(client,'/portfolio-policies',policy)
    f['config'].update(policy_id=policy['id'],daily_schedule={**f['config']['daily_schedule'],
        'start_date':f['dates'][500],'end_date':f['dates'][502],'max_sessions':3})
    opt(client,f);measurements=[];actual=engine.advance_shadow;original_freeze=inputs.freeze;reserved=[]
    def capture(c,s,row,fence,data,payload,**kw):
        reserved.append(canonical(payload))
        return original_freeze(c,s,row,fence,data,payload,**kw)
    def checked(**kw):
        old=canonical(kw);refused=False
        original_payload=reserved.pop(0)
        assert old==original_payload  # Pre-reservation arguments, not a copy of the loaded view.
        try:inputs.encode(kw)
        except HTTPException as exc:assert exc.detail['code']=='SHADOW_INPUT_BUDGET';refused=True
        result=actual(**kw);golden=actual(**json.loads(original_payload));assert canonical(result)==canonical(golden)
        measurements.append({'old_input_bytes':len(old),'old_encoder_refused':refused,'pre_reservation_arguments_exact':True,
            'full_result_equal':True,'result_bytes':len(inputs.encode(result))})
        return result
    with monkeypatch.context() as patch:
        patch.setattr(engine,'advance_shadow',checked);patch.setattr(inputs,'freeze',capture)
        for n in range(500,503):
            r=daily(client,f,n);assert r.status_code==200,r.text
    assert len(measurements)==3 and all(x['old_encoder_refused'] for x in measurements[1:])
    with database(app.state.var_dir) as c:
        rows=c.execute(f'SELECT d.content FROM {unique.BINDINGS} b JOIN {unique.DOCS} d ON d.account=b.account AND d.sha=b.doc_sha JOIN shadow_daily_runs r ON r.id=b.run_id WHERE r.strategy_id=? ORDER BY r.trade_date',(f['strategy']['id'],)).fetchall()
        for value,row in zip(measurements,rows):
            value['stored_document_bytes']=len(row[0]);assert len(row[0])<=inputs.MAX_BYTES
        runtime.check_history(c,f['account']['id']);quota=packed.shared_capacity(c)
    report=ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][502]})
    assert client.get('/api/v1/shadow-reports/'+report['id']).json()==report
    with monkeypatch.context() as patch:
        patch.setattr(prep,'demo_payload',lambda:scale.generated(original,12,252,True));g=prepare_shadow(client,app,patch)
    monkeypatch.setattr(runtime,'clock',lambda:g['clock'][0])
    g['config'].update(daily_schedule={**g['config']['daily_schedule'],'start_date':g['dates'][252],'end_date':g['dates'][253],'max_sessions':2})
    opt(client,g)
    before=counts(app)
    with monkeypatch.context() as patch:
        patch.setattr(engine,'advance_shadow',lambda **kw:pytest.fail('oversize unique first input must not compute'))
        denied=daily(client,g,252)
    assert denied.status_code==409 and denied.json()['error']['code']=='SHADOW_INPUT_BUDGET',denied.text
    assert counts(app)==before
    (tmp_path/'large-api.json').write_text(json.dumps({'sessions':measurements,'quota':quota,'12_symbol_first_day':'REJECTED','real_days':0},indent=2))


def test_coherently_rehashed_wrong_parent_or_mapping_still_rejects(managed):
    client,app,f=managed
    assert daily(client,f,62).status_code==200 and daily(client,f,63).status_code==200
    # Rehash and rebind only this new synthetic DB, inside rolled-back savepoints.
    # Passing local hashes does not authenticate a parent's account/state/date.
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id'])
        row=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date DESC LIMIT 1').fetchone()
        original_data=json.loads(row['content']);old_ref=original_data['decision_input_ref']
        original=json.loads(c.execute(f'SELECT d.content FROM {unique.BINDINGS} b JOIN {unique.DOCS} d ON d.account=b.account AND d.sha=b.doc_sha WHERE b.ref=?',(old_ref,)).fetchone()[0])
        faults={'account':'UNIQUE_PARENT_IDENTITY','fence':'UNIQUE_PARENT_IDENTITY','date':'UNIQUE_PARENT_DATE_OR_CYCLE',
                'cycle':'UNIQUE_PARENT_DATE_OR_CYCLE','state':'PARENT_STATE_BINDING','mapping':'UNIQUE_CONTRACT','missing':'UNIQUE_DOCUMENT'}
        for fault,code in faults.items():
            c.execute('SAVEPOINT hostile_fixture');c.execute('PRAGMA defer_foreign_keys=ON')
            try:
                doc=copy.deepcopy(original);data=copy.deepcopy(original_data)
                if fault=='account':doc['parent']['account_id']='foreign'
                elif fault=='fence':doc['parent']['fence']+=1
                elif fault=='date':doc['parent']['trade_date']=f['dates'][60]
                elif fault=='cycle':doc['parent']['run_id']=row['id']
                elif fault=='mapping':doc['mapping']='foreign'
                elif fault=='missing':doc.pop('provenance')
                else:
                    previous=doc['input']['previous'];previous['accepted_rows'][0]['close']='999'
                    previous['state_sha256']=digest({k:v for k,v in previous.items() if k!='state_sha256'})
                    payload={**doc['input'],**{k:previous[k] for k in ('accepted_rows','accepted_batches')}}
                    doc['provenance']['reserved_input_sha256']=data['input_sha256']=inputs.reserved_hash(payload)
                raw=inputs.encode(doc);sha=digest(raw);ref=unique.PREFIX+sha
                c.execute(f'INSERT INTO {unique.DOCS} VALUES(?,?,?)',(s['account_id'],sha,raw))
                for table in (unique.BINDINGS,unique.COMMITS):c.execute('DROP TRIGGER '+table+'_no_update')
                c.execute(f'UPDATE {unique.BINDINGS} SET ref=?,doc_sha=? WHERE ref=?',(ref,sha,old_ref))
                c.execute(f'UPDATE {unique.COMMITS} SET ref=?,content=? WHERE run_id=?',(ref,unique.receipt(row['id'],ref,digest(data['result'])),row['id']))
                for table in (unique.BINDINGS,unique.COMMITS):c.execute(unique.DDL[table+'_no_update'])
                data['decision_input_ref']=ref;c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(data),row['id']))
                if fault not in ('mapping','missing'):
                    unique.read(c,ref,inputs.scope(s,row,row['fence']))  # Valid raw hash/binding/reservation.
                with pytest.raises(HTTPException) as rejected:inputs.for_run(c,s,row)
                assert rejected.value.detail['code']=='SHADOW_INPUT_'+code
            finally:c.execute('ROLLBACK TO hostile_fixture');c.execute('RELEASE hostile_fixture')
    assert client.get('/api/v1/daily-runs/'+row['id']).status_code==200


def test_parent_budgets_and_incomplete_schema_refuse_before_compute(managed,monkeypatch):
    client,app,f=managed;assert daily(client,f,62).status_code==200 and daily(client,f,63).status_code==200
    from apps.api import shadow_parent_chain as chain
    for budget in ('MAX_NODES','MAX_READ_BYTES','MAX_REFERENCES','SECONDS'):
        with monkeypatch.context() as patch:
            patch.setattr(chain,budget,-1 if budget=='SECONDS' else 1)
            patch.setattr(engine,'advance_shadow',lambda **kw:pytest.fail('budget must block calculation'))
            rejected=daily(client,f,64)
            assert rejected.status_code==409 and 'PARENT_' in rejected.json()['error']['code'],rejected.text
        assert counts(app)==(2,2)
    with database(app.state.var_dir) as c:
        c.execute('DROP TRIGGER '+unique.DOCS+'_no_update')
    for r in (client.get('/api/v1/shadow-input-capacity'),daily(client,f,64),post(client,'/shadow-strategies',f['config'])):
        assert r.status_code==409
    with database(app.state.var_dir) as c:
        assert not c.execute('SELECT 1 FROM sqlite_master WHERE name=?',(unique.DOCS+'_no_update',)).fetchone()
