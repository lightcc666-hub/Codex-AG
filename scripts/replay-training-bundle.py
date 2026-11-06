"""Reconstruct synthetic development training without an API or original database."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from apps.api.research_training_replay import replay_training_bundle
from apps.api.walkforward_research import code_identity,environment

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('bundle',type=Path)
    parser.add_argument('--expected-sha256',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.bundle.stat().st_size>16*1024*1024:raise SystemExit('bundle exceeds 16MiB')
    try:
        envelope=json.loads(args.bundle.read_text())
    except (UnicodeError,json.JSONDecodeError):raise SystemExit('bundle is not valid UTF-8 JSON')
    result=replay_training_bundle(envelope,expected_sha256=args.expected_sha256,current_identity=code_identity(),current_environment=environment())
    from apps.api.workbench_writer import require_owner
    require_owner(args.output.parent)
    with args.output.open('x',encoding='utf-8') as output:output.write(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(result,ensure_ascii=False))
    raise SystemExit(0 if result['status']=='EXACT' else 1)
if __name__=='__main__':main()
