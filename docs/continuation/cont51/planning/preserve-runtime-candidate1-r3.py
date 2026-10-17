"""CONT51 candidate-1 eight-root preservation measured-budget and socket-evidence plan v3, PLAN by default; never deletes source/output.
Adapted from CONT49 v3; old helpers, failures and runtime evidence remain untouched.
Execute only by root after completion: --execute --quiescent-ack.
Fixed source/staging/destination. Compress and verify in /tmp first.
All eight runtime roots share a fixed 256 MiB total per-mount output budget: secondary124/primary48/round1=8/round2=12/round3=28/exports16/package16/bootstrap4MiB, directory allocation included;512MiB reserve unchanged.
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
SOURCES = {'secondary': Path('/tmp/c51-candidate1-secondary'), 'primary': Path('/workspace/c51-candidate1-final'), **{f'round{i}':Path(f'/tmp/cont51-round{i}') for i in (1,2,3)}, 'exports':Path('/tmp/c51-candidate1-current-exports'), 'package':Path('/tmp/c51-candidate1-pkg'), 'bootstrap':ROOT/'var'}
MEMBER = 'secondary'
EXPECTED_SOURCE = SOURCES[MEMBER]
EXPECTED_DEST = Path('/workspace/cont51-runtime-retention/candidate1-secondary')
EXPECTED_STAGE = Path('/tmp/cont51-runtime-retention-staging/candidate1-secondary')
DIRECTORY_ALLOWANCE = 1024**2
RECEIPT_SIZE = 65536
DETAIL_LIMIT = 65536
DETAIL_COUNT = 7
FAILED_INVENTORY = ROOT/"docs/continuation/cont51/planning/receipt-overflow-attempt1-retained/failed-output-inventory.json"
FAILED_INVENTORY_SHA = "146693f28293aa51db3a367836840629bd57694f3c5839cea3ada8022f677e92"
FAILED_ROOTS = (Path("/tmp/cont51-runtime-retention-staging/candidate1-round1"),Path("/workspace/cont51-runtime-retention/candidate1-round1"))
FREEZE = ROOT/'docs/continuation/cont51/planning/final-source-r2.json'
RUN = ROOT/'docs/continuation/cont51/evidence/candidate-1/round-4/final-backend-coordinator.json'
# Bound explicitly by root to the completed final run; no provisional hash/count.
EXPECTED_SOURCE_SHA256 = None
EXPECTED_SOURCE_FILES = None
SOURCE = None
DEST = None
MEMBER_BUDGETS = {k:v*1024**2 for k,v in {'secondary':124,'primary':48,'round1':8,'round2':12,'round3':28,'exports':16,'package':16,'bootstrap':4}.items()}
EXPECTED_FREEZE_SHA256 = None
EVIDENCE_COPIES = {}
HOST_IDENTITIES = {'1': {'pid': 1, 'uid': [1000, 1000, 1000, 1000], 'comm': 'tail', 'start_ticks': '26', 'cmdhash': '9eaa60f145781d1c90910e7759e82375ebdcd6ff94d9db24f11bcf81334c7b14'}, '2': {'pid': 2, 'uid': [1000, 1000, 1000, 1000], 'comm': 'cloud-agent-log', 'start_ticks': '40', 'cmdhash': 'ca53620cd4893e4715e421dfd18eda1bd25a61b2740e3c6221e3d7de1ad6e551'}, '3': {'pid': 3, 'uid': [1000, 1000, 1000, 1000], 'comm': 'caas-prefix-tra', 'start_ticks': '43', 'cmdhash': 'cbb81d3bec89a72a5532f034e8dd8753cc182932e80a768d4227fd84c0f178bb'}, '119': {'pid': 119, 'uid': [65534, 65534, 65534, 65534], 'comm': 'dockerd', 'start_ticks': '567', 'cmdhash': '643b3f717d2b63040ee8b0bfabcb3a90b44f3efe5d75340b42867a271fc03f2b'}, '169': {'pid': 169, 'uid': [65534, 65534, 65534, 65534], 'comm': 'containerd', 'start_ticks': '580', 'cmdhash': 'f1477ee9e2439cb13b4a0db23fab544c1e79872a5f3c0f93fc4b9a84769afc6a'}, '443': {'pid': 443, 'uid': [1000, 1000, 1000, 1000], 'comm': 'codex', 'start_ticks': '653', 'cmdhash': '2c667ba84688a6353bd9a187eff19681b22ce5dcd65297378c509e74972897f8'}}
ANCESTOR_IDENTITIES = None
R2_SUCCESS_HELPER_SHA = '0e8ee712eb581a403ef8461b8f05b82368cdbe7799145e6547c2f00c768fca11'
R2_ROUND1_RECEIPT_SHA = '9e72e03c24956a4dc089f3991088c4de4bbfad2be237e43881748f077f37c6c5'
EXPLICIT_SOCKET = Path('/tmp/cont51-round3/browser-preflight/temp/org.chromium.Chromium.phGwgb/SingletonSocket')
EXPLICIT_SOCKET_METADATA = {'mode': 448, 'uid': 1000, 'gid': 1000, 'size': 0, 'dev': 33, 'ino': 31814, 'nlink': 1, 'mtime_ns': 1792222551819798019, 'ctime_ns': 1792222551819798019}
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
    kind = 'f' if stat.S_ISREG(s.st_mode) else 'd' if stat.S_ISDIR(s.st_mode) else 'l' if stat.S_ISLNK(s.st_mode) else 's' if stat.S_ISSOCK(s.st_mode) and path==EXPLICIT_SOCKET else '?'
    require(kind != '?', 'Unsupported special file: '+str(path))
    require(not os.listxattr(path,follow_symlinks=False), 'xattrs/ACL need extended verification: '+str(path))
    value = dict(type=kind,mode=stat.S_IMODE(s.st_mode),uid=s.st_uid,gid=s.st_gid,
                 mtime_ns=s.st_mtime_ns,ctime_ns=s.st_ctime_ns,dev=s.st_dev,ino=s.st_ino,nlink=s.st_nlink,size=s.st_size)
    if kind=='s':require(all(value[k]==v for k,v in EXPLICIT_SOCKET_METADATA.items()),'Approved socket identity changed')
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


def confirmed_zombie(pid):
    """Only skip a twice-observed identical Linux Z process, never an unreadable live PID."""
    path=Path('/proc')/str(pid)
    def read():
        raw=(path/'stat').read_text();end=raw.rfind(')');parts=raw[end+2:].split()
        return {'pid':int(pid),'name':raw[raw.find('(')+1:end],'state':parts[0],
                'ppid':int(parts[1]),'start_ticks':parts[19],'uid':path.stat().st_uid}
    try:
        first=read();second=read()
    except (OSError,ValueError,IndexError):return None
    return first if first==second and first['state']=='Z' else None


def process_identity(pid):
    path=Path('/proc')/str(pid)
    raw=(path/'stat').read_text();end=raw.rfind(')');parts=raw[end+2:].split()
    status={line.split(':',1)[0]:line.split(':',1)[1].strip() for line in (path/'status').read_text().splitlines() if ':' in line}
    command=(path/'cmdline').read_bytes()
    return {'pid':int(pid),'uid':[int(x) for x in status['Uid'].split()],
            'comm':raw[raw.find('(')+1:end],'start_ticks':parts[19],
            'cmdhash':hashlib.sha256(command).hexdigest()},int(parts[1]),command


def forbidden_command(command):
    words={Path(x.decode(errors='replace')).name for x in command.split(b'\0') if x}
    known={'pytest','pytest.py','uvicorn','validate-release.py','worker.py','run_worker.py','services.worker.main',
           'vite','vitest','final-runner.py','run-targeted.py','verify.py','manage.py',
           'export-current-package-inputs.py','package-exercise.py','chromium','chrome','chrome_crashpad_handler','esbuild'}
    return bool(words & known or any(w.startswith(('browser-', 'cont50-browser.', 'cont51-browser.')) for w in words) or b'apps.api.main:app' in command)


def ancestor_identities():
    result={};pid=os.getppid();seen=set()
    allowed={'codex','codex-linux-san','bwrap','bash','python','python3','python3.12','timeout','tail'}
    while pid:
        require(pid not in seen,'Ancestor cycle');seen.add(pid)
        first,parent,command=process_identity(pid);second,again,command2=process_identity(pid)
        require(first==second and parent==again and command==command2,'Ancestor identity unstable')
        require(not forbidden_command(command),'Test/service ancestor is never exempt')
        require(first['comm'] in allowed,'Unexpected ancestor program')
        result[str(pid)]=first;pid=parent
    return result


def process_gate():
    global ANCESTOR_IDENTITIES
    import psutil
    ancestors=ancestor_identities()
    if ANCESTOR_IDENTITIES is None:ANCESTOR_IDENTITIES=ancestors
    require(ancestors==ANCESTOR_IDENTITIES,'Ancestor identity changed during preservation')
    forbidden=[];unreadable=[];handles=[];zombies={};observed={}
    for proc in psutil.process_iter(['pid','cmdline'],ad_value=None):
        if proc.pid==os.getpid():continue
        zombie=confirmed_zombie(proc.pid)
        if zombie:zombies[proc.pid]=zombie;continue
        try:
            identity,_,command=process_identity(proc.pid);observed[proc.pid]=identity
        except FileNotFoundError:continue
        except (OSError,ValueError,IndexError):
            unreadable.append({'pid':proc.pid,'scope':'identity'});continue
        if forbidden_command(command):forbidden.append({'pid':proc.pid,'comm':identity['comm']})
    require(not forbidden,'Tests/services still present: '+json.dumps(forbidden))
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name)==os.getpid():continue
        zombie=confirmed_zombie(int(proc.name))
        if zombie:zombies[int(proc.name)]=zombie;continue
        try:links=[proc/'cwd',*(proc/'fd').iterdir()]
        except OSError:
            unreadable.append({'pid':int(proc.name),'scope':'fd_directory'});links=[proc/'cwd']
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
        except OSError:unreadable.append({'pid':int(proc.name),'scope':'maps'})
    require(not handles,'Source still has visible process users: '+json.dumps(handles))
    accepted=[];unknown=[]
    for pid in sorted({v['pid'] for v in unreadable}):
        zombie=confirmed_zombie(pid)
        if zombie:zombies[pid]=zombie;continue
        try:
            current,_,command=process_identity(pid);again,_,command2=process_identity(pid)
        except FileNotFoundError:continue
        except (OSError,ValueError,IndexError):unknown.append({'pid':pid,'reason':'identity unreadable'});continue
        require(not forbidden_command(command),'Test/service cannot receive visibility exception')
        scopes=sorted({v['scope'] for v in unreadable if v['pid']==pid})
        stable=current==again==observed.get(pid) and command==command2
        classification=None
        if str(pid) in HOST_IDENTITIES:
            if current==HOST_IDENTITIES[str(pid)]:classification='EXACT_APPROVED_HOST'
        elif current==ancestors.get(str(pid)):classification='ACTUAL_ANCESTOR'
        if stable and classification:
            accepted.append({'identity':current,'classification':classification,'unreadable_scopes':scopes})
        else:unknown.append({'identity':current,'reason':'unknown or changed live process','unreadable_scopes':scopes})
    require(not unknown,'Unapproved live visibility blindspot: '+json.dumps(unknown))
    return {'visible_source_handles':0,'excluded_confirmed_zombies':list(zombies.values()),
            'zombie_exclusion_basis':'Same PID/start_ticks/state Z read twice; terminated, no active file references',
            'visibility_status':'KNOWN_HOST_VISIBILITY_LIMITATION' if accepted else 'VISIBLE_PROCESS_CHECK_ONLY',
            'accepted_visibility_limits':accepted,'ancestor_identities':ancestors,'unknown_live_blindspots':[],
            'all_system_quiescence_proven':False,'authorizes_source_deletion':False,
            'scope':'Visible references and known tests checked; exact approved host/ancestor blindspots remain. Full source content/metadata stability checks still mandatory.'}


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
    global EVIDENCE_COPIES
    require(FREEZE.is_file() and not FREEZE.is_symlink() and FREEZE.stat().st_size<8*1024**2,'Missing/unsafe freeze')
    require(digest(FREEZE)==EXPECTED_FREEZE_SHA256,'Freeze byte identity changed')
    freeze=json.loads(FREEZE.read_text())
    require(freeze['source_sha256']==EXPECTED_SOURCE_SHA256 and len(freeze['files'])==EXPECTED_SOURCE_FILES,'Frozen identity mismatch')
    require(hashlib.sha256(json.dumps(freeze['files'],sort_keys=True).encode()).hexdigest()==EXPECTED_SOURCE_SHA256,'Freeze source digest invalid')
    base=ROOT/'docs/continuation/cont51/evidence'
    records={}; identities={}; copies={'final-source-r2.json':FREEZE}
    for group,source in SOURCES.items():
        require(source.is_dir() and not source.is_symlink() and not any(p.is_symlink() for p in source.parents),'Missing/unsafe required source root: '+str(source))
        if group=='bootstrap':
            identities[group]=[{'scope':'EXISTING_SHARED_BOOTSTRAP_CURRENT_SNAPSHOT_NOT_FRESH_RUN','path':str(source),'source_sha256':None,'status':'SNAPSHOT_ONLY_NOT_TEST_RESULT'}]
            continue
        if group.startswith('round'):
            rd=base/('round-'+group[-1])
            attempts=sorted(source.iterdir())
            require(attempts and all(p.is_dir() and not p.is_symlink() for p in attempts),'Unexpected development root member')
            paths=[rd/p.name/'record.json' for p in attempts]
            require(set(paths)==set(rd.glob('*/record.json')),'Development record/runtime attempts differ')
        elif group in ('secondary','primary'):
            paths=[base/'candidate-1/round-4'/('final-'+phase+'-coordinator.json') for phase in ('build','frontend','backend','browser','package')]
        elif group=='exports':paths=[base/'candidate-1/round-4/current-reconstruction-inputs/export-receipt.json']
        else:
            paths=sorted((base/'candidate-1').rglob('package-result.json'))
            require(len(paths)==1,'Expected exactly one terminal isolated package result')
        identities[group]=[]
        for path in paths:
            require(path.is_file() and not path.is_symlink() and path.stat().st_size<8*1024**2,'Missing/unsafe run record: '+str(path))
            value=json.loads(path.read_text())
            require(value.get('status') in ('PASS','FAIL') and value.get('finished_at'),'Nonterminal run record: '+str(path))
            if group.startswith('round'):
                require(value.get('temp')==str(source/path.parent.name) and isinstance(value.get('source_files'),dict),'Development runtime/source identity mismatch')
                source_id=hashlib.sha256(json.dumps(value['source_files'],sort_keys=True).encode()).hexdigest()
            else:
                require(value.get('source_sha256')==EXPECTED_SOURCE_SHA256,'Final record source mismatch')
                if group=='exports':require(value.get('runtime')==str(source),'Export root mismatch')
                elif group=='package':
                    runtime=Path(value.get('runtime_root',''))
                    require(runtime.is_absolute() and runtime.parent==source,'Package runtime not directly owned by fixed root')
                source_id=EXPECTED_SOURCE_SHA256
            relative=str(path.relative_to(ROOT));records[relative]=digest(path)
            identities[group].append({'path':relative,'sha256':records[relative],'status':value['status'],'source_sha256':source_id,'source_unchanged':value.get('source_unchanged'),'exit_code':value.get('exit_code')})
            if group==MEMBER:copies['records/'+relative.replace('/','__')]=path
            # Pin retained adjacent evidence including failure logs; do not copy large logs.
            for item in path.parent.rglob('*'):
                if item.is_file():
                    require(not item.is_symlink(),'Evidence symlink forbidden')
                    records[str(item.relative_to(ROOT))]=digest(item)
    backend=json.loads(RUN.read_text())
    require(backend.get('temp')==str(SOURCES['primary']/'candidate-1-backend') and backend.get('secondary_temp')==str(SOURCES['secondary']/'candidate-1-backend'),'Backend roots mismatch')
    changed=[]
    for section in ('files','metadata_files','package_input_files','harness_files'):
        for name,expected in freeze.get(section,{}).items():
            path=ROOT/name
            require(path.resolve().is_relative_to(ROOT),'Unsafe frozen path')
            if not path.is_file() or path.is_symlink() or digest(path)!=expected:changed.append(name)
    EVIDENCE_COPIES=copies
    return {'preservation_helper_sha256':digest(Path(__file__)), 'retained_failure':retained_failure(), 'expected_source_sha256':EXPECTED_SOURCE_SHA256,
            'expected_source_files':EXPECTED_SOURCE_FILES,'source_sha256':EXPECTED_SOURCE_SHA256,'frozen_file_count':EXPECTED_SOURCE_FILES,
            'freeze_manifest_sha256':digest(FREEZE),'run_manifest_sha256':hashlib.sha256(json.dumps(records,sort_keys=True).encode()).hexdigest(),
            'evidence_files':records,'runtime_identities':identities,'run_status':backend['status'],'exit_code':backend['exit_code'],
            'source_unchanged_at_archive':not changed,'changed_frozen_paths':changed,'run_source_unchanged':backend.get('source_unchanged'),
            'identity_scope':'Final roots bind freeze; development attempts retain their own source identities; no combined test pass claim'}


def recover_sample(archive,rows,spawn,deadline):
    regular=[v for v in rows.values() if v['type']=='f']
    sample_count=min(SAMPLE_COUNT,len(regular))
    eligible=[k for k,v in rows.items() if v['type']=='f' and 0<=v['size']<=SAMPLE_FILE_MAX and v['nlink']==1]
    if MEMBER=='bootstrap':eligible=[k for k in eligible if not k.endswith('auth_tokens.json')]
    eligible.sort(key=lambda k:(rows[k]['size'],k))
    chosen=[];total=0
    for key in eligible:
        if len(chosen)>=sample_count:break
        if total+rows[key]['size']<=SAMPLE_BUDGET:
            chosen.append(key);total+=rows[key]['size']
    if MEMBER=='bootstrap':
        sample_count=len(chosen)
        require(sample_count>0 or not regular,'No bounded bootstrap sample available')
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
    result={'status':'VERIFIED_FILE_SAMPLE_ONLY' if chosen else 'NO_REGULAR_FILES_FULL_STREAM_ONLY','bytes':total,'files':restored,'selection':'normal groups min(8,total regular files); bootstrap up to8 fitting512KiB excluding credential sample; smallest eligible first; secondary<=8MiB others<=2MiB','selected_count':sample_count,'regular_file_count':len(regular),'empty_regular_set':not regular,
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
    suffix='candidate1-'+member+('-attempt2' if member=='round1' else '')
    return (Path('/tmp/cont51-runtime-retention-staging')/suffix,
            Path('/workspace/cont51-runtime-retention')/suffix)


def retained_failure():
    require(digest(FAILED_INVENTORY)==FAILED_INVENTORY_SHA,'Failed output inventory changed')
    value=json.loads(FAILED_INVENTORY.read_text());rows=value['files']
    seen=set()
    for root in FAILED_ROOTS:
        require(root.is_dir() and not root.is_symlink(),'Missing original failed output root')
        for path in [root,*sorted(root.rglob('*'))]:
            key=str(path);seen.add(key);require(key in rows,'Original failed output member added')
            actual=path.lstat();expected=rows[key]
            for attr in ('mode','uid','gid','mtime_ns','ctime_ns','dev','ino','size'):
                require(getattr(actual,'st_'+attr)==expected[attr],'Original failed output metadata changed: '+key)
            if 'sha256' in expected:require(digest(path)==expected['sha256'],'Original failed output bytes changed')
    require(seen==set(rows),'Original failed output member missing')
    allocation={name:allocated_bytes([root]) for name,root in zip(('staging','persistent'),FAILED_ROOTS)}
    return {'inventory_sha256':FAILED_INVENTORY_SHA,'allocated':allocation,'status':'ORIGINAL_INCOMPLETE_ATTEMPT_RETAINED_NOT_A_PASS'}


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
    require(value.get('total_output_budget_bytes')==MEMBER_BUDGETS[member]-(max(evidence['retained_failure']['allocated'].values()) if member=='round1' else 0) and value.get('combined_output_budget_bytes')==COMBINED_OUTPUT_BUDGET and value.get('member_output_budget_bytes')==MEMBER_BUDGETS,'Peer fixed budget invalid')
    peer_evidence=value.get('final_evidence',{})
    for key in ('run_manifest_sha256','freeze_manifest_sha256','expected_source_sha256','expected_source_files','source_sha256','frozen_file_count'):
        require(peer_evidence.get(key)==evidence[key],'Peer belongs to different run/freeze: '+key)
    peer_helper=value.get('executed_helper_sha256')
    legacy_round1=(member=='round1' and peer_helper==R2_SUCCESS_HELPER_SHA and digest(paths[1])==R2_ROUND1_RECEIPT_SHA)
    require(peer_helper==digest(Path(__file__)) or legacy_round1,'Peer helper is neither current nor exact approved r2 round1 success')
    if legacy_round1:require(digest(ROOT/'docs/continuation/cont51/planning/preserve-runtime-candidate1-r2.py')==R2_SUCCESS_HELPER_SHA,'Retained executed r2 helper changed')
    require(value.get('all_stream_members_verified') is True and value.get('source_rehashed_unchanged') is True,'Peer stream/source verification incomplete')
    if not legacy_round1:
        peer_excluded=value.get('excluded_nonarchivable_entries',{})
        if member=='round3':
            key=EXPLICIT_SOCKET.relative_to(SOURCES['round3'].parent).as_posix()
            require(set(peer_excluded)=={key} and peer_excluded[key]['type']=='s' and all(peer_excluded[key][k]==v for k,v in EXPLICIT_SOCKET_METADATA.items()),'Peer socket exception changed')
        else:require(peer_excluded=={},'Unexpected peer nonarchivable exception')
        require(value.get('ipc_state_captured') is False,'Peer wrongly claims IPC restoration')
    for name,key in (('runtime.tar.zst','archive_sha256'),('source-manifest.jsonl','manifest_sha256')):
        require(value.get(key)==value.get('persistent_'+key),'Peer persisted digest identity invalid')
        require(digest(stage/name)==digest(persistent/name)==value[key],'Peer archive/manifest bytes changed')
    details=value.get('detail_records',{})
    expected_details={'process_observation_start':'process-start','process_observation_end':'process-end','process_observation_before_copy':'process-before-copy','process_observation_after_copy':'process-after-copy','measured_persistent_budget':'persistent-budget','persistent_copy':'persistent-copy'}
    require(set(details)==set(expected_details.values()),'Peer detail record set incomplete/unexpected')
    for field,name in expected_details.items():require(value.get(field)==details[name],'Peer detail reference not bound to verified map: '+field)
    for name,ref in details.items():
        require(ref['path']==name+'.json' and '/' not in name and '..' not in name,'Unsafe peer detail name')
        require(ref['bytes']<=DETAIL_LIMIT,'Peer detail size bound')
        for root in (stage,persistent):
            require((root/ref['path']).stat().st_size==ref['bytes'] and digest(root/ref['path'])==ref['sha256'],'Peer detail mutated')
    copy_detail=json.loads((persistent/value['persistent_copy']['path']).read_text())
    for item in copy_detail.get('files',[]):
        name=item['relative_path']
        require(not PurePosixPath(name).is_absolute() and '..' not in PurePosixPath(name).parts,'Unsafe peer output path')
        if name=='verification.json':continue
        require(digest(stage/name)==digest(persistent/name)==item['sha256_before_receipt_finalization'],'Peer evidence/sample changed')
    expected_identity={**evidence,'preservation_helper_sha256':peer_helper}
    require(json.loads((persistent/'runtime-identities.json').read_text())==expected_identity,'Peer global runtime/evidence identities differ beyond exact helper version')
    allocation={name:allocated_bytes([root]) for name,root in (('staging',stage),('persistent',persistent))}
    require(max(allocation.values())<=value['total_output_budget_bytes'],'Peer actual allocation exceeds fixed share')
    return {'member':member,'receipt_path':str(paths[1]),'receipt_sha256':digest(paths[1]),
            'archive_sha256':value['archive_sha256'],'manifest_sha256':value['manifest_sha256'],
            'allocated_bytes':allocation,'source_unchanged_at_archive':peer_evidence.get('source_unchanged_at_archive'),
            'run_source_unchanged':peer_evidence.get('run_source_unchanged')}


def allocation_guard():
    values={}
    for member in SOURCES:
        stage,persistent=member_paths(member)
        values[member]={'staging':allocated_bytes([stage]+([FAILED_ROOTS[0]] if member=='round1' else [])),'persistent':allocated_bytes([persistent]+([FAILED_ROOTS[1]] if member=='round1' else []))}
        require(max(values[member].values())<=MEMBER_BUDGETS[member],'Actual allocated member share exceeded: '+member)
    parents=[member_paths('secondary')[i].parent for i in (0,1)]
    for parent in parents:
        if parent.exists():require({p.name for p in parent.iterdir()} <= {member_paths(m)[0].name for m in SOURCES}|{'candidate1-round1'},'Unexpected output group; preserve and review')
    combined={name:allocated_bytes([parents[index]]) for index,name in enumerate(('staging','persistent'))}
    require(max(combined.values())<=COMBINED_OUTPUT_BUDGET,'Actual eight-root allocated output exceeds256MiB')
    free_bytes={'tmp':free_at(Path('/tmp')),'workspace':free_at(Path('/workspace'))}
    require(min(free_bytes.values())>=RESERVE,'Final staging/workspace512MiB reserve breached')
    return {'members':values,'combined':combined,'free_bytes':free_bytes,'method':'lstat st_blocks*512; includes root/directories; dev+inode deduplicated'}


def main():
    global SOURCE, DEST, EXPECTED_SOURCE_SHA256, EXPECTED_SOURCE_FILES, MEMBER, EXPECTED_SOURCE, EXPECTED_DEST, EXPECTED_STAGE, TOTAL_OUTPUT_BUDGET, AUX_BUDGET, MANIFEST_LIMIT, SAMPLE_BUDGET, EXPECTED_FREEZE_SHA256, DIRECTORY_ALLOWANCE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--member', choices=tuple(SOURCES), default='secondary')
    parser.add_argument('--source', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--expected-source-sha256', help='Exact independently reviewed final-source SHA256; required for execute')
    parser.add_argument('--expected-source-files', type=int, help='Exact frozen source file count; required for execute')
    parser.add_argument('--expected-freeze-sha256', help='Exact reviewed freeze file byte hash; required to execute')
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--quiescent-ack', action='store_true',
                        help='Coordinator confirms tests/services/writers have stopped')
    args = parser.parse_args()
    MEMBER=args.member;EXPECTED_SOURCE=SOURCES[MEMBER]
    TOTAL_OUTPUT_BUDGET=MEMBER_BUDGETS[MEMBER]
    if MEMBER=='round1':TOTAL_OUTPUT_BUDGET-=max(json.loads(FAILED_INVENTORY.read_text())['allocated_by_root'].values())
    AUX_BUDGET={'secondary':64,'primary':12,'round1':5,'round2':5,'round3':9,'exports':6,'package':6,'bootstrap':2}[MEMBER]*1024**2
    SAMPLE_BUDGET=512*1024 if MEMBER=='bootstrap' else (8 if MEMBER=='secondary' else 2)*1024**2
    DIRECTORY_ALLOWANCE=256*1024 if MEMBER=='bootstrap' else 1024**2
    MANIFEST_LIMIT={'secondary':49,'primary':7,'round1':1,'round2':1,'round3':5,'exports':2,'package':2,'bootstrap':1}[MEMBER]*1024**2
    EXPECTED_STAGE,EXPECTED_DEST=member_paths(MEMBER)
    SOURCE = (args.source or EXPECTED_SOURCE).absolute()
    DEST = (args.out or EXPECTED_DEST).absolute()
    require('..' not in SOURCE.parts and '..' not in DEST.parts, 'Parent traversal forbidden')
    require(SOURCE.name not in ('', '.', '..'), 'Source must be a dedicated runtime directory')
    require(str(SOURCE) not in ('/', '/tmp', '/workspace', '/workspace/Codex-AG'), 'Broad source roots forbidden')
    require(DEST.is_relative_to('/workspace') and DEST != Path('/workspace'), 'Output must be under workspace')
    require(not DEST.is_relative_to(SOURCE) and not SOURCE.is_relative_to(DEST), 'Source/output must be disjoint')
    require(SOURCE == EXPECTED_SOURCE and DEST == EXPECTED_DEST, 'Only reviewed candidate-1 source/destination allowed')
    if not args.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','source':str(SOURCE),'destination':str(DEST),'staging':str(EXPECTED_STAGE),
                          'persistent_capacity_gate':'actual verified outputs rounded to allocation + selected directory allowance + 512 MiB reserve','directory_allowance_bytes':DIRECTORY_ALLOWANCE,
                          'reserve_bytes':RESERVE,'auxiliary_budget_bytes':AUX_BUDGET,'combined_output_budget_bytes':COMBINED_OUTPUT_BUDGET,'member_output_budget_bytes':MEMBER_BUDGETS,'total_output_budget_bytes':TOTAL_OUTPUT_BUDGET,'sample_budget_bytes':SAMPLE_BUDGET,'source_deleted':False,
                          'archive_hard_limit_bytes':TOTAL_OUTPUT_BUDGET-AUX_BUDGET-DIRECTORY_ALLOWANCE,
                          'freeze':str(FREEZE),'run':str(RUN),
                          'member':MEMBER,'all_roots_require_separate_success_receipts':True,
                          'execute_requires':'--member GROUP --expected-freeze-sha256 FREEZE_BYTE_SHA --expected-source-sha256 FINAL_SOURCE_SHA --expected-source-files FINAL_COUNT --execute --quiescent-ack',
                          'persistence_boundary':'same execution environment only, not an offsite backup',
                          'restore_limits':'complete file stream; normal groups min(8, regular count) samples; bootstrap up to8 fitting512KiB excluding credential sample, not all files; no database open, WAL replay, app restart, or original inode/ctime restoration'}))
        return
    require(args.quiescent_ack, 'Explicit stopped-writers acknowledgment required')
    require(isinstance(args.expected_source_sha256,str) and len(args.expected_source_sha256)==64 and
            all(c in '0123456789abcdef' for c in args.expected_source_sha256), 'Explicit final freeze SHA256 required')
    require(type(args.expected_source_files) is int and 0 < args.expected_source_files <= 10000, 'Explicit final frozen file count required')
    require(isinstance(args.expected_freeze_sha256,str) and len(args.expected_freeze_sha256)==64 and all(c in '0123456789abcdef' for c in args.expected_freeze_sha256),'Exact freeze byte SHA required')
    EXPECTED_FREEZE_SHA256=args.expected_freeze_sha256
    EXPECTED_SOURCE_SHA256=args.expected_source_sha256
    EXPECTED_SOURCE_FILES=args.expected_source_files
    # This is intentionally the SAME lock used by CONT51 final-runner.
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
        others=[m for m in SOURCES if m!=MEMBER]
        peer_before={m:verify_peer(m,evidence) for m in others}
        allocation_guard()
        remaining=TOTAL_OUTPUT_BUDGET+sum(MEMBER_BUDGETS[m]-(max(evidence['retained_failure']['allocated'].values()) if m=='round1' else 0) for m,v in peer_before.items() if v is None)
        require(initial_workspace_free>=RESERVE+remaining,'Need remaining share of original256MiB combined output budget plus reserve')
        require(initial_free>=RESERVE+remaining,'Need remaining share of original256MiB combined staging budget plus reserve')
        cap = TOTAL_OUTPUT_BUDGET-AUX_BUDGET-DIRECTORY_ALLOWANCE
        require(cap > 0, 'No archive budget after selected auxiliary allowance; 512 MiB reserve is additional')
        rows = metadata()
        excluded={k:v for k,v in rows.items() if v['type']=='s'}
        require(set(excluded)==({EXPLICIT_SOCKET.relative_to(SOURCE.parent).as_posix()} if MEMBER=='round3' else set()),'Exact approved socket exception set mismatch')
        groups = collections.defaultdict(list)
        for key,row in rows.items():
            if row['type'] == 'f':
                groups[(row['dev'],row['ino'])].append(key)
        require(all(rows[names[0]]['nlink'] == len(names) for names in groups.values()), 'External hardlink needs separate preservation plan')
        hardgroups = [names for names in groups.values() if len(names)>1]
        planned_manifest_bytes=sum(len(manifest_line(key,row,estimate=True)) for key,row in sorted(rows.items()))
        require(planned_manifest_bytes <= MANIFEST_LIMIT,
                'Serialized manifest exceeds selected member bound')
        planned_auxiliary=planned_manifest_bytes+SAMPLE_BUDGET+2*RECEIPT_SIZE+sum(p.stat().st_size for p in EVIDENCE_COPIES.values())+len((json.dumps(evidence,ensure_ascii=False,indent=2)+'\n').encode())+DETAIL_COUNT*DETAIL_LIMIT
        require(planned_auxiliary<=AUX_BUDGET,'Manifest, samples and frozen evidence exceed member auxiliary budget')
        DEST.parent.mkdir(mode=0o700,exist_ok=True)
        DEST.mkdir(mode=0o700,exist_ok=False)
        deadline = time.monotonic()+TOTAL_SECONDS
        children = []
        archive = DEST/'runtime.tar.zst'
        detail_records={}
        def detail_record(name,value):
            require(name not in detail_records and len(detail_records)<DETAIL_COUNT,'Detail record count/name bound')
            raw=(json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode()
            require(len(raw)<=DETAIL_LIMIT,'Detail record size bound; retain failure without overwriting')
            filename=name+'.json'
            for destination in [DEST]+([persistent_destination] if persistent_destination.exists() else []):
                require(free_at(destination)-len(raw)-8192>=RESERVE,'Detail record reserve')
                with (destination/filename).open('xb') as stream:
                    os.chmod(destination/filename,0o600);stream.write(raw);stream.flush();os.fsync(stream.fileno())
                fsync_directory(destination)
            ref={'path':filename,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
            detail_records[name]=ref
            return ref
        receipt = {'status':'FAIL','started_at':stamp(),'source':str(SOURCE),'member':MEMBER,'required_runtime_roots':{k:str(v) for k,v in SOURCES.items()},'archive':str(archive),
                   'initial_free_staging_bytes':initial_free,'initial_free_workspace_bytes':initial_workspace_free,
                   'staging_directory':str(DEST),'persistent_destination':str(persistent_destination),
                   'staging_archive_path':str(archive),
                   'persistent_archive_path':str(persistent_destination/'runtime.tar.zst'),
                   'persistent_receipt_path':str(persistent_destination/'verification.json'),
                   'archive_hard_limit_bytes':cap,'reserve_bytes':RESERVE,
                   'auxiliary_budget_bytes':AUX_BUDGET,'combined_output_budget_bytes':COMBINED_OUTPUT_BUDGET,'member_output_budget_bytes':MEMBER_BUDGETS,'total_output_budget_bytes':TOTAL_OUTPUT_BUDGET,'sample_budget_bytes':SAMPLE_BUDGET,'source_deleted':False,'partial_output_retained':True,
                   'process_observation_start':detail_record('process-start',inactive),'detail_records':detail_records,'quiescent_ack':True,
                   'backup_scope':'WORKSPACE_LOCAL_COPY_ONLY_NOT_OFFSITE_BACKUP',
                   'persistence_boundary':'workspace avoids tmp-only retention, but environment reset/loss can still lose every local copy',
                   'second_copy_status':'NOT_CREATED; separate user-controlled destination and verified download/upload needed',
                   'restoration_limits':['No full runtime unpack/restart','No combined SQLite main/WAL recovery test','Original inode/device/ctime identities cannot be restored'],
                   'remote_backup':False,
                   'budget_scope':'EIGHT_ROOTS_COMBINED_256_MIB_FIXED_SHARES_INCLUDING_AUX_AND_DIRECTORY; TMP_VERIFY_FIRST; ACTUAL_DURABLE_ALLOCATION_PLUS_512_MIB_WORKSPACE_RESERVE; no cleanup/test authorization',
                   'executed_helper_sha256':digest(Path(__file__)),'final_evidence':{k:v for k,v in evidence.items() if k not in ('evidence_files','runtime_identities','changed_frozen_paths')},
                   'test_outcome':evidence['run_status'] if MEMBER!='bootstrap' else 'NOT_APPLICABLE_SHARED_BOOTSTRAP_SNAPSHOT','test_exit_code':evidence['exit_code'] if MEMBER!='bootstrap' else None,
                   'excluded_nonarchivable_entries':excluded,'ipc_state_captured':False,'archive_members_scope':'ALL_MANIFEST_ENTRIES_MINUS_EXPLICIT_SOCKET_EXCEPTION' if excluded else 'ALL_MANIFEST_ENTRIES',
                   'source_snapshot_scope':'EXISTING_SHARED_BOOTSTRAP_CURRENT_SNAPSHOT_NOT_FRESH_RUN' if MEMBER=='bootstrap' else 'COMPLETE_RETAINED_RUNTIME_ROOT',
                   'combined_output_budget_bytes':COMBINED_OUTPUT_BUDGET,'member_output_budget_bytes':MEMBER_BUDGETS,'total_output_budget_bytes':TOTAL_OUTPUT_BUDGET,'sample_budget_bytes':SAMPLE_BUDGET}
        persistent_receipt_fd=None
        receipt_path = DEST/'verification.json'
        receipt_fd = os.open(receipt_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        reserve_write(65536)
        os.posix_fallocate(receipt_fd,0,65536)
        initial_receipt = (json.dumps({**receipt,'status':'INCOMPLETE_PRESERVATION','note':'Reserved receipt slot; incomplete unless final PASSED_PRESERVATION receipt is written'})+'\n').encode()
        require(len(initial_receipt)<=RECEIPT_SIZE,'Initial receipt exceeds fixed slot')
        os.write(receipt_fd,initial_receipt+b' '*(RECEIPT_SIZE-len(initial_receipt)))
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
            save_json(DEST/'runtime-identities.json',evidence)
            # Keep exact original records alongside the archive; logs remain hash-pinned in workspace.
            for name,original in EVIDENCE_COPIES.items():
                (DEST/name).parent.mkdir(mode=0o700,parents=True,exist_ok=True)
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
            tar = spawn(['tar','--format=pax','--numeric-owner',*['--exclude='+k for k in sorted(excluded)],'-C',str(SOURCE.parent),'-cf','-','--',SOURCE.name],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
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
            require(seen==set(rows)-set(excluded),'Tar member set differs from full metadata minus exact documented socket exception')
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
            receipt.update(process_observation_end=detail_record('process-end',process_gate()))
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
            receipt['process_observation_before_copy']=detail_record('process-before-copy',process_gate())
            require(len((json.dumps(receipt,ensure_ascii=False,indent=2)+'\n').encode())<=RECEIPT_SIZE//2,'Receipt headroom insufficient before persistent copy')
            plan=persistent_plan(DEST,persistent_destination)
            receipt['measured_persistent_budget']=detail_record('persistent-budget',plan)
            plan=persistent_plan(DEST,persistent_destination)
            receipt['persistent_copy']=detail_record('persistent-copy',copy_verified_outputs(DEST,persistent_destination,plan,deadline))
            # The copied INCOMPLETE receipt already has its own exclusive, durable slot.
            persistent_receipt_fd=os.open(persistent_destination/'verification.json',os.O_WRONLY|os.O_NOFOLLOW)
            require(os.fstat(persistent_receipt_fd).st_size==RECEIPT_SIZE,'Persistent receipt slot size mismatch')
            require(final_evidence()==evidence,'Freeze/run evidence changed during persistent copy')
            require(metadata()==before_without_hash,'Source metadata changed during persistent copy')
            for key,row in rows.items():
                if row['type']=='f':require(digest(SOURCE.parent/key,deadline)==row['sha256'],'Source changed during persistent copy')
            require(metadata()==before_without_hash,'Source mutated during post-copy rehash')
            receipt['process_observation_after_copy']=detail_record('process-after-copy',process_gate())
            receipt['persistent_archive_sha256']=digest(persistent_destination/'runtime.tar.zst',deadline)
            require(receipt['persistent_archive_sha256']==digest(archive,deadline),'Persistent archive differs from fully verified staging archive')
            receipt['persistent_manifest_sha256']=digest(persistent_destination/'source-manifest.jsonl',deadline)
            require(receipt['persistent_manifest_sha256']==digest(manifest_path,deadline),'Persistent manifest mismatch')
            receipt.update(status='PASSED_PRESERVATION',partial_output_retained=False,archive_sha256=digest(archive,deadline),
                           manifest_sha256=digest(manifest_path),manifest_bytes=manifest_bytes,entries=len(rows),
                           regular_files=sum(r['type']=='f' for r in rows.values()),
                           symlinks=sum(r['type']=='l' for r in rows.values()),hardlink_groups=len(hardgroups),
                           all_stream_members_verified=True,source_rehashed_unchanged=True,
                           recovery_scope='BOUNDED_REGULAR_FILE_SAMPLE_RESTORED; all archivable member bytes verified plus full directory-entry metadata; explicit socket IPC state not captured; NO_DATABASE_OPEN_OR_RESTART',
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
                require(retained_failure()==evidence['retained_failure'],'Original failed preservation mutated')
                actual=allocation_guard()
                require(sum(p.stat().st_size for p in DEST.rglob('*') if p.is_file() and p!=archive)<=AUX_BUDGET,'Final auxiliary budget exceeded')
                peer_after={m:verify_peer(m,evidence) for m in others}
                require(peer_after==peer_before,'Peer preservation changed during this member')
                receipt['actual_allocation_final']=actual
                if receipt['status']=='PASSED_PRESERVATION' and all(v is not None for v in peer_after.values()):
                    receipt['paired_preservation']={'status':'VERIFIED_EIGHT_ROOT_FILE_EVIDENCE','peer':peer_after,
                        'current_member':MEMBER,'current_archive_sha256':receipt['archive_sha256'],
                        'current_manifest_sha256':receipt['manifest_sha256'],
                        'run_manifest_sha256':evidence['run_manifest_sha256'],'freeze_manifest_sha256':evidence['freeze_manifest_sha256'],
                        'source_identity_unchanged':evidence['source_unchanged_at_archive'] is True and evidence['run_source_unchanged'] is True and all(v['source_unchanged_at_archive'] is True and v['run_source_unchanged'] is True for v in peer_after.values()),
                        'test_pass_claim':False,'full_runtime_restart_verified':False,'remote_backup':False}
                else:
                    receipt['paired_preservation']={'status':'INCOMPLETE_EIGHT_ROOT_SET','completed_member':MEMBER if receipt['status']=='PASSED_PRESERVATION' else None,'missing_or_unverified_members':[m for m,v in peer_after.items() if v is None]}
            except Exception as audit_error:
                receipt.update(status='FAIL',partial_output_retained=True,error='Final allocation/peer audit: '+str(audit_error)[:1500],paired_preservation={'status':'INCOMPLETE_EIGHT_ROOT_SET'})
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
