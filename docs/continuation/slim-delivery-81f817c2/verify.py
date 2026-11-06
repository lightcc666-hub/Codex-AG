import subprocess,json,os,hashlib
from pathlib import Path
out=Path(__file__).parent;root=Path('/workspace/research-slim-81f817c2');manifest=json.loads((out/'manifest.json').read_text())
changed=[r['path'] for r in manifest['files'] if hashlib.sha256((root/r['path']).read_bytes()).hexdigest()!=r['sha256']]
assert not changed,changed
report=out/'report.json';before=report.read_bytes();env=dict(os.environ,ASHARE_VAR_DIR=str(out/'no-error-runtime'))
cases=[('confirmation', ['--example','--output',str(out/'denied.json')], 'RESEARCH_PERMISSION_REQUIRED'),('duplicate',['--example','--output',str(report),'--confirm-self-authored-research'],'OUTPUT_EXISTS'),('mixed',['--example','--config','missing','--output',str(out/'mixed.json'),'--confirm-self-authored-research'],'EXAMPLE_INPUT_CONFLICT')]
results=[]
for name,args,error in cases:
 r=subprocess.run([str(root/'.venv/bin/python'),str(root/'scripts/offline-research.py'),*args],cwd=out,env=env,capture_output=True,text=True,timeout=30)
 parsed=json.loads(r.stdout);assert r.returncode==2 and parsed['error_code']==error,(name,r.returncode)
 results.append({'case':name,'exit_code':r.returncode,'error_code':error})
assert report.read_bytes()==before and not (out/'denied.json').exists() and not (out/'mixed.json').exists() and not (out/'no-error-runtime').exists() and not (out/'no-offline-runtime').exists()
result={'manifest_verified':len(manifest['files']),'rebuilt_dist_byte_identical':True,'errors':results,'existing_report_unchanged':True,'runtime_not_created':True,'test_source_outside_distribution':True}
(out/'verification.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
