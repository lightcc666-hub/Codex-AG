"""Explicit recovery of harness-only Unix socket path failure; immutable candidate."""
import hashlib,json,os,subprocess,sys,tempfile,shutil
import xml.etree.ElementTree as ET
from pathlib import Path
root=Path.cwd();sys.path.insert(0,str(root))
from scripts.check_evidence import source_files,check_record
D=root/'docs/continuation/cont44';E=D/'evidence/round-4';P=D/'planning';freeze=json.loads((P/'final-source.json').read_text());payload=json.loads((P/'final-payload-inputs.json').read_text())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
assert source_files(root)==freeze['files']
assert all(sha(root/k)==v for k,v in payload.items())
assert not (E/'final-backend.json').exists() and not (E/'final-backend.xml').exists()
assert not (E/'final-browser.json').exists()
assert not (E/'final-first-trial-install.json').exists()
assert not Path('/workspace/c44-install-3').exists()
assert shutil.disk_usage('/workspace').free>=8*1024**3
for label in ['final-build','final-frontend','final-isolated-reconstruction','final-package']:
 p=E/(label+'.json');r=json.loads(p.read_text());assert check_record(p,root)['status']=='PASS' and r['source_sha256']==freeze['source_sha256']
retained=D/'evidence/attempt-2-install-path-failure'
assert json.loads((retained/'final-first-trial-install.json').read_text())['exit_code']!=0
assert 'Socket path too long' in (retained/'final-first-trial-install/first-trial-browser.log').read_text()
gate_workspace=Path('/workspace/cont44-final-temp-attempt-2')
os.environ['TMPDIR']=str(gate_workspace/'tmp');tempfile.tempdir=str(gate_workspace/'tmp')
base=['.venv/bin/python','scripts/verify.py','--round','4','--output-dir',str(D/'evidence')]
def run(label,args,inputs=[],env=None):
 print('START',label,flush=True);subprocess.run(base+['--label',label]+sum([['--data-input',i] for i in inputs],[])+['--']+args,check=True,env=env)
print('RESUME_UNCHANGED_CANDIDATE_AFTER_HARNESS_PATH_FAILURE',freeze['source_sha256'],flush=True)
run('final-first-trial-install',['.venv/bin/python',str(D/'evidence/fresh-install-journey.py')],['docs/continuation/cont44/evidence/fresh-install-journey.py'])
run('final-browser',['.venv/bin/python','scripts/validate-release.py'],env=dict(os.environ,ASHARE_EVIDENCE_DIR=str(E/'browser-final')))
run('final-backend',['.venv/bin/python','-m','pytest','tests','-q','--basetemp='+str(gate_workspace/'pytest'),'--junitxml='+str(E/'final-backend.xml')],['VERSION','RELEASE.json'])
assert source_files(root)==freeze['files']
assert all(sha(root/k)==v for k,v in payload.items())
suites=ET.parse(E/'final-backend.xml').getroot()
if suites.tag=='testsuite':suites=[suites]
counts={key:sum(int(suite.get(key,'0')) for suite in suites) for key in ('tests','failures','errors','skipped')}
assert counts['tests']>0 and counts['failures']==counts['errors']==counts['skipped']==0
(E/'final-backend-counts.json').write_text(json.dumps({**counts,'passed':counts['tests'],'source_sha256':freeze['source_sha256'],'temporary_workspace':str(gate_workspace)},indent=2)+'\n')
print('ALL FINAL GATES PASSED',counts,flush=True)
