"""Run production lifecycle + real browser with one supervising process; redact login tokens."""
import datetime,json,os,socket,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=Path(os.environ.get('ASHARE_EVIDENCE_DIR') or ROOT/'docs/evidence/round-5').resolve()
OUT.mkdir(parents=True,exist_ok=True)
with socket.socket() as sock:
    sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
if os.environ.get('ASHARE_RELEASE_VAR'):
    runtime=Path(os.environ['ASHARE_RELEASE_VAR']).resolve()
    try:
        # Atomic ownership claim: never start or stop services in an existing directory.
        runtime.mkdir(parents=True,exist_ok=False)
    except FileExistsError:
        print('发布验证需要不存在的专用运行目录；拒绝操作已有运行目录。',file=sys.stderr)
        raise SystemExit(2)
else:
    runtime=Path(tempfile.mkdtemp(prefix='ashare-release-'))
env=os.environ.copy();env.update(ASHARE_VAR_DIR=str(runtime),ASHARE_PORT=str(port),ASHARE_BROWSER_URL=f'http://127.0.0.1:{port}',ASHARE_BROWSER_VAR=str(runtime),ASHARE_EVIDENCE_DIR=str(OUT))
records=[]
def lifecycle(action):
    result=subprocess.run([sys.executable,'scripts/manage.py',action],cwd=ROOT,env=env,text=True,capture_output=True)
    lines=[('登录令牌：[REDACTED]' if '登录令牌：' in line else line) for line in result.stdout.splitlines()]
    record={'action':action,'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'port':port,'exit_code':result.returncode,'stdout':'\n'.join(lines),'stderr':result.stderr}
    records.append(record);print(json.dumps(record,ensure_ascii=False),flush=True);return result.returncode
code=lifecycle('start')
try:
    if not code and env.get('ASHARE_BROWSER_BACKUP_LOGICAL_LIMIT'):
        import psutil
        if str(runtime)!='/workspace/cont55-runs/candidate-1/browser/managed-runtime':
            raise ValueError('Bounded backup requires the exclusive CONT55 browser runtime')
        state=json.loads((runtime/'processes.json').read_text())
        participants={}
        for name in ('api','worker'):
            record=state[name]
            process=psutil.Process(record['pid'])
            if process.create_time()!=record['created'] or not process.is_running():
                raise ValueError('Managed browser participant identity changed')
            participants[name]={'pid':record['pid'],'created':record['created']}
        identity=runtime.stat()
        with (OUT/'cont55-browser-namespace.json').open('x') as output:
            json.dump({'runtime':str(runtime),'exclusive_mkdir':True,
                'root_device':identity.st_dev,'root_inode':identity.st_ino,
                'participants':participants,'backup_journey':'scripts/browser-test.cjs',
                'record_type':'PRE_EXECUTION_NAMESPACE_ATTESTATION',
                'planned_backup_calls':1,'planned_restore_calls':0,
                'contract':'docs/continuation/cont55/planning/browser-namespace-contract.json',
                'scope':'FROZEN_SUPERVISED_SYNTHETIC_NAMESPACE_NOT_HOSTILE_SAME_UID_ISOLATION'},
                output,indent=2)
    if not code:code=lifecycle('diagnose')
    if not code:code=subprocess.call(['node','scripts/browser-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-reference-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-raw-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-evidence-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-errors-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-versions-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-config-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-model-config-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-prediction-lineage-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-quarantine-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-portfolio-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-actions-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-adjustments-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-comparison-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-walkforward-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-walkforward-portfolio-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont42-research-reports.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont43-report-lifecycle.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-metrics-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-stress-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-research-gate-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-shadow-daily-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-shadow-continuity-test.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-library-governance.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-library-acquisition.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont24-research-journey.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont25-translation-lineage.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont26-identity.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont27-operational-metrics.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont29-minute-research.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont32-document-checkpoints.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont35-failure-review.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont36-failure-revisions.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont38-experiment-comparison.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont39-library-comparability.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont34-library-index.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont37-job-details.cjs'],cwd=ROOT,env=env)
    # First trial intentionally seals a fresh global holdout; run after legacy raw-data journeys.
    if not code:code=subprocess.call(['node','scripts/browser-cont44-first-trial.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/cont45-browser.mjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/cont46-browser.mjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/cont47-browser.mjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/cont48-browser.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/cont49-browser.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/cont50-browser.mjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont51-protocol.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont52-stress.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont53-feature-set.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont54-change-control.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont33-queue-clock.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont55-retention.cjs'],cwd=ROOT,env=env)
finally:
    stopped=lifecycle('stop');code=code or stopped
    diagnosis=lifecycle('diagnose')
    if diagnosis!=1:code=1
    with socket.socket() as sock:
        port_closed=sock.connect_ex(('127.0.0.1',port))!=0
    records.append({'process_record_removed':not (runtime/'processes.json').exists(),'api_port_closed':port_closed})
    if not port_closed or (runtime/'processes.json').exists():code=1
    (OUT/'lifecycle-managed.json').write_text(json.dumps(records,ensure_ascii=False,indent=2))
if not code:
    # Capacity fault injection owns a separate disposable runtime and starts only
    # after the managed API/worker above are confirmed stopped.
    code=subprocess.call([sys.executable,'scripts/browser-cont37-storage-diagnostics.py'],cwd=ROOT,env=env)
raise SystemExit(code)
