"""Read-only final artifact verification; never starts tests or services."""
import hashlib,json,sys,zipfile,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT/'scripts'))
from check_evidence import check_record,source_files
base=ROOT/'docs/continuation/cont35'; evidence=base/'evidence/round-4'
labels=['final-backend-after-fixture-fix','final-browser-canonical','final-build-canonical','final-frontend-canonical','final-package-canonical']
freeze=json.loads((base/'planning/final-source.json').read_text()); checks={}
for name in labels:
 p=evidence/(name+'.json');d=json.loads(p.read_text());checks[name]={**check_record(p,ROOT),'source_sha256':d['source_sha256'],'elapsed_seconds':d['elapsed_seconds'],'command':d['command']}
 assert checks[name]['status']=='PASS' and d['source_sha256']==freeze['source_sha256'],name
assert source_files(ROOT)==freeze['files']
payload=json.loads((base/'planning/final-payload-inputs.json').read_text())
assert all(hashlib.sha256((ROOT/k).read_bytes()).hexdigest()==v for k,v in payload.items())
backend=json.loads((evidence/(labels[0]+'.json')).read_text())
assert all(backend['data_inputs'].get(k)==payload[k] for k in ('VERSION','RELEASE.json'))
x=ET.parse(evidence/(labels[0]+'.xml')); cases=x.findall('.//testcase'); suites=x.findall('.//testsuite')
assert len(cases)==2205 and not x.findall('.//failure') and not x.findall('.//error') and not x.findall('.//skipped')
independent=sum('test_cont35_independent' in c.attrib['classname'] for c in cases)
crash=sum('test_cont35_process' in c.attrib['classname'] for c in cases)
assert independent==23 and crash==2
history={}
for cont,n in [('cont34','retained-validation-history'),('cont35','retained-failed-full')]:
 d=ROOT/f'docs/continuation/{cont}';saved=json.loads((d/f'planning/{n}.json').read_text());history[cont]={k:hashlib.sha256((d/'evidence/round-4'/k).read_bytes()).hexdigest()==v for k,v in saved.items()};assert all(history[cont].values())
pkg=json.loads((evidence/'package-inspection-canonical.json').read_text());archive=Path('/workspace/Codex-AG-artifacts/0.35.0-rc.1-engineering-failure-review-canonical.zip')
assert hashlib.sha256(archive.read_bytes()).hexdigest()==pkg['archive_sha256']
with zipfile.ZipFile(archive) as z:
 for f in pkg['manifest']['file_manifest']:
  b=z.read(f['path']);assert b==(ROOT/f['path']).read_bytes() and hashlib.sha256(b).hexdigest()==f['sha256'] and len(b)==f['size']
browser_files=sorted((evidence/'browser-canonical-final').glob('*summary.json'))
browser=[json.loads(p.read_text()) for p in browser_files]
assert len(browser)==32 and all(v['status']=='PASS' for v in browser)
flow_count=sum(len(v['flows']) if isinstance(v['flows'],list) else v['flows'] for v in browser)
assert flow_count==137
lifecycle=json.loads((evidence/'browser-canonical-final/lifecycle-managed.json').read_text())
assert lifecycle[-1]['process_record_removed'] and lifecycle[-1]['api_port_closed']
result={'browser':{'scripts':len(browser),'flows':flow_count,'cleanup_confirmed':True},'status':'PASS','reviewer':'/root/final_qa','scope':'Frozen CONT35 bounded engineering acceptance; not whole PRD or live readiness','source_sha256':freeze['source_sha256'],'source_files':len(freeze['files']),'records':checks,'backend':{'testcases':len(cases),'failures':0,'errors':0,'skipped':0,'independent_cont35':independent,'actual_crash_windows':crash,'suite_seconds':suites[0].attrib.get('time')},'payload_root_hashes':payload,'package':{'archive_sha256':pkg['archive_sha256'],'manifest_sha256':pkg['manifest_sha256'],'payload_count':len(pkg['manifest']['file_manifest']),'all_match_workspace':True,'trusted':pkg['trusted']},'retained_history':history,'acceptance_limits':['E070 only partial; R45 remains partial','Windows and real external interfaces unverified','Synthetic data does not establish strategy efficacy or forward observation','live disabled']}
(base/'review/final-evidence-verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'status':result['status'],'backend':result['backend'],'source_sha256':result['source_sha256']},indent=2))
