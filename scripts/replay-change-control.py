"""Recompute a change-control export without an API or original database."""
import argparse,hashlib,json,re,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from apps.api.change_control import verify_change_bundle
LIMIT=16*1024**2

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('bundle',type=Path);p.add_argument('--expected-sha256',required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if a.output.exists() or a.output.is_symlink():raise SystemExit('Output exists; preserve previous attempt')
    if a.bundle.stat().st_size>LIMIT:raise SystemExit('Bundle exceeds16MiB')
    try:
        if not re.fullmatch('[0-9a-f]{64}',a.expected_sha256):raise ValueError('INVALID_EXTERNAL_ANCHOR')
        envelope=json.loads(a.bundle.read_text(encoding='utf-8'))
        snapshot=envelope['snapshot'];canonical=envelope['canonical_snapshot_json']
        if json.loads(canonical)!=snapshot or hashlib.sha256(canonical.encode()).hexdigest()!=a.expected_sha256:raise ValueError('EXTERNAL_ANCHOR_MISMATCH')
        if envelope['expected_sha256']!=a.expected_sha256:raise ValueError('TRANSPORT_ANCHOR_MISMATCH')
        result=verify_change_bundle(snapshot,a.expected_sha256,canonical)
        if result.get('live_authorized') is not False:raise ValueError('INVALID_AUTHORITY_RESULT')
    except (ValueError,KeyError,TypeError) as exc:
        result={'status':'REJECTED','error_type':type(exc).__name__,'live_authorized':False}
    from apps.api.workbench_writer import require_owner
    require_owner(a.output.parent)
    with a.output.open('x',encoding='utf-8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2);stream.write('\n')
    print(json.dumps(result,ensure_ascii=False))
    raise SystemExit(0 if result.get('status')=='VERIFIED' else 1)
if __name__=='__main__':main()
