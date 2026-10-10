from pathlib import Path
import json,re,os,hashlib
stage=Path('/workspace/github-upload-v0.22.0-rc.1');tokens=set();sources=0
roots=[Path('/workspace/research-build/ashare-research-system/var')]
roots += [p for p in Path('/tmp').iterdir() if p.is_dir() and any(p.name.startswith(x) for x in ['ashare-release-','cont22-','cont21-','cont20-','cont19-','cont18-','cont17-'])]
for root in roots:
 f=root/'auth_tokens.json'
 if f.is_file():
  obj=json.loads(f.read_text());values=[v for v in obj.values() if isinstance(v,str) and v];tokens.update(values);sources+=1
patterns=[re.compile(r'gh[pousr]_[A-Za-z0-9]{30,}'),re.compile(r'github_pat_[A-Za-z0-9_]{40,}'),re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),re.compile(r'AKIA[A-Z0-9]{16}'),re.compile(r'sk-[A-Za-z0-9_-]{32,}')]
# Literal values remain in process memory only; no token value is printed or saved.
token_lengths={len(v) for v in tokens}
known_tokens={n:{v for v in tokens if len(v)==n} for n in token_lengths}
def contains_known(text):
 for m in re.finditer(r'[A-Za-z0-9_-]{20,}',text):
  word=m.group(0)
  for n,values in known_tokens.items():
   if len(word)==n and word in values:return True
   if len(word)>n and any(word[i:i+n] in values for i in range(len(word)-n+1)):return True
 # Literal short/non-url-safe values, if a managed runtime supplied any.
 return any(v in text for v in tokens if len(v)<20 or not re.fullmatch(r'[A-Za-z0-9_-]+',v))
hits=[];files=0
for f in stage.rglob('*'):
 if not f.is_file():continue
 files+=1
 try:s=f.read_text()
 except UnicodeError:continue
 if any(p.search(s) for p in patterns) or contains_known(s):hits.append(str(f.relative_to(stage)))
result={'status':'PASS' if not hits else 'FAIL','stage':str(stage),'files_scanned':files,'runtime_credential_files':sources,'actual_runtime_values_checked':len(tokens),'credential_values_recorded':False,'hits':hits,'scope':'selected managed browser/current runtimes and generic key patterns; excludes transient pytest fixture identities','application_executed_in_stage':False}
p=Path('/workspace/research-build/ashare-research-system/docs/continuation/cont22/stage-secret-check.json');p.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result));assert not hits
