"""CONT50 candidate-2 two-root preservation plan v1, PLAN by default; never deletes source/output.
Adapted from CONT49 v3; old helpers, failures and runtime evidence remain untouched.
Execute only by root after completion: --execute --quiescent-ack.
Fixed source/staging/destination. Compress and verify in /tmp first.
Both runtime roots share a fixed 256 MiB total per-mount output budget: secondary224MiB and primary32MiB, directory allocation included;512MiB reserve unchanged.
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
SOURCES = {'secondary': Path('/tmp/c50-candidate2-secondary/candidate-2-backend'), 'primary': Path('/workspace/c50-candidate2-final/candidate-2-backend')}
MEMBER = 'secondary'
EXPECTED_SOURCE = SOURCES[MEMBER]
EXPECTED_DEST = Path('/workspace/cont50-runtime-retention/candidate2-secondary')
EXPECTED_STAGE = Path('/tmp/cont50-runtime-retention-staging/candidate2-secondary')
DIRECTORY_ALLOWANCE = 1024**2
RECEIPT_SIZE = 65536
FREEZE = ROOT/'docs/continuation/cont50/planning/final-source-candidate2.json'
RUN = ROOT/'docs/continuation/cont50/evidence/candidate-2/round-4/final-backend-coordinator.json'
# Bound explicitly by root to the completed final run; no provisional hash/count.
EXPECTED_SOURCE_SHA256 = None
EXPECTED_SOURCE_FILES = None
SOURCE = None
DEST = None
MEMBER_BUDGETS = {'secondary':224*1024**2,'primary':32*1024**2}
COMBINED_OUTPUT_BUDGET = 256*1024**2
TOTAL_OUTPUT_BUDGET = MEMBER_BUDGETS[MEMBER]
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


def free_at(path):
    while not path.exists():path=path.parent
    st=os.statvfs(path)
    return st.f_bavail*st.f_frsize


def free():
    return free_at(DEST.parent)


def reserve_write(size=0):
    require(free()-size >= RESERVE, 'Staging filesystem would breach 512 MiB reserve; all partial artifacts retained')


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
    forbidden=[];unreadable=[];handles=[]
    for proc in psutil.process_iter(['pid','cmdline'],ad_value=None):
        if proc.pid==os.getpid():continue
        cmd=proc.info.get('cmdline')
        if cmd is None:unreadable.append({'pid':proc.pid,'scope':'cmdline'});continue
        words={Path(x).name for x in cmd[:4]}
        if words.intersection({'pytest','pytest.py','uvicorn','validate-release.py','worker.py','run_worker.py','services.worker.main','vite','vitest'}) or 'apps.api.main:app' in cmd:
            forbidden.append({'pid':proc.pid,'programs':sorted(words)})
    require(not forbidden,'Tests/services still present: '+json.dumps(forbidden))
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name)==os.getpid():continue
        try:
            links=[proc/'cwd',*(proc/'fd').iterdir()]
        except OSError:
            unreadable.append({'pid':int(proc.name),'scope':'fd_directory'})
            links=[proc/'cwd']
        for link in links:
            try:target=os.readlink(link).removesuffix(' (deleted)')
            except OSError:
                unreadable.append({'pid':int(proc.name),'scope':link.name});continue
            if any(target==str(root) or target.startswith(str(root)+'/') for root in SOURCES.values()):
                handles.append({'pid':proc.name,'scope':'cwd/fd'})
        try:
            with (proc/'maps').open() as stream:
                for line in stream:
                    parts=line.split(None,5)
                    if len(parts)!=6:continue
                    target=parts[5].strip().removesuffix(' (deleted)')
                    if any(target==str(root) or target.startswith(str(root)+'/') for root in SOURCES.values()):
                        handles.append({'pid':proc.name,'scope':'maps'})
        except OSError:
            unreadable.append({'pid':int(proc.name),'scope':'maps'})
    require(not handles,'Source still has visible process users: '+json.dumps(handles))
    return {'visible_source_handles':0,'unreadable_proc_entries':len(unreadable),
            'unreadable_pid_count':len({v['pid'] for v in unreadable}),
            'unreadable_examples':unreadable[:32],
            'scope':'Known tests/services and visible cwd/fd/maps only; inaccessible processes and other namespaces are not proven inactive'}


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
    require(digest(FREEZE)=='b443c76325243850bc4ad188ceb1b75c4a20a1d8b6ac16107547b6fec4ca28bb','Candidate2 freeze file changed')
    freeze=json.loads(FREEZE.read_text());run=json.loads(RUN.read_text())
    require(run.get('status') in ('PASS','FAIL') and run.get('finished_at') and type(run.get('exit_code')) is int,'Backend must have completed, including failed outcomes')
    require(run.get('phase')=='backend' and run.get('secondary_temp')==str(SOURCES['secondary']) and run.get('temp')==str(SOURCES['primary']),'Run does not own selected source')
    require(run['source_sha256']==freeze['source_sha256']==EXPECTED_SOURCE_SHA256,'Run/source freeze identity mismatch')
    require(len(freeze['files'])==EXPECTED_SOURCE_FILES,'Frozen file count mismatch')
    calculated=hashlib.sha256(json.dumps(freeze['files'],sort_keys=True).encode()).hexdigest()
    require(calculated==freeze['source_sha256'],'Freeze source manifest digest invalid')
    changed=[]
    bound_files={}
    for section in (freeze['files'],freeze.get('metadata_files',{}),freeze.get('package_input_files',{}),run.get('payload_inputs',{})):
        require(isinstance(section,dict),'Malformed frozen input map')
        for name,expected in section.items():
            require(name not in bound_files or bound_files[name]==expected,'Conflicting frozen input hashes: '+name)
            bound_files[name]=expected
    for name,expected in bound_files.items():
        path=ROOT/name
        require(path.resolve().is_relative_to(ROOT),'Unsafe frozen path')
        if not path.is_file() or path.is_symlink() or digest(path)!=expected:changed.append(name)
    # A failed test run is still preserved; source drift is explicit, never relabelled PASS.
    return {'preservation_helper_sha256':digest(Path(__file__)),
            'expected_source_sha256':EXPECTED_SOURCE_SHA256,'expected_source_files':EXPECTED_SOURCE_FILES,
            'run_manifest_sha256':digest(RUN),'freeze_manifest_sha256':digest(FREEZE),
            'source_sha256':freeze['source_sha256'],'frozen_file_count':len(freeze['files']),
            'run_status':run['status'],'exit_code':run['exit_code'],
            'source_unchanged_at_archive':not changed,'changed_frozen_paths':changed,
            'run_source_unchanged':run.get('source_unchanged'),
            'run_payload_unchanged':run.get('payload_unchanged'),
            'run_historical_unchanged':run.get('historical_unchanged'),
            'run_capacity_aborted':run.get('capacity_aborted'),
            'bound_input_count':len(bound_files),
            'run_manifest_path':str(RUN),'freeze_manifest_path':str(FREEZE)}


def recover_sample(archive,rows,spawn,deadline):
    regular=[v for v in rows.values() if v['type']=='f']
    sample_count=SAMPLE_COUNT if MEMBER=='secondary' else min(SAMPLE_COUNT,len(regular))
    eligible=[k for k,v in rows.items() if v['type']=='f' and 0<=v['size']<=SAMPLE_FILE_MAX and v['nlink']==1]
    eligible.sort(key=lambda k:(not k.endswith(('.sqlite','.db')),k))
    chosen=[];total=0
    for key in eligible:
        if len(chosen)>=sample_count:break
        if total+rows[key]['size']<=SAMPLE_BUDGET:
            chosen.append(key);total+=rows[key]['size']
    require(len(chosen)==sample_count,'Required bounded recovery sample count unavailable; retain outputs and obtain separate review')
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
    result={'status':'VERIFIED_FILE_SAMPLE_ONLY' if chosen else 'NO_REGULAR_FILES_FULL_STREAM_ONLY','bytes':total,'files':restored,'selection':'secondary exactly8; primary min(8,total regular files), all regular files when fewer than8; each<=2MiB total<=8MiB','selected_count':sample_count,'regular_file_count':len(regular),'empty_regular_set':not regular,
            'database_opened':False,'application_restarted':False,'full_restore_tested':False,'inode_ctime_restoration':False}
    save_json(DEST/'sample-recovery.json',result)
    return result



def fsync_directory(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


def persistent_plan(stage, destination):
    """Charge rounded file allocations and a separate conservative directory allowance."""
    block=os.statvfs(destination.parent if destination.parent.exists() else Path('/workspace')).f_frsize
    files=[];logical=0;allocation=0
    for path in sorted(stage.rglob('*')):
        require(not path.is_symlink(),'Unexpected symlink in generated staging outputs')
        if path.is_dir():continue
        require(path.is_file(),'Unexpected special staging output')
        size=path.stat().st_size
        charged=max(((size+block-1)//block)*block,path.stat().st_blocks*512)
        files.append({'relative_path':path.relative_to(stage).as_posix(),'bytes':size,'charged_bytes':charged})
        logical+=size;allocation+=charged
    planned=allocation+DIRECTORY_ALLOWANCE
    require(logical<=TOTAL_OUTPUT_BUDGET and planned<=TOTAL_OUTPUT_BUDGET,
            'Actual durable output plus directory allowance exceeds selected member share of combined256MiB cap')
    require(free_at(destination.parent)>=RESERVE+planned,
            'Workspace cannot retain actual verified outputs plus directory allowance and 512 MiB reserve')
    return {'logical_bytes':logical,'rounded_file_allocation_bytes':allocation,
            'directory_allowance_bytes':DIRECTORY_ALLOWANCE,'persistent_allocation_bytes':planned,
            'required_workspace_free_bytes':RESERVE+planned,'files':files}


def copy_verified_outputs(stage,destination,plan,deadline):
    require(not destination.exists() and not destination.is_symlink(),'Persistent destination already exists; never overwrite')
    require(not any(p.is_symlink() for p in destination.parents),'Persistent destination parent symlink')
    require(free_at(destination.parent)>=RESERVE+plan['persistent_allocation_bytes'],'Workspace allocation changed before exclusive copy')
    destination.parent.mkdir(mode=0o700,exist_ok=True)
    destination.mkdir(mode=0o700,exist_ok=False)
    fsync_directory(destination.parent);fsync_directory(destination.parent.parent)
    directories=[destination];copied=[]
    for source in sorted(stage.rglob('*'),key=lambda p:(len(p.parts),p.as_posix())):
        require(time.monotonic()<deadline,'Copy time bound exceeded')
        target=destination/source.relative_to(stage)
        require(not source.is_symlink(),'Unexpected staging symlink during copy')
        if source.is_dir():
            target.mkdir(mode=0o700,exist_ok=False);directories.append(target);continue
        before=attrs(source);require(before['type']=='f','Only generated regular outputs copied')
        expected=digest(source,deadline);size=0
        with source.open('rb') as src,target.open('xb') as dst:
            os.chmod(target,0o600)
            while block:=src.read(CHUNK):
                require(time.monotonic()<deadline,'Copy time bound exceeded')
                require(free_at(destination.parent)-len(block)-2*os.statvfs(destination.parent).f_frsize>=RESERVE,'Workspace reserve breached during rounded copy; partial retained')
                size+=len(block);require(size<=before['size'],'Staging output grew during copy')
                dst.write(block)
            dst.flush();os.fsync(dst.fileno())
        require(size==before['size'] and digest(target,deadline)==expected and attrs(source)==before,'Copied bytes/source metadata mismatch')
        os.chown(target,before['uid'],before['gid'],follow_symlinks=False)
        os.chmod(target,before['mode'],follow_symlinks=False)
        os.utime(target,ns=(before['mtime_ns'],before['mtime_ns']),follow_symlinks=False)
        actual=attrs(target)
        require(all(actual[k]==before[k] for k in ('type','mode','uid','gid','mtime_ns','size')),'Copied metadata mismatch')
        fd=os.open(target,os.O_RDONLY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
        copied.append({'relative_path':source.relative_to(stage).as_posix(),'bytes':size,'sha256_before_receipt_finalization':expected})
    expected_paths={v['relative_path'] for v in plan['files']}
    require({v['relative_path'] for v in copied}==expected_paths,'Copied output set differs from measured allocation')
    for directory in sorted(directories+[destination.parent,destination.parent.parent],key=lambda p:len(p.parts),reverse=True):fsync_directory(directory)
    require(free_at(destination.parent)>=RESERVE,'Workspace reserve breached after copy')
    return {'files':copied,'all_regular_files_hash_verified':True,'metadata_verified':True,
            'receipt_note':'verification.json copied INCOMPLETE slot; both receipt slots finalized only after all checks',
            'fsynced_directories':[str(p) for p in directories]}



def manifest_line(key, row, *, estimate=False):
    # SHA256 is exactly 64 ASCII hex characters. A placeholder changes no byte
    # length; only regular-file rows receive the same appended field as hashing.
    value = dict(row)
    if estimate and value['type'] == 'f':
        value['sha256'] = '0' * 64
    return (json.dumps({'path': key, **value}, ensure_ascii=False) + '\n').encode('utf-8')


def allocated_bytes(roots):
    """Actual allocated blocks, including roots/directories; inode deduplicated."""
    seen=set();total=0
    for root in roots:
        if not root.exists():continue
        stack=[root]
        while stack:
            path=stack.pop();st=path.lstat();identity=(st.st_dev,st.st_ino)
            require(not stat.S_ISLNK(st.st_mode),'Generated preservation output contains symlink')
            require(stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode),'Unexpected preservation output type')
            if identity not in seen:seen.add(identity);total+=st.st_blocks*512
            if stat.S_ISDIR(st.st_mode):
                with os.scandir(path) as entries:stack.extend(path/entry.name for entry in entries)
    return total


def member_paths(member):
    return (Path('/tmp/cont50-runtime-retention-staging')/('candidate2-'+member),
            Path('/workspace/cont50-runtime-retention')/('candidate2-'+member))


def verify_peer(member,evidence):
    stage,persistent=member_paths(member)
    if not stage.exists() and not persistent.exists():return None
    # Any partial peer is retained and blocks a new member; no status-only trust.
    paths=[stage/'verification.json',persistent/'verification.json']
    require(all(p.is_file() and not p.is_symlink() and p.stat().st_size==RECEIPT_SIZE for p in paths),'Peer incomplete or unsafe; retain and review')
    require(paths[0].read_bytes()==paths[1].read_bytes(),'Peer staging/persistent receipts differ')
    value=json.loads(paths[1].read_text())
    require(value.get('status')=='PASSED_PRESERVATION' and value.get('member')==member and value.get('source')==str(SOURCES[member]),'Peer preservation identity/status invalid')
    require(value.get('persistent_destination')==str(persistent) and value.get('staging_directory')==str(stage),'Peer directory identity invalid')
    require(value.get('total_output_budget_bytes')==MEMBER_BUDGETS[member] and value.get('combined_output_budget_bytes')==COMBINED_OUTPUT_BUDGET and value.get('member_output_budget_bytes')==MEMBER_BUDGETS,'Peer fixed budget invalid')
    peer_evidence=value.get('final_evidence',{})
    for key in ('run_manifest_sha256','freeze_manifest_sha256','expected_source_sha256','expected_source_files','source_sha256','frozen_file_count'):
        require(peer_evidence.get(key)==evidence[key],'Peer belongs to different run/freeze: '+key)
    require(value.get('executed_helper_sha256')==digest(Path(__file__)),'Peer used different preservation helper')
    require(value.get('all_stream_members_verified') is True and value.get('source_rehashed_unchanged') is True,'Peer stream/source verification incomplete')
    for name,key in (('runtime.tar.zst','archive_sha256'),('source-manifest.jsonl','manifest_sha256')):
        require(value.get(key)==value.get('persistent_'+key),'Peer persisted digest identity invalid')
        require(digest(stage/name)==digest(persistent/name)==value[key],'Peer archive/manifest bytes changed')
    allocation={name:allocated_bytes([root]) for name,root in (('staging',stage),('persistent',persistent))}
    require(max(allocation.values())<=MEMBER_BUDGETS[member],'Peer actual allocation exceeds fixed share')
    return {'member':member,'receipt_path':str(paths[1]),'receipt_sha256':digest(paths[1]),
            'archive_sha256':value['archive_sha256'],'manifest_sha256':value['manifest_sha256'],
            'allocated_bytes':allocation,'source_unchanged_at_archive':peer_evidence.get('source_unchanged_at_archive'),
            'run_source_unchanged':peer_evidence.get('run_source_unchanged')}


def allocation_guard():
    values={}
    for member in SOURCES:
        stage,persistent=member_paths(member)
        values[member]={'staging':allocated_bytes([stage]),'persistent':allocated_bytes([persistent])}
        require(max(values[member].values())<=MEMBER_BUDGETS[member],'Actual allocated member share exceeded: '+member)
    combined={name:allocated_bytes([member_paths(m)[index] for m in SOURCES]) for index,name in enumerate(('staging','persistent'))}
    require(max(combined.values())<=COMBINED_OUTPUT_BUDGET,'Actual two-root allocated output exceeds256MiB')
    free_bytes={'tmp':free_at(Path('/tmp')),'workspace':free_at(Path('/workspace'))}
    require(min(free_bytes.values())>=RESERVE,'Final staging/workspace512MiB reserve breached')
    return {'members':values,'combined':combined,'free_bytes':free_bytes,'method':'lstat st_blocks*512; includes root/directories; dev+inode deduplicated'}


def main():
    global SOURCE, DEST, EXPECTED_SOURCE_SHA256, EXPECTED_SOURCE_FILES, MEMBER, EXPECTED_SOURCE, EXPECTED_DEST, EXPECTED_STAGE, TOTAL_OUTPUT_BUDGET, AUX_BUDGET, MANIFEST_LIMIT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--member', choices=('secondary','primary'), default='secondary')
    parser.add_argument('--source', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--expected-source-sha256', help='Exact independently reviewed final-source SHA256; required for execute')
    parser.add_argument('--expected-source-files', type=int, help='Exact frozen source file count; required for execute')
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--quiescent-ack', action='store_true',
                        help='Coordinator confirms tests/services/writers have stopped')
    args = parser.parse_args()
    MEMBER=args.member;EXPECTED_SOURCE=SOURCES[MEMBER]
    TOTAL_OUTPUT_BUDGET=MEMBER_BUDGETS[MEMBER]
    AUX_BUDGET=(64 if MEMBER=='secondary' else 16)*1024**2
    MANIFEST_LIMIT=(48 if MEMBER=='secondary' else 6)*1024**2
    EXPECTED_DEST=Path('/workspace/cont50-runtime-retention')/('candidate2-'+MEMBER)
    EXPECTED_STAGE=Path('/tmp/cont50-runtime-retention-staging')/('candidate2-'+MEMBER)
    SOURCE = (args.source or EXPECTED_SOURCE).absolute()
    DEST = (args.out or EXPECTED_DEST).absolute()
    require('..' not in SOURCE.parts and '..' not in DEST.parts, 'Parent traversal forbidden')
    require(SOURCE.name not in ('', '.', '..'), 'Source must be a dedicated runtime directory')
    require(str(SOURCE) not in ('/', '/tmp', '/workspace', '/workspace/Codex-AG'), 'Broad source roots forbidden')
    require(DEST.is_relative_to('/workspace') and DEST != Path('/workspace'), 'Output must be under workspace')
    require(not DEST.is_relative_to(SOURCE) and not SOURCE.is_relative_to(DEST), 'Source/output must be disjoint')
    require(SOURCE == EXPECTED_SOURCE and DEST == EXPECTED_DEST, 'Only reviewed candidate-2 source/destination allowed')
    if not args.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','source':str(SOURCE),'destination':str(DEST),'staging':str(EXPECTED_STAGE),
                          'persistent_capacity_gate':'actual verified outputs rounded to allocation + 1 MiB directory allowance + 512 MiB reserve',
                          'reserve_bytes':RESERVE,'auxiliary_budget_bytes':AUX_BUDGET,'combined_output_budget_bytes':COMBINED_OUTPUT_BUDGET,'member_output_budget_bytes':MEMBER_BUDGETS,'total_output_budget_bytes':TOTAL_OUTPUT_BUDGET,'sample_budget_bytes':SAMPLE_BUDGET,'source_deleted':False,
                          'archive_hard_limit_bytes':TOTAL_OUTPUT_BUDGET-AUX_BUDGET-DIRECTORY_ALLOWANCE,
                          'freeze':str(FREEZE),'run':str(RUN),
                          'member':MEMBER,'all_roots_require_separate_success_receipts':True,
                          'execute_requires':'--member secondary|primary --expected-source-sha256 FINAL_SHA --expected-source-files FINAL_COUNT --execute --quiescent-ack',
                          'persistence_boundary':'same execution environment only, not an offsite backup',
                          'restore_limits':'complete file stream and secondary eight restored file samples; primary up to eight (all regular files if fewer, zero only when no regular files); no database open, WAL replay, app restart, or original inode/ctime restoration'}))
        return
    require(args.quiescent_ack, 'Explicit stopped-writers acknowledgment required')
    require(isinstance(args.expected_source_sha256,str) and len(args.expected_source_sha256)==64 and
            all(c in '0123456789abcdef' for c in args.expected_source_sha256), 'Explicit final freeze SHA256 required')
    require(type(args.expected_source_files) is int and 0 < args.expected_source_files <= 10000, 'Explicit final frozen file count required')
    require(args.expected_source_sha256=='4248105afc544a5206436634089ee594e9f03a906189c6d06d0191a1e4eefa29' and args.expected_source_files==458,'Expected exact reviewed candidate2 source')
    EXPECTED_SOURCE_SHA256=args.expected_source_sha256
    EXPECTED_SOURCE_FILES=args.expected_source_files
    # This is intentionally the SAME lock used by CONT50 final-runner.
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
        persistent_destination=DEST
        initial_workspace_free=free_at(persistent_destination.parent)
        require(not EXPECTED_STAGE.exists() and not EXPECTED_STAGE.is_symlink(),'Staging attempt exists; never overwrite or delete')
        require(not any(p.is_symlink() for p in EXPECTED_STAGE.parents),'Staging parent symlink')
        require(not EXPECTED_STAGE.is_relative_to(SOURCE) and not SOURCE.is_relative_to(EXPECTED_STAGE),'Staging/source overlap')
        DEST=EXPECTED_STAGE
        initial_free=free_at(DEST.parent)
        other='primary' if MEMBER=='secondary' else 'secondary'
        peer_before=verify_peer(other,evidence)
        allocation_guard()
        other_complete=peer_before is not None
        remaining=TOTAL_OUTPUT_BUDGET if other_complete else COMBINED_OUTPUT_BUDGET
        require(initial_workspace_free>=RESERVE+remaining,'Need remaining share of original256MiB combined output budget plus reserve')
        require(initial_free>=RESERVE+remaining,'Need remaining share of original256MiB combined staging budget plus reserve')
        cap = TOTAL_OUTPUT_BUDGET-AUX_BUDGET-DIRECTORY_ALLOWANCE
        require(cap > 0, 'No archive budget after 64 MiB auxiliary allowance; 512 MiB reserve is additional')
        rows = metadata()
        groups = collections.defaultdict(list)
        for key,row in rows.items():
            if row['type'] == 'f':
                groups[(row['dev'],row['ino'])].append(key)
        require(all(rows[names[0]]['nlink'] == len(names) for names in groups.values()), 'External hardlink needs separate preservation plan')
        hardgroups = [names for names in groups.values() if len(names)>1]
        planned_manifest_bytes=sum(len(manifest_line(key,row,estimate=True)) for key,row in sorted(rows.items()))
        require(planned_manifest_bytes <= MANIFEST_LIMIT,
                'Serialized manifest exceeds selected member bound')
        planned_auxiliary=planned_manifest_bytes+SAMPLE_BUDGET+2*RECEIPT_SIZE+FREEZE.stat().st_size+RUN.stat().st_size
        require(planned_auxiliary<=AUX_BUDGET,'Manifest, samples and frozen evidence exceed member auxiliary budget')
        DEST.parent.mkdir(mode=0o700,exist_ok=True)
        DEST.mkdir(mode=0o700,exist_ok=False)
        deadline = time.monotonic()+TOTAL_SECONDS
        children = []
        archive = DEST/'runtime.tar.zst'
        receipt = {'status':'FAIL','started_at':stamp(),'source':str(SOURCE),'member':MEMBER,'required_runtime_roots':{k:str(v) for k,v in SOURCES.items()},'archive':str(archive),
                   'initial_free_staging_bytes':initial_free,'initial_free_workspace_bytes':initial_workspace_free,
                   'staging_directory':str(DEST),'persistent_destination':str(persistent_destination),
                   'staging_archive_path':str(archive),
                   'persistent_archive_path':str(persistent_destination/'runtime.tar.zst'),
                   'persistent_receipt_path':str(persistent_destination/'verification.json'),
                   'archive_hard_limit_bytes':cap,'reserve_bytes':RESERVE,
                   'auxiliary_budget_bytes':AUX_BUDGET,'combined_output_budget_bytes':COMBINED_OUTPUT_BUDGET,'member_output_budget_bytes':MEMBER_BUDGETS,'total_output_budget_bytes':TOTAL_OUTPUT_BUDGET,'sample_budget_bytes':SAMPLE_BUDGET,'source_deleted':False,'partial_output_retained':True,
                   'process_observation_start':inactive,'quiescent_ack':True,
                   'backup_scope':'WORKSPACE_LOCAL_COPY_ONLY_NOT_OFFSITE_BACKUP',
                   'persistence_boundary':'workspace avoids tmp-only retention, but environment reset/loss can still lose every local copy',
                   'second_copy_status':'NOT_CREATED; separate user-controlled destination and verified download/upload needed',
                   'restoration_limits':['No full runtime unpack/restart','No combined SQLite main/WAL recovery test','Original inode/device/ctime identities cannot be restored'],
                   'remote_backup':False,
                   'budget_scope':'TWO_ROOTS_COMBINED_256_MIB_MAX_SECONDARY224_PRIMARY32_INCLUDING_AUX_AND_DIRECTORY; TMP_VERIFY_FIRST; ACTUAL_DURABLE_ALLOCATION_PLUS_512_MIB_WORKSPACE_RESERVE; no cleanup/test authorization',
                   'executed_helper_sha256':digest(Path(__file__)),'final_evidence':evidence,
                   'test_outcome':evidence['run_status'],'test_exit_code':evidence['exit_code'],
                   'combined_output_budget_bytes':COMBINED_OUTPUT_BUDGET,'member_output_budget_bytes':MEMBER_BUDGETS,'total_output_budget_bytes':TOTAL_OUTPUT_BUDGET,'sample_budget_bytes':SAMPLE_BUDGET}
        persistent_receipt_fd=None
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
            # Keep exact original evidence bytes alongside the archive, not just repository paths.
            for original,name in ((FREEZE,'final-source.json'),(RUN,'final-backend-coordinator.json')):
                content=original.read_bytes()
                reserve_write(len(content))
                with (DEST/name).open('xb') as copied:
                    os.chmod(DEST/name,0o600)
                    copied.write(content);copied.flush();os.fsync(copied.fileno())
                require(digest(DEST/name)==digest(original),'Frozen evidence copy mismatch')
            require(metadata() == rows, 'Metadata changed before hashing')
            for key,row in rows.items():
                if row['type'] == 'f':
                    row['sha256'] = digest(SOURCE.parent/key,deadline)
            manifest_path = DEST/'source-manifest.jsonl'
            manifest_bytes = 0
            with manifest_path.open('xb') as stream:
                os.chmod(manifest_path,0o600)
                for key,row in sorted(rows.items()):
                    data = manifest_line(key,row)
                    manifest_bytes += len(data)
                    require(manifest_bytes <= MANIFEST_LIMIT, 'Manifest byte limit exceeded')
                    reserve_write(len(data))
                    stream.write(data)
                stream.flush(); os.fsync(stream.fileno())
            require(manifest_bytes==planned_manifest_bytes,'Actual manifest differs from exact preflight serialization')
            receipt['planned_manifest_bytes']=planned_manifest_bytes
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
            auxiliary_bytes=sum(p.stat().st_size for p in DEST.rglob('*') if p.is_file() and p != archive)
            require(auxiliary_bytes<=AUX_BUDGET,'Manifest, sample and receipt auxiliary allowance exceeded; all outputs retained')
            receipt['auxiliary_bytes']=auxiliary_bytes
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
            require(archive.stat().st_size<=cap and manifest_bytes<=MANIFEST_LIMIT,'Staged archive/manifest cap changed')
            receipt['staged_verification_complete']=True
            receipt['process_observation_before_copy']=process_gate()
            plan=persistent_plan(DEST,persistent_destination)
            receipt['measured_persistent_budget']=plan
            receipt['persistent_copy']=copy_verified_outputs(DEST,persistent_destination,plan,deadline)
            # The copied INCOMPLETE receipt already has its own exclusive, durable slot.
            persistent_receipt_fd=os.open(persistent_destination/'verification.json',os.O_WRONLY|os.O_NOFOLLOW)
            require(os.fstat(persistent_receipt_fd).st_size==RECEIPT_SIZE,'Persistent receipt slot size mismatch')
            require(final_evidence()==evidence,'Freeze/run evidence changed during persistent copy')
            require(metadata()==before_without_hash,'Source metadata changed during persistent copy')
            for key,row in rows.items():
                if row['type']=='f':require(digest(SOURCE.parent/key,deadline)==row['sha256'],'Source changed during persistent copy')
            require(metadata()==before_without_hash,'Source mutated during post-copy rehash')
            receipt['process_observation_after_copy']=process_gate()
            receipt['persistent_archive_sha256']=digest(persistent_destination/'runtime.tar.zst',deadline)
            require(receipt['persistent_archive_sha256']==digest(archive,deadline),'Persistent archive differs from fully verified staging archive')
            receipt['persistent_manifest_sha256']=digest(persistent_destination/'source-manifest.jsonl',deadline)
            require(receipt['persistent_manifest_sha256']==digest(manifest_path,deadline),'Persistent manifest mismatch')
            receipt.update(status='PASSED_PRESERVATION',partial_output_retained=False,archive_sha256=digest(archive,deadline),
                           manifest_sha256=digest(manifest_path),manifest_bytes=manifest_bytes,entries=len(rows),
                           regular_files=sum(r['type']=='f' for r in rows.values()),
                           symlinks=sum(r['type']=='l' for r in rows.values()),hardlink_groups=len(hardgroups),
                           all_stream_members_verified=True,source_rehashed_unchanged=True,
                           recovery_scope='BOUNDED_REGULAR_FILE_SAMPLE_RESTORED; full archive stream verified; NO_DATABASE_OPEN_OR_RESTART',
                           sqlite_scope='All main/WAL/SHM bytes retained; no DB open/checkpoint or health claim',
                           remote_backup=False)
        except BaseException as error:
            receipt.update(status='FAIL',partial_output_retained=True,error_type=type(error).__name__,error=str(error)[:2000])
            raise
        finally:
            watchdog.cancel()
            stop_children()
            output_bytes=sum(p.stat().st_size for p in DEST.rglob('*') if p.is_file())
            if output_bytes>TOTAL_OUTPUT_BUDGET:
                receipt.update(status='FAIL',partial_output_retained=True,error='Total output budget exceeded; partial retained')
            persistent_bytes=sum(p.stat().st_size for p in persistent_destination.rglob('*') if p.is_file()) if persistent_destination.exists() else 0
            if persistent_bytes>TOTAL_OUTPUT_BUDGET or free_at(persistent_destination.parent)<RESERVE:
                receipt.update(status='FAIL',partial_output_retained=True,error='Persistent output cap/reserve violation; all partial retained')
            receipt.update(finished_at=stamp(),staging_output_bytes=output_bytes,persistent_output_bytes=persistent_bytes,
                           free_staging_bytes=free(),free_workspace_bytes=free_at(persistent_destination.parent),
                           partial_archive_bytes=archive.stat().st_size if archive.exists() else 0)
            try:
                actual=allocation_guard()
                peer_after=verify_peer(other,evidence)
                require(peer_after==peer_before,'Peer preservation changed during this member')
                receipt['actual_allocation_final']=actual
                if receipt['status']=='PASSED_PRESERVATION' and peer_after is not None:
                    receipt['paired_preservation']={'status':'VERIFIED_TWO_ROOT_FILE_EVIDENCE','peer':peer_after,
                        'current_member':MEMBER,'current_archive_sha256':receipt['archive_sha256'],
                        'current_manifest_sha256':receipt['manifest_sha256'],
                        'run_manifest_sha256':evidence['run_manifest_sha256'],'freeze_manifest_sha256':evidence['freeze_manifest_sha256'],
                        'source_identity_unchanged':all(v is True for v in (evidence['source_unchanged_at_archive'],evidence['run_source_unchanged'],peer_after['source_unchanged_at_archive'],peer_after['run_source_unchanged'])),
                        'test_pass_claim':False,'full_runtime_restart_verified':False,'remote_backup':False}
                else:
                    receipt['paired_preservation']={'status':'INCOMPLETE_TWO_ROOT_SET','completed_member':MEMBER if receipt['status']=='PASSED_PRESERVATION' else None,'missing_or_unverified_member':other}
            except Exception as audit_error:
                receipt.update(status='FAIL',partial_output_retained=True,error='Final allocation/peer audit: '+str(audit_error)[:1500],paired_preservation={'status':'INCOMPLETE_TWO_ROOT_SET'})
            # Finalize only this attempt's preallocated slot: no allocation needed at low disk.
            try:
                data=(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n').encode()
                require(len(data)<=65536,'Receipt exceeds reserved slot; INCOMPLETE record retained')
                # Staging finalized first. If persistent finalization fails, its slot
                # remains INCOMPLETE; a staging PASS alone is never durable-copy acceptance.
                for fd in [receipt_fd]+([persistent_receipt_fd] if persistent_receipt_fd is not None else []):
                    os.lseek(fd,0,os.SEEK_SET)
                    view=memoryview(data+b' '*(RECEIPT_SIZE-len(data)))
                    while view:
                        written=os.write(fd,view);require(written>0,'Receipt write failed');view=view[written:]
                    os.fsync(fd)
                fsync_directory(DEST)
                if persistent_receipt_fd is not None:fsync_directory(persistent_destination)
            finally:
                os.close(receipt_fd)
                if persistent_receipt_fd is not None:os.close(persistent_receipt_fd)
        require(receipt['status']=='PASSED_PRESERVATION' and persistent_receipt_fd is not None,
                'Persistent preservation did not complete; all artifacts retained, no success output')
        print(json.dumps({k:receipt[k] for k in ('status','persistent_archive_path','persistent_receipt_path','archive_bytes','archive_sha256','source_deleted','paired_preservation','actual_allocation_final')}))


if __name__ == '__main__':
    main()
