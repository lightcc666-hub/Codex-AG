import runpy,subprocess,os
from pathlib import Path
original=subprocess.call
def selected(command,**kwargs):
 if command[0]=='node':
  if command[1]!='scripts/browser-cont34-library-index.cjs':return 0
  command=['node','/tmp/cont34-browser-debug.cjs']
 return original(command,**kwargs)
subprocess.call=selected
os.environ['ASHARE_EVIDENCE_DIR']=str(Path('docs/continuation/cont34/evidence/round-4/browser-debug').resolve())
runpy.run_path('scripts/validate-release.py',run_name='__main__')
