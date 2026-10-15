# Preparation only: run only after final backend ends and capacity is measured.
# Archives and verifies; NEVER deletes source. Deletion requires new explicit user authorization.
import os,stat,json,hashlib,subprocess,tarfile,decimal,time,collections
from pathlib import Path
S=Path('/workspace/c47-final/candidate-1-backend'); E=Path('/workspace/cont47-candidate1-runtime-manifests'); A=Path('/tmp/cont47-retained-runtime-archives/candidate-1-backend.tar.zst')
def digest(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def inactive():
 hits=[];unreadable=0
 for p in Path('/proc').iterdir():
  if not p.name.isdigit() or int(p.name)==os.getpid():continue
  for q in [p/'cwd',*(p/'fd').glob('*')]:
   try:t=os.readlink(q)
   except (OSError,PermissionError):unreadable+=1;continue
   if t==str(S) or t.startswith(str(S)+'/'):hits.append([p.name,str(q),t])
 assert not hits,hits
 return {"visible_matching_handles":len(hits),"unreadable_proc_entries":unreadable,"scope":"visible cwd/fd only, not proof of whole-system inactivity"}

def walk_error(exc):raise exc

def manifest():
 rows={}
 for root,dirs,files in os.walk(S,followlinks=False,onerror=walk_error):
  for p in ([Path(root)] if root==str(S) else [])+[Path(root)/n for n in dirs+files]:
   s=p.lstat();typ='f' if stat.S_ISREG(s.st_mode) else 'd' if stat.S_ISDIR(s.st_mode) else 'l' if stat.S_ISLNK(s.st_mode) else '?'
   assert typ!='?',str(p)
   attrs=os.listxattr(p,follow_symlinks=False);assert not attrs,('xattrs require extended verification',str(p),attrs)
   r=dict(type=typ,mode=stat.S_IMODE(s.st_mode),uid=s.st_uid,gid=s.st_gid,mtime_ns=s.st_mtime_ns,dev=s.st_dev,ino=s.st_ino,nlink=s.st_nlink,size=s.st_size)
   if typ=='f':r['sha256']=digest(p)
   if typ=='l':r['target']=os.readlink(p)
   rows[str(p.relative_to(S.parent))]=r
 return rows
children=[]
def spawn(*args,**kwargs):
 child=subprocess.Popen(*args,**kwargs);children.append(child);return child
def stop_children():
 for child in children:
  if child.poll() is None:child.terminate()
 for child in children:
  try:child.wait(timeout=5)
  except subprocess.TimeoutExpired:child.kill();child.wait(timeout=5)

try:
 gate=json.loads(Path('/workspace/Codex-AG/docs/continuation/cont47/evidence/candidate-1/round-4/final-backend-coordinator.json').read_text())
 assert gate['status']=='FAIL' and gate['exit_code']!=0 and gate['phase']=='backend' and gate['temp']==str(S),'backend must have completed unsuccessfully before archival'
 start=time.time(); assert S.is_dir() and not S.is_symlink();proc_start=inactive()
 before={p:os.statvfs(p).f_bavail*os.statvfs(p).f_frsize for p in ['/workspace','/tmp']}
 E.mkdir(mode=0o700,exist_ok=False)
 A.parent.mkdir(mode=0o700,exist_ok=False)
 M=E/'candidate-1-backend.jsonl'
 rows=manifest()
 with M.open('x') as stream:
  for key,value in sorted(rows.items()):stream.write(json.dumps({'path':key,**value},ensure_ascii=False)+'\n')
 assert manifest()==rows,'source changed since initial manifest'
 groups=collections.defaultdict(list)
 for k,r in rows.items():
  if r['type']=='f':groups[(r['dev'],r['ino'])].append(k)
 assert all(rows[v[0]]['nlink']==len(v) for v in groups.values()),'external hardlinks require preservation plan'
 hardgroups=[v for v in groups.values() if len(v)>1]
 print('manifest',len(rows),'files',sum(v['type']=='f' for v in rows.values()),flush=True)
 with (E/'archive-stderr.log').open('xb') as err,A.open('xb') as out:
  os.chmod(A,0o600)
  t=spawn(['tar','--format=pax','--acls','--xattrs','--numeric-owner','-C',str(S.parent),'-cf','-',S.name],stdout=subprocess.PIPE,stderr=err)
  z=spawn(['zstd','-6','--long=27','-T1','-c'],stdin=t.stdout,stdout=subprocess.PIPE,stderr=err);t.stdout.close()
  total=0
  while b:=z.stdout.read(1024*1024):
   total+=len(b);assert total<=384*1024**2,'archive exceeds cap';out.write(b)
  assert z.wait()==0 and t.wait()==0
 assert subprocess.run(['zstd','-t',str(A)],capture_output=True).returncode==0
 # Select a complete SQLite sidecar group for bounded actual restoration.
 wals=[k for k,v in rows.items() if v['type']=='f' and k.endswith('-wal') and k[:-4] in rows and v['size']>0]
 assert wals,'no WAL recovery group found'
 base=min(wals,key=lambda k:sum(rows.get(k[:-4]+s,{}).get('size',0) for s in ['', '-wal','-shm']))[:-4]
 selected={base+s for s in ['', '-wal','-shm'] if base+s in rows}
 selected.add(next(k for k,v in rows.items() if v['type']=='l'))
 selected.add(next(k for k,v in rows.items() if v['type']=='f' and not k.endswith(('.sqlite','-wal','-shm')) and 0<v['size']<65536))
 selected.update(min(hardgroups,key=len))
 # Tar may represent any selected file as a link; restore its entire inode group.
 for names in groups.values():
  if selected.intersection(names):selected.update(names)
 R=E/'recovery-probe';R.mkdir(mode=0o700);seen=set();restored=[];archive_links={}
 with (E/'verify-stderr.log').open('xb') as err:
  z=spawn(['zstd','-dc',str(A)],stdout=subprocess.PIPE,stderr=err)
  with tarfile.open(fileobj=z.stdout,mode='r|') as tf:
   for m in tf:
    k=m.name.rstrip('/');assert k in rows and k not in seen,('unexpected/duplicate',k);seen.add(k);r=rows[k]
    typ='f' if (m.isfile() or m.islnk()) else 'd' if m.isdir() else 'l' if m.issym() else '?';assert typ==r['type'],k
    assert (m.mode,m.uid,m.gid)==(r['mode'],r['uid'],r['gid']),('metadata',k)
    ns=int(decimal.Decimal(m.pax_headers.get('mtime',str(m.mtime)))*10**9);assert ns==r['mtime_ns'],('mtime',k,ns,r['mtime_ns'])
    dest=R/k;save=k in selected
    if save:dest.parent.mkdir(parents=True,exist_ok=True)
    if m.islnk():
     target=m.linkname;assert target in seen and target!=k
     tr=rows[target];assert (tr['dev'],tr['ino'],tr['sha256'])==(r['dev'],r['ino'],r['sha256'])
     archive_links[k]=target
     if save:os.link(R/target,dest)
    elif typ=='f':
     assert m.size==r['size'];h=hashlib.sha256();f=tf.extractfile(m);out=dest.open('xb') if save else None
     for b in iter(lambda:f.read(1024*1024),b''):
      h.update(b)
      if out:out.write(b)
     if out:out.close()
     assert h.hexdigest()==r['sha256'],('hash',k)
    elif typ=='l':
     assert m.linkname==r['target']
     if save:os.symlink(m.linkname,dest)
    if save:
     if typ!='l':os.chmod(dest,r['mode'])
     os.utime(dest,ns=(r['mtime_ns'],r['mtime_ns']),follow_symlinks=False)
     st=dest.lstat();assert (stat.S_IMODE(st.st_mode),st.st_uid,st.st_gid,st.st_mtime_ns)==(r['mode'],r['uid'],r['gid'],r['mtime_ns'])
     if typ=='f':assert digest(dest)==r['sha256']
     else:assert os.readlink(dest)==r['target']
     restored.append(k)
  assert z.wait()==0
 assert seen==set(rows)
 assert len(archive_links)==sum(len(g)-1 for g in hardgroups)
 for g in hardgroups:
  assert sum(k not in archive_links for k in g)==1
 for g in groups.values():
  if set(g)<=selected:
   assert len({((R/k).stat().st_dev,(R/k).stat().st_ino) for k in g})==1
   assert all((R/k).stat().st_nlink==len(g) for k in g)
 assert manifest()==rows,'source changed'
 proc_end=inactive()
 receipt=dict(status='PASS',recovered_inode_groups=sum(set(g)<=selected for g in groups.values()),process_observation_start=proc_start,process_observation_end=proc_end,source=str(S),archive=str(A),archive_sha256=digest(A),archive_bytes=A.stat().st_size,manifest_sha256=digest(M),entries=len(rows),regular_files=sum(v['type']=='f' for v in rows.values()),symlinks=sum(v['type']=='l' for v in rows.values()),all_stream_members_verified=True,source_rehashed_unchanged=True,xattrs_present=False,hardlinks_present=True,hardlink_groups=len(hardgroups),hardlink_members=len(archive_links),recovery_subset=restored,recovery_scope='actual bounded file/SQLite+WAL+SHM/symlink restoration; full archive stream content and metadata validated, not full runtime extraction',sqlite_scope='bytes preserved including WAL/SHM; no database mutation/checkpoint or claim intentional corrupt fixtures are healthy',before_free_bytes=before,elapsed_seconds=time.time()-start,deletion_performed=False)
 (E/'verification.json').write_text(json.dumps(receipt,indent=2));print(json.dumps(receipt),flush=True)

finally:
 stop_children()
