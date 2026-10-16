"""CONT49 coordinator. No work runs without --execute. Never installs or deletes.
Use one phase at a time from one supervising terminal. This is not a scheduler.
"""
from pathlib import Path
import argparse,datetime,fcntl,hashlib,json,os,shutil,subprocess,sys,time
ROOT=Path('/workspace/Codex-AG');PY=ROOT/'.venv/bin/python'
SCOPE=('apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts')
EXT={'.py','.ts','.tsx','.css','.cjs','.mjs','.json'}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def snapshot():
    return {str(p.relative_to(ROOT)):sha(p) for base in SCOPE for p in sorted((ROOT/base).rglob('*')) if p.is_file() and '__pycache__' not in str(p) and p.suffix in EXT}
def stamp():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('phase',choices=['build','frontend','backend','browser','package'])
    p.add_argument('--execute',action='store_true');p.add_argument('--attempt',default='final')
    p.add_argument('--freeze',default='docs/continuation/cont49/planning/final-source.json')
    p.add_argument('--temp-root',default='/workspace/c49-final')
    p.add_argument('--secondary-root',default='/tmp/c49-final-secondary')
    p.add_argument('--min-free-gib',type=float,default=6.0)
    args=sys.argv[1:]
    split=args.index('--') if '--' in args else len(args)
    command=args[split+1:] if split<len(args) else []
    a=p.parse_args(args[:split])
    if a.phase=='backend' and a.min_free_gib<6.0:p.error('Backend total storage floor must remain at least 6 GiB')
    if not a.attempt.replace('-','').replace('_','').isalnum():p.error('Invalid attempt name')
    work=Path(a.temp_root)/f'{a.attempt}-{a.phase}'
    secondary=Path(a.secondary_root)/f'{a.attempt}-{a.phase}'
    evidence=ROOT/'docs/continuation/cont49/evidence'/a.attempt
    label='final-'+a.phase;rounddir=evidence/'round-4'
    commands={'build':['npm','--prefix','apps/web','run','build'],'frontend':['npm','--prefix','apps/web','test'],
      'backend':[str(PY),'-m','pytest','-p','cont47_temp_plugin','tests','-q','--basetemp='+str(work/'py'),'--junitxml='+str(rounddir/(label+'.xml'))],
      'browser':[str(PY),'scripts/validate-release.py']}
    if a.phase=='package':
        if not command:p.error('package requires a reviewed isolated harness command after --')
    else:
        if command:p.error('No command override outside package phase')
        command=commands[a.phase]
    info={'status':'PLAN_NOT_RUN','phase':a.phase,'command':command,'temp':str(work),'evidence':str(evidence),
          'secondary_temp':str(secondary) if a.phase=='backend' else None,'capacity_floor_gib':a.min_free_gib,'warning':'Capacity floor is an operator budget, not proof of sufficient space; no deletion, dependency installation or automatic retry.'}
    if not a.execute:print(json.dumps(info,ensure_ascii=False,indent=2));return
    lock=open('/workspace/c48-verify.lock','a+')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:raise SystemExit('Another CONT49 coordinator is running; do not duplicate tests')
    import psutil
    for proc in psutil.process_iter(['pid','cmdline']):
        args=proc.info['cmdline'] or []
        if proc.pid!=os.getpid() and (any(Path(x).name=='verify.py' for x in args[1:3]) or args[1:3]==['-m','pytest'] or any(Path(x).name=='validate-release.py' for x in args[1:3])):
            raise SystemExit(f'Existing verification process pid={proc.pid}; inspect it instead of starting another')
    if work.exists() or (a.phase=='backend' and secondary.exists()) or any((rounddir/(label+s)).exists() for s in ('.json','.log','.xml')):raise SystemExit('Attempt paths already exist; preserve them and choose an explicit new attempt only after diagnosis')
    before=snapshot();freeze=json.loads((ROOT/a.freeze).read_text())
    if before!=freeze['files']:raise SystemExit('Current source differs from frozen final-source.json')
    if any(sha(ROOT/n)!=h for n,h in freeze['metadata_files'].items()):raise SystemExit('Metadata/locks differ from candidate freeze')
    # A new browser entry must pass the independent exact roster before costly suites.
    sys.path.insert(0,str(ROOT))
    from scripts.check_evidence import check_record
    import xml.etree.ElementTree as ET
    preflight=evidence/'round-3/release-preflight.json'
    if not preflight.exists() or check_record(preflight,ROOT)['status']!='PASS':
        raise SystemExit('Missing/stale independent release preflight; no final suite started')
    gate=json.loads(preflight.read_text())
    if gate['exit_code']!=0 or gate['files']!=before or gate['command'][1:3]!=['-m','pytest'] or gate['command'][3:5]!=['tests/test_cont17_release_independent.py','-q']:
        raise SystemExit('Invalid independent release preflight scope')
    tree=ET.parse(preflight.with_suffix('.xml'));cases=tree.findall('.//testcase')
    import ast
    expected={n.name for n in ast.walk(ast.parse((ROOT/'tests/test_cont17_release_independent.py').read_text())) if isinstance(n,ast.FunctionDef) and n.name.startswith('test_')}
    if {c.attrib['name'] for c in cases}!=expected or len(cases)!=len(expected) or any(tree.findall('.//'+tag) for tag in ('failure','error','skipped')):
        raise SystemExit('Incomplete/failed independent release preflight')
    source_hash=hashlib.sha256(json.dumps(before,sort_keys=True).encode()).hexdigest()
    if source_hash!=freeze['source_sha256']:raise SystemExit('Frozen source digest invalid')
    if (ROOT/'VERSION').read_text().strip()!='0.49.0-rc.1' or json.loads((ROOT/'RELEASE.json').read_text())['version']!='0.49.0-rc.1':raise SystemExit('Final VERSION / RELEASE metadata is not CONT49')
    payload={n:sha(ROOT/n) for n in ('docs/continuation/cont49/evidence/final-runner.py','docs/continuation/cont49/evidence/package-exercise.py','docs/continuation/cont49/evidence/prepare-final-package-inputs.py','VERSION','RELEASE.json','README.md','Plan.md','requirements.lock','apps/web/pnpm-lock.yaml','tests/fixtures/cont47-ledger-v0.sql')}
    if a.phase=='package':
        if '--inputs' not in command:raise SystemExit('Package must specify frozen inputs')
        manifest=Path(command[command.index('--inputs')+1]).resolve()
        if not manifest.is_relative_to(ROOT):raise SystemExit('Inputs must be repository evidence')
        if json.loads(manifest.read_text())['source_sha256']!=source_hash:raise SystemExit('Package inputs differ from frozen source')
        payload[str(manifest.relative_to(ROOT))]=sha(manifest)
    historical=json.loads((ROOT/'docs/continuation/cont44/planning/retained-historical-evidence.json').read_text())
    for i in (1,2,3):
        preserved=json.loads((ROOT/f'docs/continuation/cont45/planning/attempt-{i}-preservation.json').read_text())
        historical.update(preserved['files'])
    historical.update(json.loads((ROOT/'docs/continuation/cont47/planning/retained-evidence.json').read_text())['files'])
    historical.update(json.loads((ROOT/'docs/continuation/cont47/planning/candidate-1-preservation.json').read_text())['files'])
    historical.update(json.loads((ROOT/'docs/continuation/cont48/planning/retained-failed-attempt1.json').read_text())['files'])
    historical.update(json.loads((ROOT/'docs/continuation/cont48/planning/retained-candidate2.json').read_text())['files'])
    historical.update(json.loads((ROOT/'docs/continuation/cont49/planning/retained-stage-evidence.json').read_text())['files'])
    if any(sha(ROOT/n)!=h for n,h in historical.items()):raise SystemExit('Historical CONT34/CONT45 evidence changed')
    helper=Path('/workspace/cont47_temp_plugin.py')
    helper_hash=sha(helper) if a.phase=='backend' else None
    parent=work.parent
    existing=parent
    while not existing.exists():existing=existing.parent
    capacity=[existing]
    if a.phase=='backend':
        other=secondary.parent
        while not other.exists():other=other.parent
        if existing.stat().st_dev==other.stat().st_dev:raise SystemExit('Backend storage roots must be distinct filesystems')
        capacity.append(other)
    free=[shutil.disk_usage(x).free for x in capacity]
    if sum(free)<a.min_free_gib*1024**3 or min(free)<.5*1024**3:raise SystemExit('Capacity below declared budget/reserves; no tests started, nothing removed')
    work.mkdir(parents=True);(work/'tmp').mkdir();rounddir.mkdir(parents=True,exist_ok=True)
    env={**os.environ,'TMPDIR':str(work/'tmp'),'TEMP':str(work/'tmp'),'TMP':str(work/'tmp'),
         'PYTHONPATH':str(ROOT)+':/workspace','PYTHONUNBUFFERED':'1','PYTHONDONTWRITEBYTECODE':'1','ASHARE_EVIDENCE_DIR':str(rounddir/'browser')}
    if a.phase=='browser':env['ASHARE_RELEASE_VAR']=str(work/'managed-runtime')
    if a.phase=='backend':env.update(CONT47_SECONDARY_TEMP=str(secondary/'py'),CONT47_TEMP_JOURNAL=str(rounddir/'backend-temp-allocations.jsonl'))
    verified=[str(PY),'scripts/verify.py','--round','4','--label',label,'--output-dir',str(evidence)]
    for n in ('VERSION','RELEASE.json','README.md','Plan.md','tests/fixtures/cont47-ledger-v0.sql'):verified+=['--data-input',n]
    verified+=['--',*command]
    state={**info,'status':'RUNNING','started_at':stamp(),'source_sha256':source_hash,'payload_inputs':payload,'historical_files':historical,'helper_sha256':helper_hash,'storage_free_before':free}
    lifecycle=rounddir/(label+'-coordinator.json');lifecycle.write_text(json.dumps(state,indent=2)+'\n')
    with (rounddir/(label+'-supervisor.log')).open('x') as log:
        child=subprocess.Popen(verified,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        state['pid']=child.pid
        with (rounddir/(label+'-observations.jsonl')).open('x') as observations:
            while child.poll() is None:
                descendants=[]
                try:
                    for proc in [psutil.Process(child.pid),*psutil.Process(child.pid).children(recursive=True)]:
                        try:descendants.append({'pid':proc.pid,'name':proc.name(),'status':proc.status(),'cpu_seconds':sum(proc.cpu_times()[:2]),'rss_bytes':proc.memory_info().rss})
                        except psutil.Error:pass
                except psutil.Error:pass
                observations.write(json.dumps({'at':stamp(),'free_bytes':[shutil.disk_usage(x).free for x in capacity],'processes':descendants})+'\n');observations.flush()
                try:child.wait(timeout=20)
                except subprocess.TimeoutExpired:pass
        state.update(finished_at=stamp(),exit_code=child.returncode)
    state['source_unchanged']=snapshot()==before;state['payload_unchanged']=all(sha(ROOT/n)==h for n,h in payload.items())
    state['historical_unchanged']=all(sha(ROOT/n)==h for n,h in historical.items())
    state['helper_unchanged']=helper_hash is None or sha(helper)==helper_hash
    state['status']='PASS' if child.returncode==0 and state['source_unchanged'] and state['payload_unchanged'] and state['historical_unchanged'] and state['helper_unchanged'] else 'FAIL'
    lifecycle.write_text(json.dumps(state,indent=2)+'\n')
    print(json.dumps({k:state[k] for k in ('status','exit_code','source_unchanged','payload_unchanged','finished_at')}))
    raise SystemExit(0 if state['status']=='PASS' else 1)
if __name__=='__main__':main()
