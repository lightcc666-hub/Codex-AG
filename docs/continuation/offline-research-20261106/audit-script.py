import os,sys,runpy
from pathlib import Path
sys.dont_write_bytecode=True
folder=Path('/tmp/review-offline-cli');root=Path('/workspace/Codex-AG-action-pit')
def audit(event,args):
 if event.startswith(('sqlite3.connect','socket.','os.system','os.posix_spawn')):raise AssertionError('FORBIDDEN '+event)
 if event=='subprocess.Popen':
  if args[1]!=['git','-C',str(root),'rev-parse','HEAD']:raise AssertionError('FORBIDDEN PROCESS')
 if event=='open':
  path=str(args[0]);mode=args[1]
  if 'auth_tokens' in path or path.endswith('.sqlite'):raise AssertionError('CREDENTIAL_DB_READ')
  if not isinstance(args[0],int) and isinstance(mode,str) and any(c in mode for c in 'wax+') and not path.startswith(str(folder)):raise AssertionError('WRITE_OUTSIDE_REPORT')
sys.addaudithook(audit)
sys.argv=[str(root/'scripts/offline-research.py')]
for flag in ('sample','reference','license-evidence','declaration','config'):sys.argv+=['--'+flag,str(folder/flag)]
sys.argv+=['--output',str(folder/'report.json'),'--confirm-self-authored-research']
try:runpy.run_path(sys.argv[0],run_name='__main__')
except SystemExit as e:assert e.code==0,e.code
assert not Path(os.environ['ASHARE_VAR_DIR']).exists()
assert len(list(folder.iterdir()))==6
print('AUDIT PASS: report only; no DB, credentials, network or service process; read-only git identity subprocess allowed')
