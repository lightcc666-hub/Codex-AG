"""Stream a single frozen final phase. No automatic retries or cleanup."""
import argparse,fcntl,os,platform,signal,subprocess,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'evidence/harness'))
from common import *

SUPPLEMENT_PATH=Path(__file__).with_suffix('.manifest.json')
SUPPLEMENT=json.loads(SUPPLEMENT_PATH.read_text())
SUPPLEMENT_SHA=sha(SUPPLEMENT_PATH)
def verify_supplement(freeze):
    if sha(SUPPLEMENT_PATH)!=SUPPLEMENT_SHA or sha(Path(__file__))!=SUPPLEMENT['ops_sha256']:raise RuntimeError('Retry supplement changed')
    if sha(ROOT/SUPPLEMENT['original_runner'])!=SUPPLEMENT['original_runner_sha256'] or sha(freeze)!=SUPPLEMENT['freeze_sha256']:raise RuntimeError('Retry original identity changed')
    if not (ROOT/'.venv').is_symlink() or (ROOT/'.venv').resolve()!=Path(SUPPLEMENT['venv_target']).resolve():raise RuntimeError('Verified venv path changed')
    if any(sha(ROOT/n)!=h for n,h in SUPPLEMENT['locks'].items()):raise RuntimeError('Dependency lock changed')
    if sha(ROOT/SUPPLEMENT['original_failure_receipt'])!=SUPPLEMENT['original_failure_sha256']:raise RuntimeError('Original failure changed')
    for name,row in SUPPLEMENT['copied_build_evidence'].items():
        if sha(ROOT/row['source'])!=row['sha256'] or sha(ROOT/SUPPLEMENT['evidence']/name)!=row['sha256']:raise RuntimeError('Copied build provenance changed')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('phase',choices=['browser'])
    p.add_argument('--freeze',type=Path,required=True);p.add_argument('--execute',action='store_true')
    p.add_argument('--work-root',type=Path,default=Path('/workspace/cont52-runs/browser-retry1'))
    p.add_argument('--remaining-budget-gib',type=float,default=21)
    args=sys.argv[1:];split=args.index('--') if '--' in args else len(args)
    extra=args[split+1:]
    a=p.parse_args(args[:split]);verify_supplement(a.freeze);f=verify_freeze(a.freeze);attempt=f['attempt']
    if not attempt or '/' in attempt or '..' in attempt:raise ValueError('Unsafe attempt')
    work=a.work_root.resolve()/attempt/a.phase
    if not work.is_relative_to(Path('/workspace')):raise ValueError('Runtime must be workspace')
    evidence=ROOT/'docs/continuation/cont52/evidence'/attempt/'round-4-browser-retry1'
    label='final-'+a.phase
    if str(work)!=SUPPLEMENT['runtime'] or str(evidence.relative_to(ROOT))!=SUPPLEMENT['evidence']:raise RuntimeError('Retry output routing changed')
    commands={'backend':[str(PY),'-m','pytest','-p','retain_temp','tests','-q','-o','tmp_path_retention_policy=all','--basetemp='+str(work/'py'),'--junitxml='+str(evidence/(label+'.xml'))], 'frontend':['npm','--prefix','apps/web','test'],'build':['npm','--prefix','apps/web','run','build'],'browser':[str(PY),'scripts/validate-release.py']}
    if a.phase=='package':
        if not extra:raise ValueError('Package needs reviewed explicit command after --')
        command=extra
    else:
        if extra:raise ValueError('Command override forbidden')
        command=commands[a.phase]
    if command!=SUPPLEMENT['command']:raise RuntimeError('Retry command changed')
    if not a.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','command':command,'work':str(work),'receipt':str(evidence/(label+'.json'))}));return
    lock=open('/workspace/cont52-verification.lock','a+')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    import psutil
    for proc in psutil.process_iter(['pid','cmdline']):
        argv=proc.info['cmdline'] or []
        if proc.pid!=os.getpid() and (argv[1:3]==['-m','pytest'] or any(Path(x).name in {'validate-release.py','verify.py'} for x in argv[1:3])):
            raise RuntimeError('Existing verification process; inspect pid '+str(proc.pid))
    if work.exists() or any((evidence/(label+x)).exists() for x in ('.json','.log','.xml','-coordinator.json')):raise RuntimeError('Attempt exists; preserve and inspect receipt')
    free=check_free()
    if a.remaining_budget_gib<2 or free['/workspace']<a.remaining_budget_gib*GIB:raise RuntimeError('Insufficient complete remaining budget')
    # Fixed initial environment baseline counts dependencies/development/failed attempts too.
    initial=32034643968
    if initial-free['/workspace']>(55*GIB//2):raise RuntimeError('Cumulative 27.5GiB envelope exhausted')
    dist_before=None
    if a.phase in ('browser','package'):
        built=json.loads((evidence/'final-dist.json').read_text())
        if built['source_sha256']!=f['source_sha256'] or built['freeze_sha256']!=sha(a.freeze):raise RuntimeError('Build identity mismatch')
        dist_before={str(x.relative_to(ROOT)):sha(x) for x in walk(ROOT/'apps/web/dist')}
        if dist_before!=built['files']:raise RuntimeError('Built dist changed')
    work.mkdir(parents=True);(work/'tmp').mkdir();evidence.mkdir(parents=True,exist_ok=True)
    env={**os.environ,'ASHARE_VAR_DIR':str(work/'bootstrap-runtime'),'TMPDIR':str(work/'tmp'),'TMP':str(work/'tmp'),'TEMP':str(work/'tmp'),'PYTHONPATH':str(HARNESS)+':'+str(ROOT),'PYTHONDONTWRITEBYTECODE':'1','PYTHONUNBUFFERED':'1','CONT52_RUNTIME':str(work),'ASHARE_EVIDENCE_DIR':str(evidence/'browser'),'CHROMIUM_PATH':'/usr/bin/chromium'}
    if a.phase=='browser':env['ASHARE_RELEASE_VAR']=str(work/'managed-runtime')
    state={'status':'RUNNING','phase':a.phase,'command':command,'pid':None,'supervisor_pid':os.getpid(),'started_at':stamp(),'work':str(work),'source_sha256':f['source_sha256'],'freeze_sha256':sha(a.freeze),'storage_free_before':free,'monitor':'BEST_EFFORT_NOT_FILESYSTEM_QUOTA','budget_bytes':(55*GIB//2)}
    state.update(supplement_sha256=SUPPLEMENT_SHA,ops_sha256=SUPPLEMENT['ops_sha256'],environment_repair='REPOSITORY_VENV_SYMLINK_TO_EXISTING_LOCKED_ENVIRONMENT')
    lifecycle=evidence/(label+'-coordinator.json');write_new(lifecycle,state)
    def update():lifecycle.write_text(json.dumps(state,indent=2)+'\n')
    started=time.monotonic();aborted=False
    with (evidence/(label+'.log')).open('x') as log,(evidence/(label+'-capacity.jsonl')).open('x') as observations:
        child=subprocess.Popen(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        state['pid']=child.pid;update()
        while child.poll() is None:
            try:
                seen=check_free()
                if initial-seen['/workspace']>(55*GIB//2):raise RuntimeError('Cumulative 27.5GiB envelope exceeded')
                observations.write(json.dumps({'at':stamp(),'free':seen})+'\n');observations.flush()
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:pass
            except (RuntimeError,KeyboardInterrupt) as exc:
                aborted=True;state['abort_reason']=str(exc);update()
                try:os.killpg(child.pid,signal.SIGTERM)
                except ProcessLookupError:pass
                try:child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid,signal.SIGKILL);child.wait()
                break
    changed=False
    try:
        verify_supplement(a.freeze)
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
