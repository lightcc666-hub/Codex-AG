"""Verify unchanged sources and write bounded recovery samples; never delete or test."""
import ast, collections, decimal, fcntl, gzip, hashlib, importlib.util, json, os
from pathlib import Path, PurePosixPath
import stat, subprocess, tarfile, time, datetime, sys
sys.dont_write_bytecode=True
if sys.flags.optimize:raise RuntimeError('Optimized Python disables required assertions; refuse execution')

ROOT=Path('/workspace/Codex-AG')
HERE=Path(__file__).resolve().parent
OUT=HERE/'preflight-result.json'
PATHS=[Path('/tmp/c50-final-secondary/candidate-1-backend'),Path('/workspace/c44-install-3/cont44-fresh-bo1ow0ai/application/apps/web/node_modules'),Path('/workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/pnpm-home/store')]
ARCH=Path('/workspace/cont50-runtime-retention/candidate1-backend/runtime.tar.zst')
EXPECTED='faf251791d8c146d0cac4b3eb1649a62273c0f3d9470ff301954fb5f684f7b67'
RET=Path('/workspace/cont50-capacity-option-retention')
SAMPLE_OUT=Path('/tmp/cont50-cleanup-1210-recovery-sample')
AUTH='Sentinel_6aeaf7f610f48191a9731794f9c1feaf'

def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        while b:=f.read(1048576): h.update(b)
    return h.hexdigest()

def free():
    return {str(p):os.statvfs(p).f_bavail*os.statvfs(p).f_frsize for p in ['/workspace','/tmp']}

def fingerprints(expected_hashes=None):
    result={};nodes={};counts=collections.Counter()
    for root in PATHS:
        h=hashlib.sha256();n=0
        for p in walk(root):
            s=p.lstat();assert s.st_dev==root.lstat().st_dev
            assert not os.listxattr(p,follow_symlinks=False)
            row=[str(p),s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid,s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_nlink]
            if stat.S_ISREG(s.st_mode):
                value=sha(p)
                if expected_hashes is not None:assert value==expected_hashes[str(p)],('final content drift',str(p))
                row.append(value)
            elif stat.S_ISLNK(s.st_mode):row.append(os.readlink(p))
            else:assert stat.S_ISDIR(s.st_mode)
            h.update(json.dumps(row).encode());n+=1;nodes[(s.st_dev,s.st_ino)]=s;counts[(s.st_dev,s.st_ino)]+=1
        result[str(root)]={'fingerprint':h.hexdigest(),'entries':n,'root_identity':[root.stat().st_dev,root.stat().st_ino]}
    assert all(s.st_nlink==counts[k] for k,s in nodes.items() if stat.S_ISREG(s.st_mode))
    return result

def walk(root):
    stack=[root]
    while stack:
        p=stack.pop();yield p
        if stat.S_ISDIR(p.lstat().st_mode):stack.extend(sorted(p.iterdir(),reverse=True))

def process_gate():
    import psutil
    hidden=[];refs=[];zombies=0;active=[]
    own={os.getpid(),*[p.pid for p in psutil.Process().parents()]}
    known={1:'tail',2:'cloud-agent-log-forwarder',3:'caas-prefix-transfer-server',118:'dockerd',172:'containerd',440:'codex'}
    for p in psutil.process_iter(['pid','name','status']):
        if p.info['status']=='zombie':zombies+=1;continue
        if p.pid==os.getpid():continue
        try:
            vals=[p.cwd(),*[x.path for x in p.open_files()],*[x.path for x in p.memory_maps(grouped=True)]]
            if any(v==str(q) or v.startswith(str(q)+'/') for v in vals for q in PATHS):refs.append(p.pid)
            cmd=p.cmdline()
            if p.pid not in own and any(x in {'pytest','playwright','vitest'} or x.endswith('/pytest') for x in cmd):active.append(p.pid)
        except psutil.NoSuchProcess:continue
        except (psutil.AccessDenied,PermissionError):
            hidden.append(p.info)
            assert known.get(p.pid)==p.info['name'] or (p.pid in own and p.info['name'] in {'codex-linux-sandbox','bwrap','codex','bash'}),('unknown live process',p.info)
    assert not refs and not active,(refs,active)
    return {'references':refs,'active_test_processes':active,'inaccessible_live':hidden,'zombies':zombies,'limitation':'host/wrapper handles cannot be fully inspected'}

def protected():
    roots=[ROOT,Path('/workspace/c44-install-3'),Path('/workspace/cont50-runtime-retention'),RET,Path('/workspace/cont49-runtime-retention')]
    excluded=set(PATHS)|{ROOT/'.git',HERE}
    h=hashlib.sha256();count=0
    for root in roots:
        stack=[root]
        while stack:
            p=stack.pop()
            if p in excluded:continue
            s=p.lstat()
            if stat.S_ISDIR(s.st_mode):stack.extend(sorted(p.iterdir(),reverse=True));continue
            row=[str(p),s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid,s.st_size,s.st_mtime_ns,s.st_nlink]
            if stat.S_ISREG(s.st_mode):row.append(sha(p))
            elif stat.S_ISLNK(s.st_mode):row.append(os.readlink(p))
            else:raise AssertionError(('protected special file',str(p)))
            h.update(json.dumps(row).encode());count+=1
    return {'files':count,'sha256':h.hexdigest(),'scope':'all repo files including current dependencies except .git/cleanup-1210 scripts separately pinned; old c44 siblings except two approved roots; complete c49/c50 retention and dependency retention'}

def main():
    started=time.monotonic();lock=open('/workspace/c48-verify.lock','a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    assert not (HERE/'cleanup-receipt.json').exists(),'scope receipt exists'
    assert all(x>512*1024**2 for x in free().values())
    for root in PATHS:
        for p in [root,*root.parents]:assert stat.S_ISDIR(p.lstat().st_mode) and not p.is_symlink()
    before_process=process_gate();before_protected=protected()
    assert sha(ARCH)==EXPECTED
    spec=importlib.util.spec_from_file_location('retention',ROOT/'docs/continuation/cont50/planning/preserve-runtime.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    assert sha(Path(m.__file__))=='4fd6d4ca56ac84dd351613342e47ab03d92602667a74178e34a11e8e5be809a5'
    m.SOURCE=PATHS[0]
    rows={}
    for line in (ARCH.parent/'source-manifest.jsonl').open():
        r=json.loads(line);key=r.pop('path');assert key not in rows;rows[key]=r
    assert len(rows)==132650
    assert m.metadata()=={k:{a:b for a,b in r.items() if a!='sha256'} for k,r in rows.items()}
    counts=collections.Counter();nodes={}
    for key,r in rows.items():
        p=PATHS[0].parent/key;s=p.lstat();counts[(s.st_dev,s.st_ino)]+=1;nodes[(s.st_dev,s.st_ino)]=s
        if r['type']=='f':assert m.digest(p)==r['sha256']
    assert all(s.st_nlink==counts[k] for k,s in nodes.items() if stat.S_ISREG(s.st_mode))
    raw_alloc=sum(s.st_blocks*512 for s in nodes.values());assert raw_alloc==5292412928
    samples=json.loads((ARCH.parent/'sample-recovery.json').read_text())['files'];assert len(samples)==8
    assert not SAMPLE_OUT.exists(),'new recovery destination already exists; retain it and review before any rerun'
    assert sum(q['bytes'] for q in samples)<=8*1024**2
    SAMPLE_OUT.mkdir(mode=0o700)
    sample_map={r['source_member']:r for r in samples};sample_seen=set();seen=set();links={}
    proc=subprocess.Popen(['zstd','-dc',str(ARCH)],stdout=subprocess.PIPE)
    try:
        with tarfile.open(fileobj=proc.stdout,mode='r|') as t:
            for a in t:
                assert time.monotonic()-started<900,'preflight deadline'
                key=a.name.rstrip('/');assert key in rows and key not in seen and not PurePosixPath(key).is_absolute() and '..' not in PurePosixPath(key).parts
                seen.add(key);r=rows[key];kind='f' if a.isfile() or a.islnk() else 'd' if a.isdir() else 'l' if a.issym() else '?'
                assert kind==r['type'] and (a.mode,a.uid,a.gid)==(r['mode'],r['uid'],r['gid'])
                assert int(decimal.Decimal(a.pax_headers.get('mtime',str(a.mtime)))*10**9)==r['mtime_ns']
                if a.islnk():
                    assert a.linkname in seen and a.linkname!=key
                    rr=rows[a.linkname];assert (rr['dev'],rr['ino'],rr['sha256'])==(r['dev'],r['ino'],r['sha256']);links[key]=a.linkname
                elif kind=='f':
                    assert a.size==r['size'];h=hashlib.sha256();f=t.extractfile(a)
                    recovered=SAMPLE_OUT/Path(sample_map[key]['restored_file']).name if key in sample_map else None
                    rf=recovered.open('xb') if recovered else None
                    try:
                        while b:=f.read(1048576):
                            h.update(b)
                            if rf:rf.write(b)
                    finally:
                        if rf:rf.close()
                    assert h.hexdigest()==r['sha256']
                    if key in sample_map:
                        q=sample_map[key];p=ARCH.parent/'recovery-sample'/Path(q['restored_file']).name
                        ss=p.stat()
                        assert sha(p)==q['sha256']==r['sha256'] and ss.st_size==q['bytes']==r['size']
                        for attr,value in [('mode',stat.S_IMODE(ss.st_mode)),('uid',ss.st_uid),('gid',ss.st_gid),('mtime_ns',ss.st_mtime_ns)]:assert value==q[attr]==r[attr]
                        os.chmod(recovered,r['mode']);os.utime(recovered,ns=(r['mtime_ns'],r['mtime_ns']))
                        with recovered.open('rb') as saved:os.fsync(saved.fileno())
                        rs=recovered.stat();assert sha(recovered)==r['sha256'] and rs.st_size==r['size']
                        assert (stat.S_IMODE(rs.st_mode),rs.st_uid,rs.st_gid,rs.st_mtime_ns)==(r['mode'],r['uid'],r['gid'],r['mtime_ns'])
                        sample_seen.add(key)
                elif kind=='l':assert a.linkname==r['target']
        while b:=proc.stdout.read(1048576):assert not b.strip(b'\0')
        assert proc.wait(timeout=30)==0
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
    assert seen==set(rows) and sample_seen==set(sample_map)
    groups=collections.defaultdict(list)
    for k,r in rows.items():
        if r['type']=='f':groups[(r['dev'],r['ino'])].append(k)
    assert len(links)==sum(len(v)-1 for v in groups.values())
    for group in groups.values():assert sum(k not in links for k in group)==1
    assert m.metadata()=={k:{a:b for a,b in r.items() if a!='sha256'} for k,r in rows.items()}
    assert sha(RET/'manifest.json.gz')=='a0e18584cb37ef3d37f9d08b5100a99fdbea51301ae4ee27093f26b3c8bf27c3'
    assert sha(RET/'non-cas-install-evidence.tar.gz')=='721be6213195313587e52b33945564b67cd10280466b72d71bfe35c7d7d38930'
    dep=json.loads(gzip.decompress((RET/'manifest.json.gz').read_bytes()));depseen=set();nodes={};counts=collections.Counter();noncas=[]
    for e in dep['entries']:
        p=PATHS[e['root']+1]/e['path'];s=p.lstat();depseen.add(str(p));nodes[(s.st_dev,s.st_ino)]=s;counts[(s.st_dev,s.st_ino)]+=1
        for k in ['dev','ino','nlink','mode','uid','gid','size','mtime_ns']:assert getattr(s,'st_'+k)==e[k],(str(p),k)
        assert not os.listxattr(p,follow_symlinks=False)
        if 'sha256' in e:
            assert sha(p)==e['sha256'];h=hashlib.sha512(p.read_bytes()).hexdigest();assert h==e['sha512']
            if e['class']!='CAS':noncas.append(e)
            elif e['root']==1:assert h==p.parent.name+p.name.removesuffix('-exec')
        if e['class']=='symlink':assert os.readlink(p)==e['target']
    assert depseen=={str(p) for root in PATHS[1:] for p in walk(root)}
    assert all(s.st_nlink==counts[k] for k,s in nodes.items() if stat.S_ISREG(s.st_mode))
    dep_alloc=sum(s.st_blocks*512 for s in nodes.values());assert dep_alloc==128225280
    assert not any((PATHS[1]/'.vite-temp').iterdir())
    with tarfile.open(RET/'non-cas-install-evidence.tar.gz') as t:
        assert len(noncas)==42
        for e in noncas:assert hashlib.sha256(t.extractfile(f"root-{e['root']}/"+e['path']).read()).hexdigest()==e['sha256']
    assert before_protected==protected(),'protected set changed'
    after_process=process_gate();assert sha(ARCH)==EXPECTED
    expected_hashes={str(PATHS[0].parent/k):r['sha256'] for k,r in rows.items() if r['type']=='f'}
    expected_hashes.update({str(PATHS[e['root']+1]/e['path']):e['sha256'] for e in dep['entries'] if 'sha256' in e})
    candidate_fingerprints=fingerprints(expected_hashes)
    assert m.metadata()=={k:{a:b for a,b in r.items() if a!='sha256'} for k,r in rows.items()}
    for e in dep['entries']:
        p=PATHS[e['root']+1]/e['path'];s=p.lstat()
        for k in ['dev','ino','nlink','mode','uid','gid','size','mtime_ns']:assert getattr(s,'st_'+k)==e[k]
        if e['class']=='symlink':assert os.readlink(p)==e['target']
    assert before_protected==protected(),'protected set changed during final fingerprint'
    fd=os.open(SAMPLE_OUT,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
    result={'status':'PASS_READ_ONLY_NO_DELETION','authorization':AUTH,'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'script_sha256':sha(Path(__file__)),'paths':list(map(str,PATHS)),'root_ids':[[p.stat().st_dev,p.stat().st_ino] for p in PATHS],'raw_members':len(rows),'raw_unique_allocated':raw_alloc,'archive_sha256':EXPECTED,'archive_all_members_verified':True,'archive_hardlinks':len(links),'persisted_samples_content_verified':len(sample_seen),'dependency_members':len(depseen),'dependency_unique_allocated':dep_alloc,'dependency_retained_noncas_verified':42,'protected':before_protected,'processes_before':before_process,'processes_after':after_process,'free':free(),'elapsed_seconds':time.monotonic()-started,'limitations':['No full runtime restart or SQLite/WAL recovery','Samples reread from archive stream and existing independent recovered files; no new large extraction','Single environment backups','Host/wrapper visibility boundaries'],'deleted':False}
    result['candidates']=candidate_fingerprints
    result['persisted_samples_metadata_verified']=len(sample_seen)
    result['new_sample_recovery']={'directory':str(SAMPLE_OUT),'files':len(sample_seen),'bytes':sum(q['bytes'] for q in samples),'hash_size_mode_uid_gid_mtime_verified':True,'deleted':False}
    result['minimum_planning_free_bytes']={'/workspace':1342177280,'/tmp':7247757312}
    encoded=json.dumps(result,indent=2).encode();assert len(encoded)<65536
    assert all(x>512*1024**2 for x in free().values());OUT.write_bytes(encoded+b'\n');print(json.dumps(result))

if __name__=='__main__':main()
