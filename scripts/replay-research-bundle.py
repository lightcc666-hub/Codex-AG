"""Replay a synthetic portfolio bundle without a running API or original database."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from apps.api.research_replay import replay_bundle
from apps.api.walkforward_research import code_identity,environment

def main():
    p=argparse.ArgumentParser();p.add_argument('bundle',type=Path);p.add_argument('--expected-sha256',required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if a.bundle.stat().st_size>16*1024*1024:raise SystemExit('bundle exceeds 16MiB')
    result=replay_bundle(json.loads(a.bundle.read_text()),expected_sha256=a.expected_sha256,current_identity=code_identity(),current_environment=environment())
    from apps.api.workbench_writer import require_owner
    require_owner(a.output.parent)
    with a.output.open('x',encoding='utf-8') as output:output.write(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(result,ensure_ascii=False))
    raise SystemExit(0 if result['status']=='EXACT' else 1)
if __name__=='__main__':main()
