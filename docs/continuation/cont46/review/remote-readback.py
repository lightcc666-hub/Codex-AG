import subprocess,json,hashlib,datetime,sys
from pathlib import Path
root=Path('/workspace/Codex-AG')
def git(*args):return subprocess.check_output(['git',*args],cwd=root)
commit=git('rev-parse','HEAD').decode().strip()
refs={line.split()[1]:line.split()[0] for line in git('ls-remote','origin','refs/heads/main','refs/heads/versions/v0.46.0-rc.1').decode().splitlines()}
assert set(refs)=={'refs/heads/main','refs/heads/versions/v0.46.0-rc.1'} and set(refs.values())=={commit},refs
git('fetch','origin','main','versions/v0.46.0-rc.1')
source=json.loads((root/'docs/continuation/cont46/planning/final-source.json').read_text())
package=json.loads((root/'docs/continuation/cont46/evidence/candidate-2/round-4/package/package-inspection.json').read_text())
files=set(source['files'])|{r['path'] for r in package['manifest']['file_manifest']}|{'docs/releases/v0.46.0-rc.1.md','docs/requirements-audit.json','docs/requirements-audit.csv','docs/PROJECT-DELIVERY-PLAN.md'}
files.update(git('ls-files','docs/continuation/cont46').decode().splitlines())
verified={}
for name in sorted(files):
 local=hashlib.sha256((root/name).read_bytes()).hexdigest()
 remote=hashlib.sha256(git('show',commit+':'+name)).hexdigest()
 assert local==remote,name
 if name in source['files']:assert remote==source['files'][name],name
 verified[name]=remote
result={'status':'PASS','observed_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'commit':commit,'remote_refs':refs,'source_sha256':source['source_sha256'],'source_files_verified':len(source['files']),'package_payload_files_verified':len(package['manifest']['file_manifest']),'total_unique_files_verified':len(verified),'files':verified,'remote_readback_method':'git ls-remote then fetch and git show each exact remote commit blob SHA256','live_enabled':False}
Path(sys.argv[1]).write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k!='files'},ensure_ascii=False))
