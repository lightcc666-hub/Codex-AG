"""One explicitly bounded pure-domain test run. No automatic retry or cleanup."""
from pathlib import Path
import datetime, fcntl, hashlib, json, os, shutil, subprocess, time
ROOT=Path('/workspace/Codex-AG')
OUT=ROOT/'docs/continuation/cont49/evidence/cash-flow-attempt-1'
TMP=Path('/tmp/cont49-cash-flow-attempt-1')
FILES=['apps/api/ledger_cash_flows.py', 'apps/api/ledger_cash_flow_schema.py', 'apps/api/ledger_cash_flow_replay.py', 'apps/api/ledger_lifecycle_replay.py', 'scripts/application_releases.py', 'scripts/release_recovery_facts.py', 'apps/api/research_simulation_bindings.py', 'apps/api/ledger.py', 'apps/api/main.py', 'tests/test_cont49_cash_flows.py', 'tests/test_cont49_migration_replay.py', 'tests/test_ledger_lifecycle.py', 'tests/test_cont47_monthly_reports.py']
def stamp():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def hashes():return {p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in FILES}
def allocated(path):
    total=0
    for root,dirs,files in os.walk(path):
        for name in files:
            try:total+=os.lstat(os.path.join(root,name)).st_blocks*512
            except FileNotFoundError:pass
    return total
with open('/workspace/c48-verify.lock','a') as lock:
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if OUT.exists() or TMP.exists():raise SystemExit('Attempt path exists: no overwrite/retry')
    free={p:shutil.disk_usage(p).free for p in ['/workspace','/tmp']}
    if min(free.values())<512*1024**2+128*1024**2:raise SystemExit('Per-mount reserve plus targeted budget unavailable')
    before=hashes(); OUT.mkdir();TMP.mkdir()
    command=[str(ROOT/'.venv/bin/python'),'-m','pytest','tests/test_cont49_cash_flows.py','tests/test_cont49_migration_replay.py','tests/test_ledger_lifecycle.py','tests/test_cont47_monthly_reports.py','-q','-p','no:cacheprovider','--basetemp='+str(TMP/'py'),'--junitxml='+str(OUT/'result.xml')]
    record={'started_at':stamp(),'command':command,'source_sha256':before,'free_before':free,'scope':'CASH_FLOW_MIGRATION_REPLAY_TARGETED_NOT_FINAL_FULL_SUITE','new_allocation_limit_bytes':128*1024**2,'wall_limit_seconds':120}
    env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','TMPDIR':str(TMP)}
    with open(OUT/'pytest.log','xb') as log:
        child=subprocess.Popen(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        start=time.monotonic();reason=None;peak=0
        while child.poll() is None:
            used=allocated(OUT)+allocated(TMP);peak=max(peak,used)
            if allocated(OUT)>16*1024**2 or used>128*1024**2 or time.monotonic()-start>120 or any(shutil.disk_usage(p).free<512*1024**2 for p in free):
                reason='TARGETED_BUDGET_EXCEEDED';child.terminate();break
            try:child.wait(timeout=0.25)
            except subprocess.TimeoutExpired:pass
        child.wait(timeout=10)
    record.update(finished_at=stamp(),exit_code=child.returncode,termination_reason=reason,peak_observed_allocated_bytes=peak,retained_allocated_bytes=allocated(OUT)+allocated(TMP),source_unchanged=before==hashes(),free_after={p:shutil.disk_usage(p).free for p in free})
    (OUT/'result.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps(record))
