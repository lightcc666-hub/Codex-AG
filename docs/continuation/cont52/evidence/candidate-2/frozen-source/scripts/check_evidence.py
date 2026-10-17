"""Read-only evidence freshness checks; no command execution or status promotion."""
from __future__ import annotations
import argparse
import hashlib
import json
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SCOPE = ['apps/api', 'apps/web/src', 'apps/web/tests', 'services', 'packages', 'tests', 'scripts']
SOURCE_EXTENSIONS = ['.py', '.ts', '.tsx', '.css', '.cjs', '.mjs', '.json']
LOCKS = {'requirements.lock', 'apps/web/pnpm-lock.yaml'}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def junit_node_id(classname, name, root=ROOT):
    """Resolve pytest's module[.Class] JUnit classname against real source files."""
    if (not isinstance(classname, str) or not isinstance(name, str) or not name
            or not all(re.fullmatch(r'[A-Za-z_]\w*', part) for part in classname.split('.'))):
        raise ValueError('invalid JUnit testcase identity')
    parts = classname.split('.')
    for prefix in ('', 'tests/'):
        for length in range(len(parts), 0, -1):
            module = prefix + '/'.join(parts[:length]) + '.py'
            if safe_path(root, module).is_file():
                return module + '::' + '::'.join(parts[length:] + [name])
    raise ValueError('JUnit testcase module is missing')


def safe_path(root, name):
    """Reject escapes, platform-dependent paths and symlinks outside the root."""
    if (not isinstance(name, str) or not name or '\\' in name
            or PurePosixPath(name).is_absolute() or PureWindowsPath(name).drive
            or any(part in ('', '.', '..') for part in name.split('/'))):
        raise ValueError('unsafe path')
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('path escapes root')
    return path


def source_files(root):
    return {str(path.relative_to(root)): sha(safe_path(root, str(path.relative_to(root))))
            for base in SOURCE_SCOPE for path in sorted((root / base).rglob('*'))
            if path.is_file() and '__pycache__' not in str(path) and path.suffix in SOURCE_EXTENSIONS}


def input_version(files, explicit_inputs):
    payload = {'source_defined_fixtures': files, 'explicit_files': explicit_inputs}
    return 'repo-input-v1:' + hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def check_record(record_path, root=ROOT):
    root = root.resolve()
    record_path = record_path.resolve()
    errors = []
    unverifiable = []
    try:
        if not record_path.is_relative_to(root):
            raise ValueError('record outside root')
        record = json.loads(record_path.read_text(encoding='utf-8'))
        if not isinstance(record, dict):
            raise ValueError('record must be object')
    except (OSError, ValueError):
        return {'status': 'FAIL', 'errors': ['record_missing_invalid_or_outside_root'], 'unverifiable': []}

    def check_map(field, allow_empty=False):
        values = record.get(field)
        if not isinstance(values, dict) or (not values and not allow_empty):
            errors.append(field + ':missing_or_invalid')
            return {}
        for name, digest in values.items():
            try:
                path = safe_path(root, name)
                if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
                    errors.append(field + ':invalid_hash:' + name)
                elif not path.is_file():
                    errors.append(field + ':missing_file:' + name)
                elif sha(path) != digest:
                    errors.append(field + ':hash_mismatch:' + name)
            except (OSError, ValueError):
                errors.append(field + ':unsafe_or_unreadable_path:' + name)
        return values

    files = check_map('files')
    locks = check_map('dependency_locks')
    if not LOCKS.issubset(locks):
        errors.append('dependency_locks:required_lock_missing')
    if 'data_version' in record:
        inputs = check_map('data_inputs', allow_empty=True)
        if record['data_version'] != input_version(files, inputs):
            errors.append('data_version:manifest_mismatch')
    expected = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    if record.get('source_sha256') != expected:
        errors.append('source_sha256:manifest_mismatch')
    if record.get('schema_version') != 2:
        unverifiable.append('legacy_or_unknown_schema:complete_source_coverage_unverifiable')
    else:
        if record.get('source_scope') != SOURCE_SCOPE or record.get('source_extensions') != SOURCE_EXTENSIONS:
            errors.append('source_scope:unsupported_or_incomplete')
        try:
            current = source_files(root)
            if set(current) != set(files):
                errors.append('files:source_inventory_mismatch')
        except (OSError, ValueError):
            errors.append('files:source_inventory_unreadable')
    try:
        log = safe_path(record_path.parent, record.get('log'))
        if not log.is_relative_to(root):
            raise ValueError('log outside root')
        if not log.is_file():
            errors.append('log:missing_file')
        elif 'log_sha256' not in record:
            (errors if record.get('schema_version') == 2 else unverifiable).append('log:hash_missing')
        elif sha(log) != record['log_sha256']:
            errors.append('log:hash_mismatch')
    except (OSError, ValueError):
        errors.append('log:unsafe_or_unreadable_path')
    if type(record.get('exit_code')) is not int or record['exit_code'] != 0:
        errors.append('command:not_successful')
    return {'status': 'FAIL' if errors else ('UNVERIFIABLE' if unverifiable else 'PASS'),
            'errors': errors, 'unverifiable': unverifiable,
            'scope': 'recorded source/dependency/log integrity; not independent review or requirement acceptance'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('record', type=Path)
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    result = check_record(args.record, args.root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit({'PASS': 0, 'FAIL': 1, 'UNVERIFIABLE': 2}[result['status']])


if __name__ == '__main__':
    main()
