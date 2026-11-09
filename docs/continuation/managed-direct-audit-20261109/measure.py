"""Actual bounded managed synthetic API/worker long run; no real observation.
No old database is opened. No application code, guard, limit or worker patched.
Only self-authored fixture data/time and transparent capture/oracle hooks.
"""
from pathlib import Path
import copy,hashlib,importlib.util,json,os,subprocess,sys,time,zlib,functools,threading
ROOT=Path('/workspace/Codex-AG-action-pit');sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
import pytest
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.core import database,digest
from apps.api.workbench_writer import RuntimeWriter
from apps.api import shadow_inputs as inputs,shadow_prestate_inputs as archive,shadow_packed_inputs as packed
from apps.api import shadow_runtime as runtime,shadow_engine as engine,shadow_compute as compute
from apps.api import shadow_segmented_result as segments,shadow_prestate_compute as prestate
from tests import test_walkforward_portfolio_research as prep
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_portfolio_research import ok

CODE=json.loads(Path('/workspace/cont54-runs/managed-direct-audit-20261109/tested-code.json').read_text());HEAD=CODE['head']
assert all(hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==h for n,h in CODE['sha256'].items())
assert not subprocess.check_output(['git','status','--porcelain','--untracked-files=no'],cwd=ROOT,text=True)
assert subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()==HEAD
OUT=Path(sys.argv[1]).absolute();assert OUT.parent.resolve().is_relative_to('/tmp') and not OUT.exists() and not OUT.is_symlink();OUT.mkdir(mode=0o700)
START=time.monotonic();samples=[];captures={};current={};computations=[];api_committed=[];stopped=None;final_errors=[]
canonical=lambda v:json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
sha=lambda v:hashlib.sha256(canonical(v)).hexdigest()
def write(name,value):
 with (OUT/name).open('x') as h:json.dump(value,h,ensure_ascii=False,indent=2);h.write('\n')
def append(name,value):
 with (OUT/name).open('a') as h:h.write(json.dumps(value,ensure_ascii=False)+'\n')
def progress(value):print(json.dumps(value,ensure_ascii=False),flush=True)
def resources():
 free=lambda p:os.statvfs(p).f_bavail*os.statvfs(p).f_frsize
 mem=int(Path('/sys/fs/cgroup/memory.current').read_text());limit=int(Path('/sys/fs/cgroup/memory.max').read_text())
 value={'workspace_free':free('/workspace'),'tmp_free':free('/tmp'),'memory_headroom':limit-mem}
 assert value['workspace_free']>=1073741824+8388608,'pre-step workspace stop'
 assert value['tmp_free']>=1073741824,'pre-step tmp stop'
 assert value['memory_headroom']>=2684354560,'pre-step memory stop'
 return value

def state(app,f):
 with database(app.state.var_dir) as c:
  rows=[dict(r) for r in c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date',(f['strategy']['id'],))]
  events=[dict(r) for r in c.execute('SELECT * FROM shadow_events WHERE account_id=? ORDER BY seq',(f['account']['id'],))]
  return {'rows_sha':sha(rows),'statuses':[r['status'] for r in rows],'runs':len(rows),'strategy_sha':sha(runtime.strategy(c,f['strategy']['id'],hydrate=False)),
   'account_sha':sha(runtime.account(c,f['account']['id'])),'event_sha':sha(events),'events':len(events),'quota':packed.shared_capacity(c),
   'commits':c.execute('SELECT count(*) FROM '+archive.COMMITS).fetchone()[0],'results':c.execute('SELECT count(*) FROM '+segments.RECORDS).fetchone()[0]}

try:
 resources();identity=runtime.identity()
 path=ROOT/'docs/continuation/packed-input-scale-20261108/measure_scale.py'
 spec=importlib.util.spec_from_file_location('same_synthetic_scale',path);scale=importlib.util.module_from_spec(spec);spec.loader.exec_module(scale)
 with RuntimeWriter(OUT/'runtime'),pytest.MonkeyPatch.context() as patch:
  app=create_app(OUT/'runtime')
  with TestClient(app) as client:
   client.headers['Authorization']='Bearer '+app.state.tokens['owner']
   original=prep.demo_payload;patch.setattr(prep,'demo_payload',lambda:scale.generated(original,3,500,True))
   f=prepare_shadow(client,app,patch)
   with database(app.state.var_dir) as c:policy=copy.deepcopy(runtime.strategy(c,f['strategy']['id'])['content']['policy'])
   policy.update(id='unique60-self-authored-top-one',top_n=1,max_weight='1',cash_buffer='0.1');policy=ok(client,'/portfolio-policies',policy)
   f['config'].update(policy_id=policy['id'],parent_handoff=archive.DIRECT_HANDOFF,input_capture=archive.CONTRACT,compute_mode=prestate.MODE,compute_transport='JSON_V1',input_lineage='OFF',packed_archive_check='OFF',result_archive_check='OFF',result_storage=segments.CONTRACT,
    daily_schedule={**f['config']['daily_schedule'],'start_date':f['dates'][500],'end_date':f['dates'][559],'max_sessions':60})
   f['strategy']=ok(client,'/shadow-strategies',f['config']);assert f['strategy']['content']['config']['parent_handoff']==archive.DIRECT_HANDOFF
   ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
   initial=state(app,f);assert initial['quota']['pending_first_attempts']==60 and initial['quota']['used_bindings']==0
   write('initial.json',{'head':HEAD,'engine_identity':identity,'strategy':f['strategy']['id'],'account':f['account']['id'],'target_sessions':38,'planned_sessions':60,'parent_handoff':archive.DIRECT_HANDOFF,'symbols':3,'prior_history':500,
    'scope':'SELF_AUTHORED_WEEKDAY_CALENDAR_ROTATING_PRICES_NOT_EXCHANGE_DATA','compute_mode':prestate.MODE,'input_contract':archive.CONTRACT,'result_contract':segments.CONTRACT,
    'fixture_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'comparison':'Same generator/top-one policy as previous 37-commit managed scenario; new IDs and actual supervised worker/reference contract with explicit DIRECT_SYNTHETIC_V1. No padding; old scene never opened.','initial':initial,'max_seconds':21600,'resources':resources()})
   audit_budgets=[];direct_init=archive._DirectParentHandoff.__init__
   def observed_direct_init(self,c,s,budget):
    direct_init(self,c,s,budget);audit_budgets.append(budget)
   patch.setattr(archive._DirectParentHandoff,'__init__',observed_direct_init)
   freeze=inputs.freeze;prepare=prestate.prepare;execute=compute.execute
   def captured_freeze(c,s,row,fence,data,payload,**kw):
    raw=canonical(payload);assert len(raw)<=8*1048576,'measurement full-view memory guard'
    current.clear();current.update(raw=raw,day=payload['session_date'],run=row['id'])
    item={'date':payload['session_date'],'run_id':row['id'],'full_argument_bytes':len(raw),'full_argument_sha256':hashlib.sha256(raw).hexdigest(),'operation':kw.get('operation','advance')}
    try:
     ref=freeze(c,s,row,fence,data,payload,**kw)
     restored,env=archive.read(c,ref,inputs.scope(s,row,fence,kw.get('operation','advance')))
     assert canonical(restored)==raw,'reservation full bytes changed'
     stored=c.execute(f'SELECT d.* FROM {archive.DOCS} d JOIN {archive.BINDINGS} b ON d.account=b.account AND d.sha=b.doc_sha WHERE b.ref=?',(ref,)).fetchone()
     docraw=zlib.decompress(stored['packed']);assert len(docraw)==stored['raw_bytes']<=inputs.MAX_BYTES
     doc=inputs.decode(docraw);assert digest(docraw)==stored['sha'] and ref==archive.PREFIX+digest(docraw)
     assert inputs.encode(doc['input']['previous'])==inputs.encode(prestate.projection(payload['previous'],segmented=True))
     item.update(input_ref=ref,document_bytes=len(docraw),document_sha256=digest(docraw),parent_ref_sha256=digest(doc['parent_result_ref']),stored=True)
     captures[payload['session_date']]=item
     return ref
    except BaseException as exc:
     item.update(stored=False,error=getattr(exc,'detail',type(exc).__name__));raise
    finally:append('candidates.jsonl',item)
   def captured_prepare(s,row,fence,data,operation,payload,envelope):
    value=prepare(s,row,fence,data,operation,payload,envelope)
    # Called for old terminal ancestors too; only current compute is compared
    # below against its independently captured reservation, not older current.
    if row['id']==current.get('run'):assert canonical(payload)==current['raw']
    return value
   def checked_execute(operation,payload,binding,started,**kw):
    assert operation=='advance' and current['run']==binding['run_id']
    original_payload=json.loads(current['raw']);assert binding['prestate']['original_call_sha256']==digest(original_payload)
    compact=inputs.encode({'input':{k:v for k,v in payload.items() if k not in prestate.ALIASES},'binding':binding})
    tick=time.monotonic();golden=engine.advance_shadow(**original_payload);golden_seconds=time.monotonic()-tick
    try:golden_raw=segments.encode(golden)
    except BaseException as exc:
     current['measurement_refusal_phase']='ORACLE_PREFLIGHT_LIMIT'
     append('hook-failures.jsonl',{'run':binding['run_id'],'phase':'ORACLE_PREFLIGHT_LIMIT','detail':getattr(exc,'detail',str(exc)[:500])});raise
    def observed_start(evidence):
     append('started-processes.jsonl',{'run':binding['run_id'],'supervisor_pid':evidence.get('pid'),'scope':evidence.get('process_scope')})
     return started(evidence)
    tick=time.monotonic();result,evidence=execute(operation,payload,binding,observed_start,**kw);worker_seconds=time.monotonic()-tick
    raw=segments.encode(result);assert raw==golden_raw,'complete worker result differs from full original engine'
    assert evidence['root_exited'] and evidence['process_scope']['kernel_observation']=='ECHILD' and not evidence['recovery_allowed']
    item={'date':payload['session_date'],'run_id':binding['run_id'],'compact_compute_bytes':len(compact),'binding':binding,
     'full_result_sha256':digest(raw),'full_result_bytes':len(raw),'full_engine_equal':True,'worker_seconds':worker_seconds,'golden_seconds':golden_seconds,
     'worker_pid':evidence['process_scope']['worker_pid'],'supervisor_pid':evidence['pid'],'root_exited':True,'real_forward_days':0}
    computations.append(item);append('computations.jsonl',item)
    current['result_raw']=raw
    return result,evidence
   patch.setattr(inputs,'freeze',captured_freeze);patch.setattr(prestate,'prepare',captured_prepare);patch.setattr(compute,'execute',checked_execute)
   stage_stats={};local_stack=threading.local();stats_lock=threading.Lock();history_comparison=None
   def observe_stage(module,name):
    original=getattr(module,name);label=module.__name__.rsplit('.',1)[-1]+'.'+name
    @functools.wraps(original)
    def call(*a,**kw):
     if not hasattr(local_stack,'stack'):local_stack.stack=[]
     stack=local_stack.stack;frame=[time.perf_counter(),0.];stack.append(frame)
     try:return original(*a,**kw)
     finally:
      duration=time.perf_counter()-frame[0];stack.pop()
      if stack:stack[-1][1]+=duration
      with stats_lock:
       v=stage_stats.setdefault(label,{'calls':0,'inclusive_seconds':0.,'exclusive_seconds':0.})
       v['calls']+=1;v['inclusive_seconds']+=duration;v['exclusive_seconds']+=duration-frame[1]
    patch.setattr(module,name,call)
   for module,names in [(runtime,['recover_through','check_history','_active_sources','compute_for_run']),
                         (archive,['verify_history','for_run']),
                         (inputs,['freeze','load','link']), (compute,['execute'])]:
    for name in names:observe_stage(module,name)
   for number in range(1,39):
    r=resources();elapsed=time.monotonic()-START
    if samples:
     tail=samples[-3:];next_estimate=1.5*max(x['total_seconds'] for x in tail)*(number/max(1,number-1))**2
     reserve=max(900.,2*number*max(x['verification_seconds']+x['duplicate_seconds'] for x in tail)+180.)
     if elapsed+next_estimate+reserve+120>=21600:
      stopped={'kind':'AUDIT_TIME_RESERVE_STOP','next_session':number,'elapsed_seconds':elapsed,'next_estimate':next_estimate,'audit_reserve':reserve};write('rejection.json',stopped);break
    audit_budgets.clear();before=state(app,f);progress({'phase':'daily_api_start','session':number,'resources':r});total_tick=time.monotonic();tick=time.monotonic()
    with stats_lock:stage_stats.clear()
    tick=time.monotonic()
    reply=daily(client,f,499+number);api_seconds=time.monotonic()-tick
    with stats_lock:api_profile=copy.deepcopy(stage_stats)

    if reply.status_code!=200:
     try:after=state(app,f)
     except BaseException as exc:after={'state_read_error':getattr(exc,'detail',str(exc)[:500])}
     stopped={'kind':current.get('measurement_refusal_phase','PRODUCT_REFUSAL'),'session':number,'date':f['dates'][499+number],'http_status':reply.status_code,'error':reply.json().get('error'),
      'state_unchanged':after==before,'api_seconds':api_seconds,'state_before':before,'state_after':after}
     write('rejection.json',stopped);progress({'rejected':stopped});break
    value=reply.json();assert value['status']=='COMPLETED' and value['fence']==1
    api_committed.append({'id':value['id'],'date':value['trade_date'],'status':value['status']})
    public=value['result'];assert public['effective_forward_days']==0 and value['valid_forward_observation'] is False and value['real_forward_verified'] is False
    assert public['reconciliation']['status']=='EXACT'
    ledger=public['canonical_ledger'];fills=public['canonical_fills']
    assert len({x['event_id'] for x in ledger})==len(ledger) and len({x['fill_id'] for x in fills})==len(fills)
    if samples:
     assert sha(ledger[:samples[-1]['ledger_events']])==samples[-1]['ledger_sha256']
     assert sha(fills[:samples[-1]['fills']])==samples[-1]['fills_sha256']
    tick=time.monotonic()
    with database(app.state.var_dir) as c:
     s=runtime.strategy(c,f['strategy']['id']);row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(value['id'],)).fetchone()
     restored,env=archive.for_run(c,s,row);assert canonical(restored)==current['raw']
     full=segments.load(c,s,row);raw=segments.encode(full);assert raw==current['result_raw'] and inputs.public_result(full)==public
     assert s['state']['engine_result']==full and s['state']['session_date']==value['trade_date']
     archive.verify_commit(c,row['id'],value['decision_input_ref'],digest(public))
     q=packed.shared_capacity(c);assert q['used_bindings']==number and q['prestate_reference']['committed_runs']==number and q['segmented_result']['records']==number
     assert q['pending_first_attempts']==60-number and q['charged_content_bytes']<=16777216
    verification_seconds=time.monotonic()-tick
    duplicate_checked=number in (1,25,38,50,60);duplicate_seconds=0.0
    if duplicate_checked:
     snapshot=state(app,f);progress({'phase':'duplicate_api_start','session':number});tick=time.monotonic();repeat=daily(client,f,499+number);duplicate_seconds=time.monotonic()-tick
     assert repeat.status_code==200 and repeat.json()==value and state(app,f)==snapshot,'duplicate changed committed state'
    info=computations[-1];assert info['run_id']==value['id']
    item={'session':number,'run_id':value['id'],'date':value['trade_date'],**captures[value['trade_date']],
     'complete_result_bytes':len(raw),'complete_result_sha256':digest(raw),'segments':(len(raw)+segments.BLOCK-1)//segments.BLOCK,
     'compact_compute_bytes':info['compact_compute_bytes'],'ledger_events':len(ledger),'ledger_sha256':sha(ledger),'fills':len(fills),'fills_sha256':sha(fills),
     'charged_content_bytes':q['charged_content_bytes'],'remaining_content_bytes':q['remaining_content_bytes'],'api_seconds_including_oracle':api_seconds,
     'worker_seconds':info['worker_seconds'],'oracle_seconds':info['golden_seconds'],'verification_seconds':verification_seconds,'duplicate_seconds':duplicate_seconds,
     'parent_budget_scope':'API_AND_EXTRA_VERIFICATION_AND_DUPLICATE_DISTINCT_CONTEXTS_NOT_ONE_REQUEST', 'parent_budgets':[{'nodes':b.nodes,'bytes':b.bytes,'references':b.references} for b in audit_budgets], 'api_profile':api_profile,'total_seconds':time.monotonic()-total_tick,'original_input_exact':True,'worker_full_result_exact':True,'stored_full_result_exact':True,'duplicate_checked':duplicate_checked,'duplicate_state_unchanged':True if duplicate_checked else None,'real_forward_days':0}
    samples.append(item);append('samples.jsonl',item);current.clear()
    progress({'completed':number,'input_bytes':item['document_bytes'],'result_bytes':len(raw),'archive_bytes':q['charged_content_bytes'],'total_seconds':item['total_seconds'],'real_days':0})
    if number in (12,17,37,38,49,50,51,52,60):write('checkpoint-'+str(number)+'.json',{'sample':item,'resources':resources(),'not_real_observation':True})
   progress({'phase':'final_audit_start','completed':len(samples)})
   final=state(app,f);write('pre-audit-state.json',final)
   audit={};report=review=None
   if samples:
    for name,path,body in (
     ('report','/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':samples[-1]['date']}),
     ('review','/shadow-reviews',{'strategy_version':f['strategy']['id']})):
     try:
      value=ok(client,path,body);assert client.get('/api/v1'+path+'/'+value['id']).json()==value
      if name=='review':assert value['content']['effective_real_observation_days']==0 and value['content']['live_permission'] is False
      audit[name]={'id':value['id'],'get_exact':True}
     except BaseException as exc:audit[name]={'error':getattr(exc,'detail',str(exc)[:500])};final_errors.append(name)
    try:
     with database(app.state.var_dir) as c:
      s=runtime.strategy(c,f['strategy']['id']);rows=c.execute("SELECT * FROM shadow_daily_runs WHERE strategy_id=? AND status IN ('COMPLETED','RECONCILED_MISSING') ORDER BY trade_date,id",(s['id'],)).fetchall()
      assert len(rows)==len(samples)
      for row,item in zip(rows,samples):
       full=segments.load(c,s,row);raw=segments.encode(full);assert digest(raw)==item['complete_result_sha256'] and len(raw)==item['complete_result_bytes']
       payload,_=archive.read(c,json.loads(row['content'])['decision_input_ref'],inputs.scope(s,row,row['fence']))
       assert digest(payload)==item['full_argument_sha256']
      audit['all_results_and_input_hashes']=True
      audit['history']=runtime.check_history(c,f['account']['id'])
    except BaseException as exc:audit['archive_error']=getattr(exc,'detail',str(exc)[:1000]);final_errors.append('archive')
   assert runtime.identity()==identity and subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()==HEAD
   assert not subprocess.check_output(['git','status','--porcelain','--untracked-files=no'],cwd=ROOT,text=True)
   assert all(hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==h for n,h in CODE['sha256'].items())
   result={'head':HEAD,'source_sha256':CODE['sha256'],'profile_timing_notice':'wall time; exclusive subtracts only instrumented same-thread children, not CPU time; no legacy performance probe in this run','target_sessions':38,'planned_sessions':60,'parent_handoff':archive.DIRECT_HANDOFF,'committed_and_daily_verified':len(samples),'full_25_passed':len(samples)>=25 and not final_errors,'full_38_passed':len(samples)==38 and not final_errors,'full_60_passed':False,
    'crossed_previous_25':len(samples)>=25,'crossed_previous_38':len(samples)>=38,'crossed_previous_50':len(samples)>=50,'symbols':3,'prior_history':500,'input_contract':archive.CONTRACT,'result_contract':segments.CONTRACT,'compute_mode':prestate.MODE,
    'history_comparison':history_comparison,'rejection':stopped,'final_audit':audit,'final_audit_errors':final_errors,'final_state':final,'last':samples[-1] if samples else None,
    'elapsed_seconds_before_close':time.monotonic()-START,'resources':resources(),'production_limits_changed':False,'real_forward_days':0,'live_enabled':False,
    'scope':'NEW_UP_TO_38_EXPLICIT_DIRECT_ACTUAL_WORKER_3_SYMBOL_500_HISTORY_DUPLICATE_1_25_38_NO_REAL_DAYS'}
  write('closed-state.json',{'writer_context_next_exit':True,'testclient_closed':True,'no_session_recovery_claim':True})
 result.update(writer_closed=True,elapsed_seconds=time.monotonic()-START)
 write('result.json',result);progress({'result':result})
except BaseException as exc:
 write('failure.json',{'exception':type(exc).__name__,'detail':getattr(exc,'detail',str(exc)[:2000]),'committed_and_daily_verified':len(samples),'completed_api_responses':api_committed,'durable_commit_count':'NOT_DEDUCED_FROM_VERIFIED_SAMPLE_COUNT','elapsed_seconds':time.monotonic()-START})
 raise
