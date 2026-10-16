import os,sys,json,stat,hashlib,subprocess,shutil,fcntl,datetime
from pathlib import Path
ROOT=Path('/workspace/Codex-AG'); OUT=Path('/workspace/cont50-cleanup-preflight.json'); REC=Path('/workspace/cont50-cleanup-receipt.json')
P=json.loads((ROOT/'docs/continuation/cont50/planning/capacity-proposal.json').read_text())
PATHS=[Path('/tmp/c49-final-secondary/candidate-1-backend'),*[Path(x['path']) for x in P['workspace_candidates']]]
assert tuple(map(str,PATHS)) == ('/tmp/c49-final-secondary/candidate-1-backend','/workspace/cont41-clean-install-dsgc3e5l/checkout/.venv/lib/python3.12/site-packages','/workspace/cont41-clean-install-q4u100mt/checkout/.venv/lib/python3.12/site-packages','/workspace/cont41-clean-install-_u3u0bcq/xdg_cache_home','/workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/xdg/pnpm','/workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/corepack')
ARCH=Path('/workspace/cont49-runtime-retention/candidate1-backend/runtime.tar.zst')
EXPECTED='b87b03bca8fc04bb4df4db6b3e0a6121f7068415e22650affff9d24e4d5fcee2'
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  while b:=f.read(1048576):h.update(b)
 return h.hexdigest()
def rows(root,excluded=(),content=False):
 for parent,ds,fs in os.walk(root,followlinks=False):
  ds[:]=sorted(d for d in ds if Path(parent)/d not in excluded)
  for q in [Path(parent),*[Path(parent)/n for n in sorted(fs)],*[Path(parent)/n for n in ds if (Path(parent)/n).is_symlink()]]:
   if q in excluded:continue
   s=q.lstat();r=[str(q),s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid,s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_nlink]
   if stat.S_ISLNK(s.st_mode):r.append(os.readlink(q))
   elif stat.S_ISREG(s.st_mode) and content:r.append(sha(q))
   yield r,s

def fingerprint(root,content=True):
 h=hashlib.sha256();count=0;unique={}
 for r,s in rows(root,content=content):
  assert s.st_dev==root.lstat().st_dev,'nested mount';assert stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode) or stat.S_ISLNK(s.st_mode),'special file'
  h.update(json.dumps(r).encode());count+=1
  x=unique.setdefault((s.st_dev,s.st_ino),[s.st_blocks*512,0,s.st_nlink,stat.S_ISREG(s.st_mode)]);x[1]+=1
 assert all(not x[3] or x[1]==x[2] for x in unique.values()),'external hardlinks'
 return {'fingerprint':h.hexdigest(),'entries':count,'allocated':sum(x[0] for x in unique.values()),'root_identity':[root.lstat().st_dev,root.lstat().st_ino]}
def ancestors(q):
 for p in [q,*q.parents]:assert stat.S_ISDIR(p.lstat().st_mode) and not p.is_symlink(),str(p)
def protected():
 # Current source/evidence, old checkout siblings and complete retained archive directories.
 roots=[ROOT,Path('/workspace/cont49-runtime-retention'),Path('/workspace/cont41-clean-install-dsgc3e5l'),Path('/workspace/cont41-clean-install-q4u100mt'),Path('/workspace/cont41-clean-install-_u3u0bcq'),Path('/workspace/c44-install-3')]
 excluded=set(PATHS)|{ROOT/'.git',ROOT/'.venv',ROOT/'apps/web/node_modules'}
 h=hashlib.sha256();n=0
 for root in roots:
  for r,s in rows(root,excluded,True):
   # Parent directory mtime changes by legitimate child removal; compare file content/identity instead.
   if stat.S_ISDIR(s.st_mode):continue
   h.update(json.dumps(r).encode());n+=1
 return {'file_count':n,'sha256':h.hexdigest(),'scope':'repo except git/current dependencies; complete retained v49 archive; all old checkout sibling files except six approved roots'}
def references():
 import psutil
 found=[];hidden=[];zombies=0
 for p in psutil.process_iter(['pid','status','name']):
  if p.pid==os.getpid():continue
  if p.info['status']=='zombie':zombies+=1;continue
  try:
   vals=[p.cwd()]+[x.path for x in p.open_files()]+[x.path for x in p.memory_maps(grouped=True)]
   if any(v==str(q) or v.startswith(str(q)+'/') for v in vals for q in PATHS):found.append(p.pid)
  except psutil.NoSuchProcess:pass
  except (psutil.AccessDenied,PermissionError):hidden.append(p.info)
 known={1:'tail',2:'cloud-agent-log-forwarder',3:'caas-prefix-transfer-server',118:'dockerd',172:'containerd',440:'codex'}
 ancestors_now={p.pid for p in psutil.Process().parents()}
 for item in hidden:
  assert (item['pid'] in known and item['name']==known[item['pid']]) or (item['pid'] in ancestors_now and item['name'] in {'codex-linux-sandbox','bwrap','codex','bash'}), ('unknown inaccessible process',item)
 return {'references':found,'inaccessible_live':hidden,'zombies':zombies}
def free():return {p:shutil.disk_usage(p).free for p in ['/workspace','/tmp']}
lock=open('/workspace/cont50-cleanup.lock','a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
assert len(PATHS)==6 and not REC.exists(),'already consumed or wrong scope'
for q in PATHS:ancestors(q)
assert sha(ARCH)==EXPECTED
check=json.loads(Path('/workspace/cont50-cleanup-preflight-0911.log').read_text().splitlines()[-1]);assert check['all_archive_members_content_metadata_match'] and check['persisted_samples_verified']==8 and not check['process_references']
# Rebind source inode identities against original retained manifest.
for line in (ARCH.parent/'source-manifest.jsonl').open():
 r=json.loads(line);s=(PATHS[0].parent/r['path']).lstat();assert (s.st_dev,s.st_ino)==(r['dev'],r['ino'])
fp={str(q):fingerprint(q,content=q!=PATHS[0]) for q in PATHS}
assert fp[str(PATHS[0])]['allocated']==P['tmp_expected_reclaim']
for q,e in zip(PATHS[1:],P['workspace_candidates']):assert fp[str(q)]['entries']==e['entries'] and fp[str(q)]['allocated']==e['allocated_unique_bytes']
ref=references();assert not ref['references']
prot=protected();state={'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'candidates':fp,'protected':prot,'processes':ref,'free':free(),'archive_sha256':EXPECTED,'authorization':'Sentinel_b9929e80340c8191b438d3f0c6866091','deleted':False}
if '--execute' not in sys.argv:
 OUT.write_text(json.dumps(state,indent=2));print(json.dumps(state,indent=2));sys.exit(0)
old=json.loads(OUT.read_text());assert old['candidates']==fp and old['protected']==prot,'changed preflight'
review=json.loads(Path('/workspace/cont50-cleanup-dependency-review.json').read_text());assert review['approved_for_bounded_cleanup'] is True
receipt={'authorization':state['authorization'],'before':state,'items':[],'scope_consumed':False}
REC.write_text(json.dumps(receipt,indent=2))
assert protected()==prot and sha(ARCH)==EXPECTED
assert shutil.rmtree.avoids_symlink_attacks
for q in PATHS:
 assert not references()['references']
 assert sha(ARCH)==EXPECTED
 ancestors(q);assert fingerprint(q,content=q!=PATHS[0])==fp[str(q)]
 # Open each parent component without following symlinks, retain final parent descriptor.
 fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
 try:
  for part in q.parent.parts[1:]:
   nf=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd);os.close(fd);fd=nf
  s=os.stat(q.name,dir_fd=fd,follow_symlinks=False);assert [s.st_dev,s.st_ino]==fp[str(q)]['root_identity']
  before=free();shutil.rmtree(q.name,dir_fd=fd);assert not q.exists()
  receipt['items'].append({'path':str(q),'removed':True,'free_before':before,'free_after':free()});REC.write_text(json.dumps(receipt,indent=2))
 finally:os.close(fd)
assert protected()==prot;assert sha(ARCH)==EXPECTED
receipt.update(scope_consumed=True,protected_unchanged=True,after=free(),finished_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
receipt['budget_pass']={p:receipt['after'][p]>=v for p,v in P['minimum_planning_free_bytes'].items()};REC.write_text(json.dumps(receipt,indent=2));print(json.dumps(receipt,indent=2))
