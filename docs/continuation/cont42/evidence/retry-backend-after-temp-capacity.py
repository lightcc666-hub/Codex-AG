from pathlib import Path
import json,hashlib,os,subprocess,sys,shutil
sys.path.insert(0,str(Path.cwd()))
from scripts.check_evidence import source_files
r=Path.cwd();p=r/'docs/continuation/cont42/planning';f=json.loads((p/'final-source.json').read_text());assert source_files(r)==f['files']
assert all(hashlib.sha256((r/n).read_bytes()).hexdigest()==s for n,s in json.loads((p/'final-payload-inputs.json').read_text()).items())
temp=Path('/workspace/cont42-final-backend-temp');assert not temp.exists();temp.mkdir();assert shutil.disk_usage(temp).free>10*1024**3
base=temp/'pytest';assert not base.exists()
cmd=['.venv/bin/python','scripts/verify.py','--round','4','--output-dir','docs/continuation/cont42/evidence','--label','final-backend','--data-input','VERSION','--data-input','RELEASE.json','--data-input','docs/continuation/cont42/evidence/retry-backend-after-temp-capacity.py','--','.venv/bin/python','-m','pytest','tests','-q','--basetemp='+str(base),'--junitxml=docs/continuation/cont42/evidence/round-4/final-backend.xml']
print('SAME FREEZE FULL BACKEND RETRY',f['source_sha256'],'TMPDIR',temp,flush=True)
subprocess.run(cmd,env=dict(os.environ,TMPDIR=str(temp)),check=True)
assert source_files(r)==f['files'];assert all(hashlib.sha256((r/n).read_bytes()).hexdigest()==s for n,s in json.loads((p/'final-payload-inputs.json').read_text()).items())
print('FINAL BACKEND PASS AND FREEZE UNCHANGED',flush=True)
