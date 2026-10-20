"""CONT54 validation infrastructure; hash inventories only, no backup copies. No historical runtime access or deletion."""
from pathlib import Path
import hashlib,json,os,shutil,datetime

ROOT=Path('/workspace/Codex-AG')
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
    def fail(error):raise error
    for directory,dirs,names in os.walk(base,followlinks=False,onerror=fail):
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
def harness_map():return {str(p):sha(p) for p in walk(HARNESS) if p.suffix in {'.py','.md'}}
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

BUDGET_PATH=ROOT/'docs/continuation/cont54/planning/capacity-plan-candidate-3.json'
PHASES=('backend','frontend','build','browser','package')
def metadata_hash(name):
    # Serial validation: reject every symlink component before reading file bytes.
    # lstat/open is not an atomic adversarial-filesystem guarantee.
    from external_inputs import observe
    seen=observe(name)
    if seen['state']!='FILE':raise ValueError('Unsafe/missing metadata: '+str(name)+' '+seen['state'])
    return seen['sha256']

APPROVAL_PATH=Path('/workspace/cont54-candidate3-approval/CONT54-candidate3-exact-approval.md')
APPROVAL_SHA256='d2e4911cf86781d1336d76c1e8708767cacfbdf0c6e3c2ac7a07b30d6d220479'
def verify_approval():
    import stat
    for p in reversed((APPROVAL_PATH,*APPROVAL_PATH.parents)):
        if stat.S_ISLNK(p.lstat().st_mode):raise ValueError('Approval symlink prohibited')
    if sha(APPROVAL_PATH)!=APPROVAL_SHA256:raise ValueError('Exact candidate3 approval identity differs')
    return APPROVAL_SHA256

def load_budget(path=BUDGET_PATH):
    path=Path(path)
    if path.absolute()!=BUDGET_PATH:raise ValueError('Unexpected capacity plan path')
    metadata_hash(str(path.absolute().relative_to(ROOT)))
    b=json.loads(path.read_text())
    verify_approval()
    if b.get('approval_sha256')!=APPROVAL_SHA256 or b.get('approved_attempt')!='candidate-3':raise ValueError('Candidate3 approved budget identity required')
    if b.get('preflight_increment_limit_bytes')!=32*1024**2 or type(b.get('preflight_accounting_origin_free_bytes')) is not int:raise ValueError('Candidate3 bounded preflight accounting required')
    minima={'preflight':9*GIB,'backend':9*GIB,'frontend':int(2.5*GIB),'build':int(2.46875*GIB),'browser':int(2.4375*GIB),'package':int(1.9375*GIB)}
    for phase,minimum in minima.items():
        if b['phase_limits'][phase]['remaining_required_bytes']<minimum:raise ValueError('Failure buffer must remain reserved at every handoff')
    if b['status']!='GO':raise ValueError('Independent budget GO required')
    if b['initial_workspace_free_bytes']!=11046293504 or b['total_budget_bytes']!=10*GIB:raise ValueError('CONT54 baseline/envelope differs from authorization')
    if b.get('cleanup_credit_bytes')!=1802182656 or b.get('original_baseline_free_bytes')!=9244110848:raise ValueError('Actual CONT54 cleanup credit required')
    if b.get('physical_reserve_bytes')!=256*1024**2 or b.get('transient_allowance_bytes')!=b['physical_reserve_bytes']:raise ValueError('One256MiB physical allowance required')
    if b.get('development_accounting_origin_cumulative_bytes')!=0:raise ValueError('Prior CONT54 development must stay charged')
    if b.get('development_round_caps_bytes')!={'round1':256*1024**2,'round2':384*1024**2,'round3':384*1024**2}:raise ValueError('Three development round caps differ')
    if b.get('specialized_recovery_suballocation_bytes')!=256*1024**2 or b.get('specialized_recovery_suballocation_parent')!='final_backend' or b.get('specialized_recovery_max_executions')!=1 or b.get('specialized_recovery_execution_policy')!='FINAL_BACKEND_FULL_SUITE_ONLY_NO_DEVELOPMENT_RUN_NO_AUTOMATIC_RETRY':raise ValueError('Recovery must be single final backend suballocation')
    if sum(b['components_bytes'].values())!=b['total_budget_bytes']:raise ValueError('Budget components must sum to10GiB')
    if b.get('no_further_deletion') is not True or b.get('no_deletion') is not True or b.get('new_whole_backups_archives_restores') is not False or b.get('new_dependencies') is not False:raise ValueError('Unsafe policy')
    for phase in ('preflight',*PHASES):
        for k in ('runtime_bytes','remaining_required_bytes','timeout_seconds','log_bytes'):
            if type(b['phase_limits'][phase][k]) is not int or b['phase_limits'][phase][k]<=0:raise ValueError('Invalid phase limit')
    for k in ('observation_interval_seconds','observation_max_bytes'):
        if type(b[k]) is not int or b[k]<=0:raise ValueError('Invalid observation bound')
    root=Path(b['runtime_root'])
    if root.is_symlink() or str(root)!='/workspace/cont54-runs' or root.resolve()!=root:raise ValueError('Runtime must stay in workspace')
    return b

def budget_capacity(b,remaining=0):
    free={p:shutil.disk_usage(p).free for p in ('/workspace','/tmp')}
    used=max(0,b['initial_workspace_free_bytes']-free['/workspace'])
    if used>b['total_budget_bytes']:raise RuntimeError('Authorized10GiB net-retained budget exceeded')
    if free['/workspace']<remaining+b['physical_reserve_bytes']:raise RuntimeError('Complete remaining physical capacity plus256MiB unavailable')
    if remaining>b['total_budget_bytes']-used:raise RuntimeError('Complete remaining work allocation unavailable')
    return free

def check_free():return budget_capacity(load_budget())

def verify_freeze(path):
    f=json.loads(Path(path).read_text())
    if f.get('attempt')!='candidate-3' or f.get('approval_sha256')!=verify_approval():raise ValueError('Freeze not approved candidate3')
    if f['files']!=source_map() or f['source_sha256']!=digest(f['files']):raise ValueError('Source differs from freeze')
    if f['package_input_files']!=package_map() or f['harness_files']!=harness_map():raise ValueError('Package/harness differs from freeze')
    from external_inputs import verify as verify_external
    external_name=f['external_inputs_manifest']
    verify_external(ROOT/external_name)
    if f['metadata_files'].get(external_name)!=f['external_inputs_sha256'] or metadata_hash(external_name)!=f['external_inputs_sha256']:raise ValueError('External manifest not frozen')
    if any(metadata_hash(n)!=h for n,h in f['metadata_files'].items()):raise ValueError('Metadata differs from freeze')
    b=load_budget(ROOT/f['budget_file'])
    if b!=f['budget'] or metadata_hash(f['budget_file'])!=f['budget_sha256']:raise ValueError('Budget differs from freeze')
    if f.get('snapshot_policy')!='HASH_INVENTORY_ONLY_NO_COPY':raise ValueError('Unexpected snapshot policy')
    return f
