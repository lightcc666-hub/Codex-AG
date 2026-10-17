import hashlib
import json
import subprocess
import sys

import pytest
from scripts import check_evidence as evidence


def make_record(tmp_path):
    for name in ('scripts/example.py', 'packages/domain/contracts.py', 'requirements.lock', 'apps/web/pnpm-lock.yaml'):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('original')
    folder = tmp_path / 'evidence'
    folder.mkdir()
    (folder / 'run.log').write_text('tests passed')
    files = evidence.source_files(tmp_path)
    record = {'schema_version': 2, 'source_scope': evidence.SOURCE_SCOPE,
              'source_extensions': evidence.SOURCE_EXTENSIONS, 'files': files,
              'source_sha256': hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest(),
              'dependency_locks': {name: evidence.sha(tmp_path / name) for name in evidence.LOCKS},
              'log': 'run.log', 'log_sha256': evidence.sha(folder / 'run.log'), 'exit_code': 0}
    path = folder / 'run.json'
    path.write_text(json.dumps(record))
    return path, record


def rewrite(path, record):
    path.write_text(json.dumps(record))


def test_current_record_passes(tmp_path):
    path, _ = make_record(tmp_path)
    assert evidence.check_record(path, tmp_path)['status'] == 'PASS'


@pytest.mark.parametrize('name', ['scripts/example.py', 'packages/domain/contracts.py', 'requirements.lock', 'apps/web/pnpm-lock.yaml', 'evidence/run.log'])
@pytest.mark.parametrize('change', ['modify', 'delete'])
def test_changed_or_missing_inputs_fail(tmp_path, name, change):
    path, _ = make_record(tmp_path)
    target = tmp_path / name
    if change == 'modify': target.write_text('changed')
    else: target.unlink()
    result = evidence.check_record(path, tmp_path)
    assert result['status'] == 'FAIL'
    assert any('hash_mismatch' in err or 'missing_file' in err for err in result['errors'])


def test_new_unrecorded_source_fails(tmp_path):
    path, _ = make_record(tmp_path)
    (tmp_path / 'scripts/new.py').write_text('new')
    assert 'files:source_inventory_mismatch' in evidence.check_record(path, tmp_path)['errors']


@pytest.mark.parametrize('name', ['../secret', '/etc/passwd', 'C:/secret', 'a/../../secret', r'..\secret', ''])
def test_unsafe_paths_rejected(tmp_path, name):
    path, record = make_record(tmp_path)
    record['files'][name] = '0' * 64
    record['log'] = name
    rewrite(path, record)
    errors = evidence.check_record(path, tmp_path)['errors']
    assert any('unsafe_or_unreadable_path' in error for error in errors)


def test_symlink_escape_rejected(tmp_path):
    root = tmp_path / 'root'
    root.mkdir()
    path, record = make_record(root)
    (tmp_path / 'secret').write_text('secret')
    (root / 'outside.txt').symlink_to(tmp_path / 'secret')
    record['files']['outside.txt'] = '0' * 64
    rewrite(path, record)
    assert 'files:unsafe_or_unreadable_path:outside.txt' in evidence.check_record(path, root)['errors']


def test_legacy_is_unverifiable_not_pass(tmp_path):
    path, record = make_record(tmp_path)
    del record['schema_version']
    del record['log_sha256']
    rewrite(path, record)
    result = evidence.check_record(path, tmp_path)
    assert result['status'] == 'UNVERIFIABLE'
    assert not result['errors']


@pytest.mark.parametrize('mutate,error', [
    (lambda r: r.update(source_sha256='0' * 64), 'source_sha256:manifest_mismatch'),
    (lambda r: r.update(source_scope=[]), 'source_scope:unsupported_or_incomplete'),
    (lambda r: r.update(exit_code=1), 'command:not_successful'),
    (lambda r: r['dependency_locks'].pop('requirements.lock'), 'dependency_locks:required_lock_missing'),
    (lambda r: r.pop('log_sha256'), 'log:hash_missing')])
def test_invalid_claim_fails(tmp_path, mutate, error):
    path, record = make_record(tmp_path)
    mutate(record)
    rewrite(path, record)
    assert error in evidence.check_record(path, tmp_path)['errors']


def test_cli_json_exit_status(tmp_path):
    path, record = make_record(tmp_path)
    for schema, code in ((2, 0), (1, 2)):
        record['schema_version'] = schema
        rewrite(path, record)
        result = subprocess.run([sys.executable, str(evidence.ROOT / 'scripts/check_evidence.py'),
                                 str(path), '--root', str(tmp_path)], capture_output=True, text=True)
        assert result.returncode == code
        assert json.loads(result.stdout)['status'] == ('PASS' if code == 0 else 'UNVERIFIABLE')
