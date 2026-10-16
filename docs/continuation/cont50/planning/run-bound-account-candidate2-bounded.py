"""Prepare-only by default. Child owns c48 lock; no deletion or automatic retry."""
from pathlib import Path
import argparse,datetime,hashlib,importlib.util,json,os,shutil,signal,subprocess,sys,time
ROOT=Path('/workspace/Codex-AG')
BASE=ROOT/'docs/continuation/cont50'
OUT=BASE/'evidence/bound-account-candidate2'
TMP=Path('/tmp/cont50-bound-account-candidate2')
SCRIPT=BASE/'planning/accept-bound-account-candidate2.py'
FREEZE=BASE/'planning/final-source-candidate2.json'
FH='b443c76325243850bc4ad188ceb1b75c4a20a1d8b6ac16107547b6fec4ca28bb'
SH='89bb45653ab574f075aee67e591a2757da00f9b4475dc64a2a13c407b0692a50'
LIMIT={'tmp':64*1024**2,'workspace':8*1024**2};RESERVE=512*1024**2
sys.dont_write_bytecode=True

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def stamp():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def allocated(path):
    total=0;seen=set()
    if not path.exists():return 0
    for directory,dirs,files in os.walk(path,followlinks=False):
        for p in [Path(directory),*[Path(directory)/n for n in dirs+files]]:
            try:s=p.lstat()
            except FileNotFoundError:continue
            k=(s.st_dev,s.st_ino)
            if k not in seen:seen.add(k);total+=s.st_blocks*512
    return total

def free():return {p:shutil.disk_usage(p).free for p in ('/tmp','/workspace')}
def guard():
    assert sha(FREEZE)==FH and sha(SCRIPT)==SH,'identity drift'
    frozen=json.loads(FREEZE.read_text())
    for group in ('files','metadata_files','harness_files','package_input_files'):
        assert all(sha(ROOT/n)==h for n,h in frozen[group].items()),group
    assert all(sha(Path(n))==h for n,h in frozen['external_preserved_files'].items())
    spec=importlib.util.spec_from_file_location('bound_candidate2_inventory',BASE/'evidence/final-runner-candidate2.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    assert module.snapshot()==frozen['files']
    assert module.package_input_map(ROOT)==frozen['package_input_files']
    return frozen['source_sha256']

def main():
    if not __debug__ or os.environ.get('PYTHONOPTIMIZE'):raise SystemExit('Optimized Python forbidden')
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    if not args.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','output':str(OUT),'temp':str(TMP),'limits':LIMIT,'reserve_per_mount':RESERVE,'wall_seconds':120,'lock':'CHILD_OWNS_C48_LOCK'}));return
    assert not OUT.exists() and not OUT.is_symlink() and not TMP.exists() and not TMP.is_symlink(),'Retain previous attempt'
    import psutil
    for p in psutil.process_iter(['pid','cmdline']):
        cmd=p.info['cmdline'] or []
        if p.pid!=os.getpid() and (('-m' in cmd and 'pytest' in cmd) or any(Path(x).name in ('verify.py','validate-release.py') for x in cmd[1:3])):
            raise SystemExit('Existing test process; no acceptance started')
    source=guard();helper_sha=sha(Path(__file__))
    initial=free();assert initial['/tmp']>=RESERVE+LIMIT['tmp'] and initial['/workspace']>=RESERVE+LIMIT['workspace']
    OUT.mkdir();TMP.mkdir();(TMP/'temp').mkdir()
    command=[str(ROOT/'.venv/bin/python'),str(SCRIPT),'--out',str(OUT/'evidence'),'--runtime',str(TMP/'runtime')]
    result={'status':'RUNNING','started_at':stamp(),'source_sha256':source,'freeze_sha256':FH,'acceptance_script_sha256':SH,'helper_sha256':helper_sha,'command':command,'free_before':initial,'scope':'BOUND_SYNTHETIC_FILLS_FEES_NONEMPTY_MONTHLY_MANUAL_GOLDEN_NOT_FULL_SUITE','capacity_monitor':'BEST_EFFORT_POLLING_NOT_QUOTA','limits':LIMIT,'reserve_per_mount':RESERVE}
    (OUT/'started.json').write_text(json.dumps(result,indent=2))
    assert allocated(OUT)<=LIMIT['workspace'] and allocated(TMP)<=LIMIT['tmp'] and min(free().values())>=RESERVE
    env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','TMPDIR':str(TMP/'temp'),'TEMP':str(TMP/'temp'),'TMP':str(TMP/'temp'),'ASHARE_VAR_DIR':str(TMP/'bootstrap')}
    reason=None;peak={'tmp':0,'workspace':0}
    with (OUT/'acceptance.log').open('xb') as log:
        child=subprocess.Popen(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True);start=time.monotonic()
        while child.poll() is None:
            used={'tmp':allocated(TMP),'workspace':allocated(OUT)};peak={k:max(peak[k],used[k]) for k in peak}
            if any(used[k]>LIMIT[k] for k in LIMIT) or min(free().values())<RESERVE or time.monotonic()-start>120:
                reason='BUDGET_OR_WALL_LIMIT'
                try:os.killpg(child.pid,signal.SIGTERM)
                except ProcessLookupError:pass
                try:child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:os.killpg(child.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                break
            try:child.wait(timeout=.25)
            except subprocess.TimeoutExpired:pass
        child.wait()
    result.update(finished_at=stamp(),exit_code=child.returncode,termination_reason=reason,peak_observed=peak)
    try:
        result['identity_unchanged']=guard()==source and sha(Path(__file__))==helper_sha
        inner=json.loads((OUT/'evidence/result.json').read_text())
        result['child_pass']=inner['status']=='PASS' and inner['source_sha256']==source
    except Exception as exc:result.update(identity_unchanged=False,child_pass=False,verification_error=str(exc))
    result.update(retained={'tmp':allocated(TMP),'workspace':allocated(OUT)},free_after=free())
    result['status']='PASS' if child.returncode==0 and reason is None and result['identity_unchanged'] and result['child_pass'] and all(result['retained'][k]<=LIMIT[k] for k in LIMIT) and min(result['free_after'].values())>=RESERVE else 'FAIL'
    (OUT/'result.json').write_text(json.dumps(result,indent=2))
    if allocated(OUT)>LIMIT['workspace'] or allocated(TMP)>LIMIT['tmp'] or min(free().values())<RESERVE:
        result.update(status='FAIL',termination_reason='FINAL_RECEIPT_BUDGET_OR_RESERVE');(OUT/'result.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result));raise SystemExit(0 if result['status']=='PASS' else 1)
if __name__=='__main__':main()
