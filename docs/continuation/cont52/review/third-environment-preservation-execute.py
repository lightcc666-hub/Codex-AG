"""Execute reviewed disjoint full file restorations; retain every source/output."""
from pathlib import Path
import json, subprocess, os, sys, datetime, shutil
ROOT=Path('/workspace/Codex-AG'); BASE=ROOT/'docs/continuation/cont52'; RUN=Path('/workspace/cont52-third-runs'); OUT=Path('/workspace/cont52-third-preserved'); GIB=1024**3
roots=[('final-backend',RUN/'candidate-third/backend')]
roots += [('final-'+n,RUN/'candidate-third'/n) for n in ['frontend','build','browser','package-api-exports','package']]
roots += [(n,RUN/n) for n in ['dependency-preparation','preflight-migration','preflight-migration-corrected','preflight-build','preflight-fixture','harness-static-retained']]
roots += [('evidence-'+n,BASE/'evidence'/n) for n in ['third-preflight','third-preflight-fixture','candidate-third','harness-third']]
roots += [('generated-'+str(i),ROOT/n) for i,n in enumerate(['.pytest_cache','apps/__pycache__','apps/api/__pycache__','apps/web/dist','scripts/__pycache__'])]
plan=BASE/'planning/third-environment-preservation-execution.json'
assert not plan.exists()
obj={'started_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'status':'RUNNING','roots':[{'name':n,'source':str(p)} for n,p in roots],'existing_selftest_receipt':str(OUT/'harness-selftest/restore-receipt.json'),'metadata_closure':'Pending after these quiescent roots and independent review','receipts':[]}
def save():plan.write_text(json.dumps(obj,indent=2)+'\n')
save(); other_used=(OUT/'harness-selftest/runtime.tar.gz').stat().st_size
for name,source in roots:
 cap=GIB if name=='final-backend' else GIB-other_used
 log=OUT/(name+'-supervisor.log')
 assert not log.exists() and cap>0
 command=['/workspace/cont52-venv/bin/python',str(BASE/'evidence/harness-third/preserve.py'),'--budget',str(BASE/'planning/third-environment-budget.json'),'--source',str(source),'--output',str(OUT/name),'--archive-budget-bytes',str(cap),'--execute']
 print('START',name,flush=True)
 with log.open('x') as stream:
  result=subprocess.run(command,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},timeout=3600)
 if result.returncode:
  obj.update(status='FAIL',failed_root=name,exit_code=result.returncode);save();sys.exit(result.returncode)
 receipt=json.loads((OUT/name/'restore-receipt.json').read_text());assert receipt['status']=='PASS'
 if name!='final-backend':other_used+=receipt['archive_bytes']
 obj['receipts'].append({'name':name,**receipt});obj['other_archives_bytes']=other_used;save()
 print('PASS',name,receipt['members_verified'],receipt['nonempty_files_verified'],receipt['archive_bytes'],flush=True)
obj.update(status='PASS_MAIN_ROOTS_METADATA_CLOSURE_PENDING',finished_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),workspace_free_bytes=shutil.disk_usage('/workspace').free);save()
