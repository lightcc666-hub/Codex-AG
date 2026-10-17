"""Freeze current inputs; only --execute writes a new immutable record."""
import argparse,subprocess,fcntl
from common import *
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--budget',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--attempt',required=True);p.add_argument('--metadata',action='append',default=[]);p.add_argument('--execute',action='store_true');a=p.parse_args()
    output=a.output.resolve()
    if not a.attempt or '/' in a.attempt or '..' in a.attempt: p.error('Unsafe attempt')
    if not output.is_relative_to(ROOT/'docs/continuation/cont52/planning'):p.error('Freeze must be CONT52 planning')
    budget_path=a.budget.resolve();budget=load_budget(budget_path);budget_name=str(budget_path.relative_to(ROOT))
    budget_capacity(budget)
    files=source_map();package=package_map();harness=harness_map()
    names=['VERSION','RELEASE.json','README.md','Plan.md','requirements.lock','apps/web/pnpm-lock.yaml',budget_name,*a.metadata]
    for n in names:
        if not (ROOT/n).resolve().is_relative_to(ROOT):p.error('Metadata escapes repository')
    metadata={n:sha(ROOT/n) for n in names}
    record={'status':'FROZEN_NOT_ACCEPTED','created_at':stamp(),'attempt':a.attempt,'source_sha256':digest(files),'source_files':len(files),'files':files,'package_input_files':package,'harness_files':harness,'metadata_files':metadata,'code_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'workspace_free_at_freeze':budget_capacity(budget)['/workspace'],'budget_bytes':budget['total_budget_bytes'],'budget_file':budget_name,'budget_sha256':sha(budget_path),'budget':budget,'old_environment_accessed':False}
    if a.execute:
        lock=open('/workspace/cont52-verification.lock','a+')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if output.exists():raise RuntimeError('Freeze receipt exists; preserve it')
        release=json.loads((ROOT/'RELEASE.json').read_text())
        if release.get('source_sha256')!=record['source_sha256'] or release.get('source_files')!=len(files):raise RuntimeError('Prepare final RELEASE source identity before freezing')
        if release.get('version')!=(ROOT/'VERSION').read_text().strip():raise RuntimeError('VERSION/RELEASE mismatch')
        if files!=source_map() or package!=package_map() or harness!=harness_map():raise RuntimeError('Inputs changed during freeze')
        destination=ROOT/'docs/continuation/cont52/evidence'/a.attempt/'frozen-source'
        if destination.exists():raise RuntimeError('Frozen source exists; retain partial and inspect')
        inputs={**files,**package,**harness,**metadata}
        if budget_capacity(budget)['/workspace']<sum((ROOT/n).stat().st_size for n in inputs)+budget['workspace_reserve_bytes']:raise RuntimeError('Insufficient frozen copy budget')
        destination.mkdir(parents=True)
        for name,expected in inputs.items():
            budget_capacity(budget)
            target=destination/name;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(ROOT/name,target)
            if sha(target)!=expected or sha(ROOT/name)!=expected:raise RuntimeError('Changed freeze input; preserve partial copy')
        if files!=source_map() or package!=package_map() or harness!=harness_map():raise RuntimeError('Inputs changed during snapshot')
        record['snapshot']={'root':str(destination.relative_to(ROOT)),'files':inputs,'scope':'Inventoried product, tests, package inputs, harness and explicit metadata only; no historical runtime copies'}
        write_new(output,record)
    print(json.dumps({'status':record['status'] if a.execute else 'PLAN_NOT_RUN','output':str(output),'source_sha256':record['source_sha256'],'source_files':len(files)}))
if __name__=='__main__':main()
