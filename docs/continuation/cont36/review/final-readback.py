"""Read-only final artifact verification; never starts tests or services."""
import hashlib,json,sys,zipfile,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT/'scripts'))
from check_evidence import check_record,source_files
base=ROOT/'docs/continuation/cont36'; evidence=base/'evidence/round-4'
labels=['final-backend','final-browser-observed','final-build-observed','final-frontend-observed','final-package-observed']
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
assert len(cases)==2257 and not x.findall('.//failure') and not x.findall('.//error') and not x.findall('.//skipped')
independent=sum('test_cont36_independent' in c.attrib['classname'] for c in cases)
crash=sum('test_cont36_process' in c.attrib['classname'] for c in cases)
assert independent==30 and crash==2
history={}
def retained(label, parent, hashes):
 verified={}
 for name,expected in hashes.items():
  path=(parent/name).resolve()
  assert path.is_relative_to(ROOT),name
  actual=hashlib.sha256(path.read_bytes()).hexdigest()
  assert actual==expected,('retained history changed',name)
  verified[str(path.relative_to(ROOT))]=actual
 history[label]={'file_count':len(verified),'files':verified}
for cont,name in [('cont34','retained-validation-history'),('cont35','retained-failed-full')]:
 d=ROOT/f'docs/continuation/{cont}'
 retained(cont,d/'evidence/round-4',json.loads((d/f'planning/{name}.json').read_text()))
retained('cont35_extended',ROOT,json.loads((base/'planning/v35-history-confirmed.json').read_text())['retained'])
retained('cont36_development',base,json.loads((base/'planning/retained-development-failures.json').read_text()))
pkg=json.loads((evidence/'package-inspection-observed.json').read_text());archive=Path(json.loads((evidence/'final-package-observed.json').read_text())['command'][-1])
assert hashlib.sha256(archive.read_bytes()).hexdigest()==pkg['archive_sha256']
with zipfile.ZipFile(archive) as z:
 for f in pkg['manifest']['file_manifest']:
  b=z.read(f['path']);assert b==(ROOT/f['path']).read_bytes() and hashlib.sha256(b).hexdigest()==f['sha256'] and len(b)==f['size']
browser_files=sorted((evidence/'browser-observed-final').glob('*summary.json'))
browser=[json.loads(p.read_text()) for p in browser_files]
assert len(browser)==33 and all(v['status']=='PASS' for v in browser)
flow_count=sum(len(v['flows']) if isinstance(v['flows'],list) else v['flows'] for v in browser)
assert flow_count==142
lifecycle=json.loads((evidence/'browser-observed-final/lifecycle-managed.json').read_text())
assert lifecycle[-1]['process_record_removed'] and lifecycle[-1]['api_port_closed']
result={'browser':{'scripts':len(browser),'flows':flow_count,'cleanup_confirmed':True},'status':'PASS','reviewer':'/root/final_qa','scope':'Frozen CONT36 bounded engineering acceptance; not whole PRD or live readiness','source_sha256':freeze['source_sha256'],'source_files':len(freeze['files']),'records':checks,'backend':{'testcases':len(cases),'failures':0,'errors':0,'skipped':0,'independent_cont36':independent,'actual_crash_windows':crash,'suite_seconds':suites[0].attrib.get('time')},'payload_root_hashes':payload,'package':{'archive_sha256':pkg['archive_sha256'],'manifest_sha256':pkg['manifest_sha256'],'payload_count':len(pkg['manifest']['file_manifest']),'all_match_workspace':True,'trusted':pkg['trusted']},'retained_history':history,'acceptance_limits':['E070 and R45 remain partial','Windows and real external interfaces unverified','Synthetic data does not establish strategy efficacy or forward observation','live disabled','Prior single 12-second queue-clock UI timeout was not reproduced; root cause remains undetermined; original failure retained']}
(base/'review/final-evidence-verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'status':result['status'],'backend':result['backend'],'source_sha256':result['source_sha256']},indent=2))
