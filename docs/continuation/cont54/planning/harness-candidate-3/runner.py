"""Stream a single frozen final phase. No automatic retries or cleanup."""
import argparse,fcntl,os,platform,signal,subprocess,sys,time,selectors
from common import *

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('phase',choices=['preflight',*PHASES]);p.add_argument('--attempt');p.add_argument('--planned-bytes',type=int);p.add_argument('--development-round',choices=['round1','round2','round3']);p.add_argument('--specialized-recovery',action='store_true')
    p.add_argument('--freeze',type=Path);p.add_argument('--execute',action='store_true')
    p.add_argument('--budget',type=Path,default=BUDGET_PATH)
    args=sys.argv[1:];split=args.index('--') if '--' in args else len(args)
    extra=args[split+1:]
    a=p.parse_args(args[:split]);budget=load_budget(a.budget)
    if a.specialized_recovery:raise ValueError('Specialized recovery has no separate entrypoint; final backend full suite only')
    if a.phase=='preflight':
        if not a.attempt or a.freeze or not a.development_round:raise ValueError('Preflight requires attempt and no final freeze')
        metadata_names=['VERSION','RELEASE.json','README.md','Plan.md','requirements.lock','apps/web/pnpm-lock.yaml',str(BUDGET_PATH.relative_to(ROOT))]
        metadata_names.extend(str(p.relative_to(ROOT)) for p in walk(ROOT/'tests') if p.suffix not in EXT)
        metadata_names.extend(n for n in ('pytest.ini','pyproject.toml','conftest.py') if (ROOT/n).is_file())
        f={'attempt':a.attempt,'source_sha256':digest(source_map()),'budget':budget,'budget_file':str(BUDGET_PATH.relative_to(ROOT)),'budget_sha256':sha(BUDGET_PATH),'files':source_map(),'metadata_files':{n:metadata_hash(n) for n in metadata_names},'harness_files':harness_map(),'code_commit':'DEVELOPMENT_NOT_FINAL'}
    else:
        if not a.freeze or a.attempt or a.development_round or a.specialized_recovery:raise ValueError('Final phase requires freeze and no attempt override')
        f=verify_freeze(a.freeze)
    freeze_hash=sha(a.freeze) if a.freeze else None
    attempt=f['attempt']
    if not attempt or '/' in attempt or '..' in attempt:raise ValueError('Unsafe attempt')
    if a.phase!='preflight' and attempt!='candidate-3':raise ValueError('Only approved candidate-3 final execution')
    if a.phase=='preflight' and not attempt.startswith('candidate-3-preflight-'):raise ValueError('Dedicated candidate3 preflight attempt required')
    budget=load_budget(a.budget)
    if a.budget.resolve()!=ROOT/f['budget_file'] or budget!=f['budget']:raise ValueError('Require identical frozen budget')
    limits=dict(budget['phase_limits'][a.phase])
    if a.phase=='preflight':
        if not a.planned_bytes or not 0<a.planned_bytes<=limits['runtime_bytes']:raise ValueError('Preflight needs positive --planned-bytes within development allocation')
        limits['runtime_bytes']=a.planned_bytes
        limits['remaining_required_bytes']+=a.planned_bytes
    elif a.planned_bytes is not None:raise ValueError('Final budget overrides forbidden')
    work=Path(budget['runtime_root']).resolve()/attempt/a.phase
    if not work.resolve().is_relative_to(Path(budget['runtime_root'])) or any(p.is_symlink() for p in (work,*work.parents)):raise ValueError('Runtime must stay in exact CONT54 root without symlinks')
    round_id=int(a.development_round[-1]) if a.phase=='preflight' else 4
    evidence=ROOT/'docs/continuation/cont54/evidence'/attempt/('preflight' if a.phase=='preflight' else 'round-4')
    label='preflight' if a.phase=='preflight' else 'final-'+a.phase
    commands={'backend':[str(PY),'-m','pytest','-p','retain_temp','tests','-q','-o','tmp_path_retention_policy=all','--basetemp='+str(work/'py'),'--junitxml='+str(evidence/(label+'.xml'))], 'frontend':['npm','--prefix','apps/web','test'],'build':['npm','--prefix','apps/web','run','build'],'browser':[str(PY),'scripts/validate-release.py']}
    if a.phase=='preflight':
        if not extra:raise ValueError('Preflight requires explicit command after --')
        command=extra
    elif a.phase=='package':
        if extra:raise ValueError('Package command must be frozen')
        command=[str(PY),str(HARNESS/'package-sequence.py'),'--freeze',str(a.freeze.resolve())]
    else:
        if extra:raise ValueError('Command override forbidden')
        command=commands[a.phase]
    if not a.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','command':command,'work':str(work),'receipt':str(evidence/(label+'.json'))}));return
    lock=open('/workspace/cont54-verification.lock','a+')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    import psutil
    for proc in psutil.process_iter(['pid','cmdline']):
        argv=proc.info['cmdline'] or []
        if proc.pid!=os.getpid() and (argv[1:3]==['-m','pytest'] or any(Path(x).name in {'validate-release.py','verify.py'} for x in argv[1:3])):
            raise RuntimeError('Existing verification process; inspect pid '+str(proc.pid))
    if work.exists() or any((evidence/(label+x)).exists() for x in ('.json','.log','.xml','-coordinator.json','-capacity.jsonl')):raise RuntimeError('Attempt exists; preserve and inspect receipt')
    if a.phase=='backend' and (Path(budget['runtime_root'])/'specialized-recovery-candidate-3-once.json').exists():raise RuntimeError('Single recovery reservation consumed; no new candidate/retry authorized')
    free=budget_capacity(budget,limits['remaining_required_bytes'])
    development_marker=None
    if a.phase=='preflight':
        import development
        development_marker=development.prepare(budget,a.development_round,attempt,a.planned_bytes,free)
    if a.phase in PHASES and a.phase!='backend':
        previous=PHASES[PHASES.index(a.phase)-1]
        prior=json.loads((evidence/('final-'+previous+'.json')).read_text())
        if prior['status']!='PASS' or prior['freeze_sha256']!=freeze_hash:raise RuntimeError('Prior complete phase has not passed this freeze')
    dist_before=None
    if a.phase in ('browser','package'):
        built=json.loads((evidence/'final-dist.json').read_text())
        if built['source_sha256']!=f['source_sha256'] or built['freeze_sha256']!=freeze_hash:raise RuntimeError('Build identity mismatch')
        dist_before={str(x.relative_to(ROOT)):sha(x) for x in walk(ROOT/'apps/web/dist')}
        if dist_before!=built['files']:raise RuntimeError('Built dist changed')
    work.mkdir(parents=True);(work/'tmp').mkdir();evidence.mkdir(parents=True,exist_ok=True)
    env={**os.environ,'ASHARE_VAR_DIR':str(work/'bootstrap-runtime'),'TMPDIR':str(work/'tmp'),'TMP':str(work/'tmp'),'TEMP':str(work/'tmp'),'PYTHONPATH':str(HARNESS)+':'+str(ROOT),'PYTHONDONTWRITEBYTECODE':'1','PYTHONUNBUFFERED':'1','ASHARE_EVIDENCE_DIR':str(evidence/'browser'),'CHROMIUM_PATH':'/usr/bin/chromium','NPM_CONFIG_CACHE':str(work/'npm-cache'),'npm_config_cache':str(work/'npm-cache'),'NODE_COMPILE_CACHE':str(work/'node-compile-cache'),'CI':'1','npm_config_update_notifier':'false'}
    env.pop('CONT54_RECOVERY_ROOT',None)
    recovery_marker=None
    if a.phase=='backend':
        recovery=work/'specialized-recovery';recovery.mkdir()
        env['CONT54_RECOVERY_ROOT']=str(recovery)
        recovery_marker=Path(budget['runtime_root'])/'specialized-recovery-candidate-3-once.json'
        # Exclusive creation is permanent: launch failure or failed tests never release it.
        write_new(recovery_marker,{'attempt':attempt,'phase':'backend','reserved_at':stamp(),'freeze_sha256':freeze_hash,'budget_sha256':f['budget_sha256'],'root':str(recovery),'limit_bytes':budget['specialized_recovery_suballocation_bytes'],'max_executions':1,'approval_sha256':verify_approval(),'reservation_released':False})
    if a.phase=='browser':env['ASHARE_RELEASE_VAR']=str(work/'managed-runtime')
    state={'status':'RUNNING','phase':a.phase,'command':command,'pid':None,'supervisor_pid':os.getpid(),'started_at':stamp(),'work':str(work),'source_sha256':f['source_sha256'],'freeze_sha256':freeze_hash,'storage_free_before':free,'monitor':'BEST_EFFORT_NOT_FILESYSTEM_QUOTA','budget_bytes':budget['total_budget_bytes'],'phase_limits':limits,'budget_sha256':f['budget_sha256'],'development_round':a.development_round,'specialized_recovery':a.phase=='backend','specialized_recovery_reservation':str(recovery_marker) if recovery_marker else None}
    lifecycle=evidence/(label+'-coordinator.json');write_new(lifecycle,state)
    def update():lifecycle.write_text(json.dumps(state,indent=2)+'\n')
    def phase_capacity():
        seen=budget_capacity(budget)
        growth=max(0,free['/workspace']-seen['/workspace'])
        state['workspace_growth_bytes']=growth
        if growth>limits['runtime_bytes']:raise RuntimeError('Phase total workspace growth limit exceeded')
        if development_marker:development.monitor(budget,development_marker,seen)
        if a.phase=='backend' and max(tree_bytes(work/'specialized-recovery').values())>budget['specialized_recovery_suballocation_bytes']:raise RuntimeError('Specialized recovery subtree exceeds256MiB')
        return seen
    started=time.monotonic();aborted=False
    def interrupted(signum,frame):raise RuntimeError('Supervisor signal '+str(signum))
    signal.signal(signal.SIGTERM,interrupted)
    signal.signal(signal.SIGHUP,interrupted)
    log_bytes=observation_bytes=0;next_observation=started
    def stop_child(reason):
        nonlocal aborted
        aborted=True;state['abort_reason']=str(reason)
        # Stop first: inability to write evidence must not leave the child running.
        try:os.killpg(child.pid,signal.SIGTERM)
        except ProcessLookupError:pass
        try:child.wait(timeout=10)
        except subprocess.TimeoutExpired:pass
        try:os.killpg(child.pid,signal.SIGKILL)
        except ProcessLookupError:pass
        child.wait()
        update()
    with (evidence/(label+'.log')).open('xb') as log,(evidence/(label+'-capacity.jsonl')).open('xb') as observations:
        try:child=subprocess.Popen(command,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
        except Exception as exc:
            state.update(status='FAIL',abort_reason='Launch failed: '+str(exc),finished_at=stamp());update();write_new(evidence/(label+'.json'),state);raise
        state['pid']=child.pid;update()
        selector=selectors.DefaultSelector();selector.register(child.stdout,selectors.EVENT_READ)
        try:
            while selector.get_map() or child.poll() is None:
                if time.monotonic()-started>limits['timeout_seconds']:raise RuntimeError('Phase wall timeout exceeded')
                if time.monotonic()>=next_observation:
                    seen=phase_capacity();runtime=tree_bytes(work)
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
            phase_capacity()
            state['runtime_last']=tree_bytes(work)
            if max(state['runtime_last'].values())>limits['runtime_bytes']:raise RuntimeError('Final phase runtime budget exceeded')
        except (Exception,KeyboardInterrupt) as exc:stop_child(exc)
        finally:
            selector.close();child.stdout.close()
            state['log_bytes']=log_bytes;state['observation_bytes']=observation_bytes
    changed=False
    try:
        if a.freeze:verify_freeze(a.freeze)
        elif digest(source_map())!=f['source_sha256'] or harness_map()!=f['harness_files'] or {n:metadata_hash(n) for n in metadata_names}!=f['metadata_files']:raise ValueError('Preflight source/harness/metadata changed while running')
        if dist_before is not None and dist_before!={str(x.relative_to(ROOT)):sha(x) for x in walk(ROOT/'apps/web/dist')}:changed=True
    except Exception as exc:changed=True;state['identity_error']=str(exc)
    state.update(status='PASS' if child.returncode==0 and not aborted and not changed else 'FAIL',exit_code=child.returncode,finished_at=stamp(),elapsed_seconds=round(time.monotonic()-started,3),inputs_unchanged=not changed)
    update()
    inputs=f['metadata_files'];files=f['files'];locks={n:sha(ROOT/n) for n in ('requirements.lock','apps/web/pnpm-lock.yaml')}
    receipt={**state,'schema_version':2,'source_scope':SCOPE,'source_extensions':EXT,'round_id':round_id,'label':label,'files':files,'dependency_locks':locks,'data_inputs':inputs,'data_version':'repo-input-v1:'+digest({'source_defined_fixtures':files,'explicit_files':inputs}),'code_commit':f['code_commit'],'environment':{'python':platform.python_version(),'os':platform.platform()},'log':label+'.log','log_sha256':sha(evidence/(label+'.log')),'reviewer':None,'review_note':'Actual command result only; independent acceptance required.'}
    if state['status']!='PASS' and receipt['exit_code']==0:receipt['exit_code']=1
    write_new(evidence/(label+'.json'),receipt)
    if a.phase=='build' and state['status']=='PASS':write_new(evidence/'final-dist.json',{'source_sha256':f['source_sha256'],'freeze_sha256':freeze_hash,'files':{str(x.relative_to(ROOT)):sha(x) for x in walk(ROOT/'apps/web/dist')},'coordinator_sha256':sha(lifecycle)})
    print(json.dumps({k:state[k] for k in ('status','phase','exit_code','finished_at')}));raise SystemExit(0 if state['status']=='PASS' else 1)
if __name__=='__main__':main()
