"""Explicit CONT50 final candidate freeze; default PLAN, no tests or deletion."""
from pathlib import Path
import argparse,datetime,hashlib,json,subprocess
ROOT=Path(__file__).resolve().parents[4]
SCOPE=('apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts')
EXT={'.py','.ts','.tsx','.css','.cjs','.mjs','.json'}
HARNESSES=('final-runner.py','package-exercise.py','prepare-final-package-inputs.py','export-current-package-inputs.py','freeze-candidate.py')
def package_input_map(root):
    """Exact non-generated release payload inventory, including additions/deletions."""
    import os,sys
    if str(root) not in sys.path:sys.path.insert(0,str(root))
    from scripts.release_packages import ROOT_FILES,WEB_FILES,TREE_ROOTS
    found={}
    def add(path):
        if path.is_symlink() or not path.is_file():raise RuntimeError('Unsafe package input: '+str(path))
        found[str(path.relative_to(root))]=hashlib.sha256(path.read_bytes()).hexdigest()
    for name in sorted(ROOT_FILES|WEB_FILES):
        path=root/name
        if path.is_symlink():raise RuntimeError('Symlink package input: '+name)
        if path.exists():add(path)
    for prefix in TREE_ROOTS:
        if prefix=='apps/web/dist':continue  # Built only after final metadata freeze.
        tree=root/prefix
        if tree.is_symlink():raise RuntimeError('Symlink package tree: '+prefix)
        for directory,subdirs,names in os.walk(tree,followlinks=False):
            for name in subdirs+names:
                if (Path(directory)/name).is_symlink():raise RuntimeError('Symlink package tree member')
            subdirs[:]=[d for d in subdirs if d not in {'__pycache__','node_modules','.git','.pytest_cache'}]
            for name in names:
                if not name.endswith(('.pyc','.pyo','.tsbuildinfo')):add(Path(directory)/name)
    return found

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--attempt',default='candidate-1')
    a=parser.parse_args()
    if not a.attempt.replace('-','').replace('_','').isalnum():raise SystemExit('Unsafe attempt')
    out=ROOT/'docs/continuation/cont50/planning/final-source.json'
    destination=ROOT/'docs/continuation/cont50/evidence'/a.attempt/'frozen-source'
    original=ROOT/'docs/continuation/cont50/planning/RELEASE-v49-before-update.json'
    if not a.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','freeze':str(out),'snapshot':str(destination),'required_original_metadata':str(original)}));return
    if out.exists() or destination.exists():raise SystemExit('Existing freeze/snapshot retained; no overwrite or automatic retries')
    if original.is_symlink() or not original.is_file() or original.read_bytes()!=(ROOT/'RELEASE.json').read_bytes():raise SystemExit('Retained original v49 metadata must exist and match current RELEASE.json before freeze')
    meta=json.loads(original.read_text())
    if meta['version']!='0.49.0-rc.1' or (ROOT/'VERSION').read_text().strip()!='0.49.0-rc.1':raise SystemExit('Expected original v49 metadata')
    paths=[p for scope in SCOPE for p in sorted((ROOT/scope).rglob('*')) if p.is_file() and '__pycache__' not in str(p) and p.suffix in EXT]
    if any(p.is_symlink() for p in paths):raise SystemExit('Source symlinks forbidden')
    files={str(p.relative_to(ROOT)):sha(p) for p in paths}
    source_sha=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
    # Existing CONT50 stages (including failures) and every CONT49 artifact are
    # pinned before metadata mutation. Historical archived runtimes stay external.
    historical={str(p.relative_to(ROOT)):sha(p) for scope in ('docs/continuation/cont49','docs/continuation/cont50/evidence')
                for p in sorted((ROOT/scope).rglob('*')) if p.is_file() and '__pycache__' not in p.parts}
    harness={f'docs/continuation/cont50/evidence/{n}':sha(ROOT/'docs/continuation/cont50/evidence'/n) for n in HARNESSES}
    note=ROOT/'docs/releases/v0.50.0-rc.1.md'
    if not note.is_file():raise SystemExit('Final release notes required before freeze')
    meta.update(version='0.50.0-rc.1',generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        parent_git_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        source_sha256=source_sha,source_files=len(files),source_inventory=str(out.relative_to(ROOT)),
        release_notes=str(note.relative_to(ROOT)),prior_release_metadata=str(original.relative_to(ROOT)))
    meta['checks'].update(acceptance='docs/continuation/cont50/review/acceptance.md',
        backend_evidence=[f'docs/continuation/cont50/evidence/{a.attempt}/round-4/final-backend.json'],
        prior_release_history='docs/continuation/cont49/CHECKPOINT.md',retained_development_failures='docs/continuation/cont50/DEFECTS.md')
    # Preserve historical ledgers/migrations and scope declarations; add only
    # the new managed business contract. Dev bootstrap continues user_version0.
    meta['schema_package_scope']['business']={'read':[5,6],'write':6,'migration':'daily-page-ingestion-v1','development_bootstrap':'USER_VERSION_0_WITH_PERSISTENT_SCHEMA_MARKER'}
    meta['daily_page_ingestion_scope']={'modes':['SYNTHETIC_PAGED','MANUAL_FILE'],'source_qualification':'UNKNOWN',
        'real_provider_verified':False,'live_authorized':False,'windows_parquet_verified':False,
        'forward_observation_verified':False,'verification':'SEE_FINAL_ACCEPTANCE_EVIDENCE'}
    readme=ROOT/'README.md';old=readme.read_text()
    before='· v0.49.0-rc.1（候选验收状态见 [CONT49 检查点](docs/continuation/cont49/CHECKPOINT.md)）'
    after='· v0.50.0-rc.1（候选验收状态见 [CONT50 检查点](docs/continuation/cont50/CHECKPOINT.md)）'
    if old.count(before)!=1:raise SystemExit('README release header must match original exactly once')
    import shutil
    needed=sum(p.stat().st_size for p in paths)+2*1024**2
    if shutil.disk_usage('/workspace').free-needed<512*1024**2:raise SystemExit('Insufficient freeze snapshot room plus512MiB reserve')
    # All prerequisites checked before modifying current release metadata.
    (ROOT/'VERSION').write_text('0.50.0-rc.1\n')
    (ROOT/'RELEASE.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2)+'\n')
    readme.write_text(old.replace(before,after))
    for name in files:
        source=ROOT/name;dest=destination/name;dest.parent.mkdir(parents=True,exist_ok=True)
        raw=source.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=files[name]:raise SystemExit('Source changed mid-freeze; retain partial snapshot')
        with dest.open('xb') as f:f.write(raw)
    metadata=['VERSION','RELEASE.json','README.md','Plan.md','requirements.lock','apps/web/pnpm-lock.yaml',str(note.relative_to(ROOT)),str(original.relative_to(ROOT))]
    record={'files':files,'source_sha256':source_sha,'source_files':len(files),'frozen_at':meta['generated_at'],
        'metadata_files':{n:sha(ROOT/n) for n in metadata},'package_input_files':package_input_map(ROOT),'harness_files':harness,'historical_files':historical,
        'attempt':a.attempt,'scope':'CANDIDATE_FROZEN_NOT_ACCEPTED'}
    if any(sha(ROOT/n)!=h for n,h in {**files,**historical,**harness}.items()):raise SystemExit('Frozen evidence changed; preserve partial, do not retry')
    with out.open('x') as f:json.dump(record,f,indent=2);f.write('\n')
    print(json.dumps({'source_sha256':source_sha,'files':len(files),'status':'FROZEN_NOT_ACCEPTED'}))
if __name__=='__main__':main()
