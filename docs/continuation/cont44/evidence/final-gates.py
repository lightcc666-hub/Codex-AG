import json,hashlib,datetime,subprocess,os,sys,tempfile,shutil
import xml.etree.ElementTree as ET
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from pathlib import Path
from scripts.check_evidence import source_files
from scripts.release_packages import build_package,inspect_package,DATABASES
assert shutil.disk_usage('/workspace').free>=8*1024**3, 'Insufficient capacity; preserve earlier evidence'
gate_workspace=Path('/workspace/cont44-final-temp-attempt-2')
assert not gate_workspace.exists(), 'Preserve existing final workspace; no implicit resume or rerun'
(gate_workspace/'tmp').mkdir(parents=True,exist_ok=False)
os.environ['TMPDIR']=str(gate_workspace/'tmp');tempfile.tempdir=str(gate_workspace/'tmp')
root=Path.cwd();d=root/'docs/continuation/cont44';p=d/'planning';e=d/'evidence/round-4';e.mkdir(parents=True,exist_ok=True)
f=source_files(root);h=hashlib.sha256(json.dumps(f,sort_keys=True).encode()).hexdigest();now=datetime.datetime.now(datetime.timezone.utc).isoformat()
assert len(sys.argv)==1, 'No implicit resume: diagnose and retain failed evidence before new authorized run'
resume=False
if not resume:
 assert not (p/'final-source.json').exists()
 (p/'final-source.json').write_text(json.dumps({'at':now,'base_commit':'6e60fc3aef82fc89830a5fcdb03ccd36dc905290','source_sha256':h,'file_count':len(f),'files':f},indent=2)+'\n')
 r=json.loads((root/'RELEASE.json').read_text());r.update(generated_at=now,source_sha256=h,source_files=len(f));(root/'RELEASE.json').write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n')
 sha=lambda x:hashlib.sha256(x.read_bytes()).hexdigest()
 (p/'final-payload-inputs.json').write_text(json.dumps({n:sha(root/n) for n in ['VERSION','RELEASE.json','README.md','Plan.md']},indent=2)+'\n')
else:
 assert json.loads((p/'final-source.json').read_text())['files']==f
 assert all(hashlib.sha256((root/k).read_bytes()).hexdigest()==v for k,v in json.loads((p/'final-payload-inputs.json').read_text()).items())
sha=lambda x:hashlib.sha256(x.read_bytes()).hexdigest()
base=['.venv/bin/python','scripts/verify.py','--round','4','--output-dir',str(d/'evidence')]
def run(label,args,inputs=[],env=None):
 print('START',label,flush=True);subprocess.run(base+['--label',label]+sum([['--data-input',str(i)] for i in inputs],[])+['--']+args,check=True,env=env)
print('FINAL FREEZE',h,len(f),flush=True)
if not resume:run('final-build',['npm','--prefix','apps/web','run','build'])
if not resume:run('final-frontend',['npm','--prefix','apps/web','test'])
run('final-isolated-reconstruction',['.venv/bin/python',str(d/'evidence/isolated-reconstruction.py')],[str((d/'evidence/isolated-reconstruction.py').relative_to(root))])
archive=root.parent/'Codex-AG-artifacts/0.44.0-rc.1-engineering-unified-reconstruction-first-trial-candidate2.zip';assert not archive.exists()
build_package(root,archive,release_id='v0.44.0-rc.1-unified-reconstruction-first-trial',application_version='0.44.0-rc.1',schema_contract=[{'database':n,'read_versions':[5] if n=='business.sqlite' else [2] if n=='research_catalog.sqlite' else [0],'write_version':5 if n=='business.sqlite' else 2 if n=='research_catalog.sqlite' else 0,'version_basis':'SQLITE_PRAGMA_USER_VERSION'} for n in sorted(DATABASES)],config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]},migrations=[])
inspection=e/'package-inspection.json';inspection.write_text(json.dumps(inspect_package(archive),ensure_ascii=False,indent=2)+'\n')
harness=d/'evidence/package-exercise.py'
run('final-package',['.venv/bin/python',str(harness),str(archive)],[str(harness.relative_to(root)),str(inspection.relative_to(root))])
run('final-first-trial-install',['.venv/bin/python',str(d/'evidence/fresh-install-journey.py')],[str((d/'evidence/fresh-install-journey.py').relative_to(root))])
run('final-browser',['.venv/bin/python','scripts/validate-release.py'],env=dict(os.environ,ASHARE_EVIDENCE_DIR=str(e/'browser-final')))
run('final-backend',['.venv/bin/python','-m','pytest','tests','-q','--basetemp='+str(gate_workspace/'pytest'),'--junitxml='+str(e/'final-backend.xml')],['VERSION','RELEASE.json'])
assert source_files(root)==f
assert all(sha(root/k)==v for k,v in json.loads((p/'final-payload-inputs.json').read_text()).items())
suites=ET.parse(e/'final-backend.xml').getroot()
if suites.tag=='testsuite':suites=[suites]
counts={key:sum(int(suite.get(key,'0')) for suite in suites) for key in ('tests','failures','errors','skipped')}
assert counts['tests']>0 and counts['failures']==counts['errors']==counts['skipped']==0
(e/'final-backend-counts.json').write_text(json.dumps({**counts,'passed':counts['tests']-counts['failures']-counts['errors']-counts['skipped'],'source_sha256':h,'temporary_workspace':str(gate_workspace)},indent=2)+'\n')
print('ALL FINAL GATES PASSED',counts,flush=True)
