"""Archive and fully restore a quiescent CONT52 runtime; never delete originals."""
import argparse,stat,tarfile,os,fcntl
from common import *

BUDGET=None
def capacity():
    return budget_capacity(BUDGET)

class ArchiveBudgetExceeded(RuntimeError):
    pass

class BudgetWriter:
    """Observe every compressed write, including gzip headers and trailers.

    A write crossing the cap is retained, then fails. This is an audited
    stopping boundary, not a promise that a partial file never exceeds its cap.
    """
    def __init__(self,stream,cap):self.stream=stream;self.cap=cap
    def __getattr__(self,name):return getattr(self.stream,name)
    def write(self,data):
        capacity()
        size=self.stream.write(data);self.stream.flush()
        if self.cap is not None and self.stream.tell()>self.cap:
            raise ArchiveBudgetExceeded('Compressed archive exceeded explicit cap; partial bytes retained')
        return size

def inventory(root):
    result={}
    paths=[root]
    def walk_error(error):raise error
    for directory,dirs,names in os.walk(root,followlinks=False,onerror=walk_error):
        paths.extend(Path(directory)/n for n in dirs+names)
    for p in paths:
        s=p.lstat();kind='file' if stat.S_ISREG(s.st_mode) else 'directory' if stat.S_ISDIR(s.st_mode) else 'symlink' if stat.S_ISLNK(s.st_mode) else 'socket' if stat.S_ISSOCK(s.st_mode) else 'unsupported'
        row={'kind':kind,'mode':stat.S_IMODE(s.st_mode),'uid':s.st_uid,'gid':s.st_gid,'mtime_ns':s.st_mtime_ns}
        if kind=='file':row.update(size=s.st_size,sha256=sha(p))
        if kind=='symlink':row['target']=os.readlink(p)
        if kind=='unsupported':raise RuntimeError('Unsupported special file: '+str(p))
        result[str(p.relative_to(root))]=row
    return result

def main():
    global BUDGET
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--budget',type=Path,required=True);p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--execute',action='store_true')
    p.add_argument('--archive-budget-bytes',type=int,help='Explicit compressed archive cap; default keeps conservative 2*logical+reserve preflight')
    a=p.parse_args();BUDGET=load_budget(a.budget)
    if a.archive_budget_bytes is not None and a.archive_budget_bytes<=0:p.error('Archive cap must be a positive integer')
    source=a.source.absolute();out=a.output.absolute()
    if not source.resolve().is_relative_to(Path('/workspace')) or not out.resolve().is_relative_to(Path('/workspace')):p.error('Persistent workspace required')
    if not out.resolve().is_relative_to(Path(BUDGET['preservation_root']).resolve()):p.error('Output must use reviewed preservation root')
    if source.is_symlink() or out.is_relative_to(source) or source.is_relative_to(out):p.error('Distinct nonnested roots required')
    if not a.execute:print(json.dumps({'status':'PLAN_NOT_RUN','source':str(source),'output':str(out),'archive_budget_bytes':a.archive_budget_bytes}));return
    lock=open('/workspace/cont52-verification.lock','a+');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if out.exists():raise RuntimeError('Preservation output exists; inspect and retain it')
    capacity();before=inventory(source)
    total=sum(row.get('size',0) for row in before.values())
    archive_allowance=total if a.archive_budget_bytes is None else a.archive_budget_bytes
    required=total+archive_allowance+BUDGET['workspace_reserve_bytes']
    free=shutil.disk_usage('/workspace').free
    if free<required:raise RuntimeError('Archive plus full restore peak budget unavailable: '+str({'logical_bytes':total,'archive_allowance_bytes':archive_allowance,'required_bytes':required,'free_bytes':free}))
    if not any(r.get('size',0)>0 for r in before.values()):raise RuntimeError('Nonempty real file required for recovery proof')
    out.mkdir(parents=True);write_new(out/'inventory.json',before)
    budget={'source_logical_bytes':total,'archive_budget_bytes':a.archive_budget_bytes,'archive_allowance_bytes':archive_allowance,'initial_required_bytes':required,'initial_free_bytes':free,'reserve_bytes':BUDGET['workspace_reserve_bytes'],'policy':'EXPLICIT_COMPRESSED_CAP' if a.archive_budget_bytes is not None else 'CONSERVATIVE_TWO_LOGICAL','crossing_write_policy':'Retain crossing compressed write and any close trailer, record failure; no restore or deletion'}
    write_new(out/'archive-budget.json',budget)
    archive=out/'runtime.tar.gz'
    try:
        with archive.open('xb') as raw:
            with tarfile.open(fileobj=BudgetWriter(raw,a.archive_budget_bytes),mode='w:gz',format=tarfile.PAX_FORMAT,dereference=False) as tar:
                for name,row in before.items():
                    capacity()
                    if row['kind']=='socket':continue
                    path=source/name
                    info=tar.gettarinfo(str(path),arcname='runtime' if name=='.' else 'runtime/'+name)
                    info.pax_headers['mtime']=str(row['mtime_ns']//1000000000)+'.'+str(row['mtime_ns']%1000000000).zfill(9)
                    if info.isfile():
                        with path.open('rb') as stream:tar.addfile(info,stream)
                    else:tar.addfile(info)
        if a.archive_budget_bytes is not None and archive.stat().st_size>a.archive_budget_bytes:raise ArchiveBudgetExceeded('Closed archive exceeded explicit cap')
    except Exception as exc:
        write_new(out/'archive-failure.json',{'status':'FAIL','error_type':type(exc).__name__,'error':str(exc),'archive_bytes':archive.stat().st_size if archive.exists() else 0,'archive_budget_bytes':a.archive_budget_bytes,'partial_archive_retained':archive.exists(),'restore_started':False,'finished_at':stamp()})
        raise
    if inventory(source)!=before:raise RuntimeError('Runtime changed during archive; retained partial output')
    restore_free=capacity()['/workspace']
    if restore_free<total+BUDGET['workspace_reserve_bytes']:
        write_new(out/'restore-capacity-failure.json',{'status':'FAIL','required_bytes':total+BUDGET['workspace_reserve_bytes'],'free_bytes':restore_free,'restore_started':False,'archive_retained':True})
        raise RuntimeError('Full restore logical size plus reserve unavailable; archive retained')
    restore=out/'restored';restore.mkdir()
    with tarfile.open(archive,'r:gz') as tar:
        # All names originate from our no-follow inventory, so no member can
        # traverse an archived symlink. External symlink targets are inert.
        expected={'runtime' if n=='.' else 'runtime/'+n for n,r in before.items() if r['kind']!='socket'}
        members=tar.getmembers()
        if {m.name for m in members}!=expected or len(members)!=len(expected):raise RuntimeError('Archive member mismatch')
        # Preserve tarfile's deferred directory metadata handling while checking
        # capacity at every member boundary, including large restore sessions.
        def checked_members():
            for member in members:
                capacity();yield member
        tar.extractall(restore,members=checked_members(),filter='fully_trusted')
    for name,row in before.items():
        if row['kind']!='socket':os.utime(restore/'runtime'/name,ns=(row['mtime_ns'],row['mtime_ns']),follow_symlinks=False)
    capacity();actual=inventory(restore/'runtime');expected={n:r for n,r in before.items() if r['kind']!='socket'}
    mismatches=[n for n in set(actual)|set(expected) if actual.get(n)!=expected.get(n)]
    if inventory(source)!=before:raise RuntimeError('Source changed during restore')
    report={'status':'PASS' if not mismatches else 'FAIL','archive_sha256':sha(archive),'archive_bytes':archive.stat().st_size,'archive_budget_bytes':a.archive_budget_bytes,'source_logical_bytes':total,'restore_free_before_bytes':restore_free,'source':str(source),'members_verified':len(actual),'nonempty_files_verified':sum(r.get('size',0)>0 for r in actual.values()),'mismatches':mismatches,'socket_paths_not_restored':[n for n,r in before.items() if r['kind']=='socket'],'scope':'All archived regular contents, modes, uid/gid, mtime_ns and symlink targets verified. Socket IPC cannot be restored. File restoration is not application restart recovery. ACL/xattrs/atime/ctime are outside this portable archive contract.','finished_at':stamp()}
    write_new(out/'restore-receipt.json',report);print(json.dumps(report));raise SystemExit(0 if not mismatches else 1)
if __name__=='__main__':main()
