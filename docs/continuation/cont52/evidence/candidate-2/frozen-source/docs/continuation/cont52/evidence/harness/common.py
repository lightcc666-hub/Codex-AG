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
    snapshot=f.get('snapshot')
    if not snapshot:raise ValueError('Frozen source snapshot required')
    base=ROOT/snapshot['root']
    if not base.resolve().is_relative_to(ROOT):raise ValueError('Snapshot escapes repository')
    actual={str(p.relative_to(base)):sha(p) for p in walk(base)}
    if actual!=snapshot['files']:raise ValueError('Frozen source snapshot differs from inventory')
    return f
