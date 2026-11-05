#!/usr/bin/env python3
"""Read an existing synthetic ingestion store and compose offline diagnostics."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.api.synthetic_evidence_flow import run_synthetic_flow

# Reuse the existing strict JSON decoder and exclusive 0600 output publication.
spec = importlib.util.spec_from_file_location('bundle_cli_io', Path(__file__).with_name('paper-recovery-bundle.py'))
io = importlib.util.module_from_spec(spec)
spec.loader.exec_module(io)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--var-dir', required=True)
    p.add_argument('--input', required=True)
    p.add_argument('--output', required=True)
    args = p.parse_args()
    try:
        with Path(args.input).open('rb') as f: raw = f.read(4*1024*1024+1)
        if len(raw) > 4*1024*1024: raise ValueError('INPUT_TOO_LARGE')
        def nonfinite(_): raise ValueError('NONFINITE_JSON')
        b = json.loads(raw, object_pairs_hook=io.unique, parse_constant=nonfinite)
        if set(b) != {'run_id','symbols','actions','window','as_of'}:
            raise ValueError('INPUT_FIELDS')
        result = run_synthetic_flow(args.var_dir, **b)
        io.write_new(args.output, result)
        print(json.dumps({'flow_completed':result['flow_completed'],
            'real_shadow_start':'BLOCKED','effective_real_observation_days':0}))
        return 0 if result['flow_completed'] else 2
    except Exception as exc:
        print(json.dumps({'flow_completed':False,'error_class':type(exc).__name__,
            'real_shadow_start':'BLOCKED','effective_real_observation_days':0}))
        return 2


if __name__ == '__main__': raise SystemExit(main())
