"""Stream a single frozen final phase. No automatic retries or cleanup."""
import argparse,fcntl,os,platform,signal,subprocess,sys,time,selectors
from common import *

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('phase',choices=['backend','frontend','build','browser','package'])
    p.add_argument('--freeze',type=Path,required=True);p.add_argument('--execute',action='store_true')
    p.add_argument('--budget',type=Path,required=True)
    args=sys.argv[1:];split=args.index('--') if '--' in args else len(args)
    extra=args[split+1:]
    a=p.parse_args(args[:split]);f=verify_freeze(a.freeze);attempt=f['attempt']
    if not attempt or '/' in attempt or '..' in attempt:raise ValueError('Unsafe attempt')
    budget=load_budget(a.budget)
    if a.budget.resolve()!=ROOT/f['budget_file'] or budget!=f['budget']:raise ValueError('Require identical frozen budget')
    limits=budget['phase_limits'][a.phase]
    work=Path(budget['runtime_root']).resolve()/attempt/a.phase
    if not work.is_relative_to(Path('/workspace')):raise ValueError('Runtime must be workspace')
    evidence=ROOT/'docs/continuation/cont52/evidence'/attempt/'round-4'
    label='final-'+a.phase
    commands={'backend':[str(PY),'-m','pytest','-p','retain_temp','tests','-q','-o','tmp_path_retention_policy=all','--basetemp='+str(work/'py'),'--junitxml='+str(evidence/(label+'.xml'))], 'frontend':['npm','--prefix','apps/web','test'],'build':['npm','--prefix','apps/web','run','build'],'browser':[str(PY),'scripts/validate-release.py']}
    if a.phase=='package':
        if not extra:raise ValueError('Package needs reviewed explicit command after --')
        command=extra
    else:
        if extra:raise ValueError('Command override forbidden')
        command=commands[a.phase]
    if not a.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','command':command,'work':str(work),'receipt':str(evidence/(label+'.json'))}));return
    lock=open('/workspace/cont52-verification.lock','a+')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    import psutil
    for proc in psutil.process_iter(['pid','cmdline']):
        argv=proc.info['cmdline'] or []
        if proc.pid!=os.getpid() and (argv[1:3]==['-m','pytest'] or any(Path(x).name in {'validate-release.py','verify.py'} for x in argv[1:3])):
            raise RuntimeError('Existing verification process; inspect pid '+str(proc.pid))
    if work.exists() or any((evidence/(label+x)).exists() for x in ('.json','.log','.xml','-coordinator.json','-capacity.jsonl')):raise RuntimeError('Attempt exists; preserve and inspect receipt')
    free=budget_capacity(budget)
    if free['/workspace']<limits['remaining_required_bytes']:raise RuntimeError('Insufficient complete remaining budget')
    dist_before=None
    if a.phase in ('browser','package'):
        built=json.loads((evidence/'final-dist.json').read_text())
        if built['source_sha256']!=f['source_sha256'] or built['freeze_sha256']!=sha(a.freeze):raise RuntimeError('Build identity mismatch')
        dist_before={str(x.relative_to(ROOT)):sha(x) for x in walk(ROOT/'apps/web/dist')}
        if dist_before!=built['files']:raise RuntimeError('Built dist changed')
    work.mkdir(parents=True);(work/'tmp').mkdir();evidence.mkdir(parents=True,exist_ok=True)
    env={**os.environ,'ASHARE_VAR_DIR':str(work/'bootstrap-runtime'),'TMPDIR':str(work/'tmp'),'TMP':str(work/'tmp'),'TEMP':str(work/'tmp'),'PYTHONPATH':str(HARNESS)+':'+str(ROOT),'PYTHONDONTWRITEBYTECODE':'1','PYTHONUNBUFFERED':'1','CONT52_RUNTIME':str(work),'ASHARE_EVIDENCE_DIR':str(evidence/'browser'),'CHROMIUM_PATH':'/usr/bin/chromium'}
    if a.phase=='browser':env['ASHARE_RELEASE_VAR']=str(work/'managed-runtime')
    state={'status':'RUNNING','phase':a.phase,'command':command,'pid':None,'supervisor_pid':os.getpid(),'started_at':stamp(),'work':str(work),'source_sha256':f['source_sha256'],'freeze_sha256':sha(a.freeze),'storage_free_before':free,'monitor':'BEST_EFFORT_NOT_FILESYSTEM_QUOTA','budget_bytes':budget['total_budget_bytes'],'phase_limits':limits,'budget_sha256':f['budget_sha256']}
    lifecycle=evidence/(label+'-coordinator.json');write_new(lifecycle,state)
    def update():lifecycle.write_text(json.dumps(state,indent=2)+'\n')
    started=time.monotonic();aborted=False
    log_bytes=observation_bytes=0;next_observation=started
    def stop_child(reason):
        nonlocal aborted
        aborted=True;state['abort_reason']=str(reason);update()
        try:os.killpg(child.pid,signal.SIGTERM)
        except ProcessLookupError:pass
        try:child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            try:os.killpg(child.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            child.wait()
    with (evidence/(label+'.log')).open('xb') as log,(evidence/(label+'-capacity.jsonl')).open('xb') as observations:
        child=subprocess.Popen(command,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
        state['pid']=child.pid;update()
        selector=selectors.DefaultSelector();selector.register(child.stdout,selectors.EVENT_READ)
        try:
            while selector.get_map() or child.poll() is None:
                if time.monotonic()-started>limits['timeout_seconds']:raise RuntimeError('Phase wall timeout exceeded')
                if time.monotonic()>=next_observation:
                    seen=budget_capacity(budget);runtime=tree_bytes(work)
                    state['runtime_last']=runtime
                    if max(runtime.values())>limits['runtime_bytes']:raise RuntimeError('Phase runtime budget exceeded')
                    row=(json.dumps({'at':stamp(),'free':seen,'runtime':runtime})+'\n').encode()
                    if observation_bytes+len(row)>budget['observation_max_bytes']:raise RuntimeError('Capacity observation log limit exceeded')
                    observations.write(row);observations.flush();observation_bytes+=len(row)
                    next_observation=time.monotonic()+budget['observation_interval_seconds']
                for key,_ in selector.select(timeout=0.2):
                    chunk=os.read(key.fileobj.fileno(),65536)
                    if not chunk:selector.unregister(key.fileobj);continue
                    allowed=limits['log_bytes']-log_bytes
                    log.write(chunk[:allowed]);log.flush();log_bytes+=min(len(chunk),allowed)
                    if len(chunk)>allowed:raise RuntimeError('Phase output byte limit exceeded; accepted prefix retained')
            child.wait()
            budget_capacity(budget)
            state['runtime_last']=tree_bytes(work)
            if max(state['runtime_last'].values())>limits['runtime_bytes']:raise RuntimeError('Final phase runtime budget exceeded')
        except (Exception,KeyboardInterrupt) as exc:stop_child(exc)
        finally:
            selector.close();child.stdout.close()
            state['log_bytes']=log_bytes;state['observation_bytes']=observation_bytes
    changed=False
    try:
        verify_freeze(a.freeze)
        if dist_before is not None and dist_before!={str(x.relative_to(ROOT)):sha(x) for x in walk(ROOT/'apps/web/dist')}:changed=True
    except Exception as exc:changed=True;state['identity_error']=str(exc)
    state.update(status='PASS' if child.returncode==0 and not aborted and not changed else 'FAIL',exit_code=child.returncode,finished_at=stamp(),elapsed_seconds=round(time.monotonic()-started,3),inputs_unchanged=not changed)
    update()
    inputs=f['metadata_files'];files=f['files'];locks={n:sha(ROOT/n) for n in ('requirements.lock','apps/web/pnpm-lock.yaml')}
    receipt={**state,'schema_version':2,'source_scope':SCOPE,'source_extensions':EXT,'round_id':4,'label':label,'files':files,'dependency_locks':locks,'data_inputs':inputs,'data_version':'repo-input-v1:'+digest({'source_defined_fixtures':files,'explicit_files':inputs}),'code_commit':f['code_commit'],'environment':{'python':platform.python_version(),'os':platform.platform()},'log':label+'.log','log_sha256':sha(evidence/(label+'.log')),'reviewer':None,'review_note':'Actual command result only; independent acceptance required.'}
    if state['status']!='PASS' and receipt['exit_code']==0:receipt['exit_code']=1
    write_new(evidence/(label+'.json'),receipt)
    if a.phase=='build' and state['status']=='PASS':write_new(evidence/'final-dist.json',{'source_sha256':f['source_sha256'],'freeze_sha256':sha(a.freeze),'files':{str(x.relative_to(ROOT)):sha(x) for x in walk(ROOT/'apps/web/dist')},'coordinator_sha256':sha(lifecycle)})
    print(json.dumps({k:state[k] for k in ('status','phase','exit_code','finished_at')}));raise SystemExit(0 if state['status']=='PASS' else 1)
if __name__=='__main__':main()
