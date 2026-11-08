"""New synthetic only result contract, actual API/worker and bounded faults."""
import copy
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import pytest
from fastapi import HTTPException

from apps.api import shadow_segmented_result as segments, shadow_runtime as runtime
from apps.api import shadow_prestate_compute as prestate, shadow_compute as compute
from apps.api import shadow_engine as engine
from apps.api import shadow_inputs as inputs, shadow_unique_packed as packed, shadow_packed_inputs as shared
from apps.api.core import database, digest
from tests.test_shadow_compute_wire import managed as base
from tests.test_portfolio_research import ok,post
from tests.test_shadow_runtime import daily
from tests import test_shadow_prestate_compute as prior_tests

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='managed Linux synthetic only')


@pytest.fixture
def managed(base):
    client,app,f=base
    f['config'].update(compute_mode=prestate.MODE,compute_transport='JSON_V1',input_capture=packed.CONTRACT,
        input_lineage='OFF',packed_archive_check='OFF',result_archive_check='OFF',result_storage=segments.CONTRACT)
    f['strategy']=ok(client,'/shadow-strategies',f['config'])
    ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    return base


def test_actual_api_worker_gap_report_cache_response_loss_and_sole_authority(managed,monkeypatch,tmp_path):
    client,app,f=managed
    full={};calls=[];prepare=prestate.prepare;execute=compute.execute
    def capture(s,row,fence,data,operation,payload,envelope):
        bound=prepare(s,row,fence,data,operation,payload,envelope);full[row['id']]=copy.deepcopy(payload);return bound
    def run(operation,payload,binding,started,**kw):
        golden=(engine.advance_shadow if operation=='advance' else engine.recover_missing_session)(**full[binding['run_id']])
        result,evidence=execute(operation,payload,binding,started,**kw)
        assert segments.encode(result)==segments.encode(golden)
        assert evidence['pid']!=os.getpid() and evidence['root_exited']
        assert evidence['process_scope']['kernel_observation']=='ECHILD' and not evidence['recovery_allowed']
        calls.append(operation);return result,evidence
    monkeypatch.setattr(prestate,'prepare',capture);monkeypatch.setattr(compute,'execute',run)
    assert daily(client,f,62).status_code==200
    with ThreadPoolExecutor(max_workers=2) as pool:replies=list(pool.map(lambda _:daily(client,f,64),range(2)))
    assert all(r.status_code==200 for r in replies),[r.text for r in replies]
    assert replies[0].json()==replies[1].json() and calls==['advance','gap','advance']
    body={'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][64]};headers={'Idempotency-Key':str(uuid.uuid4())}
    report=client.post('/api/v1/shadow-reports',json=body,headers=headers)
    assert report.status_code==201,report.text
    assert report.json()['content']['result_storage_contract']==segments.CONTRACT
    assert client.post('/api/v1/shadow-reports',json=body,headers=headers).json()==report.json()
    assert client.get('/api/v1/shadow-reports/'+report.json()['id']).json()==report.json()
    assert ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})['content']['effective_real_observation_days']==0
    checkpoint=runtime.checkpoint_session
    monkeypatch.setattr(runtime,'checkpoint_session',lambda *a:(_ for _ in ()).throw(HTTPException(503,'self-authored response loss')))
    assert daily(client,f,65).status_code==409
    monkeypatch.setattr(runtime,'checkpoint_session',checkpoint)
    assert daily(client,f,65).status_code==200 and len(calls)==4
    assert client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').status_code==200
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id']);raw=runtime.strategy(c,s['id'],hydrate=False)
        assert set(raw['state'])=={'session_date','frozen_account','result_ref'}
        assert 'engine_result' in s['state']
        rows=c.execute("SELECT * FROM shadow_daily_runs WHERE strategy_id=? AND status IN ('COMPLETED','RECONCILED_MISSING')",(s['id'],)).fetchall()
        assert len(rows)==4
        for row in rows:
            data=json.loads(row['content']);assert 'result' not in data and data['result_ref']['contract']==segments.CONTRACT
            full=segments.load(c,s,row)
            assert digest(inputs.public_result(full))==data['result_ref']['public_sha256']
        capacity=shared.shared_capacity(c)
        assert capacity['schema_version']=='shadow-primary-capacity-v6'
        assert capacity['segmented_result']['records']==4 and capacity['segmented_result']['charged_content_bytes']>0
        assert capacity['charged_content_bytes']==capacity['unique_packed_v1']['charged_content_bytes']+capacity['segmented_result']['charged_content_bytes']
    from apps.api.paper_recovery_bundle import export_bundle
    with pytest.raises(ValueError,match='SEGMENTED_RESULT_EXPORT_UNSUPPORTED'):export_bundle(app.state.var_dir,s['id'])
    assert client.get('/api/v1/shadow-runs/'+rows[0]['id']+'/recovery-preview').status_code==409
    (tmp_path/'journey.json').write_text(json.dumps({'calls':calls,'capacity':capacity,'real_days':0},indent=2))


@pytest.mark.parametrize('fault',['withdraw','pause','fence','binding','kill_before_go','publication'])
def test_actual_worker_prior_faults_roll_back_new_authority(managed,monkeypatch,fault,tmp_path):
    prior_tests.test_actual_worker_fault_keeps_unpublished_task_unresolved(managed,monkeypatch,fault,tmp_path)
    _,app,_=managed
    with database(app.state.var_dir) as c:assert segments.capacity(c)['records']==1


def large_fixture_worker(monkeypatch):
    """TEST ONLY fixed child launcher. No production hooks or limit changes.

    Economic output still comes from the actual engine, then a self-authored
    audit field exercises output/storage size. This is NOT a long-market run.
    """
    child='''import sys
sys.path.insert(0,sys.argv[1])
from apps.api import shadow_compute as compute,shadow_engine as engine
from apps.api.core import digest
original=engine.advance_shadow
def boundary(**kw):
 value=original(**kw)
 value['SELF_AUTHORED_OUTPUT_BOUNDARY']=[str(i)+':'+('x'*112000) for i in range(20)]
 value['state_sha256']=digest({k:v for k,v in value.items() if k!='state_sha256'})
 return value
engine.advance_shadow=boundary
compute.worker()
'''
    supervisor='''import sys,subprocess
sys.path.insert(0,sys.argv[1])
from apps.api import shadow_compute as compute
original=subprocess.Popen
child_code=CHILD
def child(argv,*a,**kw):
 if '--worker' in argv:argv=[sys.executable,'-I','-B','-c',child_code,sys.argv[1]]
 return original(argv,*a,**kw)
subprocess.Popen=child
compute.supervised_worker()
'''.replace('CHILD',repr(child))
    original=subprocess.Popen;project=str(Path(__file__).resolve().parents[1])
    def launch(argv,*a,**kw):
        if '--supervised-worker' in argv:argv=[sys.executable,'-I','-B','-c',supervisor,project]
        return original(argv,*a,**kw)
    monkeypatch.setattr(subprocess,'Popen',launch)


def test_big_worker_result_complete_api_report_and_next_day_rejected(managed,monkeypatch,tmp_path):
    client,app,f=managed;large_fixture_worker(monkeypatch)
    reply=daily(client,f,62);assert reply.status_code==200,reply.text
    record=reply.json();run=record['id']
    assert len(inputs.public_result(record['result'])['SELF_AUTHORED_OUTPUT_BOUNDARY'])==20
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(run,)).fetchone()
        s=runtime.strategy(c,f['strategy']['id']);full=segments.load(c,s,row);raw=segments.encode(full)
        assert inputs.MAX_BYTES<len(raw)<=segments.MAX_BYTES
        with pytest.raises(HTTPException):inputs.encode(full)
        assert record['result']==inputs.public_result(full)
        capacity=shared.shared_capacity(c)
    assert client.get('/api/v1/daily-runs/'+run).json()==record
    assert client.get('/api/v1/daily-runs').json()['items'][0]==record
    assert daily(client,f,62).json()==record
    assert client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').status_code==200
    body={'strategy_version':s['id'],'period':'DAILY','period_date':f['dates'][62]};key={'Idempotency-Key':str(uuid.uuid4())}
    report=client.post('/api/v1/shadow-reports',json=body,headers=key);assert report.status_code==201,report.text
    assert client.get('/api/v1/shadow-reports/'+report.json()['id']).json()==report.json()
    assert client.post('/api/v1/shadow-reports',json=body,headers=key).json()==report.json()
    # Re-snapshot after the explicitly requested report event; next run may not
    # alter account, head, reservation or any committed content on input refusal.
    with database(app.state.var_dir) as c:
        tables=('shadow_accounts','shadow_strategies','shadow_daily_runs','shadow_events',packed.BINDINGS,packed.COMMITS,segments.RECORDS,segments.BLOCKS)
        # BLOBs are hashed individually for a canonical read-only snapshot.
        def state():return {t:[{k:digest(v) if type(v) is bytes else v for k,v in dict(r).items()} for r in c.execute(f'SELECT * FROM {t}')] for t in tables}
        previous=digest(state())
    next_day=daily(client,f,63)
    assert next_day.status_code==409 and 'BUDGET' in next_day.json()['error']['code'],next_day.text
    with database(app.state.var_dir) as c:assert digest(state())==previous and shared.shared_capacity(c)==capacity
    (tmp_path/'large-output.json').write_text(json.dumps({'raw_bytes':len(raw),'full_sha256':digest(raw),'parts':(len(raw)+segments.BLOCK-1)//segments.BLOCK,'real_days':0,'next_day_error':next_day.json()['error']['code'],'capacity':capacity,'scope':'TEST_ONLY_AUDIT_FIELD_ADDED_BY_CHILD_NOT_60_DAY_ENGINE_TRACE'},indent=2))


def small_output():
    value={'synthetic':True,'live_authorized':False,'effective_forward_days':0,'mode':'BACKFILL',
        'reconciliation':{'status':'EXACT'},'text':['自制'+str(i)+'x'*10000 for i in range(16)]}
    value['state_sha256']=digest(value)
    return value,{'result_contract':segments.CONTRACT,'account_id':'a','run_id':'r','fence':1}


@pytest.mark.parametrize('fault',['missing','extra','reorder','corrupt','version','foreign','bool_fence','size','scalar','nodes','depth','bomb','trailing'])
def test_bounded_codec_negative_cases(fault):
    value,bound=small_output();packet=segments.pack(value,bound)
    assert segments.encode(segments.unpack(packet,bound))==segments.encode(value)
    if fault=='missing':packet['parts'].pop()
    elif fault=='extra':packet['parts'].append(packet['parts'][0])
    elif fault=='reorder':packet['parts'].reverse()
    elif fault=='corrupt':packet['parts'][0]='AAAA'
    elif fault=='version':packet['manifest']['contract']='INLINE_V1'
    elif fault=='foreign':bound={**bound,'account_id':'foreign'}
    elif fault=='bool_fence':bound={**bound,'fence':True}
    elif fault=='size':packet['manifest']['raw_bytes']=segments.MAX_BYTES+1
    elif fault in ('scalar','nodes','depth'):
        x='x'*(segments.BLOCK+1) if fault=='scalar' else [0]*inputs.MAX_NODES
        if fault=='depth':
            x=0
            for _ in range(inputs.MAX_DEPTH+1):x=[x]
        with pytest.raises(HTTPException):segments.encode({'x':x})
        return
    else:
        import zlib
        raw=b'x'*segments.BLOCK;packed_value=zlib.compress(raw)
        if fault=='bomb':packed_value=zlib.compress(b'x'*(segments.BLOCK*2))
        else:packed_value+=b'junk'
        meta=inputs.encode({'contract':segments.CONTRACT,'account':'a','sha256':digest(raw),'raw_bytes':len(raw),'stored_bytes':len(packed_value),'codec':'zlib'})
        with pytest.raises(HTTPException):segments.unpack_block('a',digest(raw),meta,packed_value)
        return
    with pytest.raises(HTTPException):segments.unpack(packet,bound)


@pytest.mark.parametrize('fault',['missing_block','corrupt_block','missing_chunk','foreign_account','wrong_fence','wrong_date','version','inline_fallback','earlier_head','missing_head','initial_account'])
def test_stored_corruption_blocks_detail_health_report_cache_and_new_run(managed,fault):
    client,app,f=managed
    first=daily(client,f,62);last=daily(client,f,63)
    assert first.status_code==last.status_code==200
    body={'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][63]};headers={'Idempotency-Key':str(uuid.uuid4())}
    report=client.post('/api/v1/shadow-reports',json=body,headers=headers);assert report.status_code==201
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(last.json()['id'],)).fetchone();data=json.loads(row['content'])
        # Damage ONLY the new test database. No real data or old scenes touched.
        for table in (segments.BLOCKS,segments.RECORDS):c.execute(f'DROP TRIGGER {table}_no_update')
        item=c.execute(f'SELECT * FROM {segments.RECORDS} WHERE run_id=?',(row['id'],)).fetchone()
        bound=inputs.decode(item['binding']);m=inputs.decode(item['manifest'])
        if fault in ('missing_block','corrupt_block'):
            key=m['chunks'][0]['sha256']
            if fault=='missing_block':c.execute(f'UPDATE {segments.BLOCKS} SET sha=? WHERE account=? AND sha=?',('f'*64,row['account_id'],key))
            else:c.execute(f'UPDATE {segments.BLOCKS} SET packed=? WHERE account=? AND sha=?',(b'corrupt',row['account_id'],key))
        elif fault in ('earlier_head','missing_head','initial_account'):
            stored=c.execute('SELECT state FROM shadow_strategies WHERE id=?',(row['strategy_id'],)).fetchone()[0];state=json.loads(stored)
            if fault=='earlier_head':state.update(session_date=first.json()['trade_date'],result_ref=first.json()['result_ref'])
            elif fault=='initial_account':state['frozen_account']['cash_cny']='1.00'
            c.execute('UPDATE shadow_strategies SET state=? WHERE id=?',(None if fault=='missing_head' else json.dumps(state),row['strategy_id']))
        elif fault=='inline_fallback':
            data.pop('result_ref');data['result']=last.json()['result']
        else:
            if fault=='missing_chunk':m['chunks'].pop()
            elif fault=='foreign_account':bound['account_id']='foreign-self-authored-account'
            elif fault=='wrong_fence':bound['fence']+=1
            elif fault=='wrong_date':bound['trade_date']='2000-01-01'
            else:m['contract']='INLINE_V1'
            # Recompute all local digests: these cannot grant a different scope.
            m['binding_sha256']=digest(inputs.encode(bound));ref=segments.reference(row,m);data['result_ref']=ref
            c.execute(f'UPDATE {segments.RECORDS} SET binding=?,manifest=?,reference=? WHERE run_id=?',(inputs.encode(bound),inputs.encode(m),inputs.encode(ref),row['id']))
        c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(data),row['id']))
        # Restore the exact immutable schema so these tests exercise content
        # validation, not merely the schema-tampering rejection.
        for table in (segments.BLOCKS,segments.RECORDS):c.execute(segments.DDL[table+'_no_update'])
    for path in ('/daily-runs/'+row['id'],'/shadow-accounts/'+f['account']['id']+'/health','/shadow-reports/'+report.json()['id']):
        response=client.get('/api/v1'+path);assert response.status_code==409,(fault,path,response.text)
        assert response.json()['error']['code']!='SHADOW_INPUT_SEGMENTED_RESULT_SCHEMA'
    assert client.post('/api/v1/shadow-reports',json=body,headers=headers).status_code==409
    assert daily(client,f,64).status_code==409
    with database(app.state.var_dir) as c:
        assert c.execute(f'SELECT count(*) FROM {segments.RECORDS}').fetchone()[0]==2
        assert c.execute(f'SELECT count(*) FROM {packed.COMMITS}').fetchone()[0]==2


@pytest.mark.parametrize('fault',['missing','foreign','inline'])
def test_actual_supervised_worker_damaged_delivery_never_publishes(managed,monkeypatch,fault):
    client,app,f=managed;receive=compute._receive
    def corrupt(*a,**kw):
        obj=receive(*a,**kw)
        if obj.get('state')=='RESULT':
            packet=obj['result_segments']
            if fault=='missing':packet['parts'].pop()
            elif fault=='foreign':packet['manifest']['binding_sha256']='f'*64
            else:obj['result']=segments.unpack(obj.pop('result_segments'),obj['binding'])
        return obj
    monkeypatch.setattr(compute,'_receive',corrupt)
    response=daily(client,f,62);assert response.status_code==409,response.text
    with database(app.state.var_dir) as c:
        assert segments.capacity(c)['records']==0
        assert c.execute(f'SELECT count(*) FROM {packed.COMMITS}').fetchone()[0]==0
        assert runtime.strategy(c,f['strategy']['id'])['state'] is None


def test_old_writers_charge_new_storage_and_new_scope_rejects_incompatible_options(managed,monkeypatch):
    client,app,f=managed
    assert runtime.StrategyInput.model_fields['result_storage'].default==segments.INLINE
    for role in ('viewer','researcher','research_worker'):
        assert post(client,'/shadow-strategies',f['config'],app,role).status_code==403
    for change in ({'compute_mode':'SESSION_SYNTHETIC'},{'compute_mode':'IN_PROCESS'},{'result_archive_check':'CAS_RESULT_AUDIT_V1'},{'input_capture':'FROZEN_V1'}):
        assert post(client,'/shadow-strategies',{**f['config'],**change}).status_code==422
    assert daily(client,f,62).status_code==200
    competitors=[]
    for capture in ('FROZEN_V1','FROZEN_PACKED_V2','FROZEN_UNIQUE_V1','FROZEN_UNIQUE_PACKED_V1'):
        a=ok(client,'/shadow-accounts',{'name':'self authored quota competitor','mode':'BACKFILL','initial_cash':'100000'})
        cfg={**f['config'],'account_id':a['id'],'input_capture':capture,'compute_mode':'IN_PROCESS','result_storage':segments.INLINE}
        s=ok(client,'/shadow-strategies',cfg);competitors.append(s['id'])
        ok(client,'/shadow-observations',{'strategy_version':s['id'],'snapshot_id':f['data']['id']})
    with database(app.state.var_dir) as c:
        cap=shared.shared_capacity(c)
        assert cap['segmented_result']['charged_content_bytes']>0
    monkeypatch.setattr(shared,'MAX_STORED_BYTES',cap['charged_content_bytes'])
    monkeypatch.setattr(compute,'execute',lambda *a,**kw:pytest.fail('quota must precede execution'))
    with ThreadPoolExecutor(max_workers=5) as pool:
        replies=list(pool.map(lambda sid:post(client,'/shadow-runs',{'strategy_version':sid,'trade_date':f['dates'][63 if sid==f['strategy']['id'] else 62]}),[*competitors,f['strategy']['id']]))
    assert all(r.status_code==409 and 'BUDGET' in r.json()['error']['code'] for r in replies),[(r.status_code,r.json().get('error',{}).get('code')) for r in replies]
    with database(app.state.var_dir) as c:
        current=shared.shared_capacity(c)
        assert current['charged_content_bytes']==cap['charged_content_bytes'] and current['used_bindings']==cap['used_bindings']
        assert current['segmented_result']==cap['segmented_result']


@pytest.mark.parametrize('point',['after_store','after_commit'])
def test_process_exit_atomicity_and_new_process_read_or_refusal(managed,tmp_path,point):
    client,app,f=managed
    client.__exit__(None,None,None);managed.owner.close()
    script='''import sys,os,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from apps.api.main import create_app
from apps.api.workbench_writer import RuntimeWriter
from apps.api import shadow_segmented_result as segments,shadow_runtime as runtime
from fastapi.testclient import TestClient
with RuntimeWriter(Path(sys.argv[2])):
 app=create_app(Path(sys.argv[2]))
 with TestClient(app) as c:
  c.headers['Authorization']='Bearer '+app.state.tokens['owner']
  if sys.argv[5]=='after_store':
   store=segments.store
   def fail(*a,**kw):
    store(*a,**kw);os._exit(81)
   segments.store=fail
  else:runtime.checkpoint_session=lambda *a:os._exit(82)
  r=c.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[3],'trade_date':sys.argv[4]},headers={'Idempotency-Key':'self-authored-crash'})
  raise AssertionError(r.text)
'''
    args=[str(Path(__file__).resolve().parents[1]),str(app.state.var_dir),f['strategy']['id'],f['dates'][62],point]
    child=subprocess.run([sys.executable,'-I','-B','-c',script,*args],capture_output=True,text=True,timeout=30)
    (tmp_path/'crash.log').write_text(child.stdout+child.stderr)
    assert child.returncode==(81 if point=='after_store' else 82),child.stderr
    verify='''import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from apps.api.main import create_app
from apps.api.workbench_writer import RuntimeWriter
from apps.api.core import database
from apps.api import shadow_segmented_result as segments,shadow_unique_packed as packed
from fastapi.testclient import TestClient
complete=sys.argv[5]=='after_commit'
with RuntimeWriter(Path(sys.argv[2])):
 app=create_app(Path(sys.argv[2]))
 with TestClient(app) as c:
  c.headers['Authorization']='Bearer '+app.state.tokens['owner']
  r=c.get('/api/v1/daily-runs');assert r.status_code==200,r.text
  rows=r.json()['items'];assert len(rows)==1 and rows[0]['status']==('COMPLETED' if complete else 'RUNNING')
  with database(app.state.var_dir) as db:
   assert db.execute(f'SELECT count(*) FROM {segments.RECORDS}').fetchone()[0]==int(complete)
   assert db.execute(f'SELECT count(*) FROM {packed.COMMITS}').fetchone()[0]==int(complete)
   assert bool(db.execute(f'SELECT count(*) FROM {segments.BLOCKS}').fetchone()[0])==complete
  repeat=c.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[3],'trade_date':sys.argv[4]},headers={'Idempotency-Key':'read-original-crash-result'})
  assert repeat.status_code==200 and repeat.json()==rows[0],repeat.text
  p=c.get('/api/v1/shadow-runs/'+rows[0]['id']+'/recovery-preview');assert p.status_code==409,p.text
  nxt=c.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[3],'trade_date':sys.argv[6]},headers={'Idempotency-Key':'after-process-exit-next'})
  assert nxt.status_code==(200 if complete else 409),nxt.text
  print(json.dumps({'new_process_verified':True,'committed_before_exit':complete,'unknown_adoption':False,'real_days':0}))
'''
    result=subprocess.run([sys.executable,'-I','-B','-c',verify,*args,f['dates'][63]],capture_output=True,text=True,timeout=30)
    (tmp_path/'restart.log').write_text(result.stdout+result.stderr)
    assert result.returncode==0,result.stdout+result.stderr


def test_report_cannot_drop_format_tags_to_skip_authoritative_dispatch(managed):
    client,app,f=managed;assert daily(client,f,62).status_code==200
    report=ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][62]})
    content=copy.deepcopy(report['content']);content.pop('result_storage_contract');content.pop('frozen_input_contract')
    identifier='shr_'+digest(content)[:24]
    # Add a forged record in this test's own database with a consistent content
    # ID. Format must come from the frozen strategy, not self-claimed tags.
    with database(app.state.var_dir) as c:c.execute('INSERT INTO shadow_report_objects VALUES(?,?,?,?)',(identifier,'REPORT',json.dumps(content),runtime.stamp()))
    response=client.get('/api/v1/shadow-reports/'+identifier)
    assert response.status_code==409,response.text


@pytest.mark.parametrize('fault',['report_tags','report_rehashed','run_input','run_missing','run_provenance'])
def test_actual_idempotent_cache_cannot_downgrade_missing_identity(managed,fault):
    client,app,f=managed;key=str(uuid.uuid4());headers={'Idempotency-Key':key}
    if fault.startswith('run_'):
        path='/api/v1/shadow-runs';body={'strategy_version':f['strategy']['id'],'trade_date':f['dates'][62]}
    else:
        assert daily(client,f,62).status_code==200
        path='/api/v1/shadow-reports';body={'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][62]}
    first=client.post(path,json=body,headers=headers);assert first.status_code in (200,201),first.text
    corrupt=first.json()
    if fault=='run_input':corrupt.pop('decision_input_ref')
    elif fault=='run_missing':
        corrupt.pop('decision_input_ref');corrupt.pop('result_ref');corrupt['id']='day_self_authored_missing'
    elif fault=='run_provenance':
        corrupt.update(synthetic=False,real_forward_verified=True,valid_forward_observation=True)
    else:
        corrupt['content'].pop('frozen_input_contract');corrupt['content'].pop('result_storage_contract')
        if fault=='report_rehashed':
            corrupt['content_sha256']=digest(corrupt['content']);corrupt['id']='shr_'+corrupt['content_sha256'][:24]
    with database(app.state.var_dir) as c:
        rows=c.execute('SELECT scope FROM api_idempotency WHERE scope=?',(digest({'actor':'owner','key':key}),)).fetchall();assert len(rows)==1
        # Historical inline caches remain a supported storage representation.
        # Feed a corrupted one through the real middleware, no mocked guard.
        c.execute('UPDATE api_idempotency SET response=? WHERE scope=?',(json.dumps(corrupt),rows[0][0]))
    repeated=client.post(path,json=body,headers=headers)
    assert repeated.status_code in (404,409),(fault,repeated.status_code)
