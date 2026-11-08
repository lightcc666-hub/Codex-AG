"""650 historical synthetic sessions, within unchanged fixture time coverage.

The reused reference/rule/action fixtures are available from 2024-01-01.
1000 generated past sessions were correctly blocked before that coverage.
This case uses their original timestamps; no gate, date or clock is changed.
"""
import argparse
import importlib.util
from pathlib import Path

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('boundary_probe',HERE/'probe.py')
probe=importlib.util.module_from_spec(spec);spec.loader.exec_module(probe)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();probe.run(args.output,650,60)
