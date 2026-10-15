"""Read published private refs and compare exact Git blobs with delivered bytes.
Run only after the authorized push. No push, checkout, reset, deletion or service.
"""
import datetime,hashlib,json,subprocess,sys
from pathlib import Path
ROOT=Path('/workspace/Codex-AG')
def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT)
def main():
    output=Path(sys.argv[1])
    if output.exists():raise SystemExit('Receipt already exists; preserve it')
    head=git('rev-parse','HEAD').decode().strip()
    names=['refs/heads/main','refs/heads/versions/v0.47.0-rc.1']
    refs={line.split()[1]:line.split()[0] for line in git('ls-remote','origin',*names).decode().splitlines()}
    assert set(refs)==set(names) and set(refs.values())=={head},refs
    git('fetch','origin','main','versions/v0.47.0-rc.1')
    assert git('rev-parse','origin/main').decode().strip()==head
    assert git('rev-parse','origin/versions/v0.47.0-rc.1').decode().strip()==head
    freeze=json.loads((ROOT/'docs/continuation/cont47/planning/final-source-candidate2-resumed.json').read_text())
    inspection=json.loads((ROOT/'docs/continuation/cont47/evidence/candidate-2-resumed-package2/round-4/package/package-inspection.json').read_text())
    paths=set(freeze['files'])|set(freeze['root_payload'])|{r['path'] for r in inspection['manifest']['file_manifest']}
    paths.update(git('ls-files','docs/continuation/cont47').decode().splitlines())
    paths.update({'docs/releases/v0.47.0-rc.1.md','docs/requirements-audit.json','docs/requirements-audit.csv','docs/PROJECT-DELIVERY-PLAN.md'})
    verified={}
    for name in sorted(paths):
        expected=hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
        actual=hashlib.sha256(git('show',head+':'+name)).hexdigest()
        assert expected==actual,name
        if name in freeze['files']:assert actual==freeze['files'][name],name
        verified[name]=actual
    receipt={'status':'PASS','observed_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'commit':head,'remote_refs':refs,'source_sha256':freeze['source_sha256'],'source_files_verified':len(freeze['files']),'package_payload_files_verified':len(inspection['manifest']['file_manifest']),'total_unique_files_verified':len(verified),'files':verified,'remote_readback_method':'git ls-remote; fetch; exact remote commit blobs SHA256 vs current frozen deliverables','live_enabled':False,'whole_prd_complete':False}
    with output.open('x') as f:json.dump(receipt,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps({k:v for k,v in receipt.items() if k!='files'},ensure_ascii=False))
if __name__=='__main__':main()
