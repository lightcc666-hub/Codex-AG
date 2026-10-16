import os,stat,json,hashlib,csv,base64,importlib.util,datetime
from pathlib import Path
P=Path('/workspace/Codex-AG/docs/continuation/cont50/planning/capacity-proposal.json')
proposal=json.loads(P.read_text()); reports=[]
def sha(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  while b:=f.read(1048576):h.update(b)
 return h.hexdigest()
for old in proposal['workspace_candidates']:
 root=Path(old['path']); ancestors=[]
 for q in [root,*root.parents]:
  s=q.lstat(); assert not stat.S_ISLNK(s.st_mode),str(q)
  ancestors.append([str(q),s.st_dev,s.st_ino,s.st_mode])
 entries={}; unique={}; files=[]
 for current,dirs,names in os.walk(root,followlinks=False):
  for q in [Path(current),*(Path(current)/n for n in names),*(Path(current)/n for n in dirs if (Path(current)/n).is_symlink())]:
   s=q.lstat(); assert stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode) or stat.S_ISLNK(s.st_mode)
   assert s.st_dev==root.lstat().st_dev
   rel=str(q.relative_to(root)); entries[rel]=[s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid,s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_nlink,s.st_blocks]
   u=unique.setdefault((s.st_dev,s.st_ino),[s.st_blocks*512,0,s.st_nlink,stat.S_ISREG(s.st_mode)]);u[1]+=1
   if stat.S_ISREG(s.st_mode):files.append(q)
   assert not stat.S_ISLNK(s.st_mode),'unexpected link '+str(q)
 assert all(not x[3] or x[1]==x[2] for x in unique.values())
 allocated=sum(x[0] for x in unique.values()); assert allocated==old['allocated_unique_bytes']; assert len(entries)==old['entries']
 report={'path':str(root),'entries':len(entries),'allocated_unique_bytes':allocated,'external_regular_hardlinks':False,'ancestor_identities':ancestors,'current_metadata_sha256':hashlib.sha256(json.dumps(entries,sort_keys=True).encode()).hexdigest(),'old_metadata_digest_not_comparable':'original serialization algorithm not located; independent current metadata identity recorded','unexpected':[]}
 if root.name=='site-packages':
  owned=set(); records=list(root.glob('*.dist-info/RECORD')); hashed=0; unhashed=0
  for record in records:
   for name,digest,size in csv.reader(record.open()):
    q=Path(os.path.abspath(root/name))
    if not q.is_relative_to(root):continue
    owned.add(q); assert q.is_file(),str(q)
    if digest:
     alg,expected=digest.split('=',1); assert alg=='sha256'; actual=base64.urlsafe_b64encode(bytes.fromhex(sha(q))).decode().rstrip('=');assert actual==expected,str(q);hashed+=1
    elif q.name=='RECORD':unhashed+=1
    elif q.suffix=='.pyc':owned.discard(q)
    else:raise AssertionError('unhashed non RECORD '+str(q))
  generated=0
  for q in files:
   if q in owned:continue
   if q.suffix=='.pyc':
    try:source=Path(importlib.util.source_from_cache(str(q)))
    except ValueError:source=q.with_suffix('.py')
    assert source in owned and source.is_file(),str(q);generated+=1
   else:raise AssertionError('unowned '+str(q))
  report['ownership']={'records':len(records),'hashed_verified':hashed,'record_self':unhashed,'generated_pyc_owned_source':generated,'unowned_files':0}
 elif root.name=='xdg_cache_home' or root.name=='pnpm':
  counts={'pip_body':0,'pip_metadata':0,'pip_selfcheck':0,'pnpm_jsonl':0,'pnpm_lines':0}
  for q in files:
   rel=q.relative_to(root).as_posix()
   if root.name=='xdg_cache_home' and rel.startswith('pip/'):
    r=rel[4:]
    if r.startswith('http-v2/'):
     if r.endswith('.body'):assert q.with_name(q.name[:-5]).is_file(); counts['pip_body']+=1
     else:
      assert q.with_name(q.name+'.body').is_file()
      with q.open('rb') as f:assert f.read(5)==b'cc=4,'
      counts['pip_metadata']+=1
    elif r.startswith('selfcheck/'):json.loads(q.read_text());counts['pip_selfcheck']+=1
    else:raise AssertionError(rel)
   else:
    r=rel[5:] if root.name=='xdg_cache_home' else rel
    assert root.name=='pnpm' or rel.startswith('pnpm/')
    assert r=='lockfile-verified.jsonl' or r.startswith('v11/metadata/registry.npmjs.org/') or r.startswith('v11/metadata-full/registry.npmjs.org/')
    assert r.endswith('.jsonl');counts['pnpm_jsonl']+=1
    for line in q.open():json.loads(line);counts['pnpm_lines']+=1
  report['ownership']=counts
 else:
  package=root/'v1/pnpm/11.19.0'; assert all(q.is_relative_to(package) for q in files)
  manifest=json.loads((package/'package.json').read_text());assert manifest['name']=='pnpm' and manifest['version']=='11.19.0'
  digest=sha(package/'.corepack');assert digest=='3eeab3a456c6778797901cea7b608f0dc927808851d49f27494fc08537014a07'
  report['ownership']={'package':'pnpm@11.19.0','install_record_sha256':digest,'limitation':'package manifest/install record, no upstream all-file authenticity verification'}
 reports.append(report)
import psutil
refs=[]; inaccessible=[];zombies=0
for p in psutil.process_iter(['pid','name','status']):
 if p.pid==os.getpid():continue
 if p.info['status']==psutil.STATUS_ZOMBIE:zombies+=1;continue
 try:
  paths=[p.cwd()]+[f.path for f in p.open_files()]+[m.path for m in p.memory_maps(grouped=True)]
  for r in reports:
   if any(x==r['path'] or x.startswith(r['path']+'/') for x in paths):refs.append({'pid':p.pid,'path':r['path']})
 except psutil.NoSuchProcess:pass
 except (psutil.AccessDenied,PermissionError):inaccessible.append(p.info)
result={'checked_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'review':'INDEPENDENT_READ_ONLY','candidates':reports,'total_workspace_allocated':sum(r['allocated_unique_bytes'] for r in reports),'process_references':refs,'inaccessible_live_processes':inaccessible,'zombies':zombies,'limitations':['local ownership not upstream authenticity or proof of no secrets','visible process namespace only; future opens not excluded','original metadata serialization unavailable; new independent digests recorded','no deletion or tests or candidate execution performed']}
Path('/workspace/cont50-cleanup-dependency-review.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result))
