"""Verify native or integrated research simulation history, never restore authority."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi import HTTPException
from apps.api.research_simulation_bindings import MAX_BYTES
from apps.api.research_simulation_replay import verify_binding_bundle
from apps.api.research_simulation_integration import verify_integration_bundle

AUTHORITY_FIELDS={'current_authority_restored','live_authorized','live_enabled',
                  'promotion_authorized','promotion_approved','execution_authorized','trading_authorized'}


def reject_authority(value):
    if isinstance(value,dict):
        for key,item in value.items():
            if key in AUTHORITY_FIELDS and item is not False and item is not None:
                raise ValueError('HISTORICAL_EVIDENCE_CANNOT_RESTORE_AUTHORITY')
            reject_authority(item)
    elif isinstance(value,list):
        for item in value:reject_authority(item)


def unique_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('DUPLICATE_JSON_KEY')
        result[key]=value
    return result


def reject_constant(value):raise ValueError('NONFINITE_JSON')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle',type=Path)
    parser.add_argument('--expected-sha256',required=True,help='Independent SHA256 anchor; never read automatically from the bundle')
    parser.add_argument('--output',type=Path,required=True,help='New evidence file; existing paths are never overwritten')
    args=parser.parse_args()
    if not re.fullmatch(r'[0-9a-f]{64}',args.expected_sha256):parser.error('expected-sha256 must contain 64 lowercase hexadecimal characters')
    try:
        if args.output.exists() or args.output.is_symlink():raise ValueError('OUTPUT_EXISTS_PRESERVE_EVIDENCE')
        with args.bundle.open('rb') as stream:
            if args.bundle.stat().st_size>MAX_BYTES:raise ValueError('BUNDLE_EXCEEDS_16_MIB')
            raw=stream.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:raise ValueError('BUNDLE_EXCEEDS_16_MIB')
        value=json.loads(raw.decode('utf-8'),parse_constant=reject_constant,object_pairs_hook=unique_object)
        if not isinstance(value,dict):raise ValueError('BUNDLE_OBJECT_REQUIRED')
        reject_authority(value)
        snapshot=value.get('snapshot',value)
        if not isinstance(snapshot,dict):raise ValueError('SNAPSHOT_OBJECT_REQUIRED')
        canonical=value.get('canonical_snapshot_json') if 'snapshot' in value else None
        if canonical is not None:
            restored=json.loads(canonical,parse_constant=reject_constant,object_pairs_hook=unique_object)
            reject_authority(restored)
        kind=snapshot.get('schema_version')
        functions={'research-simulation-binding-v1':verify_binding_bundle,
                   'research-simulation-integration-v1':verify_integration_bundle}
        if kind not in functions:raise ValueError('UNSUPPORTED_BUNDLE_FORMAT')
        result=functions[kind](snapshot,args.expected_sha256,canonical_snapshot_json=canonical)
        reject_authority(result)
        if result.get('status') not in {'VERIFIED_HISTORICAL_BINDING','VERIFIED_HISTORICAL_INTEGRATION'}:
            raise ValueError('HISTORICAL_VERIFICATION_NOT_SUCCESSFUL')
        # Exclusive creation also protects against a file appearing during verification.
        from apps.api.workbench_writer import require_owner
        require_owner(args.output.parent)
        with args.output.open('x',encoding='utf-8') as stream:
            json.dump(result,stream,ensure_ascii=False,indent=2,allow_nan=False)
            stream.write('\n')
        print(json.dumps({'status':result['status'],'current_authority_restored':False,'live_authorized':False}))
        return 0
    except HTTPException as exc:
        code=exc.detail.get('code','VERIFICATION_REJECTED') if isinstance(exc.detail,dict) else 'VERIFICATION_REJECTED'
        print(json.dumps({'status':'REJECTED','code':code}),file=sys.stderr)
    except (OSError,ValueError,TypeError,RecursionError) as exc:
        print(json.dumps({'status':'REJECTED','reason':str(exc)}),file=sys.stderr)
    return 1


if __name__=='__main__':raise SystemExit(main())
