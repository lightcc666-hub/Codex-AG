import hashlib,json,os,subprocess,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[4];dest=Path('/workspace/cont19-isolated-restore')
source=json.loads((root/'docs/continuation/cont19/planning/final-source.json').read_text())
assert all(hashlib.sha256((dest/f).read_bytes()).hexdigest()==h for f,h in source['files'].items())
env={**os.environ,'ASHARE_VAR_DIR':tempfile.mkdtemp(prefix='cont19-isolated-runtime-')}
files=['tests/test_cont19_integration.py','tests/test_cont19_independent.py','tests/test_research_gate.py','tests/test_research_training_replay.py']
cmd=[str(dest/'.venv/bin/python'),'-m','pytest','-q',*files,'--junitxml='+str(root/'docs/continuation/cont19/evidence/round-4/isolated-replay.xml')]
print(json.dumps({'cwd':str(dest),'source_sha256':source['source_sha256'],'source_files':len(source['files']),'interpreter':'prior CONT17 clean-install dependencies, not a new installation','runtime':'new empty temporary directory','command':cmd}),flush=True)
raise SystemExit(subprocess.call(cmd,cwd=dest,env=env))
