import hashlib,json,os,subprocess,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[4];dest=Path('/workspace/cont18-isolated-restore')
source=json.loads((root/'docs/continuation/cont18/planning/final-source.json').read_text())
assert all(hashlib.sha256((dest/f).read_bytes()).hexdigest()==h for f,h in source['files'].items())
env={**os.environ,'ASHARE_VAR_DIR':tempfile.mkdtemp(prefix='cont18-isolated-runtime-')}
files=['tests/test_cont18_integration.py','tests/test_cont18_independent.py','tests/test_research_stress.py','tests/test_research_governance.py']
cmd=[str(dest/'.venv/bin/python'),'-m','pytest','-q',*files,'--junitxml='+str(root/'docs/continuation/cont18/evidence/round-4/isolated-replay.xml')]
print(json.dumps({'cwd':str(dest),'source_sha256':source['source_sha256'],'source_files':len(source['files']),'interpreter':'prior CONT17 clean-install dependencies, not a new installation','runtime':'new empty temporary directory','command':cmd}),flush=True)
raise SystemExit(subprocess.call(cmd,cwd=dest,env=env))
