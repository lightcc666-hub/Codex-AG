"""Read-only source/archive verification; writes only stdout. No restore/delete."""
from pathlib import Path
import json,hashlib,os,stat,tarfile,subprocess,decimal,time,datetime
SOURCE=Path('/tmp/c49-final-secondary/candidate-1-backend')
P=Path('/workspace/cont49-runtime-retention/candidate1-backend')
def sha(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  while b:=f.read(1024**2):h.update(b)
 return h.hexdigest()
receipt=json.loads((P/'verification.json').read_text());assert receipt['status']=='PASSED_PRESERVATION'
assert sha(P/'runtime.tar.zst')==receipt['archive_sha256'];assert sha(P/'source-manifest.jsonl')==receipt['manifest_sha256']
rows={}
for line in (P/'source-manifest.jsonl').open():
 row=json.loads(line);rows[row.pop('path')]=row
seen=set();unique={};external=[]
for root,dirs,files in os.walk(SOURCE,followlinks=False):
 for q in [Path(root),*(Path(root)/n for n in files),*(Path(root)/n for n in dirs if (Path(root)/n).is_symlink())]:
  k=q.relative_to(SOURCE.parent).as_posix();assert k in rows and k not in seen;seen.add(k);r=rows[k];s=q.lstat()
  kind='f' if stat.S_ISREG(s.st_mode) else 'd' if stat.S_ISDIR(s.st_mode) else 'l' if stat.S_ISLNK(s.st_mode) else '?'
  assert (kind,stat.S_IMODE(s.st_mode),s.st_uid,s.st_gid,s.st_mtime_ns,s.st_ctime_ns,s.st_size)==(r['type'],r['mode'],r['uid'],r['gid'],r['mtime_ns'],r['ctime_ns'],r['size']),k
  inode=(s.st_dev,s.st_ino);entry=unique.setdefault(inode,{'blocks':s.st_blocks*512,'count':0,'nlink':s.st_nlink,'regular':kind=='f'});entry['count']+=1
  if kind=='f':assert sha(q)==r['sha256'],k
  if kind=='l':assert os.readlink(q)==r['target'],k
assert seen==set(rows)
assert all(not x['regular'] or x['count']==x['nlink'] for x in unique.values()),'external hardlinks'
print('current source hash and metadata verified',flush=True)
z=subprocess.Popen(['zstd','-dc',str(P/'runtime.tar.zst')],stdout=subprocess.PIPE)
seen=set();links=0
with tarfile.open(fileobj=z.stdout,mode='r|') as tar:
 for m in tar:
  k=m.name.rstrip('/');assert k in rows and k not in seen;seen.add(k);r=rows[k]
  kind='f' if m.isfile() or m.islnk() else 'd' if m.isdir() else 'l' if m.issym() else '?'
  assert (kind,m.mode,m.uid,m.gid)==(r['type'],r['mode'],r['uid'],r['gid'])
  assert int(decimal.Decimal(m.pax_headers.get('mtime',str(m.mtime)))*10**9)==r['mtime_ns']
  if m.islnk():
   t=rows[m.linkname];assert m.linkname in seen and (r['dev'],r['ino'],r['sha256'])==(t['dev'],t['ino'],t['sha256']);links+=1
  elif m.isfile():
   assert m.size==r['size'];h=hashlib.sha256();f=tar.extractfile(m)
   while b:=f.read(1024**2):h.update(b)
   assert h.hexdigest()==r['sha256']
  elif m.issym():assert m.linkname==r['target']
while b:=z.stdout.read(1024**2):assert not b.strip(b'\0')
assert z.wait()==0 and seen==set(rows)
for r in receipt['sample_recovery']['files']:
 q=P/'recovery-sample'/Path(r['restored_file']).name;s=q.stat();assert sha(q)==r['sha256'];assert (s.st_size,stat.S_IMODE(s.st_mode),s.st_uid,s.st_gid,s.st_mtime_ns)==(r['bytes'],r['mode'],r['uid'],r['gid'],r['mtime_ns'])
import psutil
refs=[];inaccessible=[]
for proc in psutil.process_iter(['pid']):
 if proc.pid==os.getpid():continue
 try:
  paths=[proc.cwd()]+[f.path for f in proc.open_files()]+[m.path for m in proc.memory_maps(grouped=True)]
  if any(x==str(SOURCE) or x.startswith(str(SOURCE)+'/') for x in paths):refs.append(proc.pid)
 except psutil.NoSuchProcess:pass
 except (psutil.AccessDenied,PermissionError):inaccessible.append(proc.pid)
print(json.dumps({'status':'VERIFIED_CURRENT_FILES_NOT_FULL_RESTART','checked_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'source':str(SOURCE),'source_entries':len(rows),'source_unique_allocated_bytes':sum(x['blocks'] for x in unique.values()),'external_regular_hardlinks':False,'archive':str(P/'runtime.tar.zst'),'archive_bytes':(P/'runtime.tar.zst').stat().st_size,'archive_sha256':receipt['archive_sha256'],'manifest_sha256':receipt['manifest_sha256'],'all_current_source_files_hash_and_metadata_match':True,'all_archive_members_content_metadata_match':True,'link_members':links,'persisted_samples_verified':len(receipt['sample_recovery']['files']),'process_references':refs,'inaccessible_processes':inaccessible,'process_visibility':'OS visible cwd/open files/memory maps only; hidden namespace/future opens not proven','full_database_or_application_restore_verified':False,'offsite_backup':False,'deleted':False}))
