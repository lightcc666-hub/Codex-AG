"""Read-only legacy inventory. Never a migration authorization or database probe."""
import hashlib
import json
import os
from pathlib import Path
import stat
import time
from .core import digest


class PreviewBlocked(ValueError):
    pass


def _inventory(root, *, deadline, max_files=10000, max_bytes=512*1024*1024):
    entries=[];total=0;count=0
    def scan_error(error):raise error
    for directory, names, files in os.walk(root, followlinks=False,onerror=scan_error):
        for name in sorted(names+files):
            count+=1
            if count>max_files or time.monotonic()>deadline:raise PreviewBlocked('PREVIEW_BUDGET_EXCEEDED')
            path=Path(directory)/name;meta=path.lstat()
            if stat.S_ISLNK(meta.st_mode):raise PreviewBlocked('PREVIEW_LINK_REJECTED')
            if stat.S_ISDIR(meta.st_mode):
                entries.append({'path':path.relative_to(root).as_posix(),'type':'directory','size':0,'inode':meta.st_ino,'device':meta.st_dev,'mtime_ns':meta.st_mtime_ns})
                continue
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1:raise PreviewBlocked('PREVIEW_FILE_TYPE_REJECTED')
            relative=path.relative_to(root).as_posix()
            item={'path':relative,'size':meta.st_size,'mtime_ns':meta.st_mtime_ns,'inode':meta.st_ino}
            if not name.endswith(('.sqlite','.sqlite-wal','.sqlite-shm','.sqlite-journal')):
                item['content']='NOT_READ_NON_DATABASE_FILE'
            else:
                total+=meta.st_size
                if total>max_bytes:raise PreviewBlocked('PREVIEW_BUDGET_EXCEEDED')
                h=hashlib.sha256()
                fd=os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0))
                with os.fdopen(fd,'rb') as handle:
                    opened=os.fstat(handle.fileno())
                    if (opened.st_dev,opened.st_ino)!=(meta.st_dev,meta.st_ino) or not stat.S_ISREG(opened.st_mode):raise PreviewBlocked('PREVIEW_CHANGED')
                    read=0
                    while True:
                        if time.monotonic()>deadline:raise PreviewBlocked('PREVIEW_BUDGET_EXCEEDED')
                        chunk=handle.read(1024*1024)
                        if not chunk:break
                        read+=len(chunk)
                        if read>meta.st_size:raise PreviewBlocked('PREVIEW_CHANGED')
                        h.update(chunk)
                after=path.lstat()
                if (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns)!=(meta.st_dev,meta.st_ino,meta.st_size,meta.st_mtime_ns):raise PreviewBlocked('PREVIEW_CHANGED')
                item['sha256']=h.hexdigest()
            entries.append(item)
    return sorted(entries,key=lambda x:x['path'])


def process_blockers(root, *, deadline=None):
    import psutil
    blockers=[]
    for index,process in enumerate(psutil.process_iter(['pid','name'])):
        if index>=10000 or (deadline is not None and time.monotonic()>deadline):raise PreviewBlocked('PREVIEW_BUDGET_EXCEEDED')
        if process.pid==os.getpid():continue
        try:
            argv=process.cmdline()
            relevant=any(argv[i]=='-m' and argv[i+1] in ('uvicorn','services.worker.main') for i in range(len(argv)-1))
            relevant=relevant or any(Path(a).name=='manage.py' for a in argv[1:] if not a.startswith('-'))
            if not relevant:continue
            # Never read process environments: they may contain credentials.
            # Any matching application process conservatively blocks preview.
            blockers.append('APPLICATION_PROCESS_PRESENT')
        except psutil.NoSuchProcess:continue
        except (psutil.AccessDenied,OSError):
            if any(x in (process.info.get('name') or '').lower() for x in ('python','uvicorn','manage')):
                blockers.append('PROCESS_IDENTITY_UNVERIFIABLE')
    return sorted(set(blockers))


def preview(source):
    root=Path(source).absolute()
    result={'schema_version':'workbench-migration-preview-v1','read_only':True,
        'migration_authorized':False,'changes_applied':False,'windows_native_verified':False,
        'database_opened':False,'known_credential_files_read':False,'live_enabled':False}
    try:
        if any(p.is_symlink() for p in (root,*root.parents)) or not root.is_dir():raise PreviewBlocked('PREVIEW_ROOT_INVALID')
        root=root.resolve();root_before=root.stat();deadline=time.monotonic()+30
        first=_inventory(root,deadline=deadline)
        blockers=process_blockers(root,deadline=deadline)
        second=_inventory(root,deadline=deadline)
        root_after=root.lstat()
        if first!=second or (root_before.st_dev,root_before.st_ino,root_before.st_mtime_ns)!=(root_after.st_dev,root_after.st_ino,root_after.st_mtime_ns):raise PreviewBlocked('PREVIEW_CHANGED')
        names={e['path'] for e in first}
        if 'processes.json' in names:blockers.append('PROCESS_RECORD_REQUIRES_RECONCILIATION')
        if any((e['path'].endswith(('-wal','-journal')) and e['size']) for e in first):blockers.append('DATABASE_JOURNAL_REQUIRES_OFFLINE_REVIEW')
        if 'business.sqlite' not in names:blockers.append('LEGACY_DATABASE_MISSING')
        managed='.workbench-writer.lock' in names
        if managed:blockers.append('ALREADY_MANAGED_NO_LEGACY_ADOPTION')
        result.update(status='BLOCKED' if blockers else 'PREVIEW_COMPLETE',
            classification='MANAGED' if managed else ('RELEASE_BOUND_LEGACY' if '.application-binding.json' in names else 'LEGACY_UNMARKED'),
            blockers=sorted(set(blockers)),entries=first,inventory_sha256=digest(first),
            database_semantics='NOT_INSPECTED',
            required_before_migration=['exclusive offline ownership and process reconciliation','verified backup and isolated restore','schema/lease/STOP/budget and release binding validation','explicit approval of a concrete migration plan'],
            limits=['matching inventories do not prove absence of all concurrent writers','preview never creates a marker, lock, database or backup','only database-like files are hashed; other file contents and process environments are not read; filenames cannot prove absence of secrets'])
    except (PreviewBlocked,OSError) as exc:
        result.update(status='BLOCKED',blockers=[str(exc) if isinstance(exc,PreviewBlocked) else 'PREVIEW_IO_UNAVAILABLE'])
    return result
