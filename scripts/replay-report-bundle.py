"""Rebuild synthetic DEVELOPMENT training and report without an API/original DB."""
import argparse,json,sys,uuid
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from apps.api.research_report_replay import replay_report_bundle
from apps.api.research_report_governance import identity
from apps.api.walkforward_research import code_identity,environment

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle',type=Path)
    parser.add_argument('--expected-sha256',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.bundle.stat().st_size>16*1024*1024:raise SystemExit('bundle exceeds 16MiB')
    if args.output.exists():raise SystemExit('output already exists; use a new attempt output path')
    try: envelope=json.loads(args.bundle.read_text(encoding='utf-8'))
    except (UnicodeError,json.JSONDecodeError):raise SystemExit('bundle is not valid UTF-8 JSON')
    result=replay_report_bundle(envelope,expected_sha256=args.expected_sha256,
        current_identity={'report':identity(),'training':code_identity()},current_environment=environment())
    result.update(attempt_id='report_replay_'+uuid.uuid4().hex,generated_at=datetime.now(timezone.utc).isoformat())
    from apps.api.workbench_writer import require_owner
    require_owner(args.output.parent)
    with args.output.open('x',encoding='utf-8') as stream:stream.write(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False))
    raise SystemExit(0 if result['status']=='EXACT' else 1)
if __name__=='__main__':main()
