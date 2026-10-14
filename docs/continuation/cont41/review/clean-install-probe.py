#!/usr/bin/env python3
"""Run only after parent freezes source. No services, credentials, or repository edits.
Usage: existing .venv/bin/python THIS --source-manifest FINAL_SOURCE --output EVIDENCE_DIR
"""
import argparse, hashlib, json, os, platform, shutil, subprocess, sys, tempfile, time
from pathlib import Path
import psutil

ROOT = Path(__file__).resolve().parents[4]

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def write(path, value): path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')
def optional(path):
    try: return Path(path).read_text().strip()
    except OSError: return None

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--source-manifest',type=Path,required=True); parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(); out=args.output.resolve(); out.mkdir(parents=True,exist_ok=False)
    frozen=json.loads(args.source_manifest.read_text()); files=frozen['files']
    assert all(sha(ROOT/p)==digest for p,digest in files.items()), 'source does not match freeze'
    assert hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()==frozen['source_sha256']
    scratch=Path(tempfile.mkdtemp(prefix='cont41-clean-install-',dir='/workspace'))
    checkout=scratch/'checkout'; checkout.mkdir()
    child_env=dict(os.environ, COREPACK_HOME=str(scratch/'corepack-cache'), XDG_CACHE_HOME=str(scratch/'xdg-cache'))
    cache_keys=('COREPACK_HOME','XDG_CACHE_HOME','XDG_DATA_HOME','XDG_CONFIG_HOME','XDG_STATE_HOME','PNPM_HOME','npm_config_cache','npm_config_store_dir')
    for key in cache_keys:
        child_env[key]=str(scratch/key.lower()); Path(child_env[key]).mkdir()
    tracked=subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode().split('\0')
    paths=set(files)
    for name in tracked:
        p=Path(name)
        if name and (p.parts[0] in ('apps','services','packages','scripts','tests','config') or len(p.parts)==1):
            if (ROOT/p).is_file() and not any(v in p.parts for v in ('node_modules','.venv','var','.git','__pycache__')): paths.add(name)
    copied={}
    for name in sorted(paths):
        src=ROOT/name; dst=checkout/name; dst.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(src,dst); copied[name]=sha(dst)
    assert not (checkout/'.venv').exists() and not (checkout/'apps/web/node_modules').exists()
    hardware={'platform':platform.platform(),'architecture':platform.machine(),'python':platform.python_version(),
        'cpu_count':os.cpu_count(),'cpu_model':next((v.split(':',1)[1].strip() for v in Path('/proc/cpuinfo').read_text().splitlines() if v.startswith('model name')),None),
        'host_memory_bytes':psutil.virtual_memory().total,'host_memory_available_bytes':psutil.virtual_memory().available,'disk_before':dict(zip(('total','used','free'),shutil.disk_usage(scratch))),
        'cgroup_memory_max':optional('/sys/fs/cgroup/memory.max'),'cgroup_cpu_max':optional('/sys/fs/cgroup/cpu.max'),
        'cgroup_memory_peak_before':optional('/sys/fs/cgroup/memory.peak'),
        'scope':'Explicit Linux substitute environment on same host; no Windows or broker SDK qualification',
        'cache_environment':{k:child_env[k] for k in cache_keys},
        'dependency_origin':'Unmodified repository requirements.lock and frozen pnpm lock; existing pip/corepack/pnpm download caches permitted, no reused venv/node_modules. Install logs disclose cache hits and registry.',
        'resource_limits':'Linux wait4 ru_maxrss is OS-accounted max child RSS in KiB, not simultaneous tree sum. Tree RSS sampled every 50ms is observed lower bound and may double-count shared pages. Shared cgroup peaks are context only.'}
    hardware['runtime_versions']={}
    for name,command in [('node',['node','--version']),('pnpm',['corepack','pnpm','--version'])]:
        version=subprocess.run(command,cwd=checkout,env=child_env,capture_output=True,text=True)
        hardware['runtime_versions'][name]={'command':command,'exit_code':version.returncode,'stdout':version.stdout.strip(),'stderr':version.stderr.strip()}
    write(out/'preinstall.json',{'source_sha256':frozen['source_sha256'],'manifest_sha256':sha(args.source_manifest),'directory':str(checkout),'files':copied,'hardware':hardware})
    timer=scratch/'timed-run.py'
    timer.write_text("import json,os,subprocess,sys\nfrom pathlib import Path\np=subprocess.Popen(sys.argv[2:])\n_,status,usage=os.wait4(p.pid,0)\np.returncode=os.waitstatus_to_exitcode(status)\nPath(sys.argv[1]).write_text(json.dumps({'ru_maxrss_kib':usage.ru_maxrss,'user_seconds':usage.ru_utime,'system_seconds':usage.ru_stime,'major_page_faults':usage.ru_majflt,'exit_code':p.returncode}))\nsys.exit(p.returncode)\n")
    results=[]
    def run(label, command):
        log=out/(label+'.log'); resource_log=out/(label+'-resource.txt'); start=time.monotonic(); peak=0; samples=0
        with log.open('w') as stream:
            proc=subprocess.Popen([sys.executable,str(timer),str(resource_log),*command],cwd=checkout,env=child_env,stdout=stream,stderr=subprocess.STDOUT)
            while proc.poll() is None:
                try:
                    tree=[psutil.Process(proc.pid)]; tree+=tree[0].children(recursive=True)
                    rss=0
                    for child in tree:
                        try: rss+=child.memory_info().rss
                        except (psutil.NoSuchProcess,psutil.AccessDenied): pass
                    peak=max(peak,rss); samples+=1
                except psutil.NoSuchProcess: pass
                time.sleep(.05)
        record={'label':label,'command':command,'cwd':str(checkout),'exit_code':proc.returncode,'elapsed_seconds':time.monotonic()-start,
                'observed_tree_rss_max_bytes':peak,'sample_count':samples,'sample_interval_seconds':.05,
                'log_sha256':sha(log),'os_resource_log_sha256':sha(resource_log)}
        results.append(record); write(out/'commands.json',results)
        assert proc.returncode==0, f'{label} failed; logs retained'
    run('install',['bash','scripts/install.sh'])
    assert 'include-system-site-packages = false' in (checkout/'.venv/pyvenv.cfg').read_text()
    run('imports',[str(checkout/'.venv/bin/python'),'-c',
        "import sys,fastapi,numpy,pyarrow,pydantic,sqlite3; from apps.api import portfolio_evaluation,research_metrics,comparison_evaluation; assert sys.prefix != sys.base_prefix; print({'executable':sys.executable,'prefix':sys.prefix,'imports':'PASS'})"])
    probe=scratch/'micro.py'
    probe.write_text('''import json,hashlib,sys\nfrom pathlib import Path\nfrom decimal import Decimal as D\nfrom apps.api.research_metrics import evaluate_research_metrics\ne={"status":"EXACT","strict_drawdown_eligible":True,"unit_nav_points":[{"date":d,"daily_return":r} for d,r in zip(("2024-01-05","2024-01-08","2024-01-09"),(".1","-.1","0"))]}\ns={"frequency":"DAILY_SESSION","periods_per_year":3,"annualization_method":"GEOMETRIC_PERIOD_COUNT","volatility_scaling":"SQRT_PERIODS","minimum_observations":3}\nr=evaluate_research_metrics(e,s,e["unit_nav_points"])\nassert D(r["metrics"]["annualized_return"]["value"])==D("-.01")\nassert D(r["metrics"]["sample_volatility"]["value"])==D(".1")\nassert r["metrics"]["information_ratio"]["reason"]=="ZERO_DENOMINATOR"\np=Path("micro-result.json")\np.write_text(json.dumps(r,sort_keys=True))\nPath("micro-result.sha256").write_text(hashlib.sha256(p.read_bytes()).hexdigest())\nprint("synthetic three-session calculation and persisted result",p.resolve())\n''')
    # -c exec retains isolated checkout as sys.path[0]; external script is evidence, not installed source.
    run('micro-save',[str(checkout/'.venv/bin/python'),'-c',probe.read_text()])
    run('separate-readback',[str(checkout/'.venv/bin/python'),'-c',
        "import json,hashlib; from pathlib import Path; from decimal import Decimal as D; p=Path('micro-result.json'); assert hashlib.sha256(p.read_bytes()).hexdigest()==Path('micro-result.sha256').read_text(); r=json.loads(p.read_text()); assert D(r['metrics']['annualized_return']['value'])==D('-.01'); assert D(r['metrics']['sample_volatility']['value'])==D('.1'); print('SEPARATE_PROCESS_READBACK_PASS')"])
    immutable={p:v for p,v in copied.items() if not p.startswith('apps/web/dist/')}
    assert all(sha(checkout/p)==v for p,v in immutable.items()), 'installation mutated copied source/lock/config'
    dist_after={str(p.relative_to(checkout)):sha(p) for p in (checkout/'apps/web/dist').rglob('*') if p.is_file()}
    write(out/'build-output.json',{'before':{p:v for p,v in copied.items() if p.startswith('apps/web/dist/')},'after':dist_after,'scope':'Generated dist is expected to be rebuilt; excluded only from copied-byte immutability, not source/lock freeze checks.'})
    assert all(sha(ROOT/p)==v for p,v in files.items()), 'shared source changed during probe'
    shutil.copyfile(checkout/'micro-result.json',out/'micro-result.json'); shutil.copyfile(probe,out/'micro-input.py')
    write(out/'result.json',{'status':'PASS','source_sha256':frozen['source_sha256'],'files_verified':len(files),'directory':str(checkout),
        'commands':results,'saved_result_sha256':sha(checkout/'micro-result.json'),'disk_after':dict(zip(('total','used','free'),shutil.disk_usage(scratch))),
        'cgroup_memory_peak_after':optional('/sys/fs/cgroup/memory.peak'),'hardware':hardware,
        'boundary':'Synthetic dependency/install/import/compute/persistence smoke only; not full S1, Windows, real market data, strategy efficacy or self-sufficient training reproduction.'})

if __name__=='__main__': main()
