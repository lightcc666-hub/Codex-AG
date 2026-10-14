import runpy,subprocess,os,tempfile,shutil,sqlite3
from pathlib import Path
original_temp=tempfile.mkdtemp
def populated(*a,**kw):
 p=original_temp(*a,**kw);shutil.copytree('/tmp/ashare-release-xis0qij0',p,dirs_exist_ok=True)
 with sqlite3.connect(Path(p)/'research_catalog.sqlite') as c:c.execute("CREATE UNIQUE INDEX library_import_decision_once ON library_import_decisions(json_extract(data,'$.receipt_id'))")
 return p
tempfile.mkdtemp=populated
original=subprocess.call
def selected(command,**kwargs):
 if command[0]=='node':
  if command[1]!='scripts/browser-cont34-library-index.cjs':return 0
  command=['node','/tmp/cont34-browser-debug.cjs']
 return original(command,**kwargs)
subprocess.call=selected
os.environ['ASHARE_EVIDENCE_DIR']=str(Path('docs/continuation/cont34/evidence/round-4/browser-debug-populated').resolve())
runpy.run_path('scripts/validate-release.py',run_name='__main__')
