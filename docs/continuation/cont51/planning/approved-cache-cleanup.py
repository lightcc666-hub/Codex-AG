"""Five exact cache roots only. Preflight and execution are separate; no links followed."""
import os,stat,json,hashlib,pathlib,datetime,sys,fcntl
ROOT=pathlib.Path('/workspace/Codex-AG')
OUT=ROOT/'docs/continuation/cont51/planning/cleanup-0708'
PATHS=['/workspace/cont41-clean-install-_u3u0bcq/corepack_home/v1/pnpm','/workspace/cont41-clean-install-q4u100mt/corepack-cache/v1/pnpm','/workspace/cont41-clean-install-q4u100mt/xdg-cache/pip/http-v2','/workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/pip/http-v2','/workspace/.pnpm-cache/pnpm/v11']
def stamp():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def free():return {p:os.statvfs(p).f_bavail*os.statvfs(p).f_frsize for p in ['/workspace','/tmp']}
def digest(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
 return h.hexdigest()
def scan(root,excluded=(),hash_all=True):
 records=[]; stack=[root]
 while stack:
  p=stack.pop()
  if any(p==e or p.startswith(e+'/') for e in excluded):continue
  s=os.lstat(p);kind='d' if stat.S_ISDIR(s.st_mode) else 'f' if stat.S_ISREG(s.st_mode) else 'l' if stat.S_ISLNK(s.st_mode) else 'other'
  # Directory mtimes change when a permitted child is removed; retain identity/mode only.
  row=[p,kind,s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid]
  if kind!='d':row += [s.st_size,s.st_mtime_ns,s.st_nlink]
  if kind=='f':row += [digest(p)]
  if kind=='l':row += [os.readlink(p)]
  records.append(row)
  if kind=='d':
   with os.scandir(p) as it:stack.extend(e.path for e in it)
 return sorted(records)
def protection():
 review=str(ROOT/'docs/continuation/cont51/review/cache-cleanup-approved-preflight.md')
 rows=scan('/workspace',excluded=PATHS+[str(OUT),review])
 return {'entries':len(rows),'sha256':hashlib.sha256(json.dumps(rows,separators=(',',':')).encode()).hexdigest()}
def targets():
 result=[]
 expected=json.loads((ROOT/'docs/continuation/cont51/planning/cache-cleanup-bounded-plan.json').read_text())['candidates']
 assert len(expected)==len(PATHS)==5
 for p,e in zip(PATHS,expected):
  assert p==e['path']
  for a in [pathlib.Path(p),*pathlib.Path(p).parents]:assert not a.is_symlink(),str(a)
  rows=scan(p);assert all(r[1] in ('d','f') for r in rows)
  total=0
  for r in rows:
   s=os.lstat(r[0]);assert r[1]=='d' or s.st_nlink==1,(r[0],s.st_nlink)
   total+=s.st_blocks*512
  assert total==e['exclusive_allocated_bytes'],(p,total)
  # Original scanner stack order matches scandir order: compare its content stream too.
  h=hashlib.sha256();stack=[p]
  while stack:
   q=stack.pop();s=os.lstat(q)
   if stat.S_ISDIR(s.st_mode):
    with os.scandir(q) as it:stack.extend(z.path for z in it)
   else:h.update((os.path.relpath(q,p)+'\0'+digest(q)+'\n').encode())
  assert h.hexdigest()==e['content_inventory_stream_sha256'],p
  result.append({'path':p,'allocated':total,'rows':rows})
 return result
def refs():
 hits=[];denied=[]
 for p in pathlib.Path('/proc').iterdir():
  if not p.name.isdigit():continue
  try:
   if (p/'stat').read_text().rsplit(')',1)[1].split()[0]=='Z':continue # terminated, no file handles
  except FileNotFoundError:continue
  items=[]
  try:
   for n in ['cwd','exe','root']:
    try:items.append(os.readlink(p/n))
    except FileNotFoundError:pass
   for fd in (p/'fd').iterdir():
    try:items.append(os.readlink(fd))
    except FileNotFoundError:pass
   for line in (p/'maps').read_text().splitlines():
    s=line.split(maxsplit=5)
    if len(s)==6:items.append(s[5])
  except PermissionError:denied.append(p.name)
  except FileNotFoundError:pass
  hits += [{'pid':p.name,'target':v} for v in items if any(v==r or v.startswith(r+'/') for r in PATHS)]
 allowed={'1':'tail','2':'cloud-agent-log','3':'caas-prefix-tra','119':'dockerd','169':'containerd','443':'codex'}
 ancestors=set();pid=os.getpid()
 while pid>1:
  ancestors.add(str(pid))
  try:pid=int(pathlib.Path('/proc',str(pid),'stat').read_text().rsplit(')',1)[1].split()[1])
  except FileNotFoundError:break
 for pid in denied:
  try:comm=pathlib.Path('/proc',pid,'comm').read_text().strip()
  except FileNotFoundError:continue
  assert allowed.get(pid)==comm or (pid in ancestors and comm in ('codex','codex-linux-san','bwrap','bash','python')),('new inaccessible process',pid,comm)
 assert not hits,hits
 return {'references':hits,'inaccessible':denied,'scope':'OS visible references only; approved blindspot retained'}
def save(name,x):
 p=OUT/name
 with p.open('x') as f:json.dump(x,f,ensure_ascii=False,separators=(',',':'));f.flush();os.fsync(f.fileno())
def remove_exact(t):
 flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
 fd=os.open('/',flags)
 parts=pathlib.Path(t['path']).parts[1:]
 try:
  for part in parts[:-1]:
   nxt=os.open(part,flags,dir_fd=fd);os.close(fd);fd=nxt
  expected={r[0]:r for r in t['rows']}
  def descend(parent,name,path):
   r=expected[path];st=os.stat(name,dir_fd=parent,follow_symlinks=False)
   assert [st.st_dev,st.st_ino,st.st_mode]==r[2:5],path
   if r[1]=='f':
    assert st.st_nlink==1
    os.unlink(name,dir_fd=parent)
   else:
    child=os.open(name,flags,dir_fd=parent)
    try:
     assert os.fstat(child).st_ino==st.st_ino
     names=os.listdir(child)
     assert set(names)=={pathlib.Path(v).name for v in expected if str(pathlib.Path(v).parent)==path}
     for n in names:descend(child,n,path+'/'+n)
    finally:os.close(child)
    os.rmdir(name,dir_fd=parent)
  descend(fd,parts[-1],t['path'])
 finally:os.close(fd)
def main():
 if sys.flags.optimize:raise SystemExit('Optimized Python forbidden: guards required')
 OUT.mkdir(exist_ok=True)
 with (OUT/'operation.lock').open('a') as f:
  fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
  if sys.argv[1]=='preflight':
   t=targets();r=refs();protected=protection()
   save('preflight.json',{'at':stamp(),'authorization':'Sentinel_3cbceee9bab4819186b67cf456846361','targets':t,'processes':r,'protected':protected,'free':free()})
   print(json.dumps({'status':'PREFLIGHT_OK','protected_entries':protected['entries'],'target_entries':sum(len(x['rows']) for x in t),'free':free()}));return
  assert sys.argv[1]=='execute'
  assert not (OUT/'execution-start.json').exists(),'authorization already consumed'
  review=ROOT/'docs/continuation/cont51/review/cache-cleanup-approved-preflight.md'
  assert review.is_file() and '五根候选独立预检通过' in review.read_text(),'independent PASS review required'
  review_sha=digest(review)
  old=json.loads((OUT/'preflight.json').read_text());assert old['authorization']=='Sentinel_3cbceee9bab4819186b67cf456846361';assert targets()==old['targets'],'target drift'
  r=refs();protected=protection()
  assert protected==old['protected'],'protected content/identity drift'
  assert digest(review)==review_sha
  before=free();result={'at':stamp(),'authorization':old['authorization'],'authorization_consumed':True,'before':before,'independent_review_sha256':review_sha,'processes':r,'deleted':[],'status':'IN_PROGRESS'}
  save('execution-start.json',result)
  try:
   for t in old['targets']:
    remove_exact(t)
    result['deleted'].append(t['path'])
   after_protected=protection()
   assert after_protected==protected,'protected set changed'
   result['protected_unchanged']=True;result['status']='PASS'
  finally:
   result['finished_at']=stamp();result['after']=free();result['recovered_bytes']={p:result['after'][p]-before[p] for p in before};save('receipt.json',result)
  print(json.dumps(result))
if __name__=='__main__':main()
