"""CONT49 candidate-1 preservation, PLAN by default; never deletes source/output.
Execute only by root after completion: --execute --quiescent-ack.
Fixed source/destination. 250 MiB total output ceiling, 512 MiB workspace reserve.
Full tar content/metadata stream verification plus bounded regular-file recovery.
Recovery samples are byte/metadata checks, NOT a database restart or full restore.
"""
from pathlib import Path, PurePosixPath
import argparse
import collections
import datetime
import decimal
import fcntl
import hashlib
import json
import os
import signal
import stat
import subprocess
import tarfile
import time
import threading

ROOT = Path(__file__).resolve().parents[4]
EXPECTED_SOURCE = Path('/tmp/c49-final-secondary/candidate-1-backend')
EXPECTED_DEST = Path('/workspace/cont49-runtime-retention/candidate1-backend')
FREEZE = ROOT/'docs/continuation/cont49/planning/final-source.json'
RUN = ROOT/'docs/continuation/cont49/evidence/candidate-1/round-4/final-backend-coordinator.json'
EXPECTED_SOURCE_SHA256 = 'c6130fbdf3d3334c69b638c7758e2ea192d94198d0192e52fbb391dbe69d3dc6'
EXPECTED_SOURCE_FILES = 445
SOURCE = None
DEST = None
TOTAL_OUTPUT_BUDGET = 250*1024**2
SAMPLE_BUDGET = 8*1024**2
SAMPLE_FILE_MAX = 2*1024**2
SAMPLE_COUNT = 8
RESERVE = 512*1024**2
AUX_BUDGET = 64*1024**2
MANIFEST_LIMIT = 48*1024**2
ENTRY_LIMIT = 200000
META_SECONDS = 180
TOTAL_SECONDS = 3600
CHUNK = 1024**2


def require(value, message):
    if not value:
        raise RuntimeError(message)


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def free():
    st = os.statvfs(DEST.parent)
    return st.f_bavail*st.f_frsize


def reserve_write(size=0):
    require(free()-size >= RESERVE, 'Workspace would breach 512 MiB archive-only reserve; partial artifacts retained')


def attrs(path):
    s = path.lstat()
    kind = 'f' if stat.S_ISREG(s.st_mode) else 'd' if stat.S_ISDIR(s.st_mode) else 'l' if stat.S_ISLNK(s.st_mode) else '?'
    require(kind != '?', 'Unsupported special file: '+str(path))
    require(not os.listxattr(path,follow_symlinks=False), 'xattrs/ACL need extended verification: '+str(path))
    value = dict(type=kind,mode=stat.S_IMODE(s.st_mode),uid=s.st_uid,gid=s.st_gid,
                 mtime_ns=s.st_mtime_ns,ctime_ns=s.st_ctime_ns,dev=s.st_dev,ino=s.st_ino,nlink=s.st_nlink,size=s.st_size)
    if kind == 'l':
        value['target'] = os.readlink(path)
    return value


def metadata():
    started = time.monotonic()
    rows = {}
    stack = [SOURCE]
    device = SOURCE.lstat().st_dev
    while stack:
        require(time.monotonic()-started < META_SECONDS, 'Bounded metadata time exceeded; completeness unknown')
        path = stack.pop()
        row = attrs(path)
        require(row['dev'] == device, 'Nested filesystem requires separate retention scope')
        key = path.relative_to(SOURCE.parent).as_posix()
        require(len(rows) < ENTRY_LIMIT and key not in rows, 'Metadata count bound or duplicate')
        rows[key] = row
        if row['type'] == 'd':
            with os.scandir(path) as entries:
                for entry in entries:
                    require(len(rows)+len(stack) < ENTRY_LIMIT, 'Metadata count bound exceeded')
                    stack.append(path/entry.name)
    return rows


def digest(path, deadline=None):
    h = hashlib.sha256()
    fd = os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode), 'Not a regular file for hashing')
        while block := stream.read(CHUNK):
            if deadline is not None:
                require(time.monotonic() < deadline, 'Preservation time bound exceeded')
            h.update(block)
        after = os.fstat(stream.fileno())
        require((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)==
                (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns), 'File mutated while hashing')
    return h.hexdigest()


def process_gate():
    import psutil
    forbidden = []
    for proc in psutil.process_iter(['pid','cmdline']):
        if proc.pid == os.getpid():
            continue
        cmd = proc.info['cmdline'] or []
        words = {Path(x).name for x in cmd[:4]}
        if words.intersection({'pytest','pytest.py','uvicorn','validate-release.py','worker.py','run_worker.py','services.worker.main','vite','vitest'}) or any(x == 'apps.api.main:app' for x in cmd):
            forbidden.append({'pid':proc.pid,'programs':sorted(words)})
    require(not forbidden, 'Tests/services still present: '+json.dumps(forbidden))
    handles = []
    unreadable = 0
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid():
            continue
        for link in [proc/'cwd',*(proc/'fd').glob('*')]:
            try:
                target = os.readlink(link)
            except OSError:
                unreadable += 1
                continue
            if target == str(SOURCE) or target.startswith(str(SOURCE)+'/'):
                handles.append({'pid':proc.name,'link':str(link)})
    require(not handles, 'Source still has visible process users: '+json.dumps(handles))
    return {'visible_source_handles':0,'unreadable_proc_entries':unreadable,
            'scope':'Known tests/services and visible cwd/fd; not whole-system proof of inactivity'}


def save_json(path,value):
    data = (json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode()
    require(len(data) < MANIFEST_LIMIT, 'JSON evidence bound exceeded')
    reserve_write(len(data))
    with path.open('xb') as stream:
        os.chmod(path,0o600)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def final_evidence():
    for path in (FREEZE,RUN):
        require(path.is_file() and not path.is_symlink() and path.stat().st_size<8*1024**2,'Missing/unsafe final evidence')
    freeze=json.loads(FREEZE.read_text());run=json.loads(RUN.read_text())
    require(run.get('status') in ('PASS','FAIL') and run.get('finished_at') and type(run.get('exit_code')) is int,'Backend must have completed, including failed outcomes')
    require(run.get('phase')=='backend' and run.get('secondary_temp')==str(SOURCE),'Run does not own selected source')
    require(run['source_sha256']==freeze['source_sha256']==EXPECTED_SOURCE_SHA256,'Run/source freeze identity mismatch')
    require(len(freeze['files'])==EXPECTED_SOURCE_FILES,'Frozen file count mismatch')
    calculated=hashlib.sha256(json.dumps(freeze['files'],sort_keys=True).encode()).hexdigest()
    require(calculated==freeze['source_sha256'],'Freeze source manifest digest invalid')
    changed=[]
    for name,expected in {**freeze['files'],**freeze.get('metadata_files',{})}.items():
        path=ROOT/name
        require(path.resolve().is_relative_to(ROOT),'Unsafe frozen path')
        if not path.is_file() or path.is_symlink() or digest(path)!=expected:changed.append(name)
    # A failed test run is still preserved; source drift is explicit, never relabelled PASS.
    return {'run_manifest_sha256':digest(RUN),'freeze_manifest_sha256':digest(FREEZE),
            'source_sha256':freeze['source_sha256'],'frozen_file_count':len(freeze['files']),
            'run_status':run['status'],'exit_code':run['exit_code'],
            'source_unchanged_at_archive':not changed,'changed_frozen_paths':changed,
            'run_source_unchanged':run.get('source_unchanged'),
            'run_manifest_path':str(RUN),'freeze_manifest_path':str(FREEZE)}


def recover_sample(archive,rows,spawn,deadline):
    eligible=[k for k,v in rows.items() if v['type']=='f' and 0<v['size']<=SAMPLE_FILE_MAX and v['nlink']==1]
    eligible.sort(key=lambda k:(not k.endswith(('.sqlite','.db')),k))
    chosen=[];total=0
    for key in eligible:
        if len(chosen)>=SAMPLE_COUNT:break
        if total+rows[key]['size']<=SAMPLE_BUDGET:
            chosen.append(key);total+=rows[key]['size']
    require(chosen,'No bounded regular-file recovery sample available; preserve archive for independent review')
    directory=DEST/'recovery-sample';directory.mkdir(mode=0o700)
    mapping={key:'sample-%02d.bin'%i for i,key in enumerate(chosen)}
    restored=[]
    child=spawn(['zstd','-dc',str(archive)],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    with tarfile.open(fileobj=child.stdout,mode='r|') as members:
        for member in members:
            require(time.monotonic()<deadline,'Sample restore time bound exceeded')
            key=member.name.rstrip('/')
            if key not in mapping:continue
            require(member.isfile() and not member.islnk(),'Recovery sample member changed type')
            row=rows[key];out=directory/mapping[key];count=0
            with members.extractfile(member) as source,out.open('xb') as target:
                os.chmod(out,0o600)
                while block:=source.read(CHUNK):
                    require(time.monotonic()<deadline,'Sample restore time bound exceeded')
                    count+=len(block);require(count<=row['size'],'Recovery sample oversized')
                    reserve_write(len(block));target.write(block)
                target.flush();os.fsync(target.fileno())
            require(count==row['size'] and digest(out,deadline)==row['sha256'],'Independent restored sample content mismatch')
            os.chown(out,row['uid'],row['gid'],follow_symlinks=False)
            os.chmod(out,row['mode'],follow_symlinks=False)
            os.utime(out,ns=(row['mtime_ns'],row['mtime_ns']),follow_symlinks=False)
            actual=out.stat()
            require((stat.S_IMODE(actual.st_mode),actual.st_uid,actual.st_gid,actual.st_mtime_ns)==(row['mode'],row['uid'],row['gid'],row['mtime_ns']),'Sample metadata restoration mismatch')
            fd=os.open(out,os.O_RDONLY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)
            restored.append({'source_member':key,'restored_file':str(out),'bytes':count,'sha256':digest(out,deadline),
                             'mode':row['mode'],'uid':row['uid'],'gid':row['gid'],'mtime_ns':row['mtime_ns']})
    while block:=child.stdout.read(CHUNK):
        require(time.monotonic()<deadline and not block.strip(b'\0'),'Invalid sample stream trailer')
    require(child.wait(timeout=30)==0 and len(restored)==len(chosen),'Incomplete independent sample restore')
    result={'status':'VERIFIED_FILE_SAMPLE_ONLY','bytes':total,'files':restored,'selection':'up to8 sorted regular files <=2MiB each; SQLite preferred; total<=8MiB',
            'database_opened':False,'application_restarted':False,'full_restore_tested':False}
    save_json(DEST/'sample-recovery.json',result)
    return result


def main():
    global SOURCE, DEST
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default=EXPECTED_SOURCE, type=Path)
    parser.add_argument('--out', default=EXPECTED_DEST, type=Path)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--quiescent-ack', action='store_true',
                        help='Coordinator confirms tests/services/writers have stopped')
    args = parser.parse_args()
    SOURCE = args.source.absolute()
    DEST = args.out.absolute()
    require('..' not in SOURCE.parts and '..' not in DEST.parts, 'Parent traversal forbidden')
    require(SOURCE.name not in ('', '.', '..'), 'Source must be a dedicated runtime directory')
    require(str(SOURCE) not in ('/', '/tmp', '/workspace', '/workspace/Codex-AG'), 'Broad source roots forbidden')
    require(DEST.is_relative_to('/workspace') and DEST != Path('/workspace'), 'Output must be under workspace')
    require(not DEST.is_relative_to(SOURCE) and not SOURCE.is_relative_to(DEST), 'Source/output must be disjoint')
    require(SOURCE == EXPECTED_SOURCE and DEST == EXPECTED_DEST, 'Only reviewed candidate-1 source/destination allowed')
    if not args.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','source':str(SOURCE),'destination':str(DEST),
                          'reserve_bytes':RESERVE,'auxiliary_budget_bytes':AUX_BUDGET,'total_output_budget_bytes':TOTAL_OUTPUT_BUDGET,'sample_budget_bytes':SAMPLE_BUDGET,'source_deleted':False}))
        return
    require(args.quiescent_ack, 'Explicit stopped-writers acknowledgment required')
    # This is intentionally the SAME lock used by CONT49 final-runner.
    lock_fd=os.open('/workspace/c48-verify.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(lock_fd,'a+') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Active coordinator; preservation not started')
        require(not DEST.exists() and not DEST.is_symlink(), 'Attempt exists; never overwrite')
        require(SOURCE.is_dir() and not SOURCE.is_symlink(), 'Source missing or symlink')
        require(not any(p.is_symlink() for p in SOURCE.parents), 'Source parent symlink')
        require(not any(p.is_symlink() for p in DEST.parents), 'Destination parent symlink')
        inactive = process_gate()
        evidence = final_evidence()
        existing_parent=DEST.parent if DEST.parent.exists() else Path('/workspace')
        st=os.statvfs(existing_parent); initial_free=st.f_bavail*st.f_frsize
        require(initial_free >= RESERVE+TOTAL_OUTPUT_BUDGET, 'Need full 250 MiB output allocation plus untouched 512 MiB reserve')
        cap = TOTAL_OUTPUT_BUDGET-AUX_BUDGET
        require(cap > 0, 'No archive budget after 512 MiB archive-only reserve and 64 MiB auxiliary budget')
        rows = metadata()
        groups = collections.defaultdict(list)
        for key,row in rows.items():
            if row['type'] == 'f':
                groups[(row['dev'],row['ino'])].append(key)
        require(all(rows[names[0]]['nlink'] == len(names) for names in groups.values()), 'External hardlink needs separate preservation plan')
        hardgroups = [names for names in groups.values() if len(names)>1]
        require(sum(len(json.dumps({'path':k,**v},ensure_ascii=False).encode())+100 for k,v in rows.items()) < MANIFEST_LIMIT,
                'Manifest estimated bytes exceed bounded budget')
        DEST.parent.mkdir(mode=0o700,exist_ok=True)
        DEST.mkdir(mode=0o700,exist_ok=False)
        deadline = time.monotonic()+TOTAL_SECONDS
        children = []
        archive = DEST/'runtime.tar.zst'
        receipt = {'status':'FAIL','started_at':stamp(),'source':str(SOURCE),'archive':str(archive),
                   'initial_free_bytes':initial_free,'archive_hard_limit_bytes':cap,'reserve_bytes':RESERVE,
                   'auxiliary_budget_bytes':AUX_BUDGET,'total_output_budget_bytes':TOTAL_OUTPUT_BUDGET,'sample_budget_bytes':SAMPLE_BUDGET,'source_deleted':False,'partial_output_retained':True,
                   'process_observation_start':inactive,'quiescent_ack':True,
                   'backup_scope':'WORKSPACE_LOCAL_COPY_ONLY_NOT_OFFSITE_BACKUP',
                   'remote_backup':False,
                   'budget_scope':'TOTAL_OUTPUT_250_MIB_MAX_WITH_512_MIB_WORKSPACE_RESERVE; no cleanup or test authorization',
                   'executed_helper_sha256':digest(Path(__file__)),'final_evidence':evidence,
                   'test_outcome':evidence['run_status'],'test_exit_code':evidence['exit_code'],
                   'total_output_budget_bytes':TOTAL_OUTPUT_BUDGET,'sample_budget_bytes':SAMPLE_BUDGET}
        receipt_path = DEST/'verification.json'
        receipt_fd = os.open(receipt_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        reserve_write(65536)
        os.posix_fallocate(receipt_fd,0,65536)
        initial_receipt = (json.dumps({**receipt,'status':'INCOMPLETE_PRESERVATION','note':'Reserved receipt slot; incomplete unless final PASSED_PRESERVATION receipt is written'})+'\n').encode()
        os.write(receipt_fd,initial_receipt+b' '*(65536-len(initial_receipt)))
        os.fsync(receipt_fd)
        for directory in (DEST, DEST.parent, DEST.parent.parent):
            fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)
        def stop_children():
            for child in tuple(children):
                if child.poll() is None:
                    try:os.killpg(child.pid,signal.SIGTERM)
                    except ProcessLookupError:pass
            for child in tuple(children):
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:os.killpg(child.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                    child.wait(timeout=5)
        def spawn(command,**kwargs):
            child = subprocess.Popen(command,start_new_session=True,**kwargs)
            children.append(child)
            return child
        watchdog = threading.Timer(TOTAL_SECONDS,stop_children)
        watchdog.daemon=True
        watchdog.start()
        try:
            require(metadata() == rows, 'Metadata changed before hashing')
            for key,row in rows.items():
                if row['type'] == 'f':
                    row['sha256'] = digest(SOURCE.parent/key,deadline)
            manifest_path = DEST/'source-manifest.jsonl'
            manifest_bytes = 0
            with manifest_path.open('xb') as stream:
                os.chmod(manifest_path,0o600)
                for key,row in sorted(rows.items()):
                    data = (json.dumps({'path':key,**row},ensure_ascii=False)+'\n').encode()
                    manifest_bytes += len(data)
                    require(manifest_bytes <= MANIFEST_LIMIT, 'Manifest byte limit exceeded')
                    reserve_write(len(data))
                    stream.write(data)
                stream.flush(); os.fsync(stream.fileno())
            # Stderr redirected to DEVNULL prevents an unbounded tool log filling the disk.
            # Pipeline return codes and full verifier errors are retained in receipt.
            tar = spawn(['tar','--format=pax','--numeric-owner','-C',str(SOURCE.parent),'-cf','-','--',SOURCE.name],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            compressed = spawn(['zstd','-6','--long=27','-T1','-c'],stdin=tar.stdout,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            tar.stdout.close()
            total = 0
            with archive.open('xb') as stream:
                os.chmod(archive,0o600)
                while block := compressed.stdout.read(CHUNK):
                    require(time.monotonic()<deadline, 'Archive time bound exceeded')
                    require(total+len(block)<=cap, 'Compressed stream exceeds archive hard limit; retained output is partial')
                    reserve_write(len(block)+AUX_BUDGET-manifest_bytes)
                    stream.write(block); total += len(block)
                stream.flush(); os.fsync(stream.fileno())
            receipt['pipeline_exit_codes'] = [tar.wait(timeout=30),compressed.wait(timeout=30)]
            require(receipt['pipeline_exit_codes']==[0,0], 'Archive pipeline failed')
            receipt['archive_bytes']=total
            seen = set(); archive_links = {}
            decompressed = spawn(['zstd','-dc',str(archive)],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            with tarfile.open(fileobj=decompressed.stdout,mode='r|') as members:
                for member in members:
                    require(time.monotonic()<deadline,'Verification time bound exceeded')
                    key = member.name.rstrip('/')
                    parts = PurePosixPath(key)
                    require(not parts.is_absolute() and '..' not in parts.parts and key in rows and key not in seen,'Unexpected/duplicate/unsafe tar member')
                    seen.add(key); row=rows[key]
                    kind = 'f' if member.isfile() or member.islnk() else 'd' if member.isdir() else 'l' if member.issym() else '?'
                    require(kind==row['type'],'Member type differs: '+key)
                    require((member.mode,member.uid,member.gid)==(row['mode'],row['uid'],row['gid']),'Member metadata differs: '+key)
                    ns=int(decimal.Decimal(member.pax_headers.get('mtime',str(member.mtime)))*10**9)
                    require(ns==row['mtime_ns'],'Member mtime differs: '+key)
                    if member.islnk():
                        link=member.linkname
                        require(link in seen and link!=key,'Hardlink does not point to prior member')
                        source_row=rows[link]
                        require((source_row['dev'],source_row['ino'],source_row.get('sha256'))==(row['dev'],row['ino'],row['sha256']),'Hardlink inode group differs')
                        archive_links[key]=link
                    elif kind=='f':
                        require(member.size==row['size'],'Member size differs')
                        h=hashlib.sha256();data=members.extractfile(member)
                        with data:
                            while block:=data.read(CHUNK):
                                require(time.monotonic()<deadline,'Verification time bound exceeded')
                                h.update(block)
                        require(h.hexdigest()==row['sha256'],'Archived content SHA mismatch: '+key)
                    elif kind=='l':
                        require(member.linkname==row['target'],'Symlink target differs')
            # Drain any remaining compressed stream so zstd's frame checksum is validated.
            while block:=decompressed.stdout.read(CHUNK):
                require(time.monotonic()<deadline,'Decompression drain bound exceeded')
                require(not block.strip(b'\0'),'Unexpected nonzero tar trailer')
            require(decompressed.wait(timeout=30)==0,'zstd stream/checksum verification failed')
            require(seen==set(rows),'Tar member set incomplete')
            require(len(archive_links)==sum(len(g)-1 for g in hardgroups),'Hardlink count differs')
            for names in hardgroups:
                require(sum(n not in archive_links for n in names)==1,'Hardlink group lacks exactly one content member')
            receipt['sample_recovery']=recover_sample(archive,rows,spawn,deadline)
            require(final_evidence()==evidence,'Final run/freeze/source evidence changed during preservation')
            before_without_hash={k:{a:b for a,b in r.items() if a!='sha256'} for k,r in rows.items()}
            require(metadata()==before_without_hash,'Source metadata changed')
            for key,row in rows.items():
                if row['type']=='f':require(digest(SOURCE.parent/key,deadline)==row['sha256'],'Source contents changed')
            require(metadata()==before_without_hash,'Source changed during final rehash')
            receipt.update(process_observation_end=process_gate())
            # Persist both the attempt and its existing parent before success.
            synced_dirs=[]
            output_dirs=[DEST,DEST.parent,DEST.parent.parent,DEST/'recovery-sample']
            for directory in sorted(set(output_dirs),key=lambda p:len(p.parts),reverse=True):
                fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                try:os.fsync(fd)
                finally:os.close(fd)
                synced_dirs.append(str(directory))
            receipt['fsynced_output_directories']=synced_dirs
            receipt.update(status='PASSED_PRESERVATION',partial_output_retained=False,archive_sha256=digest(archive,deadline),
                           manifest_sha256=digest(manifest_path),manifest_bytes=manifest_bytes,entries=len(rows),
                           regular_files=sum(r['type']=='f' for r in rows.values()),
                           symlinks=sum(r['type']=='l' for r in rows.values()),hardlink_groups=len(hardgroups),
                           all_stream_members_verified=True,source_rehashed_unchanged=True,
                           recovery_scope='BOUNDED_REGULAR_FILE_SAMPLE_RESTORED; full archive stream verified; NO_DATABASE_OPEN_OR_RESTART',
                           sqlite_scope='All main/WAL/SHM bytes retained; no DB open/checkpoint or health claim',
                           remote_backup=False)
        except BaseException as error:
            receipt.update(error_type=type(error).__name__,error=str(error)[:2000])
            raise
        finally:
            watchdog.cancel()
            stop_children()
            output_bytes=sum(p.stat().st_size for p in DEST.rglob('*') if p.is_file())
            if output_bytes>TOTAL_OUTPUT_BUDGET:
                receipt.update(status='FAIL',error='Total output budget exceeded; partial retained')
            receipt.update(finished_at=stamp(),total_output_bytes=output_bytes,free_workspace_bytes=free(),partial_archive_bytes=archive.stat().st_size if archive.exists() else 0)
            # Finalize only this attempt's preallocated slot: no allocation needed at low disk.
            try:
                data=(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n').encode()
                require(len(data)<=65536,'Receipt exceeds reserved slot; INCOMPLETE record retained')
                os.lseek(receipt_fd,0,os.SEEK_SET)
                view=memoryview(data+b' '*(65536-len(data)))
                while view:
                    written=os.write(receipt_fd,view);require(written>0,'Receipt write failed');view=view[written:]
                os.fsync(receipt_fd)
                directory_fd=os.open(DEST,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                try:os.fsync(directory_fd)
                finally:os.close(directory_fd)
            finally:
                os.close(receipt_fd)
        print(json.dumps({k:receipt[k] for k in ('status','archive_bytes','archive_sha256','source_deleted')}))


if __name__ == '__main__':
    main()
