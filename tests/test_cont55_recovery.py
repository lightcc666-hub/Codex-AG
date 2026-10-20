"""C3: one final-suite-only synthetic product recovery; never clean up outputs."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys

ROOT = Path('/workspace/cont55-runs/candidate-1/backend/retention-recovery')
ONCE = Path('/workspace/cont55-runs/retention-recovery-candidate-1-once.json')
MIB = 1024 * 1024
FILE_LIMIT = 64 * 1024


def _boundary():
    assert os.environ.get('CONT55_RECOVERY_ROOT') == str(ROOT), 'Authorized final backend only'
    assert not os.environ.get('ASHARE_BROWSER_BACKUP_LOGICAL_LIMIT'), 'C3 is not browser authorization'
    for path in (ROOT, ONCE):
        assert not any(p.is_symlink() for p in (path, *path.parents))
    assert ONCE.is_file() and ONCE.stat().st_size <= FILE_LIMIT
    marker = json.loads(ONCE.read_text())
    for key, expected in {'attempt': 'candidate-1', 'phase': 'backend', 'root': str(ROOT),
                          'limit_bytes': 32 * MIB, 'max_executions': 1,
                          'reservation_released': False}.items():
        assert marker[key] == expected, (key, marker.get(key))
    for key in ('freeze_sha256', 'budget_sha256', 'approval_sha256'):
        assert re.fullmatch('[0-9a-f]{64}', marker[key])
    assert marker['reserved_at']
    return marker


def _usage():
    totals = {name: 0 for name in ('source', 'backup', 'restored', 'tmp')}
    counts = dict.fromkeys(totals, 0)
    for path in ROOT.rglob('*'):
        try:
            info = path.lstat()
        except FileNotFoundError:
            # SQLite can remove a journal after directory enumeration. Only a
            # vanished entry is harmless; retain all other errors and link checks.
            continue
        assert not stat.S_ISLNK(info.st_mode)
        rel = path.relative_to(ROOT).parts
        group = 'backup' if rel[:2] == ('source', 'backups') else rel[0]
        assert group in totals, rel
        assert stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)
        if stat.S_ISREG(info.st_mode):
            assert info.st_nlink == 1 and info.st_size <= FILE_LIMIT
        counts[group] += 1
        # Allocation observation supplements logical prewrite bounds; no quota claim.
        totals[group] += max(info.st_size, info.st_blocks * 512)
    assert all(n <= 32 for n in counts.values()), counts
    assert all(n <= 8 * MIB for n in totals.values()), totals
    assert sum(totals.values()) <= 32 * MIB
    return totals


def _drill():
    import resource
    import threading
    from apps.api.platform import create_backup, restore_backup
    from apps.api.retention_adapter import read_preview

    marker = _boundary()
    assert not any((ROOT / p).exists() for p in ('source', 'restored', 'tmp')), 'Never reuse a drill'
    # Hard per-file bound is inherited by native SQLite writes as well as Python.
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT, FILE_LIMIT))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    source, restored, scratch = (ROOT / p for p in ('source', 'restored', 'tmp'))
    backup_ids = set()
    write_paths = set()
    permitted_files = {'research_catalog.sqlite', 'research_catalog.sqlite-journal',
                       'research_catalog.sqlite-wal', 'research_catalog.sqlite-shm',
                       'research_library/source.txt', '.account-write.lock'}

    def allowed(path, directory=False):
        path = Path(os.fsdecode(path)).absolute()
        assert not any(p.is_symlink() for p in (path, *path.parents)), str(path)
        assert path == ROOT or path.is_relative_to(ROOT), str(path)
        parts = path.relative_to(ROOT).parts
        if not parts:
            assert directory
            return
        group = parts[0]
        tail = '/'.join(parts[1:])
        if group == 'source' and parts[1:2] == ('backups',):
            if len(parts) == 2:
                assert directory
                return
            bid = parts[2]
            assert re.fullmatch(r'backup_[a-zA-Z0-9]+', bid)
            backup_ids.add(bid)
            assert len(backup_ids) == 1, 'Only one product backup'
            tail = '/'.join(parts[3:])
            group = 'backup'
        assert group in ('source', 'backup', 'restored', 'tmp')
        if directory:
            assert tail in ('', 'research_library'), str(path)
        elif group == 'tmp':
            assert tail in ('attempt.json', 'receipt.json'), str(path)
        else:
            assert tail in permitted_files or (group == 'backup' and tail == 'manifest.json'), str(path)
        write_paths.add(str(path))
        # Fixed regular-file inventory and 64KiB/file bound constrain logical
        # output before writing. Native SQLite sidecars use the same file limit
        # and single fixed database; arbitrary DB connections are prohibited.
        # RLIMIT_FSIZE does not constrain directory allocation. _usage monitors
        # actual allocation against the conservative 32MiB budget, not a quota.
        assert len(write_paths) <= 32

    def audit(event, args):
        if event == 'open':
            path, mode, flags = args
            if isinstance(path, (str, bytes)) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
                allowed(path)
        elif event == 'os.mkdir':
            allowed(args[0], directory=True)
        elif event in ('os.remove', 'os.rmdir', 'os.rename'):
            raise AssertionError('Recovery evidence must never be removed or replaced')
        elif event == 'sqlite3.connect':
            value = str(args[0])
            if value != ':memory:' and not value.startswith('file:/proc/self/fd/'):
                allowed(value)
    sys.addaudithook(audit)
    ROOT.mkdir(parents=True, exist_ok=True)
    scratch.mkdir()
    # Harness reservation plus a second, permanent execution fence. No retry.
    with (scratch / 'attempt.json').open('x') as output:
        json.dump({'status': 'ATTEMPT_CONSUMED', 'freeze_sha256': marker['freeze_sha256'],
                   'file_limit': FILE_LIMIT, 'max_entries_per_category': 32,
                   'category_limit': 8 * MIB, 'retry_allowed': False}, output)
    source.mkdir()
    (source / 'research_library').mkdir()
    content = b'CONT55 synthetic registered source; no real data or credentials.\n'
    sha = hashlib.sha256(content).hexdigest()
    version = dict(id='v1', item_id='item1', sha256=sha, path='research_library/source.txt',
                   license='CC-BY', license_verified=False, rights={'download': 'ALLOW'})
    evidence = dict(id='e1', item_id='item1', version_id='v1', source_sha256=sha)
    with sqlite3.connect(':memory:') as connection:
        connection.execute('PRAGMA page_size=4096')
        connection.execute('PRAGMA max_page_count=16')
        connection.executescript('CREATE TABLE research_item(id TEXT PRIMARY KEY);'
            'CREATE TABLE research_version(id TEXT PRIMARY KEY,item_id TEXT,data TEXT);'
            'CREATE TABLE evidence(id TEXT PRIMARY KEY,item_id TEXT,version_id TEXT,data TEXT);')
        connection.execute('INSERT INTO research_item VALUES(?)', ('item1',))
        connection.execute('INSERT INTO research_version VALUES(?,?,?)', ('v1', 'item1', json.dumps(version)))
        connection.execute('INSERT INTO evidence VALUES(?,?,?,?)', ('e1', 'item1', 'v1', json.dumps(evidence)))
        connection.commit()
        image = connection.serialize()
    assert 0 < len(image) <= FILE_LIMIT and len(content) <= FILE_LIMIT
    (source / 'research_catalog.sqlite').write_bytes(image)
    (source / 'research_library/source.txt').write_bytes(content)
    stopped = threading.Event()
    failures = []
    def monitor():
        while not stopped.wait(0.02):
            try:
                _usage()
            except BaseException as exc:
                failures.append(repr(exc))
                os._exit(81)  # preserve all files; parent retains nonzero exit
    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    try:
        before = read_preview(source, 'item1', 'v1')
        assert before['status'] == 'PROTECTED' and before['referencing_objects'] == ['e1']
        assert before['completeness'] == 'INCOMPLETE' and before['delete_authorized'] is False
        assert 'UNKNOWN_LICENSE' in before['unknowns'] and 'UNKNOWN_POLICY' in before['unknowns']
        _usage()
        backup = create_backup(source, retain_failed=True)
        backup_path = source / 'backups' / backup['id']
        assert {row['path'] for row in backup['files']} == {'research_catalog.sqlite', 'research_library/source.txt'}
        assert backup['credentials_included'] is False and backup['status'] == 'VERIFIED'
        assert backup['consistency'] == 'coordinated-all-database-snapshot'
        _usage()
        actual_manifest = restore_backup(backup_path, restored)
        assert actual_manifest == backup
        for row in backup['files']:
            saved, actual = backup_path / row['path'], restored / row['path']
            assert actual.stat().st_size > 0
            assert hashlib.sha256(actual.read_bytes()).hexdigest() == row['sha256']
            assert actual.stat().st_ino != saved.stat().st_ino
            assert stat.S_IMODE(actual.stat().st_mode) == stat.S_IMODE(saved.stat().st_mode)
            assert actual.stat().st_mtime_ns == saved.stat().st_mtime_ns
        assert (source / 'research_catalog.sqlite').read_bytes() == image
        assert (restored / 'research_library/source.txt').read_bytes() == content
        after = read_preview(restored, 'item1', 'v1')
        assert {k: v for k, v in before.items() if k != 'generated_at'} == {
            k: v for k, v in after.items() if k != 'generated_at'}
        assert not failures
        receipt = json.dumps({'status': 'PASS', 'source': str(source), 'backup': str(backup_path),
            'restored': str(restored), 'usage_bytes': _usage(), 'stable_preview': after,
            'backup_count': 1, 'restore_count': 1, 'allocation_quota_enforced': False,
            'scope': 'SYNTHETIC_REGISTERED_VERSION_EVIDENCE_AND_PRODUCT_READBACK',
            'limitations': ['NO_PROCESS_OR_SOCKET_RECOVERY', 'NO_REAL_DATA_OR_LIVE_AUTHORITY']},
            ensure_ascii=False, indent=2).encode()
        assert len(receipt) <= FILE_LIMIT
        with (scratch / 'receipt.json').open('xb') as output:
            output.write(receipt)
        _usage()
    finally:
        stopped.set()
        thread.join(timeout=1)


def test_cont55_registered_evidence_product_backup_restore():
    _boundary()
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    command = [sys.executable, '-B', '-c',
               'import runpy; runpy.run_path("tests/test_cont55_recovery.py")["_drill"]()']
    # No PIPE accumulation or auto-cleaning temporary directory. Native writes
    # are bounded inside the child; the authorized harness retains console logs.
    result = subprocess.run(command, cwd=Path(__file__).resolve().parents[1],
                            env=environment, timeout=60, check=False)
    assert result.returncode == 0, 'C3 failed; preserve outputs and do not retry'
    assert json.loads((ROOT / 'tmp/receipt.json').read_text())['status'] == 'PASS'
