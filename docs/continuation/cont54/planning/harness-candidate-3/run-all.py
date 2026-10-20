"""Sequential full final acceptance, no retries and no implicit resume."""
import argparse,subprocess
from common import *
def main():
    p=argparse.ArgumentParser();p.add_argument('--freeze',type=Path,required=True);p.add_argument('--execute',action='store_true');a=p.parse_args()
    f=verify_freeze(a.freeze)
    evidence=ROOT/'docs/continuation/cont54/evidence'/f['attempt']/'round-4'
    if any((evidence/('final-'+phase+'-coordinator.json')).exists() for phase in PHASES):raise ValueError('Prior final phase exists; inspect receipts and run only pending phases explicitly')
    for phase in PHASES:
        command=[str(PY),str(HARNESS/'runner.py'),phase,'--freeze',str(a.freeze.resolve())]
        if a.execute:command.append('--execute')
        print(json.dumps({'phase':phase,'command':command}),flush=True)
        result=subprocess.run(command,cwd=ROOT,check=False)
        if result.returncode:raise SystemExit(result.returncode)
if __name__=='__main__':main()
