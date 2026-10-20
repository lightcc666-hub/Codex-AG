"""Pure logical-byte budgeting; no filesystem allocation/quota claim or I/O."""
import json
from pathlib import PurePosixPath

LIMIT = 16 * 1024 * 1024
BROWSER_ROOT = '/workspace/cont55-runs/candidate-1/browser/managed-runtime'
ONCE_PATH = '/workspace/cont55-runs/browser-backup-candidate-1-once.json'
ENV_NAME = 'ASHARE_BROWSER_BACKUP_LOGICAL_LIMIT'
ASSET_DIRS = ('datasets', 'raw_inputs', 'research_library', 'artifacts', 'experiments', 'models',
              'artifact_staging', 'artifact_objects', 'artifact_manifests', 'artifact_quarantine', 'artifact_migration_snapshots')
MAX_ENTRIES = 4096
MAX_DEPTH = 32


def relative_path(value, *, directory=False):
    if type(value) is not str or not value or len(value.encode('utf-8')) > 4096:
        raise ValueError('BACKUP_PATH_LIMIT')
    path = PurePosixPath(value)
    if path.is_absolute() or str(path) != value or any(p in ('', '.', '..') for p in path.parts) or len(path.parts) > MAX_DEPTH or '\\' in value or '\x00' in value:
        raise ValueError('BACKUP_PATH_BOUNDARY')
    if path.parts[0] not in ASSET_DIRS and not (not directory and len(path.parts) == 1 and value.endswith('.sqlite')):
        raise ValueError('BACKUP_SOURCE_NOT_ALLOWED')
    return value


def manifest_bytes(manifest):
    return json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False).encode('utf-8')


def manifest_value(identifier, created_at, paths, elapsed_seconds):
    if type(elapsed_seconds) not in (float, int) or not 0 <= elapsed_seconds <= 3600:
        raise ValueError('BACKUP_TIME_LIMIT')
    return {'id': identifier, 'created_at': created_at, 'schema_version': 1,
            'files': [{'path': path, 'sha256': '0' * 64} for path in sorted(paths)],
            'elapsed_seconds': round(elapsed_seconds, 4), 'credentials_included': False,
            'status': 'VERIFIED', 'consistency': 'coordinated-all-database-snapshot',
            'logical_size_limit_bytes': LIMIT, 'allocation_limit_enforced': False,
            'database_snapshot_method': 'sqlite-native-backup-memory-serialize',
            'namespace_contract': 'exclusive-fresh-runtime-registered-api-http-worker-no-external-namespace-writers',
            'sqlite_fd_identity_binding': False}


def plan_backup(asset_sizes, database_pages, directories, identifier, created_at, *, limit=LIMIT):
    """Reserve every payload and the manifest BEFORE creating any output directory.

    database_pages maps name to (page_count, page_size), queried in locked DBs.
    Page copies are native SQLite backup snapshots, not raw WAL file copies.
    Directory allocation is intentionally outside this logical-byte contract.
    """
    if type(limit) is not int or not 0 < limit <= LIMIT: raise ValueError('BACKUP_LIMIT')
    if type(identifier) is not str or not identifier.startswith('backup_') or not identifier.replace('_', '').isalnum() or len(identifier) > 128: raise ValueError('BACKUP_ID')
    if type(created_at) is not str or len(created_at) > 64: raise ValueError('BACKUP_TIMESTAMP')
    if len(asset_sizes) + len(database_pages) + len(directories) > MAX_ENTRIES: raise ValueError('BACKUP_ENTRY_LIMIT')
    sizes = {}
    for path, size in asset_sizes.items():
        relative_path(path)
        if '/' not in path or type(size) is not int or size < 0: raise ValueError('BACKUP_ASSET_SIZE')
        sizes[path] = size
    for path, pair in database_pages.items():
        relative_path(path)
        if '/' in path or type(pair) not in (tuple, list) or len(pair) != 2: raise ValueError('BACKUP_DATABASE_PLAN')
        count, size = pair
        if type(count) is not int or count < 1 or type(size) is not int or size not in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536): raise ValueError('BACKUP_DATABASE_PAGES')
        if path in sizes: raise ValueError('BACKUP_DUPLICATE_PATH')
        sizes[path] = count * size
    dirs = set(directories)
    if len(dirs) != len(directories): raise ValueError('BACKUP_DUPLICATE_DIRECTORY')
    for path in dirs: relative_path(path, directory=True)
    if dirs.intersection(sizes): raise ValueError('BACKUP_PATH_CONFLICT')
    for path in list(sizes) + list(dirs):
        parents = list(PurePosixPath(path).parents)[:-1]
        if any(str(parent) not in dirs for parent in parents): raise ValueError('BACKUP_PARENT_MISSING')
    # Hash substitutions have identical length. 64 extra bytes cover all accepted
    # elapsed floats, including JSON's short/scientific formatting at zero.
    template = manifest_value(identifier, created_at, sizes, 3600)
    reserved = len(manifest_bytes(template)) + 64
    payload = sum(sizes.values())
    if payload + reserved > limit: raise ValueError('BACKUP_LOGICAL_LIMIT')
    return {'files': dict(sorted(sizes.items())), 'directories': sorted(dirs, key=lambda p: (p.count('/'), p)),
            'payload_bytes': payload, 'manifest_reserved_bytes': reserved,
            'reserved_total_bytes': payload + reserved, 'limit_bytes': limit}


def validate_manifest(plan, manifest):
    raw = manifest_bytes(manifest)
    if len(raw) > plan['manifest_reserved_bytes'] or plan['payload_bytes'] + len(raw) > plan['limit_bytes']:
        raise ValueError('BACKUP_MANIFEST_LIMIT')
    return raw


def require_unused(exists):
    """Convenience for callers/tests; atomic O_EXCL remains the real once fence."""
    if exists: raise ValueError('BACKUP_ONCE_ALREADY_CONSUMED')
