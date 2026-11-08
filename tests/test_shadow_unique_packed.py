"""Actual managed synthetic API/engine/ledger; no external data or transactions."""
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
from apps.api import shadow_unique_packed as compressed, shadow_unique_inputs as unique
from apps.api import shadow_inputs as inputs, shadow_packed_inputs as packed, shadow_runtime as runtime, shadow_engine as engine
from apps.api.core import database, digest
from tests.test_shadow_compute_wire import managed as base
from tests.test_shadow_runtime import daily, prepare_shadow
from tests.test_portfolio_research import ok, post

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='managed Linux synthetic only')


def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def opt(client,f):
    f['config'].update(input_capture=compressed.CONTRACT,compute_mode='IN_PROCESS',compute_transport='JSON_V1',input_lineage='OFF',packed_archive_check='OFF')
    f['strategy']=ok(client,'/shadow-strategies',f['config'])
    ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})


@pytest.fixture
def managed(base):
    client,app,f=base;opt(client,f);return base


def counts(app):
    with database(app.state.var_dir) as c:
        return tuple(c.execute(f'SELECT count(*) FROM {n}').fetchone()[0] for n in (compressed.BINDINGS,compressed.COMMITS))


def test_block_memo_scope_limits_and_changed_bytes(monkeypatch):
    codec=compressed.codec;account='self-authored-account';connection=object()
    _,blocks=codec.prepare(account,inputs.encode({'synthetic':'x'*2048}),contract=compressed.CONTRACT)
    key,(meta,body)=next(iter(blocks.items()));original=codec.unpack;calls=[]
    def counted(*a,**kw):calls.append(a[1]);return original(*a,**kw)
    monkeypatch.setattr(codec,'unpack',counted)
    budget=compressed._BlockReadBudget(connection)
    raw=budget.decode_block(connection,account,key,meta,body)
    assert budget.decode_block(connection,account,key,meta,body)==raw and len(calls)==1
    assert budget.body_bytes==len(meta)+len(body)+len(raw)
    for bad_meta,bad_body in ((b'['+meta[1:],body),(meta,bytes([body[0]^1])+body[1:])):
        with pytest.raises(HTTPException):budget.decode_block(connection,account,key,bad_meta,bad_body)
    with pytest.raises(HTTPException):budget.decode_block(connection,'foreign',key,meta,body)
    assert budget.decode_block(object(),account,key,meta,body)==raw
    previous=len(calls)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(lambda _:budget.decode_block(connection,account,key,meta,body),range(2)))==[raw,raw]
    assert len(calls)==previous+2 # Shared objects in another thread never hit.
    budget.pid-=1;previous=len(calls)
    assert budget.decode_block(connection,account,key,meta,body)==raw and len(calls)==previous+1
    budget.close();assert budget.closed and budget.connection is None and not budget.blocks and budget.body_bytes==0
    previous=len(calls);assert budget.decode_block(connection,account,key,meta,body)==raw and len(calls)==previous+1
    for cap,value in (('MEMO_BLOCKS',0),('MEMO_BODY_BYTES',len(meta)+len(body)+len(raw)-1)):
        with monkeypatch.context() as patch:
            patch.setattr(compressed,cap,value);limited=compressed._BlockReadBudget(connection);previous=len(calls)
            for _ in range(2):assert limited.decode_block(connection,account,key,meta,body)==raw
            assert len(calls)==previous+2 and not limited.blocks and limited.body_bytes==0
            limited.close()


def test_chain_memo_fresh_reads_cleanup_nested_calls_and_hit_deadline(managed,monkeypatch):
    from apps.api import shadow_parent_chain as chain
    client,app,f=managed
    assert daily(client,f,62).status_code==200
    assert daily(client,f,63).status_code==200
    made=[];initialize=compressed._BlockReadBudget.__init__
    def capture(self,c):initialize(self,c);made.append(self)
    monkeypatch.setattr(compressed._BlockReadBudget,'__init__',capture)
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id']);rows=c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date',(s['id'],)).fetchall();row=rows[-1]
        first=compressed.for_run(c,s,row);second=compressed.for_run(c,s,row)
        assert canonical(first)==canonical(second) and len(made)==2 and made[0] is not made[1]
        assert all(b.closed and not b.blocks and b.connection is None for b in made)
        original=compressed.read_document;nested=[]
        def nest(*a,**kw):
            if not nested:
                nested.append(True);assert canonical(compressed.for_run(c,s,row))==canonical(first)
            return original(*a,**kw)
        with monkeypatch.context() as patch:
            patch.setattr(compressed,'read_document',nest)
            assert canonical(compressed.for_run(c,s,row))==canonical(first)
        assert all(b.closed and not b.blocks for b in made)
        # Alter a cached block after the child was read. The ancestor must read
        # the current DB bytes and fail even though the block SHA is unchanged.
        parent_ref=json.loads(rows[0]['content'])['decision_input_ref']
        account,recipe=c.execute(f'SELECT b.account,r.content FROM {compressed.BINDINGS} b JOIN {compressed.RECIPES} r ON r.account=b.account AND r.sha=b.recipe_sha WHERE b.ref=?',(parent_ref,)).fetchone()
        codec=compressed.codec;count=codec.HEADER.unpack_from(recipe)[3]
        parent_keys={codec.REF.unpack_from(recipe,codec.HEADER.size+i*codec.REF.size)[0].hex() for i in range(count)}
        for field in ('meta','packed'):
            altered=[];c.execute('SAVEPOINT memo_damage')
            def change(*a,**kw):
                value=original(*a,**kw)
                if not altered:
                    budget=kw['budget'];key=next(k for a,k in budget.blocks if a==account and k in parent_keys)
                    before=c.execute(f'SELECT {field} FROM {compressed.BLOCKS} WHERE account=? AND sha=?',(account,key)).fetchone()[0]
                    c.execute('DROP TRIGGER '+compressed.BLOCKS+'_no_update')
                    c.execute(f'UPDATE {compressed.BLOCKS} SET {field}=? WHERE account=? AND sha=?',(bytes([before[0]^1])+before[1:],account,key))
                    c.execute(compressed.DDL[compressed.BLOCKS+'_no_update']);altered.append(key)
                return value
            with monkeypatch.context() as patch:
                patch.setattr(compressed,'read_document',change)
                with pytest.raises(HTTPException):compressed.for_run(c,s,row)
            assert altered and made[-1].closed and not made[-1].blocks
            c.execute('ROLLBACK TO memo_damage');c.execute('RELEASE memo_damage')
            assert canonical(compressed.for_run(c,s,row))==canonical(first)
        # Budget and time checks are still executed when decoding hits a memo.
        scope=inputs.scope(s,row,row['fence']);ref=json.loads(row['content'])['decision_input_ref'];budget=compressed._BlockReadBudget(c)
        try:
            original(c,ref,scope,budget=budget);assert budget.blocks
            prior_bytes=budget.bytes
            with monkeypatch.context() as patch:
                patch.setattr(chain,'MAX_READ_BYTES',prior_bytes)
                with pytest.raises(HTTPException) as denied:original(c,ref,scope,budget=budget)
                assert denied.value.detail['code']=='SHADOW_INPUT_PARENT_BUDGET'
            ticks=[budget.started];decode=compressed._BlockReadBudget.decode_block;hits=[]
            def expire(self,connection,account,key,meta,body):
                cached=self.blocks.get((account,key));value=decode(self,connection,account,key,meta,body)
                if cached is not None and (meta,body)==cached[:2]:hits.append(key);ticks[0]=self.started+chain.SECONDS+1
                return value
            with monkeypatch.context() as patch:
                patch.setattr(chain.time,'monotonic',lambda:ticks[0]);patch.setattr(compressed._BlockReadBudget,'decode_block',expire)
                with pytest.raises(HTTPException) as denied:original(c,ref,scope,budget=budget)
                assert hits and denied.value.detail['code']=='SHADOW_INPUT_PARENT_TIME_BUDGET'
        finally:budget.close()


def test_batched_reads_preserve_reference_budget_and_reject_changes(managed,monkeypatch):
    from apps.api import shadow_parent_chain as chain
    codec=compressed.codec
    client,app,f=managed
    # An explicit self-authored annotation produces repeated blocks without
    # changing any economic input, account, source or result-reservation hash.
    store=compressed.store
    def padded(c,doc):
        doc=copy.deepcopy(doc);doc['provenance']['scope_notice']+='x'*131072
        return store(c,doc)
    with monkeypatch.context() as patch:
        patch.setattr(compressed,'store',padded)
        response=daily(client,f,62);assert response.status_code==200,response.text
    value=response.json();ref=value['decision_input_ref']
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id']);row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(value['id'],)).fetchone()
        scope=inputs.scope(s,row,row['fence']);raw,doc=compressed.read_document(c,ref,scope)
        binding=c.execute(f'SELECT * FROM {compressed.BINDINGS} WHERE ref=?',(ref,)).fetchone()
        meta,recipe=c.execute(f'SELECT meta,content FROM {compressed.RECIPES} WHERE account=? AND sha=?',(binding['account'],binding['recipe_sha'])).fetchone()
        _,size,_,count=codec.HEADER.unpack_from(recipe)
        refs=[codec.REF.unpack_from(recipe,codec.HEADER.size+i*codec.REF.size)[0].hex() for i in range(count)]
        assert len(set(refs))<len(refs)
        header_charge=size+len(meta)+len(recipe)+len(binding['envelope'])
        expected=header_charge+sum(sum(c.execute(f'SELECT length(meta),length(packed) FROM {compressed.BLOCKS} WHERE account=? AND sha=?',(binding['account'],key)).fetchone()) for key in refs)
        class Reads:
            def __init__(self,fault=None):self.fault=fault;self.bodies=0;self.max_keys=0
            def __getattr__(self,name):return getattr(c,name)
            def execute(self,sql,parameters=()):
                if sql.startswith('SELECT sha,meta,packed'):
                    self.bodies+=1;self.max_keys=max(self.max_keys,len(parameters)-1)
                    if self.fault and self.bodies==1:
                        key=parameters[1];account=parameters[0]
                        if self.fault in ('changed_length','same_size_damage','foreign_account','text_meta'):
                            c.execute('DROP TRIGGER '+compressed.BLOCKS+'_no_update')
                            if self.fault=='changed_length':c.execute(f'UPDATE {compressed.BLOCKS} SET meta=? WHERE account=? AND sha=?',(b'{}',account,key))
                            elif self.fault=='foreign_account':c.execute(f'UPDATE {compressed.BLOCKS} SET account=? WHERE account=? AND sha=?',('foreign',account,key))
                            elif self.fault=='text_meta':c.execute(f'UPDATE {compressed.BLOCKS} SET meta=CAST(meta AS TEXT) WHERE account=? AND sha=?',(account,key))
                            else:
                                body=c.execute(f'SELECT packed FROM {compressed.BLOCKS} WHERE account=? AND sha=?',(account,key)).fetchone()[0]
                                c.execute(f'UPDATE {compressed.BLOCKS} SET packed=? WHERE account=? AND sha=?',(bytes([body[0]^1])+body[1:],account,key))
                            c.execute(compressed.DDL[compressed.BLOCKS+'_no_update'])
                        elif self.fault=='missing':
                            c.execute('DROP TRIGGER '+compressed.BLOCKS+'_no_delete')
                            c.execute(f'DELETE FROM {compressed.BLOCKS} WHERE account=? AND sha=?',(account,key))
                            c.execute(compressed.DDL[compressed.BLOCKS+'_no_delete'])
                return c.execute(sql,parameters)
        probe=Reads();budget=chain.Budget()
        assert compressed.read_document(probe,ref,scope,budget=budget)[0]==raw
        assert (budget.nodes,budget.references,budget.bytes)==(1,count+1,expected)
        assert 0<probe.max_keys<=64 and probe.bodies==(count+63)//64
        for fault in ('missing','foreign_account','changed_length','same_size_damage','text_meta'):
            c.execute('SAVEPOINT synthetic_damage')
            with pytest.raises(HTTPException):compressed.read_document(Reads(fault),ref,scope)
            c.execute('ROLLBACK TO synthetic_damage');c.execute('RELEASE synthetic_damage')
            assert compressed.read_document(c,ref,scope)[0]==raw
        with monkeypatch.context() as patch:
            patch.setattr(chain,'MAX_READ_BYTES',header_charge)
            probe=Reads()
            with pytest.raises(HTTPException) as denied:compressed.read_document(probe,ref,scope,budget=chain.Budget())
            assert denied.value.detail['code']=='SHADOW_INPUT_PARENT_BUDGET' and probe.bodies==0


def test_actual_api_exact_input_gap_concurrency_report_and_export(managed,monkeypatch,tmp_path):
    client,app,f=managed;stored=[];arguments=[];original_store=compressed.store;original_freeze=inputs.freeze
    original=engine.advance_shadow;original_gap=engine.recover_missing_session
    def capture(c,doc):
        raw=inputs.encode(doc);ref=original_store(c,doc);assert compressed.read_document(c,ref,doc['scope'])[0]==raw
        stored.append(raw)
        binding=c.execute(f'SELECT envelope FROM {compressed.BINDINGS} WHERE ref=?',(ref,)).fetchone()[0]
        assert 'result_sha256' not in json.loads(binding)
        return ref
    def freeze(c,s,row,fence,data,payload,**kw):
        arguments.append(canonical(payload));ref=original_freeze(c,s,row,fence,data,payload,**kw)
        if payload.get('new_rows'):payload['new_rows'][0]['close']='9999.00'
        return ref
    consumed=[]
    def check(function,kw):
        consumed.append(canonical(kw));actual=function(**kw)
        assert canonical(actual)==canonical(function(**json.loads(arguments[len(consumed)-1])))
        return actual
    monkeypatch.setattr(compressed,'store',capture);monkeypatch.setattr(inputs,'freeze',freeze)
    monkeypatch.setattr(engine,'advance_shadow',lambda **kw:check(original,kw))
    monkeypatch.setattr(engine,'recover_missing_session',lambda **kw:check(original_gap,kw))
    assert daily(client,f,62).status_code==200
    with ThreadPoolExecutor(max_workers=2) as pool:replies=list(pool.map(lambda _:daily(client,f,64),range(2)))
    assert all(r.status_code==200 for r in replies),[r.text for r in replies]
    assert replies[0].json()==replies[1].json() and counts(app)==(3,3) and arguments==consumed
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id']);rows=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall()
        for row,raw in zip(rows,stored):
            scope=inputs.scope(s,row,row['fence'],inputs.operation_of(row));ref=json.loads(row['content'])['decision_input_ref']
            assert compressed.read_document(c,ref,scope)[0]==raw
            for field in scope:
                bad={**scope,field:99 if field=='fence' else 'wrong'}
                with pytest.raises(HTTPException):compressed.read(c,ref,bad)
            for contract in (inputs.CONTRACT,packed.CONTRACT,unique.CONTRACT):
                with pytest.raises(HTTPException):inputs.read(c,ref,scope,contract=contract)
        q=packed.shared_capacity(c);assert q['schema_version']=='shadow-primary-capacity-v4' and q['used_bindings']==3
        assert q['unique_packed_v1']['reserved_receipt_bytes']==q['unique_packed_v1']['stored_receipt_bytes']
        runtime.check_history(c,s['account_id'])
    for path,body in [('/shadow-reports',{'strategy_version':s['id'],'period':'DAILY','period_date':f['dates'][64]}),('/shadow-reviews',{'strategy_version':s['id']})]:
        key={'Idempotency-Key':str(uuid.uuid4())};r=client.post('/api/v1'+path,json=body,headers=key);assert r.status_code==201,r.text
        assert r.json()['content']['frozen_input_contract']==compressed.CONTRACT
        assert client.post('/api/v1'+path,json=body,headers=key).json()==r.json()
    assert r.json()['content']['effective_real_observation_days']==0
    monkeypatch.setattr(engine,'advance_shadow',original);monkeypatch.setattr(engine,'recover_missing_session',original_gap)
    from apps.api.paper_recovery_bundle import export_bundle,replay_bundle
    ok(client,'/shadow-accounts/'+f['account']['id']+'/pause',{'reason':'self-authored compressed journey'})
    bundle=export_bundle(app.state.var_dir,s['id']);replay=replay_bundle(bundle,expected_sha256=bundle['bundle_sha256'])
    assert replay['status']=='EXACT' and replay['effective_real_observation_days']==0
    (tmp_path/'journey.json').write_text(json.dumps({'quota':q,'exact_inputs':len(stored),'real_days':0,'export':'EXACT'},indent=2))


def test_permissions_modes_owner_and_account_seal(managed,client,app,monkeypatch):
    c,a,f=managed
    assert runtime.StrategyInput.model_fields['input_capture'].default=='NONE'
    for role in ('viewer','researcher','library_worker','evaluator'):
        assert post(c,'/shadow-strategies',f['config'],a,role).status_code==403
    for extra in ({'compute_mode':'SESSION_SYNTHETIC'},{'compute_mode':'SUBPROCESS_SYNTHETIC'},
                  {'compute_transport':'FROZEN_PACKED_WIRE_V1'},{'input_lineage':'COMMITTED_PARENT_V1'},{'packed_archive_check':'DUAL_WRITE_V1'}):
        assert post(c,'/shadow-strategies',{**f['config'],**extra}).status_code==422
    from types import SimpleNamespace
    with monkeypatch.context() as patch:
        patch.setattr(compressed,'sys',SimpleNamespace(platform='win32'))
        assert post(c,'/shadow-strategies',f['config']).status_code==409
    for changes in ({'synthetic':False},{'account_mode':'REAL_SHADOW'},{'account_mode':'SYNTHETIC_SHADOW'}):
        with pytest.raises(HTTPException):compressed.require_mode({'content':{**f['strategy']['content'],**changes}})
    other=prepare_shadow(client,app,monkeypatch)
    denied=post(client,'/shadow-strategies',{**other['config'],'input_capture':compressed.CONTRACT})
    assert denied.status_code==409 and denied.json()['error']['code']=='SHADOW_INPUT_MANAGED_BACKFILL_REQUIRED'
    assert daily(c,f,62).status_code==200
    for contract in ('NONE',inputs.CONTRACT,packed.CONTRACT,unique.CONTRACT,compressed.CONTRACT):
        r=post(c,'/shadow-strategies',{**f['config'],'input_capture':contract})
        assert r.status_code==409 and r.json()['error']['code']=='SHADOW_INPUT_UNIQUE_NEW_ACCOUNT_REQUIRED'


@pytest.mark.parametrize('phase',['reservation','publication','byte_budget','response_loss','oversize_result'])
def test_atomic_failure_and_known_retry(managed,monkeypatch,phase,tmp_path):
    # Reuse unchanged actual-API fault expectations; only its format seam varies.
    from tests import test_shadow_unique_inputs as existing
    monkeypatch.setattr(existing,'unique',compressed)
    existing.test_atomic_faults_charge_failed_attempts_and_keep_retries_explicit(managed,monkeypatch,phase,tmp_path)


def test_source_withdrawn_after_compute_cannot_publish(managed,monkeypatch):
    from tests import test_shadow_unique_inputs as existing
    monkeypatch.setattr(existing,'unique',compressed)
    existing.test_current_source_withdrawal_at_publication_rejects(managed,monkeypatch)


@pytest.mark.parametrize('contract',[inputs.CONTRACT,packed.CONTRACT,unique.CONTRACT])
def test_live_shared_quota_with_every_old_writer(managed,monkeypatch,contract):
    from tests import test_shadow_unique_inputs as existing
    monkeypatch.setattr(existing,'unique',compressed)
    existing.test_old_and_new_compete_for_same_last_byte_and_reserved_plans(managed,monkeypatch,contract)


@pytest.mark.parametrize('fault',['block','recipe','receipt','envelope','fence','schema'])
def test_corruption_blocks_run_report_cache_and_next_day(managed,fault):
    client,app,f=managed;assert daily(client,f,62).status_code==200;assert daily(client,f,63).status_code==200
    body={'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][63]};key={'Idempotency-Key':str(uuid.uuid4())}
    response=client.post('/api/v1/shadow-reports',json=body,headers=key);assert response.status_code==201;report=response.json()
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date LIMIT 1').fetchone()
        if fault=='schema':c.execute('DROP TRIGGER '+compressed.BLOCKS+'_no_update')
        else:
            table={'block':compressed.BLOCKS,'recipe':compressed.RECIPES,'receipt':compressed.COMMITS,'envelope':compressed.BINDINGS,'fence':compressed.BINDINGS}[fault]
            trigger=table+'_no_update';c.execute('DROP TRIGGER '+trigger)
            field={'block':'packed','recipe':'content','receipt':'content','envelope':'envelope','fence':'fence'}[fault]
            c.execute(f'UPDATE {table} SET {field}=?',(9 if fault=='fence' else b'{}',));c.execute(compressed.DDL[trigger])
    assert client.get('/api/v1/daily-runs/'+row['id']).status_code==409
    assert client.get('/api/v1/shadow-reports/'+report['id']).status_code==409
    assert client.post('/api/v1/shadow-reports',json=body,headers=key).status_code==409
    assert daily(client,f,64).status_code==409 and counts(app)==(2,2)


@pytest.mark.parametrize('abrupt',[False,True])
def test_process_restart_or_unknown_remains_blocked(managed,tmp_path,abrupt):
    client,app,f=managed;assert daily(client,f,62).status_code==200
    client.__exit__(None,None,None);managed.owner.close()
    code='''import sys,os
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from apps.api.workbench_writer import RuntimeWriter
from apps.api.main import create_app
from apps.api import shadow_engine,shadow_runtime,shadow_unique_packed as archive
from apps.api.core import database
from fastapi.testclient import TestClient
var=Path(sys.argv[2]);mode=sys.argv[5]
with RuntimeWriter(var):
 app=create_app(var)
 with TestClient(app) as c:
  c.headers['Authorization']='Bearer '+app.state.tokens['owner']
  if mode=='crash':shadow_engine.advance_shadow=lambda **kw:os._exit(73)
  r=c.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[3],'trade_date':sys.argv[4]},headers={'Idempotency-Key':'compressed-process-'+mode})
  assert r.status_code==200,r.text
  if mode=='unknown':
   assert r.json()['status']=='RUNNING'
   denied=c.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[3],'trade_date':sys.argv[6]},headers={'Idempotency-Key':'compressed-next-day'})
   assert denied.status_code==409,denied.text
   preview=c.get('/api/v1/shadow-runs/'+r.json()['id']+'/recovery-preview')
   assert preview.status_code==409 or preview.json().get('status')!='READY_FOR_EXPLICIT_RETRY'
  else:assert r.json()['status']=='COMPLETED' and r.json()['result']['effective_forward_days']==0
  with database(var) as db:
   assert db.execute('SELECT count(*) FROM '+archive.BINDINGS).fetchone()[0]==2
   assert db.execute('SELECT count(*) FROM '+archive.COMMITS).fetchone()[0]==(1 if mode=='unknown' else 2)
   shadow_runtime.check_history(db,shadow_runtime.strategy(db,sys.argv[3])['account_id'])
  print('NORMAL_CONTINUATION' if mode=='continue' else 'UNKNOWN_REMAINS_BLOCKED')
'''
    args=[sys.executable,'-I','-B','-c',code,str(Path(__file__).resolve().parents[1]),str(app.state.var_dir),f['strategy']['id'],f['dates'][63]]
    if abrupt:
        child=subprocess.run(args+['crash',f['dates'][64]],capture_output=True,text=True,timeout=30)
        (tmp_path/'crash.log').write_text(child.stdout+child.stderr);assert child.returncode==73,child.stderr
    child=subprocess.run(args+['unknown' if abrupt else 'continue',f['dates'][64]],capture_output=True,text=True,timeout=30)
    (tmp_path/'restart.log').write_text(child.stdout+child.stderr);assert child.returncode==0,child.stdout+child.stderr


def test_block_reference_budget_rejects_before_decompression(managed,monkeypatch):
    client,app,f=managed;assert daily(client,f,62).status_code==200
    from apps.api import shadow_parent_chain as chain
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id']);row=c.execute('SELECT * FROM shadow_daily_runs').fetchone()
        ref=json.loads(row['content'])['decision_input_ref'];scope=inputs.scope(s,row,row['fence'])
        monkeypatch.setattr(chain,'MAX_REFERENCES',1)
        monkeypatch.setattr(compressed.codec,'unpack',lambda *a,**k:pytest.fail('reference budget must reject before inflation'))
        with pytest.raises(HTTPException) as caught:compressed.read(c,ref,scope,budget=chain.Budget())
        assert caught.value.detail['code']=='SHADOW_INPUT_PARENT_BUDGET'


@pytest.mark.parametrize('fault',['parent_account','parent_fence','cycle','source_sha'])
def test_rehashed_parent_or_source_is_not_authenticated(managed,monkeypatch,fault):
    client,app,f=managed;assert daily(client,f,62).status_code==200
    original=compressed.store
    def change(c,doc):
        bad=copy.deepcopy(doc)
        if fault=='parent_account':bad['parent']['account_id']='foreign'
        elif fault=='parent_fence':bad['parent']['fence']+=1
        elif fault=='cycle':bad['parent']['run_id']=doc['scope']['run_id']
        else:bad['provenance']['snapshot_sha256']='f'*64
        return original(c,bad)  # Rehash all format layers, but no source/parent grant.
    monkeypatch.setattr(compressed,'store',change)
    monkeypatch.setattr(engine,'advance_shadow',lambda **kw:pytest.fail('invalid ancestry/source cannot reach engine'))
    denied=daily(client,f,63);assert denied.status_code==409,denied.text
    assert counts(app)==(2,1)


def test_large_unique_input_exact_api_and_original_limits(base,monkeypatch,tmp_path):
    import importlib.util
    client,app,unused=base
    path=Path(__file__).resolve().parents[1]/'docs/continuation/packed-input-scale-20261108/measure_scale.py'
    spec=importlib.util.spec_from_file_location('compressed_scale',path);scale=importlib.util.module_from_spec(spec);spec.loader.exec_module(scale)
    from tests import test_walkforward_portfolio_research as prep
    original_demo=prep.demo_payload
    with monkeypatch.context() as patch:
        patch.setattr(prep,'demo_payload',lambda:scale.generated(original_demo,3,500,True));f=prepare_shadow(client,app,patch)
    monkeypatch.setattr(runtime,'clock',lambda:f['clock'][0])
    with database(app.state.var_dir) as c:policy=copy.deepcopy(runtime.strategy(c,f['strategy']['id'])['content']['policy'])
    policy.update(id='compressed-top-one',top_n=1,max_weight='1',cash_buffer='0.1');policy=ok(client,'/portfolio-policies',policy)
    f['config'].update(policy_id=policy['id'],daily_schedule={**f['config']['daily_schedule'],'start_date':f['dates'][500],'end_date':f['dates'][502],'max_sessions':3})
    opt(client,f);reserved=[];measurements=[];freeze=inputs.freeze;advance=engine.advance_shadow
    def capture(c,s,row,fence,data,payload,**kw):
        before=canonical(payload);ref=freeze(c,s,row,fence,data,payload,**kw)
        raw,doc=compressed.read_document(c,ref,inputs.scope(s,row,fence))
        assert canonical(unique.arguments(doc))==before
        reserved.append(before);measurements.append({'document_bytes':len(raw),'duplicated_view_bytes':len(before)})
        return ref
    def check(**kw):
        before=reserved.pop(0);assert canonical(kw)==before
        result=advance(**kw);assert canonical(result)==canonical(advance(**json.loads(before)))
        measurements[-1]['result_bytes']=len(inputs.encode(result));return result
    with monkeypatch.context() as patch:
        patch.setattr(inputs,'freeze',capture);patch.setattr(engine,'advance_shadow',check)
        for n in range(500,503):
            response=daily(client,f,n);assert response.status_code==200,response.text
    assert any(m['duplicated_view_bytes']>inputs.MAX_BYTES for m in measurements)
    assert all(m['document_bytes']<=inputs.MAX_BYTES and m['result_bytes']<=inputs.MAX_BYTES for m in measurements)
    with database(app.state.var_dir) as c:
        runtime.check_history(c,f['account']['id']);quota=packed.shared_capacity(c)
    report=ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][502]})
    assert client.get('/api/v1/shadow-reports/'+report['id']).json()==report
    (tmp_path/'large-api.json').write_text(json.dumps({'sessions':measurements,'quota':quota,'real_days':0},indent=2))


def test_new_schema_creation_rolls_back_with_rejected_plan(base,monkeypatch):
    client,app,f=base
    with monkeypatch.context() as patch:
        patch.setattr(compressed,'MAX_BINDINGS',1)
        denied=post(client,'/shadow-strategies',{**f['config'],'compute_mode':'IN_PROCESS','compute_transport':'JSON_V1','input_capture':compressed.CONTRACT})
        assert denied.status_code==409 and denied.json()['error']['code']=='SHADOW_INPUT_SHARED_PLAN_BUDGET'
    with database(app.state.var_dir) as c:
        assert not c.execute('SELECT 1 FROM sqlite_master WHERE name IN ('+','.join('?' for _ in compressed.DDL)+')',tuple(compressed.DDL)).fetchone()
        q=packed.shared_capacity(c);assert q['schema_version']=='shadow-primary-capacity-v2'


def test_all_four_live_formats_are_charged_in_one_database(managed):
    client,app,f=managed;strategies=[f['strategy']['id']]
    for contract in (inputs.CONTRACT,packed.CONTRACT,unique.CONTRACT):
        account=ok(client,'/shadow-accounts',{'name':'self-authored mixed formats','mode':'BACKFILL','initial_cash':'100000'})
        strategy=ok(client,'/shadow-strategies',{**f['config'],'account_id':account['id'],'input_capture':contract})
        ok(client,'/shadow-observations',{'strategy_version':strategy['id'],'snapshot_id':f['data']['id']})
        strategies.append(strategy['id'])
    for sid in strategies:
        reply=daily(client,{**f,'strategy':{'id':sid}},62)
        assert reply.status_code==200,reply.text
    with database(app.state.var_dir) as c:
        q=packed.shared_capacity(c);parts=[q[k] for k in ('v1','packed_v2','unique_v1','unique_packed_v1')]
        assert all(p['used_bindings']==1 and p['committed_runs']==1 for p in parts)
        assert q['used_bindings']==4 and q['pending_first_attempts']==sum(p['pending_first_attempts'] for p in parts)
        assert q['charged_content_bytes']==sum(p['used_content_bytes'] if i==0 else p['charged_content_bytes'] for i,p in enumerate(parts))


def test_changed_current_fence_after_compute_cannot_publish(managed,monkeypatch):
    client,app,f=managed;assert daily(client,f,62).status_code==200
    with database(app.state.var_dir) as c:before=runtime.strategy(c,f['strategy']['id'])['state']
    original=engine.advance_shadow
    def stale(**kw):
        result=original(**kw)
        # Deliberate concurrent-state fault only in this new synthetic database.
        with database(app.state.var_dir) as c:
            c.execute("UPDATE shadow_daily_runs SET fence=fence+1 WHERE strategy_id=? AND status='RUNNING'",(f['strategy']['id'],))
        return result
    monkeypatch.setattr(engine,'advance_shadow',stale)
    denied=daily(client,f,63);assert denied.status_code==409 and denied.json()['error']['code']=='SHADOW_STALE_FENCE'
    assert counts(app)==(2,1)
    with database(app.state.var_dir) as c:assert runtime.strategy(c,f['strategy']['id'])['state']==before
