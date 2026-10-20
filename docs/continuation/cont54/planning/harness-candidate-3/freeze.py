"""Freeze inventories only. No source snapshots, backups, archives or restoration."""
import argparse,fcntl,subprocess
from common import *

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--attempt',required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--metadata',action='append',default=[])
    p.add_argument('--external-inputs',type=Path,required=True)
    p.add_argument('--package-commands',type=Path,required=True)
    p.add_argument('--execute',action='store_true');a=p.parse_args()
    if a.attempt!='candidate-3':raise ValueError('Only approved candidate-3 may freeze')
    output=a.output.resolve()
    if not output.is_relative_to(ROOT/'docs/continuation/cont54/planning'):raise ValueError('Freeze must be CONT54 planning')
    b=load_budget();budget_capacity(b)
    commands_name=str(a.package_commands.absolute().relative_to(ROOT))
    metadata_hash(commands_name)
    commands=json.loads(a.package_commands.read_text())
    if not isinstance(commands,list) or not commands or any(not isinstance(c,list) or not c or any(not isinstance(x,str) or not x for x in c) for c in commands):raise ValueError('Package commands must be nonempty argv lists')
    from external_inputs import verify as verify_external
    external_path=a.external_inputs.absolute();external_name=str(external_path.relative_to(ROOT))
    external=verify_external(external_path)
    names=['VERSION','RELEASE.json','README.md','Plan.md','requirements.lock','apps/web/pnpm-lock.yaml',str(BUDGET_PATH.relative_to(ROOT)),*a.metadata]
    names.extend(n for n,v in external['observations'].items() if v['state']=='FILE')
    names.extend([external_name,commands_name])
    names.extend(str(p.relative_to(ROOT)) for p in walk(ROOT/'tests') if p.suffix not in EXT)
    names.extend(n for n in ('pytest.ini','pyproject.toml','conftest.py') if (ROOT/n).is_file())
    files=source_map();package=package_map();harness=harness_map();metadata={n:metadata_hash(n) for n in names}
    record={'approval_sha256':verify_approval(),'status':'FROZEN_NOT_ACCEPTED','created_at':stamp(),'attempt':a.attempt,'source_sha256':digest(files),'source_files':len(files),'files':files,'package_input_files':package,'harness_files':harness,'metadata_files':metadata,'code_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'budget_file':str(BUDGET_PATH.relative_to(ROOT)),'budget_sha256':metadata[str(BUDGET_PATH.relative_to(ROOT))],'budget':b,'package_commands':commands,'external_inputs_manifest':external_name,'external_inputs_sha256':metadata[external_name],'snapshot_policy':'HASH_INVENTORY_ONLY_NO_COPY'}
    if a.execute:
        with open('/workspace/cont54-verification.lock','a+') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if metadata!={n:metadata_hash(n) for n in names}:raise ValueError('Metadata changed before freezing')
            release=json.loads((ROOT/'RELEASE.json').read_text())
            if release.get('source_sha256')!=record['source_sha256'] or release.get('source_files')!=len(files):raise ValueError('Prepare release source identity first')
            if release.get('version')!=(ROOT/'VERSION').read_text().strip():raise ValueError('Release version differs')
            if files!=source_map() or package!=package_map() or harness!=harness_map() or metadata!={n:metadata_hash(n) for n in names}:raise ValueError('Inputs changed during freezing')
            verify_external(external_path)
            write_new(output,record)
    print(json.dumps({'status':record['status'] if a.execute else 'PLAN_NOT_RUN','output':str(output),'source_sha256':record['source_sha256']}))
if __name__=='__main__':main()
