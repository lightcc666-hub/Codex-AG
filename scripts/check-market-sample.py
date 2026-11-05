#!/usr/bin/env python3
"""Check local CSV/JSON sample and declared license evidence without publishing."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from apps.api.sample_inspection import inspect_sample,strict_json
spec=importlib.util.spec_from_file_location('sample_output_io',Path(__file__).with_name('paper-recovery-bundle.py'))
io=importlib.util.module_from_spec(spec);spec.loader.exec_module(io)


def read(path,limit):
    with Path(path).open('rb') as f:value=f.read(limit+1)
    if not 0<len(value)<=limit:raise ValueError('INPUT_SIZE')
    return value


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('sample','reference','license-evidence','declaration','output'):p.add_argument('--'+name,required=True)
    a=p.parse_args()
    try:
        result=inspect_sample(read(a.sample,5*1024*1024),read(a.reference,4*1024*1024),
            read(a.license_evidence,1024*1024),strict_json(read(a.declaration,65536)))
        io.write_new(a.output,result)
        print(json.dumps({'offline_checks_passed':result['offline_checks_passed'],'errors':result['errors'],
            'license_authorized':False,'real_shadow_start':'BLOCKED'}))
        return 0 if result['offline_checks_passed'] else 2
    except Exception as exc:
        print(json.dumps({'offline_checks_passed':False,'error_class':type(exc).__name__,
            'license_authorized':False,'real_shadow_start':'BLOCKED'}))
        return 2


if __name__=='__main__':raise SystemExit(main())
