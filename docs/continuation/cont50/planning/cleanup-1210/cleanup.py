"""12:10 UTC three-root authorization only. PLAN by default; no recursive parent cleanup.
Execution is one-shot: any receipt, including a partial/interrupted one, blocks rerun.
This helper never starts tests, restores applications, deletes archives, or adds scope.
"""
from pathlib import Path
import argparse
import collections
import datetime
import fcntl
import hashlib
import importlib.util
import json
import os
import shutil
import stat
import sys
import time

ROOT = Path('/workspace/Codex-AG')
HERE = ROOT / 'docs/continuation/cont50/planning/cleanup-1210'
SCRIPT = HERE / 'cleanup.py'
HELPER = HERE / 'preflight.py'
PREFLIGHT = HERE / 'preflight-result.json'
REVIEW = HERE / 'cleanup-review.json'
RECEIPT = HERE / 'cleanup-receipt.json'
AUTH = 'Sentinel_6aeaf7f610f48191a9731794f9c1feaf'
PATHS = (
    Path('/tmp/c50-final-secondary/candidate-1-backend'),
    Path('/workspace/c44-install-3/cont44-fresh-bo1ow0ai/application/apps/web/node_modules'),
    Path('/workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/pnpm-home/store'),
)
ARCHIVE = Path('/workspace/cont50-runtime-retention/candidate1-backend/runtime.tar.zst')
ARCHIVE_SHA = 'faf251791d8c146d0cac4b3eb1649a62273c0f3d9470ff301954fb5f684f7b67'
GATES = {'/workspace': 1342177280, '/tmp': 7247757312}
PREPARATION = {'/workspace': 17825792, '/tmp': 16777216}
RECLAIM = {'/workspace': 128225280, '/tmp': 5292412928}
SLOT = 131072
LIMIT_SECONDS = 1800


def require(value, message):
    if not value:
        raise RuntimeError(message)


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def parent_fd(path):
    require(path.is_absolute() and '..' not in path.parts, 'unsafe absolute path')
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parent.parts[1:]:
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise


def safe_read(path, maximum=None):
    fd = parent_fd(path)
    try:
        leaf = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(leaf, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode), 'input must be a regular file: ' + str(path))
        require(maximum is None or before.st_size <= maximum, 'oversized input')
        data = stream.read()
        after = os.fstat(stream.fileno())
        require((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) ==
                (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns), 'input changed while reading')
        return data


def sha(path):
    fd = parent_fd(path)
    try:
        leaf = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(leaf, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode), 'hash target not regular')
        value = hashlib.sha256()
        while block := stream.read(1024 * 1024):
            value.update(block)
        after = os.fstat(stream.fileno())
        require((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) ==
                (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns), 'hash target changed')
    return value.hexdigest()


def scan(root, deadline):
    fd = parent_fd(root)
    try:
        original = os.stat(root.name, dir_fd=fd, follow_symlinks=False)
        require(stat.S_ISDIR(original.st_mode), 'approved root is no longer a directory')
    finally:
        os.close(fd)
    rows = {}
    stack = [root]
    while stack:
        require(time.monotonic() < deadline, 'bounded scan expired')
        p = stack.pop()
        s = p.lstat()
        require(s.st_dev == original.st_dev, 'nested mount not approved')
        require(stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode) or stat.S_ISLNK(s.st_mode), 'special file not approved')
        require(not os.listxattr(p, follow_symlinks=False), 'new extended metadata requires independent review')
        row = dict(dev=s.st_dev, ino=s.st_ino, mode=s.st_mode, uid=s.st_uid, gid=s.st_gid,
                   size=s.st_size, mtime_ns=s.st_mtime_ns, ctime_ns=s.st_ctime_ns,
                   nlink=s.st_nlink, allocated=s.st_blocks * 512)
        if stat.S_ISDIR(s.st_mode):
            stack.extend(sorted(p.iterdir(), reverse=True))
        elif stat.S_ISREG(s.st_mode):
            row['sha256'] = sha(p)
        else:
            row['target'] = os.readlink(p)
        rows[p.relative_to(root).as_posix()] = row
        require(len(rows) <= 200000, 'member count exceeded')
    return rows


def compare_remaining(expected, current, removed_links):
    require(set(expected) == set(current), 'remaining root gained or lost members')
    for name, old in expected.items():
        actual = current[name]
        removed = removed_links[(old['dev'], old['ino'])] if stat.S_ISREG(old['mode']) else 0
        allowed = dict(old)
        if removed:
            # Only unlinking another approved hardlink can change these fields.
            # Content, inode, permissions, ownership, size and mtime still match.
            allowed['nlink'] -= removed
            allowed['ctime_ns'] = actual['ctime_ns']
            require(actual['ctime_ns'] >= old['ctime_ns'], 'shared hardlink ctime moved backwards')
        require(actual == allowed, 'remaining root changed: ' + name)


def persist(fd, value):
    encoded = (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()
    require(len(encoded) <= SLOT, 'receipt slot too small; retain prior durable state')
    os.lseek(fd, 0, os.SEEK_SET)
    view = memoryview(encoded + b' ' * (SLOT - len(encoded)))
    while view:
        written = os.write(fd, view)
        require(written > 0, 'receipt write failed')
        view = view[written:]
    os.fsync(fd)


def main():
    require(sys.flags.optimize == 0, 'optimized Python disables independently reviewed preflight assertions')
    sys.dont_write_bytecode = True
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--authorization-id')
    parser.add_argument('--preflight-sha256')
    parser.add_argument('--review-sha256')
    args = parser.parse_args()
    if not args.execute:
        print(json.dumps({'status': 'PLAN_NOT_EXECUTED', 'authorization': AUTH, 'authorized_at': '2026-10-16T12:10:00Z',
                          'exact_roots': list(map(str, PATHS)), 'never_delete': str(ARCHIVE.parent),
                          'preflight': str(PREFLIGHT), 'independent_review': str(REVIEW), 'receipt': str(RECEIPT),
                          'minimum_after_preparation': GATES, 'preparation_reserve': PREPARATION,
                          'execute_requires': 'root reviewed explicit --execute with exact authorization/preflight/review SHA256',
                          'deletion_executed': False}))
        return
    require(args.authorization_id == AUTH, 'only the new 12:10 authorization applies')
    require(args.preflight_sha256 and args.review_sha256, 'explicit independently reviewed input hashes required')
    require(not RECEIPT.exists() and not RECEIPT.is_symlink(), 'execution already reserved/consumed; never replay partial cleanup')
    require(shutil.rmtree.avoids_symlink_attacks, 'platform lacks descriptor-relative safe rmtree')
    lock_fd = os.open('/workspace/c48-verify.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, 'a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not RECEIPT.exists() and not RECEIPT.is_symlink(), 'cleanup receipt appeared; do not rerun')
        pins = {SCRIPT: sha(SCRIPT), HELPER: sha(HELPER), PREFLIGHT: sha(PREFLIGHT), REVIEW: sha(REVIEW)}
        require(pins[PREFLIGHT] == args.preflight_sha256 and pins[REVIEW] == args.review_sha256, 'review inputs changed')
        preflight = json.loads(safe_read(PREFLIGHT, 1024 * 1024))
        review = json.loads(safe_read(REVIEW, 1024 * 1024))
        require(review.get('approved_for_bounded_cleanup') is True and review.get('authorization') == AUTH, 'independent bounded-cleanup approval missing')
        require(review.get('preflight_sha256') == pins[PREFLIGHT] and review.get('cleanup_script_sha256') == pins[SCRIPT] and
                review.get('preflight_script_sha256') == pins[HELPER], 'independent review is not bound to these exact helpers/results')
        require(preflight.get('status') == 'PASS_READ_ONLY_NO_DELETION' and preflight.get('authorization') == AUTH, 'preflight has not passed')
        require(preflight.get('paths') == list(map(str, PATHS)) and preflight.get('script_sha256') == pins[HELPER], 'preflight scope/helper mismatch')
        require(preflight.get('archive_sha256') == ARCHIVE_SHA and preflight.get('archive_all_members_verified') is True and
                preflight.get('persisted_samples_content_verified') == 8 and preflight.get('persisted_samples_metadata_verified') == 8 and
                preflight.get('dependency_retained_noncas_verified') == 42, 'full archive/dependency/sample evidence incomplete')
        require(preflight.get('raw_unique_allocated') == RECLAIM['/tmp'] and preflight.get('dependency_unique_allocated') == RECLAIM['/workspace'], 'approved allocation changed')
        spec = importlib.util.spec_from_file_location('cont50_cleanup1210_preflight', HELPER)
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        require(tuple(helper.PATHS) == PATHS and helper.AUTH == AUTH, 'helper scope changed')
        deadline = time.monotonic() + LIMIT_SECONDS
        helper.process_gate()
        require(sha(ARCHIVE) == ARCHIVE_SHA, 'retained archive integrity failure')
        require(helper.fingerprints() == preflight['candidates'], 'content or identity changed since full preflight')
        require(helper.protected() == preflight['protected'], 'protected files changed since independent review')
        original = {str(p): scan(p, deadline) for p in PATHS}
        require(helper.fingerprints() == preflight['candidates'], 'candidate changed during independent deletion scan')
        links = collections.Counter()
        nodes = {}
        for manifest in original.values():
            for row in manifest.values():
                key = row['dev'], row['ino']
                nodes[key] = row
                if stat.S_ISREG(row['mode']):
                    links[key] += 1
        require(all(row['nlink'] == links[key] for key, row in nodes.items() if stat.S_ISREG(row['mode'])), 'hardlink escapes the three approved roots')
        require(sum(row['allocated'] for row in nodes.values()) == sum(RECLAIM.values()), 'union reclaim changed; never double count shared inodes')
        before = helper.free()
        require(all(before[p] + RECLAIM[p] - PREPARATION[p] >= GATES[p] for p in GATES), 'expected capacity no longer closes both original gates')
        require(all(sha(path) == value for path, value in pins.items()), 'review inputs changed before execution')
        fd = os.open(RECEIPT, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        receipt = {'status': 'RESERVED_NOT_DELETED', 'authorization': AUTH, 'authorization_time': '2026-10-16T12:10:00Z',
                   'started_at': stamp(), 'paths': list(map(str, PATHS)), 'input_hashes': {str(k): v for k, v in pins.items()},
                   'free_before': before, 'protected_before': preflight['protected'], 'items': [], 'consumed_paths': [],
                   'possibly_partial_paths': [], 'unexecuted_paths': list(map(str, PATHS)),
                   'rerun_allowed': False, 'additional_deletion_authorized': False,
                   'limitations': ['Only visible process handles checked; known host/wrapper blind spots remain',
                                  'Workspace archives share this environment; no offsite second copy',
                                  'Complete runtime restart/SQLite-WAL restore not verified']}
        removed_links = collections.Counter()
        try:
            os.posix_fallocate(fd, 0, SLOT)
            persist(fd, receipt)
            folder_fd = os.open(HERE, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(folder_fd)
            finally:
                os.close(folder_fd)
            for root in PATHS:
                helper.process_gate()
                require(all(sha(path) == value for path, value in pins.items()), 'reviewed execution inputs changed')
                require(sha(ARCHIVE) == ARCHIVE_SHA and helper.protected() == preflight['protected'], 'protected evidence changed')
                current = scan(root, deadline)
                compare_remaining(original[str(root)], current, removed_links)
                parent = parent_fd(root)
                try:
                    parent_before = os.fstat(parent)
                    s = os.stat(root.name, dir_fd=parent, follow_symlinks=False)
                    expected = original[str(root)]['.']
                    require(stat.S_ISDIR(s.st_mode) and (s.st_dev, s.st_ino) == (expected['dev'], expected['ino']), 'root changed before descriptor-relative removal')
                    item = {'path': str(root), 'state': 'DELETE_STARTED', 'root_identity': [s.st_dev, s.st_ino], 'free_before': helper.free(), 'at': stamp()}
                    receipt['items'].append(item)
                    receipt['status'] = 'IN_PROGRESS'
                    receipt['possibly_partial_paths'] = [str(root)]
                    persist(fd, receipt)  # Durable intent before any unlink.
                    shutil.rmtree(root.name, dir_fd=parent)
                    try:
                        os.stat(root.name, dir_fd=parent, follow_symlinks=False)
                    except FileNotFoundError:
                        pass
                    else:
                        raise RuntimeError('approved root still exists or was replaced')
                    require((os.fstat(parent).st_dev, os.fstat(parent).st_ino) == (parent_before.st_dev, parent_before.st_ino), 'parent descriptor identity changed')
                    os.fsync(parent)
                    item.update(state='REMOVED', finished_at=stamp(), free_after=helper.free())
                    receipt['consumed_paths'].append(str(root))
                    receipt['possibly_partial_paths'] = []
                    receipt['unexecuted_paths'].remove(str(root))
                    for row in original[str(root)].values():
                        if stat.S_ISREG(row['mode']):
                            removed_links[(row['dev'], row['ino'])] += 1
                    persist(fd, receipt)
                finally:
                    os.close(parent)
            require(helper.protected() == preflight['protected'] and sha(ARCHIVE) == ARCHIVE_SHA, 'post-cleanup protected evidence mismatch')
            receipt['processes_after'] = helper.process_gate()
            after = helper.free()
            receipt.update(status='COMPLETED', scope_consumed=True, protected_unchanged=True, free_after=after,
                           observed_free_delta={p: after[p] - before[p] for p in GATES}, finished_at=stamp(),
                           minimum_gates=GATES, preparation_reserve=PREPARATION,
                           budget_pass={p: after[p] - PREPARATION[p] >= GATES[p] for p in GATES})
            receipt['next_suite_permitted_by_capacity_only'] = all(receipt['budget_pass'].values())
            if not receipt['next_suite_permitted_by_capacity_only']:
                receipt['status'] = 'COMPLETED_CAPACITY_BLOCKED_NO_ADDITIONAL_DELETE'
            persist(fd, receipt)
        except BaseException as exc:
            receipt.update(status='STOPPED_PARTIAL_OR_UNEXECUTED', finished_at=stamp(), error_type=type(exc).__name__, error=str(exc)[:2000],
                           scope_consumed=bool(receipt['consumed_paths'] or receipt['possibly_partial_paths']), next_suite_permitted_by_capacity_only=False)
            persist(fd, receipt)
            raise
        finally:
            os.close(fd)
        print(json.dumps(receipt, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
