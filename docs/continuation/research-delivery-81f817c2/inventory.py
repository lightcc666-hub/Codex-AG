import subprocess,json,hashlib,re
from pathlib import Path
root=Path('/workspace/research-candidate-81f817c2');out=Path(__file__).parent
commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
paths=subprocess.check_output(['git','ls-files','-z'],cwd=root).decode().split('\0')[:-1]
roots={'apps','services','scripts','packages','config','examples'}
rootfiles={'.env.example','.gitignore','README.md','requirements.lock','requirements.txt','VERSION','AGENTS.md','PRD.md','Plan.md'}
docs={'docs/RESEARCH_QUICKSTART.md','docs/OFFLINE_RESEARCH.md','docs/FIRST_USE_STATUS.md','docs/CHECKED_SAMPLE_TO_PAPER.md'}
files=[];excluded=[];findings=[]
patterns={ 'private_key':rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----', 'aws_access_key':rb'AKIA[0-9A-Z]{16}', 'github_token':rb'gh[pousr]_[A-Za-z0-9]{30,}', 'github_fine_grained':rb'github_pat_[A-Za-z0-9_]{30,}'}
for name in paths:
 p=root/name
 chosen=Path(name).parts[0] in roots or name in rootfiles or name in docs
 if 'tests' in Path(name).parts or Path(name).parts[:3]==('apps','web','dist') or (name.startswith('scripts/') and ('browser' in Path(name).name or Path(name).suffix in ('.mjs','.cjs'))):
  chosen=False
 if not chosen:
  excluded.append({'path':name,'reason':'OUTSIDE_PROPOSED_RUNTIME_AND_QUICKSTART_SCOPE'});continue
 if p.is_symlink() or any(x in Path(name).parts for x in ('node_modules','__pycache__','.venv','var','dist')) or p.suffix.lower() in ('.sqlite','.db','.pem','.key') or p.name=='auth_tokens.json':
  findings.append({'path':name,'kind':'FORBIDDEN_DELIVERY_FILE'});continue
 data=p.read_bytes()
 for kind,pattern in patterns.items():
  if re.search(pattern,data):findings.append({'path':name,'kind':kind})
 files.append({'path':name,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})
for path in sorted((root/'apps/web/dist').rglob('*')):
 if path.is_file():
  data=path.read_bytes()
  for kind,pattern in patterns.items():
   if re.search(pattern,data):findings.append({'path':path.relative_to(root).as_posix(),'kind':kind})
  files.append({'path':path.relative_to(root).as_posix(),'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'generated_from_commit':commit})
manifest={'schema_version':1,'commit':commit,'platform':'Linux candidate only','uploaded':False,'published':False,'archive_created':False,'review_status':'PROPOSED_NOT_PUBLIC_RELEASE_APPROVAL','files':files,'file_count':len(files),'total_bytes':sum(f['bytes'] for f in files),'exclusion_count':len(excluded),'sensitive_pattern_findings':findings,'scan_limits':'High confidence patterns and forbidden paths only; not proof of absence. Historical evidence excluded. Full fresh checkout, not selected manifest-only copy, was tested.'}
(out/'delivery-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
(out/'excluded-files.json').write_text(json.dumps(excluded,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in manifest.items() if k not in ('files',)},ensure_ascii=False))
