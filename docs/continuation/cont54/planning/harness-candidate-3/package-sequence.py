"""Run the reviewed frozen package argv lists once; no implicit downloads or backups."""
import argparse,subprocess,os
from common import *
def main():
    p=argparse.ArgumentParser();p.add_argument('--freeze',type=Path,required=True);a=p.parse_args()
    f=verify_freeze(a.freeze)
    for number,command in enumerate(f['package_commands'],1):
        budget_capacity(f['budget']);verify_freeze(a.freeze)
        print(json.dumps({'package_step':number,'command':command}),flush=True)
        result=subprocess.run(command,cwd=ROOT,env=os.environ.copy(),check=False)
        if result.returncode:raise SystemExit(result.returncode)
        verify_freeze(a.freeze)
if __name__=='__main__':main()
