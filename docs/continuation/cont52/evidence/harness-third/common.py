"""CONT52 validation infrastructure. No historical runtime access or deletion."""
from pathlib import Path
import hashlib,json,os,shutil,datetime

ROOT=Path(__file__).resolve().parents[5]
HARNESS=Path(__file__).resolve().parent
PY=Path('/workspace/cont52-venv/bin/python')
GIB=1024**3
SCOPE=['apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts']
EXT=['.py','.ts','.tsx','.css','.cjs','.mjs','.json']
def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()
def stamp():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def write_new(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x') as stream:json.dump(value,stream,ensure_ascii=False,indent=2);stream.write('\n')
def walk(base):
    if base.is_symlink():raise ValueError('Symlink tree: '+str(base))
    for directory,dirs,names in os.walk(base,followlinks=False):
        dirs[:]=[x for x in dirs if x not in {'__pycache__','node_modules','.git','.pytest_cache'}]
        for name in dirs+names:
            if (Path(directory)/name).is_symlink():raise ValueError('Symlink input: '+str(Path(directory)/name))
        for name in names:
            p=Path(directory)/name
            if not name.endswith(('.pyc','.pyo','.tsbuildinfo')):yield p
def source_map():return {str(p.relative_to(ROOT)):sha(p) for base in SCOPE for p in walk(ROOT/base) if p.suffix in EXT}
def package_map():
    import sys
    sys.path.insert(0,str(ROOT))
    from scripts.release_packages import ROOT_FILES,WEB_FILES,TREE_ROOTS
    paths=[ROOT/n for n in ROOT_FILES|WEB_FILES if (ROOT/n).exists()]
    for base in TREE_ROOTS:
        if base!='apps/web/dist':paths.extend(walk(ROOT/base))
    if any(p.is_symlink() for p in paths):raise ValueError('Symlink package input')
    return {str(p.relative_to(ROOT)):sha(p) for p in paths}
def harness_map():return {str(p.relative_to(ROOT)):sha(p) for p in walk(HARNESS) if p.suffix in {'.py','.md'}}
def check_free():
    free={p:shutil.disk_usage(p).free for p in ('/workspace','/tmp')}
    if free['/workspace']<2*GIB or free['/tmp']<GIB:raise RuntimeError('Capacity reserve breached: '+str(free))
    return free
def verify_freeze(path):
    f=json.loads(Path(path).read_text())
    if f['files']!=source_map() or f['source_sha256']!=digest(f['files']):raise ValueError('Source differs from freeze')
    if f['package_input_files']!=package_map() or f['harness_files']!=harness_map():raise ValueError('Package/harness differs from freeze')
    if any(sha(ROOT/n)!=h for n,h in f['metadata_files'].items()):raise ValueError('Metadata differs from freeze')
    budget_path=ROOT/f['budget_file']
    b=load_budget(budget_path)
    if sha(budget_path)!=f['budget_sha256'] or b!=f['budget']:raise ValueError('Budget differs from freeze')
    snapshot=f.get('snapshot')
    if not snapshot:raise ValueError('Frozen source snapshot required')
    base=ROOT/snapshot['root']
    if not base.resolve().is_relative_to(ROOT):raise ValueError('Snapshot escapes repository')
    actual={str(p.relative_to(base)):sha(p) for p in walk(base)}
    if actual!=snapshot['files']:raise ValueError('Frozen source snapshot differs from inventory')
    return f


def load_budget(path):
    path=Path(path).resolve()
    if not path.is_relative_to(ROOT/'docs/continuation/cont52/planning') or path.is_symlink():
        raise ValueError('Budget must be reviewed CONT52 planning metadata')
    b=json.loads(path.read_text())
    if b.get('status')!='GO':raise ValueError('Budget requires independent GO review')
    for key in ('initial_workspace_free_bytes','initial_tmp_free_bytes','total_budget_bytes','workspace_reserve_bytes','tmp_reserve_bytes','tmp_increment_limit_bytes','observation_interval_seconds','observation_max_bytes'):
        if type(b.get(key)) is not int or b[key]<=0:raise ValueError('Invalid budget '+key)
    for phase in ('backend','frontend','build','browser','package'):
        for key in ('runtime_bytes','timeout_seconds','log_bytes','remaining_required_bytes'):
            value=b['phase_limits'][phase].get(key)
            if type(value) is not int or value<=0:raise ValueError('Invalid phase limit '+phase+'.'+key)
    for key in ('runtime_root','preservation_root'):
        if not Path(b[key]).is_absolute() or not Path(b[key]).resolve().is_relative_to('/workspace'):raise ValueError('Budget paths must stay in workspace')
    if b.get('no_deletion') is not True or b.get('old_environment_accessed') is not False:raise ValueError('Unsafe budget preservation policy')
    return b

def budget_capacity(b):
    free={p:shutil.disk_usage(p).free for p in ('/workspace','/tmp')}
    if free['/workspace']<b['workspace_reserve_bytes'] or free['/tmp']<b['tmp_reserve_bytes']:raise RuntimeError('Capacity reserve breached: '+str(free))
    if b['initial_workspace_free_bytes']-free['/workspace']>b['total_budget_bytes']-b['workspace_reserve_bytes']:raise RuntimeError('Workspace cumulative envelope exceeded')
    if b['initial_tmp_free_bytes']-free['/tmp']>b['tmp_increment_limit_bytes']:raise RuntimeError('Temporary disk increment exceeded')
    return free

def tree_bytes(root):
    # Transient unlink/atomic rename is expected in live runtimes; no symlink traversal.
    logical=allocated=0
    def walk_error(error):
        if not isinstance(error,FileNotFoundError):raise error
    for directory,dirs,names in os.walk(root,followlinks=False,onerror=walk_error):
        for name in dirs+names:
            try:s=(Path(directory)/name).lstat()
            except FileNotFoundError:continue
            allocated+=s.st_blocks*512
            if __import__('stat').S_ISREG(s.st_mode):logical+=s.st_size
    return {'logical_bytes':logical,'allocated_bytes':allocated}
