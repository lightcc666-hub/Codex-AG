"""Record actual bounded verification commands, inputs and exit codes."""
import argparse,datetime,hashlib,json,os,platform,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.check_evidence import safe_path,input_version

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    p=argparse.ArgumentParser();p.add_argument('--round',type=int,choices=range(1,6),required=True);p.add_argument('--label',default='');p.add_argument('--output-dir',default='docs/evidence');p.add_argument('--data-input',action='append',default=[]);p.add_argument('command',nargs=argparse.REMAINDER);a=p.parse_args()
    command=a.command
    if command and command[0]=='--':command=command[1:]
    if not command:raise SystemExit('需要实际命令')
    target=ROOT/a.output_dir/f'round-{a.round}';target.mkdir(parents=True,exist_ok=True)
    files={str(path.relative_to(ROOT)):sha(path) for base in ('apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts') for path in sorted((ROOT/base).rglob('*')) if path.is_file() and '__pycache__' not in str(path) and path.suffix in ('.py','.ts','.tsx','.css','.cjs','.mjs','.json')}
    dependency_locks={str(p.relative_to(ROOT)):sha(p) for p in (ROOT/'requirements.lock',ROOT/'apps/web/pnpm-lock.yaml') if p.exists()}
    data_inputs={name:sha(safe_path(ROOT,name)) for name in a.data_input}
    data_version=input_version(files,data_inputs)
    started=datetime.datetime.now(datetime.timezone.utc).isoformat();clock=time.monotonic()
    result=subprocess.run(command,cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    finished=datetime.datetime.now(datetime.timezone.utc).isoformat()
    logname=(a.label or 'run')+'.log';(target/logname).write_text(result.stdout,encoding='utf-8')
    try:commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,stderr=subprocess.DEVNULL,text=True).strip()
    except Exception:commit=None
    record={'schema_version':2,'source_scope':['apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts'],'source_extensions':['.py','.ts','.tsx','.css','.cjs','.mjs','.json'],'round_id':a.round,'label':a.label,'command':command,'started_at':started,'finished_at':finished,'elapsed_seconds':round(time.monotonic()-clock,3),'exit_code':result.returncode,'environment':{'os':platform.platform(),'python':platform.python_version()},'code_commit':commit,'source_sha256':hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest(),'files':files,'dependency_locks':dependency_locks,'data_version':data_version,'data_inputs':data_inputs,'data_version_scope':'repository-defined fixtures plus explicitly declared local input files; external unlisted data not versioned','data_scope':'synthetic fixtures and manual imports; no real market/broker/LLM verification','log':logname,'log_sha256':sha(target/logname),'reviewer':None,'review_note':'Command execution is not independent review; see separate review evidence.'}
    (target/((a.label or 'run')+'.json')).write_text(json.dumps(record,ensure_ascii=False,indent=2))
    print(result.stdout,end='');print(f'round={a.round} exit={result.returncode} elapsed={record["elapsed_seconds"]}s')
    raise SystemExit(result.returncode)
if __name__=='__main__':main()
