"""Cheap mandatory release roster/cleanup/redaction gate; no real services.

The independent expected roster stays in its test, never generated from product
code. Evidence is bound to all current source files and locked dependencies.
"""
import argparse
import ast
import fcntl
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.check_evidence import check_record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--basetemp', type=Path, required=True)
    parser.add_argument('--lock-file', type=Path, required=True)
    args = parser.parse_args()
    out = args.output_dir.resolve()
    if not out.is_relative_to(ROOT):
        raise SystemExit('Evidence must be inside this checkout')
    target = out / 'round-3'
    if args.basetemp.exists() or args.basetemp.is_symlink() or any(
        (target / ('release-preflight' + ext)).exists() for ext in ('.json', '.log', '.xml')
    ):
        raise SystemExit('Retain prior evidence; use new explicit attempt paths')
    with args.lock_file.open('a+') as guard:
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Another release verification is running')
        target.mkdir(parents=True, exist_ok=True)
        test = 'tests/test_cont17_release_independent.py'
        xml = target / 'release-preflight.xml'
        command = [sys.executable, 'scripts/verify.py', '--round', '3',
                   '--label', 'release-preflight', '--output-dir', str(out), '--',
                   sys.executable, '-m', 'pytest', test, '-q',
                   '--basetemp=' + str(args.basetemp.resolve()), '--junitxml=' + str(xml)]
        result = subprocess.run(command, cwd=ROOT)
        if result.returncode:
            raise SystemExit(result.returncode)
        record = target / 'release-preflight.json'
        if check_record(record, ROOT)['status'] != 'PASS':
            raise SystemExit('Preflight source/dependencies/evidence changed')
        tree = ET.parse(xml)
        cases = tree.findall('.//testcase')
        expected = {n.name for n in ast.walk(ast.parse((ROOT / test).read_text()))
                    if isinstance(n, ast.FunctionDef) and n.name.startswith('test_')}
        actual = [c.attrib['name'] for c in cases]
        if not expected or set(actual) != expected or len(actual) != len(expected) or any(
            tree.findall('.//' + tag) for tag in ('failure', 'error', 'skipped')
        ):
            raise SystemExit('Every independent roster/cleanup/redaction check must run and pass')
        print(json.dumps({'status': 'RELEASE_PREFLIGHT_PASS', 'tests': len(cases),
                          'real_services_started': False, 'whole_backend_verified': False}))


if __name__ == '__main__':
    main()
