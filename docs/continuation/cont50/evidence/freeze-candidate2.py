"""Explicit CONT50 final candidate freeze; default PLAN, no tests or deletion."""
from pathlib import Path
import argparse,datetime,hashlib,json,subprocess
ROOT=Path(__file__).resolve().parents[4]
SCOPE=('apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts')
EXT={'.py','.ts','.tsx','.css','.cjs','.mjs','.json'}
HARNESSES=('final-runner-candidate2.py','package-exercise-candidate2.py','prepare-final-package-inputs-candidate2.py','export-current-package-inputs-candidate2.py','freeze-candidate2.py')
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
def preserved_candidate1():
    old_path=ROOT/'docs/continuation/cont50/planning/final-source.json'
    if sha(old_path)!='6288f48f09ef947cce767f26082a51939824dcf5681729d39b5b118e53922d1b':raise SystemExit('Original candidate1 freeze changed')
    old=json.loads(old_path.read_text());base=ROOT/'docs/continuation/cont50/evidence/candidate-1'
    protected={str(old_path.relative_to(ROOT)):sha(old_path)}
    mapping={}
    # Resolve each old logical input to an exact retained byte copy, never to
    # modified current product files. Prefer the original source snapshot.
    expected={}
    for group in ('files','metadata_files','package_input_files'):
        for name,h in old[group].items():
            if name in expected and expected[name]!=h:raise SystemExit('Conflicting candidate1 input identity')
            expected[name]=h
    for name,h in expected.items():
        candidates=[base/'frozen-source'/name,base/'frozen-metadata'/name]
        copies=[p for p in candidates if p.is_file() and not p.is_symlink() and sha(p)==h]
        if not copies:raise SystemExit('Missing exact retained candidate1 input: '+name)
        saved=copies[0];mapping[name]=str(saved.relative_to(ROOT));protected[mapping[name]]=h
    for group in ('harness_files','historical_files'):
        for name,h in old[group].items():
            path=ROOT/name
            if path.is_symlink() or not path.is_file() or sha(path)!=h:raise SystemExit('Old immutable evidence changed: '+name)
            protected[name]=h
    receipt=base/'round-4/final-dist.json';dist=json.loads(receipt.read_text())
    if dist['source_sha256']!=old['source_sha256'] or dist['status']!='PASS':raise SystemExit('Old build identity invalid')
    retained_dist={}
    for path in (base/'frozen-dist').rglob('*'):
        if path.is_symlink():raise SystemExit('Unsafe old dist snapshot')
        if path.is_file():retained_dist[str(path.relative_to(base/'frozen-dist'))]={'size':path.stat().st_size,'sha256':sha(path)}
    if retained_dist!=dist['files']:raise SystemExit('Old dist snapshot differs in bytes or inventory')
    for name,row in retained_dist.items():protected[str((base/'frozen-dist'/name).relative_to(ROOT))]=row['sha256']
    protected[str(receipt.relative_to(ROOT))]=sha(receipt)
    return old,protected,mapping

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute',action='store_true')
    a=parser.parse_args();attempt='candidate-2'
    out=ROOT/'docs/continuation/cont50/planning/final-source-candidate2.json'
    destination=ROOT/'docs/continuation/cont50/evidence/candidate-2/frozen-source'
    preservation=ROOT/'docs/continuation/cont50/planning/candidate-1-preservation-candidate2.json'
    original=ROOT/'docs/continuation/cont50/evidence/candidate-1/frozen-metadata/RELEASE.json'
    if not a.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','freeze':str(out),'snapshot':str(destination),'required_original_metadata':str(original),'prior_candidate_preservation':str(preservation)}));return
    if out.exists() or destination.exists() or preservation.exists():raise SystemExit('Candidate2 destination exists; retain all partial evidence, no retries')
    old,protected,mapping=preserved_candidate1()
    if sha(original)!='a15663767c75b7f4b99759f07f61526c3bf3d723ca4af4662cbb81b444a9cbb4' or original.read_bytes()!=(ROOT/'RELEASE.json').read_bytes():raise SystemExit('Current metadata must still match retained candidate1')
    meta=json.loads(original.read_text())
    prior_release='docs/continuation/cont50/planning/RELEASE-v49-before-update.json'
    if meta['version']!='0.50.0-rc.1' or meta['prior_release_metadata']!=prior_release or (ROOT/'VERSION').read_text().strip()!='0.50.0-rc.1':raise SystemExit('Candidate1 or previous release semantics changed')
    paths=[p for scope in SCOPE for p in sorted((ROOT/scope).rglob('*')) if p.is_file() and '__pycache__' not in str(p) and p.suffix in EXT]
    if any(p.is_symlink() for p in paths):raise SystemExit('Source symlinks forbidden')
    files={str(p.relative_to(ROOT)):sha(p) for p in paths}
    source_sha=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
    if len(files)!=458 or source_sha!='4248105afc544a5206436634089ee594e9f03a906189c6d06d0191a1e4eefa29':raise SystemExit('Source differs from reviewed WAITING repair; review before freezing')
    historical=dict(protected)
    for scope in ('docs/continuation/cont49','docs/continuation/cont50/evidence'):
        for p in sorted((ROOT/scope).rglob('*')):
            if not p.is_file() or '__pycache__' in p.parts:continue
            if p.is_symlink():raise SystemExit('Unsafe retained evidence')
            name=str(p.relative_to(ROOT));h=sha(p)
            if name in historical and historical[name]!=h:raise SystemExit('Retained historical hash conflict')
            historical[name]=h
    harness={f'docs/continuation/cont50/evidence/{n}':sha(ROOT/'docs/continuation/cont50/evidence'/n) for n in HARNESSES}
    external={
        '/workspace/cont50-runtime-retention/candidate1-backend/runtime.tar.zst':'faf251791d8c146d0cac4b3eb1649a62273c0f3d9470ff301954fb5f684f7b67',
        '/workspace/cont50-runtime-retention/candidate1-backend/source-manifest.jsonl':'dd9670c5b2177a3ebc2dee5f31a2d804dcc8fa957e65a42da09e53d6a467033f'}
    for name,h in external.items():
        path=Path(name)
        if path.is_symlink() or not path.is_file() or sha(path)!=h:raise SystemExit('Candidate1 runtime preservation bytes changed')
    receipt=Path('/workspace/cont50-runtime-retention/candidate1-backend/verification.json')
    verification=json.loads(receipt.read_text())
    if verification.get('status')!='PASSED_PRESERVATION' or verification.get('persistent_archive_sha256')!=external[str(receipt.with_name('runtime.tar.zst'))]:raise SystemExit('Candidate1 preservation not complete')
    external[str(receipt)]=sha(receipt)
    note=ROOT/'docs/releases/v0.50.0-rc.1.md'
    if not note.is_file():raise SystemExit('Final release notes required')
    header='· v0.50.0-rc.1（候选验收状态见 [CONT50 检查点](docs/continuation/cont50/CHECKPOINT.md)）'
    if (ROOT/'README.md').read_text().count(header)!=1:raise SystemExit('README v50 header missing')
    import shutil
    needed=sum(p.stat().st_size for p in paths)+4*1024**2
    if shutil.disk_usage('/workspace').free-needed<1.25*1024**3 or shutil.disk_usage('/tmp').free<6.75*1024**3:raise SystemExit('Candidate2 preparation must leave original workspace1.25GiB/tmp6.75GiB budget; nothing frozen')
    # Copy candidate2 source before mutable metadata, with exclusive output.
    for name in files:
        source=ROOT/name;dest=destination/name;dest.parent.mkdir(parents=True,exist_ok=True)
        raw=source.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=files[name]:raise SystemExit('Source changed; retain partial candidate2')
        with dest.open('xb') as stream:stream.write(raw)
    preserved={'status':'VERIFIED_RETAINED_INPUT_BYTES','candidate':'candidate-1','source_sha256':old['source_sha256'],
        'original_freeze_sha256':sha(ROOT/'docs/continuation/cont50/planning/final-source.json'),
        'logical_input_to_retained_copy':mapping,'files':protected,'external_files':external,
        'scope':'FILE_EVIDENCE_NOT_FULL_RUNTIME_RESTART_OR_OFFSITE_BACKUP'}
    with preservation.open('x') as stream:json.dump(preserved,stream,indent=2);stream.write('\n')
    historical[str(preservation.relative_to(ROOT))]=sha(preservation)
    meta.update(generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        parent_git_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        source_sha256=source_sha,source_files=len(files),source_inventory=str(out.relative_to(ROOT)),
        candidate_id=attempt,prior_candidate_metadata=str(original.relative_to(ROOT)))
    # prior_release_metadata remains v49; prior_candidate is a separate identity.
    meta['checks'].update(acceptance='docs/continuation/cont50/review/acceptance-candidate2.md',
        backend_evidence=['docs/continuation/cont50/evidence/candidate-2/round-4/final-backend.json'])
    (ROOT/'RELEASE.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2)+'\n')
    metadata=['VERSION','RELEASE.json','README.md','Plan.md','requirements.lock','apps/web/pnpm-lock.yaml',str(note.relative_to(ROOT)),prior_release,str(original.relative_to(ROOT))]
    record={'files':files,'source_sha256':source_sha,'source_files':len(files),'frozen_at':meta['generated_at'],
        'metadata_files':{n:sha(ROOT/n) for n in metadata},'package_input_files':package_input_map(ROOT),
        'harness_files':harness,'historical_files':historical,'external_preserved_files':external,
        'attempt':attempt,'scope':'CANDIDATE_FROZEN_NOT_ACCEPTED'}
    if any(sha(ROOT/n)!=h for n,h in {**files,**historical,**harness}.items()) or any(sha(Path(n))!=h for n,h in external.items()):raise SystemExit('Freeze inputs changed; retain partial candidate2')
    with out.open('x') as stream:json.dump(record,stream,indent=2);stream.write('\n')
    print(json.dumps({'source_sha256':source_sha,'files':len(files),'status':'FROZEN_NOT_ACCEPTED','attempt':attempt}))
if __name__=='__main__':main()
