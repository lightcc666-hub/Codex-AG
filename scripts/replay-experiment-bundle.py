"""Verify a synthetic existing-family bundle without an API or original database."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from apps.api.unified_replay import verify,LIMIT


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle',type=Path)
    parser.add_argument('--expected-sha256',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.bundle.stat().st_size>LIMIT:raise SystemExit('bundle exceeds 16MiB')
    if args.output.exists():raise SystemExit('output exists; preserve previous attempt and choose a new file')
    with args.bundle.open(encoding='utf-8') as stream:envelope=json.load(stream)
    result=verify(envelope,args.expected_sha256)
    from apps.api.workbench_writer import require_owner
    require_owner(args.output.parent)
    with args.output.open('x',encoding='utf-8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2);stream.write('\n')
    print(json.dumps(result,ensure_ascii=False))
    raise SystemExit(0 if result['status']=='EXACT' else 1)

if __name__=='__main__':main()
