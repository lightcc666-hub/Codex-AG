"""Bounded CONT47 resumed runtime preservation. Default PLAN; never delete source.
Archive, partial output, manifests and recovery probes live only on /workspace.
No test/service startup, runtime execution, database opening or checkpointing.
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

ROOT = Path('/workspace/Codex-AG')
SOURCE = Path('/tmp/c47-final-secondary/candidate-2-resumed-backend')
DEST = Path('/workspace/cont47-resumed-runtime-retention/attempt-1')
ROUND = ROOT/'docs/continuation/cont47/evidence/candidate-2-resumed/round-4'
FREEZE = ROOT/'docs/continuation/cont47/planning/final-source-candidate2-resumed.json'
RESERVE = 512*1024**2
AUX_BUDGET = 64*1024**2
MANIFEST_LIMIT = 32*1024**2
PROBE_LIMIT = 24*1024**2
ENTRY_LIMIT = 200000
META_SECONDS = 180
TOTAL_SECONDS = 3600
CHUNK = 1024**2
SCOPE = ('apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts')
EXT = {'.py','.ts','.tsx','.css','.cjs','.mjs','.json'}


def require(value, message):
    if not value:
        raise RuntimeError(message)


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def free():
    st = os.statvfs('/workspace')
    return st.f_bavail*st.f_frsize


def reserve_write(size=0):
    require(free()-size >= RESERVE, 'Workspace would breach 0.5 GiB reserve; partial artifacts retained')


def attrs(path):
    s = path.lstat()
    kind = 'f' if stat.S_ISREG(s.st_mode) else 'd' if stat.S_ISDIR(s.st_mode) else 'l' if stat.S_ISLNK(s.st_mode) else '?'
    require(kind != '?', 'Unsupported special file: '+str(path))
    require(not os.listxattr(path,follow_symlinks=False), 'xattrs/ACL need extended verification: '+str(path))
    value = dict(type=kind,mode=stat.S_IMODE(s.st_mode),uid=s.st_uid,gid=s.st_gid,
                 mtime_ns=s.st_mtime_ns,dev=s.st_dev,ino=s.st_ino,nlink=s.st_nlink,size=s.st_size)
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


def frozen_gate():
    state = json.loads((ROUND/'final-backend-coordinator.json').read_text())
    result = json.loads((ROUND/'final-backend.json').read_text())
    frozen = json.loads(FREEZE.read_text())
    require(state.get('status') == 'PASS' and state.get('exit_code') == 0 and state.get('finished_at'), 'Backend must have completed PASS')
    require(state.get('secondary_temp') == str(SOURCE) and state.get('phase') == 'backend', 'Wrong candidate/runtime')
    require(result.get('exit_code') == 0 and result.get('finished_at'), 'Real backend command not completed successfully')
    require(result['log_sha256'] == digest(ROUND/'final-backend.log'), 'Backend log mismatch')
    current = {str(p.relative_to(ROOT)):digest(p) for base in SCOPE for p in sorted((ROOT/base).rglob('*'))
               if p.is_file() and '__pycache__' not in str(p) and p.suffix in EXT}
    require(current == frozen['files'] == result['files'], 'Current source does not match resumed freeze/backend')
    source_sha = hashlib.sha256(json.dumps(current,sort_keys=True).encode()).hexdigest()
    require(source_sha == frozen['source_sha256'] == state['source_sha256'] == result['source_sha256'], 'Frozen source digest mismatch')
    for name, expected in {**frozen.get('root_payload',{}),**frozen.get('additional_data_inputs',{}),**state['payload_inputs']}.items():
        require(digest(ROOT/name) == expected, 'Frozen payload changed: '+name)
    require(all(state.get(k) is True for k in ('source_unchanged','payload_unchanged','historical_unchanged','helper_unchanged')), 'Backend freeze checks did not pass')
    return {'source_sha256':source_sha,'freeze_sha256':digest(FREEZE),'backend_result_sha256':digest(ROUND/'final-backend.json'),
            'backend_coordinator_sha256':digest(ROUND/'final-backend-coordinator.json')}


def save_json(path,value):
    data = (json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode()
    require(len(data) < MANIFEST_LIMIT, 'JSON evidence bound exceeded')
    reserve_write(len(data))
    with path.open('xb') as stream:
        os.chmod(path,0o600)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute',action='store_true')
    args = parser.parse_args()
    if not args.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','source':str(SOURCE),'destination':str(DEST),
                          'reserve_bytes':RESERVE,'auxiliary_budget_bytes':AUX_BUDGET,'source_deleted':False}))
        return
    with open('/workspace/c47-verify.lock','a+') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Active coordinator; preservation not started')
        require(not DEST.exists() and not DEST.is_symlink(), 'Attempt exists; never overwrite')
        require(SOURCE.is_dir() and not SOURCE.is_symlink(), 'Source missing or symlink')
        require(not any(p.is_symlink() for p in SOURCE.parents), 'Source parent symlink')
        require(not any(p.is_symlink() for p in DEST.parents), 'Destination parent symlink')
        frozen = frozen_gate()
        inactive = process_gate()
        initial_free = free()
        cap = initial_free-RESERVE-AUX_BUDGET
        require(cap > 0, 'No archive budget after 0.5 GiB reserve and 64 MiB auxiliary budget')
        rows = metadata()
        groups = collections.defaultdict(list)
        for key,row in rows.items():
            if row['type'] == 'f':
                groups[(row['dev'],row['ino'])].append(key)
        require(all(rows[names[0]]['nlink'] == len(names) for names in groups.values()), 'External hardlink needs separate preservation plan')
        hardgroups = [names for names in groups.values() if len(names)>1]
        require(sum(len(json.dumps({'path':k,**v},ensure_ascii=False).encode())+100 for k,v in rows.items()) < MANIFEST_LIMIT,
                'Manifest estimated bytes exceed bounded budget')
        new_parent_dirs=[]
        parent=DEST.parent
        while not parent.exists():
            new_parent_dirs.append(parent);parent=parent.parent
        DEST.mkdir(parents=True,mode=0o700,exist_ok=False)
        deadline = time.monotonic()+TOTAL_SECONDS
        children = []
        archive = DEST/'candidate-2-resumed-backend.tar.zst'
        receipt = {'status':'FAIL','started_at':stamp(),'source':str(SOURCE),'archive':str(archive),
                   'initial_free_bytes':initial_free,'archive_hard_limit_bytes':cap,'reserve_bytes':RESERVE,
                   'auxiliary_budget_bytes':AUX_BUDGET,'source_deleted':False,'partial_output_retained':True,
                   'source_freeze':frozen,'process_observation_start':inactive,
                   'backup_scope':'WORKSPACE_LOCAL_COPY_ONLY_NOT_OFFSITE_BACKUP',
                   'remote_backup':False}
        receipt_path = DEST/'verification.json'
        receipt_fd = os.open(receipt_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        reserve_write(65536)
        os.posix_fallocate(receipt_fd,0,65536)
        initial_receipt = (json.dumps({**receipt,'status':'INCOMPLETE_PRESERVATION','note':'Reserved receipt slot; incomplete unless final PASSED_PRESERVATION receipt is written'})+'\n').encode()
        os.write(receipt_fd,initial_receipt+b' '*(65536-len(initial_receipt)))
        os.fsync(receipt_fd)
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
            tar = spawn(['tar','--format=pax','--numeric-owner','-C',str(SOURCE.parent),'-cf','-',SOURCE.name],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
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
            receipt['archive_bytes'] = total
            # Select an entire ordinary SQLite+sidecars group when present and bounded.
            sqlite_groups = []
            for key,row in rows.items():
                if row['type']=='f' and key.endswith(('.sqlite','.sqlite3','.db')):
                    sqlite_groups.append({key+s for s in ('','-wal','-shm') if key+s in rows and rows[key+s]['type']=='f'})
            selected = set()
            def expand_links(values):
                result = set(values)
                for names in groups.values():
                    if result.intersection(names):result.update(names)
                return result
            def probe_size(values):
                return sum(rows[k]['size'] for k in values if rows[k]['type']=='f')
            wal_groups = [g for g in sqlite_groups if any(k.endswith('-wal') and rows[k]['size']>0 for k in g)]
            eligible_wal_groups = [expand_links(g) for g in wal_groups if probe_size(expand_links(g))<=PROBE_LIMIT]
            receipt['sqlite_probe_selection'] = {
                'sqlite_groups':len(sqlite_groups),'nonempty_wal_groups':len(wal_groups),
                'eligible_nonempty_wal_groups':len(eligible_wal_groups),'probe_limit_bytes':PROBE_LIMIT,
                'wal_status':'NONEMPTY_WAL_GROUP_SELECTED' if eligible_wal_groups else
                             'NONEMPTY_WAL_GROUP_EXCEEDS_PROBE_BUDGET' if wal_groups else
                             'NO_NONEMPTY_WAL_GROUP_PRESENT',
                'sqlite_status':'PRESENT' if sqlite_groups else 'NO_SQLITE_GROUP_PRESENT'}
            if eligible_wal_groups:
                selected = min(eligible_wal_groups,key=probe_size)
            elif sqlite_groups:
                eligible_sqlite_groups=[expand_links(g) for g in sqlite_groups if probe_size(expand_links(g))<=PROBE_LIMIT]
                require(eligible_sqlite_groups, 'SQLite probe budget limitation: no complete main/WAL/SHM group fits 24 MiB')
                selected = min(eligible_sqlite_groups,key=probe_size)
            receipt['sqlite_probe_selection']['selected_sqlite_members']=sorted(selected)
            receipt['sqlite_probe_selection']['selected_sqlite_bytes']=probe_size(selected)
            links = [k for k,r in rows.items() if r['type']=='l']
            if links:selected.add(sorted(links)[0])
            if hardgroups:selected.update(min(hardgroups,key=lambda g:probe_size(expand_links(g))))
            ordinary = [k for k,r in rows.items() if r['type']=='f' and not k.endswith(('.sqlite','.sqlite3','.db','-wal','-shm'))]
            if ordinary:selected.add(min(ordinary,key=lambda k:rows[k]['size']))
            selected = expand_links(selected)
            require(probe_size(selected)<=PROBE_LIMIT, 'Complete link/file probe exceeds budget')
            recovery = DEST/'recovery-probe'; recovery.mkdir(mode=0o700)
            seen = set(); archive_links = {}; restored = []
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
                    target=recovery/key; save=key in selected
                    if save:
                        require(not any(p.is_symlink() for p in target.parents),'Probe parent symlink')
                        target.parent.mkdir(parents=True,exist_ok=True)
                    if member.islnk():
                        link=member.linkname
                        require(link in seen and link!=key,'Hardlink does not point to prior member')
                        source_row=rows[link]
                        require((source_row['dev'],source_row['ino'],source_row.get('sha256'))==(row['dev'],row['ino'],row['sha256']),'Hardlink inode group differs')
                        archive_links[key]=link
                        if save:
                            require(link in selected and (recovery/link).is_file() and not (recovery/link).is_symlink(),'Probe hardlink target not restored')
                            os.link(recovery/link,target)
                    elif kind=='f':
                        require(member.size==row['size'],'Member size differs')
                        h=hashlib.sha256();data=members.extractfile(member)
                        output=target.open('xb') if save else None
                        try:
                            while block:=data.read(CHUNK):
                                require(time.monotonic()<deadline,'Verification time bound exceeded')
                                h.update(block)
                                if output:reserve_write(len(block));output.write(block)
                        finally:
                            if output:
                                output.flush();os.fsync(output.fileno());output.close()
                        require(h.hexdigest()==row['sha256'],'Archived content SHA mismatch: '+key)
                    elif kind=='l':
                        require(member.linkname==row['target'],'Symlink target differs')
                        if save:os.symlink(member.linkname,target)
                    if save:
                        if kind!='l':os.chmod(target,row['mode'])
                        os.utime(target,ns=(row['mtime_ns'],row['mtime_ns']),follow_symlinks=False)
                        got=target.lstat()
                        require((stat.S_IMODE(got.st_mode),got.st_uid,got.st_gid,got.st_mtime_ns)==(row['mode'],row['uid'],row['gid'],row['mtime_ns']),'Restored metadata differs')
                        if kind=='f':require(digest(target,deadline)==row['sha256'],'Restored bytes differ')
                        elif kind=='l':require(os.readlink(target)==row['target'],'Restored symlink differs')
                        restored.append(key)
            # Drain any remaining compressed stream so zstd's frame checksum is validated.
            while block:=decompressed.stdout.read(CHUNK):
                require(time.monotonic()<deadline,'Decompression drain bound exceeded')
                require(not block.strip(b'\0'),'Unexpected nonzero tar trailer')
            require(decompressed.wait(timeout=30)==0,'zstd stream/checksum verification failed')
            require(seen==set(rows),'Tar member set incomplete')
            require(len(archive_links)==sum(len(g)-1 for g in hardgroups),'Hardlink count differs')
            for names in hardgroups:
                require(sum(n not in archive_links for n in names)==1,'Hardlink group lacks exactly one content member')
            for names in groups.values():
                if set(names)<=selected:
                    got=[(recovery/n).stat() for n in names]
                    require(len({(s.st_dev,s.st_ino) for s in got})==1 and all(s.st_nlink==len(names) for s in got),'Restored hardlink identity/count differs')
            before_without_hash={k:{a:b for a,b in r.items() if a!='sha256'} for k,r in rows.items()}
            require(metadata()==before_without_hash,'Source metadata changed')
            for key,row in rows.items():
                if row['type']=='f':require(digest(SOURCE.parent/key,deadline)==row['sha256'],'Source contents changed')
            receipt.update(process_observation_end=process_gate())
            require(frozen_gate()==frozen,'Frozen sources/results changed during preservation')
            # Persist directory entries before declaring success; cover newly created
            # workspace parents as well as bounded recovery-probe directories.
            synced_dirs=[]
            output_dirs=[DEST,recovery,parent,*new_parent_dirs,*[p for p in recovery.rglob('*') if p.is_dir() and not p.is_symlink()]]
            for directory in sorted(set(output_dirs),key=lambda p:len(p.parts),reverse=True):
                fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                try:os.fsync(fd)
                finally:os.close(fd)
                synced_dirs.append(str(directory))
            receipt['fsynced_output_directories']=synced_dirs
            receipt.update(status='PASSED_PRESERVATION',partial_output_retained=False,archive_sha256=digest(archive,deadline),
                           manifest_sha256=digest(manifest_path),manifest_bytes=manifest_bytes,entries=len(rows),
                           regular_files=len([r for r in rows.values() if r['type']=='f']),symlinks=len(links),hardlink_groups=len(hardgroups),
                           sqlite_group_count=len(sqlite_groups),absent_types=[name for name,exists in [('sqlite',bool(sqlite_groups)),('symlink',bool(links)),('hardlink',bool(hardgroups))] if not exists],
                           all_stream_members_verified=True,source_rehashed_unchanged=True,recovery_subset=restored,
                           recovery_scope='Bounded complete SQLite sidecars and available link groups; not whole runtime restart',
                           sqlite_scope='Bytes only; no DB open/checkpoint/health claim for intentional corrupt fixtures',
                           remote_backup=False)
        except BaseException as error:
            receipt.update(error_type=type(error).__name__,error=str(error)[:2000])
            raise
        finally:
            watchdog.cancel()
            stop_children()
            receipt.update(finished_at=stamp(),free_workspace_bytes=free(),partial_archive_bytes=archive.stat().st_size if archive.exists() else 0)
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
