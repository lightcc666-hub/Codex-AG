"""Offline, trusted local application releases. Never starts business workers."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from contextlib import closing, contextmanager

class ReleaseError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _fail(code, message):
    raise ReleaseError(code, message)


def _sha(value):
    raw = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    return hashlib.sha256(raw).hexdigest()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,100}', value):
        _fail('INVALID_ID', 'Identifier must be a bounded single path component')
    return value


def _root(path):
    path = Path(path).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        _fail('UNSAFE_PATH', 'Symlink installation/runtime roots are forbidden')
    return path.resolve()


def _read(path):
    _root(path)
    if path.is_symlink():
        _fail('UNSAFE_PATH', 'Symlink metadata is forbidden')
    return json.loads(path.read_text(encoding='utf-8'))


def _write(path, value):
    from apps.api.workbench_writer import require_owner
    require_owner(path.parent)
    from apps.api.release_runtime import atomic_json
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        _fail('UNSAFE_PATH', 'Symlink metadata is forbidden')
    atomic_json(path, value)


def _immutable(path, value):
    if path.exists():
        if _read(path) != value:
            _fail('IMMUTABLE_CONFLICT', 'Existing immutable receipt differs')
    else:
        _write(path, value)


def _locks(root):
    from apps.api.release_runtime import controller_locks
    return controller_locks(root)


def _package(root, release_id):
    from scripts.release_packages import verify_registered_release
    return verify_registered_release(root, _id(release_id))


def _active(root):
    path = root / 'activation.json'
    if not path.exists():
        _fail('NOT_INITIALIZED', 'Installation has no active generation')
    value = _read(path)
    _id(value['runtime_generation'])
    return value


def _runtime(root, activation):
    return _root(root / 'generations' / _id(activation['runtime_generation']))


def _schema(runtime):
    rows = []
    for path in sorted(runtime.glob('*.sqlite')):
        if path.is_symlink():
            _fail('UNSAFE_PATH', 'Database symlink is forbidden')
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as c:
            rows.append({'database': path.name, 'user_version': c.execute('PRAGMA user_version').fetchone()[0]})
    return rows


def _offline(runtime):
    """Conservative cooperative-process check; not a hostile OS-user sandbox."""
    import psutil
    if (runtime / 'processes.json').exists():
        _fail('RUNNING_OR_UNCERTAIN_PROCESS', 'Stop managed services and resolve their process record first')
    for process in psutil.process_iter(['pid', 'name', 'cmdline']):
        if process.pid == os.getpid():
            continue
        try:
            cmd = process.info.get('cmdline') or []
            relevant = any(x in ' '.join(cmd) for x in ('uvicorn', 'services.worker.main', 'scripts/manage.py'))
            if relevant and (process.environ().get('ASHARE_VAR_DIR') == str(runtime) or str(runtime) in cmd):
                _fail('RUNNING_WRITER', 'A managed application process still references this runtime')
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            _fail('PROCESS_OWNERSHIP_UNKNOWN', 'Cannot determine application process ownership')
    business = runtime / 'business.sqlite'
    if business.exists():
        with sqlite3.connect(business.as_uri() + '?mode=ro', uri=True) as c:
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='worker_presence'").fetchone():
                latest = c.execute('SELECT MAX(last_seen) FROM worker_presence').fetchone()[0]
                if latest is not None and latest > time.time() - 90:
                    stopped = runtime / 'release-stop.json'
                    binding = runtime / '.application-binding.json'
                    receipt = _read(stopped) if stopped.exists() else {}
                    identity = _read(binding) if binding.exists() else {}
                    if not (receipt.get('status') == 'STOPPED' and identity.get('runtime_generation') == receipt.get('runtime_generation')
                            and identity.get('installation_root') and isinstance(receipt.get('stopped_at'), (float, int)) and receipt['stopped_at'] >= latest):
                        _fail('RECENT_WORKER', 'A recent worker heartbeat requires a verified stop receipt or quiet period')


def _pending(runtime):
    with sqlite3.connect((runtime / 'business.sqlite').as_uri() + '?mode=ro', uri=True) as c:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        checks = [('jobs', "status IN ('RUNNING','CANCEL_REQUESTED')"),
                  ('training_attempts', "status IN ('RUNNING','OUTCOME_UNKNOWN')"),
                  ('training_reservations', "status IN ('RUNNING','OUTCOME_UNKNOWN')"),
                  ('budget_reservations', "actual_cents IS NULL AND status NOT IN ('CANCELLED','RELEASED')")]
        for table, predicate in checks:
            if table in tables and c.execute(f'SELECT 1 FROM {table} WHERE {predicate} LIMIT 1').fetchone():
                _fail('UNRESOLVED_WORK', 'Unresolved work or cost in ' + table)


def _config_digest(runtime):
    from apps.api.release_runtime import runtime_config_sha256
    return runtime_config_sha256(runtime)


def _compatibility(package, runtime, *, target=False):
    manifest = package['manifest']
    with sqlite3.connect((runtime / 'business.sqlite').as_uri() + '?mode=ro', uri=True) as c:
        settings = {r[0] for r in c.execute('SELECT key FROM settings')}
    config = manifest['config_contract']
    if not set(config['required_keys']) <= settings or set(config['forbidden_keys']) & settings:
        _fail('CONFIGURATION_INCOMPATIBLE', 'Configuration keys conflict with target contract')
    actual = {r['database']: r['user_version'] for r in _schema(runtime)}
    if actual.get('business.sqlite') in (2, 3, 4, 5, 6, 7):
        from apps.api.minute_schema import validate_schema
        with sqlite3.connect((runtime/'business.sqlite').as_uri()+'?mode=ro',uri=True) as c: validate_schema(c)
    if actual.get('business.sqlite') in (3, 4, 5, 6, 7):
        from apps.api.queue_clock import validate_schema
        with sqlite3.connect((runtime/'business.sqlite').as_uri()+'?mode=ro',uri=True) as c: validate_schema(c)
    if actual.get('business.sqlite') in (4, 5, 6, 7):
        from apps.api.research_failures import validate_schema
        with sqlite3.connect((runtime/'business.sqlite').as_uri()+'?mode=ro',uri=True) as c: validate_schema(c)
    if actual.get('business.sqlite') in (5, 6, 7):
        from apps.api.research_failures import validate_source_schema
        from apps.api.research_failure_revisions import validate_schema
        with sqlite3.connect((runtime/'business.sqlite').as_uri()+'?mode=ro',uri=True) as c:
            validate_source_schema(c); validate_schema(c)
    if actual.get('business.sqlite') in (6, 7):
        from apps.api.data_continuity import validate_schema
        with sqlite3.connect((runtime/'business.sqlite').as_uri()+'?mode=ro',uri=True) as c:
            validate_schema(c)
    if actual.get('business.sqlite') == 7:
        from apps.api.comparison_progress_schema import validate_schema
        with sqlite3.connect((runtime/'business.sqlite').as_uri()+'?mode=ro',uri=True) as c:
            validate_schema(c)
    if actual.get('research_catalog.sqlite') in (1, 2):
        from apps.api.document_checkpoints import validate_schema
        with sqlite3.connect((runtime/'research_catalog.sqlite').as_uri()+'?mode=ro',uri=True) as c: validate_schema(c)
    if actual.get('research_catalog.sqlite') == 2:
        from apps.api.library_index_health import validate_schema
        with sqlite3.connect((runtime/'research_catalog.sqlite').as_uri()+'?mode=ro',uri=True) as c: validate_schema(c)
    if actual.get('ledger_shadow.sqlite') in (1, 2, 3, 4):
        from apps.api.ledger_lifecycle_schema import validate_schema
        with sqlite3.connect((runtime/'ledger_shadow.sqlite').as_uri()+'?mode=ro',uri=True) as c:
            validate_schema(c)
    if actual.get('ledger_shadow.sqlite') in (2, 3, 4):
        from apps.api.research_simulation_schema import validate_schema as validate_bindings
        with sqlite3.connect((runtime/'ledger_shadow.sqlite').as_uri()+'?mode=ro',uri=True) as c:
            validate_bindings(c)
    if actual.get('ledger_shadow.sqlite') in (3, 4):
        from apps.api.ledger_cash_flow_schema import validate_schema as validate_flows
        with sqlite3.connect((runtime/'ledger_shadow.sqlite').as_uri()+'?mode=ro',uri=True) as c:
            validate_flows(c)
    if actual.get('ledger_shadow.sqlite') == 4:
        from apps.api.ledger_period_schema import validate_schema as validate_periods
        with sqlite3.connect((runtime/'ledger_shadow.sqlite').as_uri()+'?mode=ro',uri=True) as c:
            validate_periods(c)
    migrations = manifest.get('migrations', [])
    for migration in migrations:
        if migration not in [
            {'registered_id': 'comparison-execution-progress-v1', 'database': 'business.sqlite', 'from_version': 6, 'to_version': 7, 'reversible': True},
            {'registered_id': 'daily-page-ingestion-v1', 'database': 'business.sqlite', 'from_version': 5, 'to_version': 6, 'reversible': True},
            *[{'registered_id': 'ledger-period-reports-v1', 'database': 'ledger_shadow.sqlite', 'from_version': v, 'to_version': 4, 'reversible': True} for v in (2, 3)],
            *[{'registered_id': 'ledger-cash-flows-v1', 'database': 'ledger_shadow.sqlite', 'from_version': v, 'to_version': 3, 'reversible': True} for v in (0, 1, 2)],
            *[{'registered_id': 'research-simulation-bindings-v1', 'database': 'ledger_shadow.sqlite', 'from_version': v, 'to_version': 2, 'reversible': True} for v in (0, 1)],
            {'registered_id': 'ledger-lifecycle-v1', 'database': 'ledger_shadow.sqlite', 'from_version': 0, 'to_version': 1, 'reversible': True},
            {'registered_id': 'research-failure-revisions-v1', 'database': 'business.sqlite', 'from_version': 4, 'to_version': 5, 'reversible': True},
            {'registered_id': 'research-failure-review-v1', 'database': 'business.sqlite', 'from_version': 3, 'to_version': 4, 'reversible': True},
            *[{'registered_id': 'library-index-recovery-v1', 'database': 'research_catalog.sqlite', 'from_version': v, 'to_version': 2, 'reversible': True} for v in (0, 1)],
            *[{'registered_id': 'linux-queue-clock-v1', 'database': 'business.sqlite', 'from_version': v, 'to_version': 3, 'reversible': True} for v in (0, 1, 2)],
            {'registered_id': 'application-release-history-v1', 'database': 'business.sqlite', 'from_version': 0, 'to_version': 1, 'reversible': True},
            {'registered_id': 'offline-document-checkpoints-v1', 'database': 'research_catalog.sqlite', 'from_version': 0, 'to_version': 1, 'reversible': True},
            *[{'registered_id': 'offline-minute-metadata-v1', 'database': 'business.sqlite', 'from_version': v, 'to_version': 2, 'reversible': True} for v in (0, 1)]]:
            _fail('BLOCKED_REQUIRES_DECISION', 'Unknown or irreversible migration is not executable')
    if len({m['database'] for m in migrations}) != len(migrations):
        _fail('BLOCKED_REQUIRES_DECISION', 'Duplicate migration declarations are forbidden')
    for entry in manifest['schema_contract']:
        current = actual.get(entry['database'])
        if current is None:
            _fail('SCHEMA_MISMATCH', 'Required database is missing')
        if target:
            valid = current == entry['write_version']
        else:
            valid = current in entry['read_versions']
            if current != entry['write_version']:
                valid = valid and any(m['database'] == entry['database'] and m['from_version'] == current and m['to_version'] == entry['write_version'] for m in migrations)
        if not valid:
            _fail('SCHEMA_MISMATCH', 'Database user_version is incompatible: ' + entry['database'])
    return actual


def _tokens(root):
    path = root / 'controller' / 'auth_tokens.json'
    if not path.exists():
        _fail('CREDENTIALS_MISSING', 'Authoritative credential sidecar is missing; never regenerate')
    value = _read(path)
    roles = {'owner', 'researcher', 'viewer', 'library_worker', 'research_worker', 'evaluator'}
    if set(value) != roles or any(not isinstance(v, str) or not v for v in value.values()) or len(set(value.values())) != len(roles):
        _fail('CREDENTIALS_INVALID', 'Credential sidecar is incompatible')
    return value


def _backup(runtime):
    from apps.api.platform import create_backup, restore_backup
    manifest = create_backup(runtime)
    source = runtime / 'backups' / manifest['id']
    _validate_backup(source)
    # Real restoration is performed into the final new generation by caller.
    return {'source': str(source), 'backup_id': manifest['id'], 'manifest_sha256': _sha((source / 'manifest.json').read_bytes()),
            'files_verified': len(manifest['files'])}


def _validate_backup(source):
    source = _root(source)
    manifest = _read(source / 'manifest.json')
    if manifest.get('schema_version') != 1 or manifest.get('status') != 'VERIFIED':
        _fail('BACKUP_INVALID', 'Backup schema/status is unsupported')
    seen = set()
    for row in manifest['files']:
        path = Path(row['path'])
        if path.is_absolute() or '..' in path.parts or path.as_posix() != row['path'] or '\\' in row['path'] or path.as_posix() in seen or not path.parts:
            _fail('BACKUP_INVALID', 'Backup path is unsafe or duplicated')
        seen.add(path.as_posix())
        full = _root(source / path)
        if not full.is_relative_to(source) or not full.is_file() or _sha(full.read_bytes()) != row['sha256']:
            _fail('BACKUP_INVALID', 'Backup content does not match manifest')
    if not {'business.sqlite', 'research_catalog.sqlite'} <= seen:
        _fail('BACKUP_INVALID', 'Required databases are missing')
    return manifest


def _restore(receipt, target):
    from apps.api.platform import restore_backup
    source = Path(receipt['source'])
    _validate_backup(source)
    if _sha((source / 'manifest.json').read_bytes()) != receipt['manifest_sha256']:
        _fail('BACKUP_CHANGED', 'Frozen backup manifest changed')
    if target.exists():
        _fail('GENERATION_EXISTS', 'Never overwrite a generation')
    restore_backup(source, target)
    receipt['isolated_restore'] = 'PASS'
    receipt['database_integrity'] = 'PASS'


def _event(root, operation_id, state, **details):
    directory = root / 'operations' / operation_id / 'events'
    directory.mkdir(parents=True, exist_ok=True)
    sequence = len(list(directory.glob('*.json'))) + 1
    value = {'sequence': sequence, 'state': state, 'at': _now(), **details}
    _immutable(directory / f'{sequence:05}.json', value)
    return value



def _ensure_no_pending(root, own_operation=None):
    for receipt in (root / 'candidate-processes').glob('*.json'):
        if _read(receipt).get('state') != 'STOPPED':
            _fail('RECOVERY_REQUIRED', 'A candidate process needs explicit recovery')
    for request in (root / 'operations').glob('*/request.json'):
        if request.parent.name != own_operation and not (request.parent / 'result.json').exists():
            _fail('RECOVERY_REQUIRED', 'Another operation has an incomplete durable journal')


def _begin(root, operation_id, key, request):
    _id(operation_id)
    if not isinstance(key, str) or not key or len(key) > 200:
        _fail('INVALID_KEY', 'A bounded idempotency key is required')
    index = root / 'operation_keys' / (_sha(key.encode()) + '.json')
    identity = {'operation_id': operation_id, 'request_sha256': _sha(request)}
    if index.exists():
        if _read(index) != identity:
            _fail('IDEMPOTENCY_CONFLICT', 'Idempotency key already belongs to another request')
        result = root / 'operations' / operation_id / 'result.json'
        if result.exists():
            return _read(result)
        _fail('RECOVERY_REQUIRED', 'Previous attempt is incomplete; inspect before retry')
    path = root / 'operations' / operation_id / 'request.json'
    if path.exists():
        _fail('OPERATION_EXISTS', 'Operation ID already exists')
    _immutable(path, request)
    _immutable(index, identity)
    _event(root, operation_id, 'PREPARED')
    return None


def _finish(root, operation_id, result):
    _immutable(root / 'operations' / operation_id / 'result.json', result)
    return result


def _binding(root, package, activation):
    from apps.api.release_runtime import runtime_config_sha256
    return {'format_version': 1, 'fencing_epoch': activation['fencing_epoch'], 'installation_id': activation['installation_id'], 'installation_root': str(root),
            'runtime_generation': activation['runtime_generation'], 'release_id': package['release_id'],
            'manifest_sha256': package['manifest_sha256'], 'schema_contract': package['manifest']['schema_contract'],
            'config_sha256': runtime_config_sha256(_runtime(root, activation))}


def _candidate(root, package, activation, runtime):
    binding = _binding(root, package, activation)
    _immutable(runtime / '.application-binding.json', binding)
    _immutable(root / 'candidates' / (activation['runtime_generation'] + '.json'), binding)
    _write(runtime / 'auth_tokens.json', _tokens(root))
    (runtime / 'auth_tokens.json').chmod(0o600)
    from scripts.release_processes import probe_candidate
    return probe_candidate(root, binding)


@contextmanager
def _migration_connection(path):
    # A sqlite connection context commits but does not close. Finish committed
    # WAL work here, before the candidate's strict read-only byte snapshot.
    from apps.api.workbench_writer import require_owner
    require_owner(Path(path).parent)
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            yield connection
            require_owner(Path(path).parent)
        checkpoint = connection.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
        if checkpoint[0] != 0:
            _fail('MIGRATION_CHECKPOINT_BUSY',
                  'Migration committed to retained candidate; checkpoint blocked. '
                  'Keep candidate restricted and release readers before retrying.')


def _validate_business_v5(c):
    from apps.api.minute_schema import validate_schema as validate_minute
    from apps.api.queue_clock import validate_schema as validate_clock
    from apps.api.research_failures import validate_schema as validate_failures, validate_source_schema
    from apps.api.research_failure_revisions import validate_schema as validate_revisions
    validate_minute(c)
    validate_clock(c)
    validate_source_schema(c)
    validate_failures(c)
    validate_revisions(c)


def _migration(package, runtime, activation):
    for migration in package['manifest'].get('migrations', []):
        if migration['registered_id'] == 'comparison-execution-progress-v1' and migration != {
                'registered_id': 'comparison-execution-progress-v1', 'database': 'business.sqlite',
                'from_version': 6, 'to_version': 7, 'reversible': True}:
            _fail('BLOCKED_REQUIRES_DECISION', 'Unregistered comparison progress migration')
        if migration['registered_id'] == 'daily-page-ingestion-v1' and migration != {
                'registered_id': 'daily-page-ingestion-v1', 'database': 'business.sqlite',
                'from_version': 5, 'to_version': 6, 'reversible': True}:
            _fail('BLOCKED_REQUIRES_DECISION', 'Unregistered daily page migration')
        with _migration_connection(runtime / migration['database']) as c:
            c.execute('BEGIN IMMEDIATE')
            current = c.execute('PRAGMA user_version').fetchone()[0]
            if current == migration['to_version']:
                if migration['registered_id'] == 'comparison-execution-progress-v1':
                    _validate_business_v5(c)
                    from apps.api.data_continuity import validate_schema as validate_paging
                    from apps.api.comparison_progress_schema import validate_schema
                    validate_paging(c); validate_schema(c)
                if migration['registered_id'] == 'daily-page-ingestion-v1':
                    _validate_business_v5(c)
                    from apps.api.data_continuity import validate_schema
                    validate_schema(c)
                if migration['registered_id'] == 'ledger-period-reports-v1':
                    from apps.api.ledger_period_schema import validate_schema
                    validate_schema(c)
                if migration['registered_id'] == 'ledger-cash-flows-v1':
                    from apps.api.ledger_cash_flow_schema import validate_schema
                    validate_schema(c)
                if migration['registered_id'] == 'research-simulation-bindings-v1':
                    from apps.api.research_simulation_schema import validate_schema
                    validate_schema(c)
                if migration['registered_id'] == 'ledger-lifecycle-v1':
                    from apps.api.ledger_lifecycle_schema import validate_schema
                    validate_schema(c)
                if migration['registered_id'] == 'research-failure-revisions-v1':
                    from apps.api.minute_schema import validate_schema as validate_minute
                    from apps.api.queue_clock import validate_schema as validate_clock
                    from apps.api.research_failures import validate_schema as validate_failures, validate_source_schema
                    from apps.api.research_failure_revisions import validate_schema
                    validate_minute(c); validate_clock(c); validate_source_schema(c); validate_failures(c); validate_schema(c)
                if migration['registered_id'] == 'research-failure-review-v1':
                    from apps.api.minute_schema import validate_schema as validate_minute
                    from apps.api.queue_clock import validate_schema as validate_clock
                    from apps.api.research_failures import validate_schema
                    validate_minute(c); validate_clock(c); validate_schema(c)
                if migration['registered_id'] == 'library-index-recovery-v1':
                    from apps.api.document_checkpoints import validate_schema as validate_checkpoints
                    from apps.api.library_index_health import validate_schema, validate_catalog_schema
                    validate_checkpoints(c); validate_schema(c); validate_catalog_schema(c)
                if migration['registered_id'] == 'linux-queue-clock-v1':
                    from apps.api.minute_schema import validate_schema as validate_minute
                    from apps.api.queue_clock import validate_schema
                    validate_minute(c); validate_schema(c)
                if migration['registered_id'] == 'offline-minute-metadata-v1':
                    from apps.api.minute_schema import validate_schema
                    validate_schema(c)
                if migration['registered_id'] == 'offline-document-checkpoints-v1':
                    from apps.api.document_checkpoints import validate_schema
                    validate_schema(c)
                continue
            if current != migration['from_version']:
                _fail('SCHEMA_MISMATCH', 'Migration source version changed')
            if migration['registered_id'] == 'comparison-execution-progress-v1':
                _validate_business_v5(c)
                from apps.api.data_continuity import validate_schema as validate_paging
                from apps.api.comparison_progress_schema import apply_schema, validate_schema
                validate_paging(c); apply_schema(c); validate_schema(c)
                c.execute('PRAGMA user_version=7')
                continue
            if migration['registered_id'] == 'daily-page-ingestion-v1':
                # Reversible means the existing verified-backup rollback, not
                # destructive inverse DDL; later writes remain in its branch.
                _validate_business_v5(c)
                from apps.api.data_continuity import create_schema, validate_schema
                create_schema(c)
                validate_schema(c)
                c.execute('PRAGMA user_version=6')
                continue
            if migration['registered_id'] == 'ledger-period-reports-v1':
                from apps.api.ledger_cash_flow_schema import apply_schema as apply_flows
                from apps.api.ledger_period_schema import apply_schema, validate_schema
                if current==2: apply_flows(c)
                apply_schema(c)
                c.execute('PRAGMA user_version=4')
                validate_schema(c)
                continue
            if migration['registered_id'] == 'ledger-cash-flows-v1':
                from apps.api.ledger_lifecycle_schema import apply_schema as apply_lifecycle
                from apps.api.research_simulation_schema import apply_schema as apply_bindings
                from apps.api.ledger_cash_flow_schema import apply_schema, validate_schema
                if current == 0: apply_lifecycle(c)
                if current in (0, 1): apply_bindings(c)
                apply_schema(c)
                c.execute('PRAGMA user_version=3')
                validate_schema(c)
                continue
            if migration['registered_id'] == 'research-simulation-bindings-v1':
                from apps.api.ledger_lifecycle_schema import apply_schema as apply_lifecycle
                from apps.api.research_simulation_schema import apply_schema, validate_schema
                if current == 0: apply_lifecycle(c)
                apply_schema(c)
                c.execute('PRAGMA user_version=2')
                validate_schema(c)
                continue
            if migration['registered_id'] == 'ledger-lifecycle-v1':
                from apps.api.ledger_lifecycle_schema import apply_schema, validate_schema
                apply_schema(c)
                c.execute('PRAGMA user_version=1')
                validate_schema(c)
                if c.execute('PRAGMA foreign_key_check').fetchall():
                    _fail('SCHEMA_MISMATCH', 'Account lifecycle migration has foreign-key violations')
                continue
            if migration['registered_id'] == 'research-failure-revisions-v1':
                from apps.api.minute_schema import validate_schema as validate_minute
                from apps.api.queue_clock import validate_schema as validate_clock
                from apps.api.research_failures import validate_schema as validate_failures, validate_source_schema
                from apps.api.research_failure_revisions import apply_schema
                validate_minute(c); validate_clock(c); validate_source_schema(c); validate_failures(c); apply_schema(c)
                c.execute('PRAGMA user_version=5')
                continue
            if migration['registered_id'] == 'research-failure-review-v1':
                from apps.api.minute_schema import validate_schema as validate_minute
                from apps.api.queue_clock import validate_schema as validate_clock
                from apps.api.research_failures import apply_schema, validate_source_schema
                validate_minute(c); validate_clock(c); validate_source_schema(c); apply_schema(c)
                c.execute('PRAGMA user_version=4')
                continue
            if migration['registered_id'] == 'library-index-recovery-v1':
                from apps.api.document_checkpoints import apply_schema as apply_checkpoints
                from apps.api.library_index_health import apply_schema, validate_catalog_schema
                # The v33 source must be complete before adding recovery audit
                # structure. Never reconstruct a lost checkpoint as an empty table.
                validate_catalog_schema(c, require_receipts=False)
                apply_checkpoints(c); apply_schema(c)
                c.execute('PRAGMA user_version=2')
                continue
            if migration['registered_id'] == 'linux-queue-clock-v1':
                from apps.api.minute_schema import apply_schema as apply_minute
                from apps.api.queue_clock import apply_schema, initialize_state
                apply_minute(c); apply_schema(c); initialize_state(c)
                c.execute('PRAGMA user_version=3')
                continue
            if migration['registered_id'] == 'offline-document-checkpoints-v1':
                from apps.api.document_checkpoints import apply_schema
                apply_schema(c)
                c.execute('PRAGMA user_version=1')
                continue
            if migration['registered_id'] == 'offline-minute-metadata-v1':
                from apps.api.minute_schema import apply_schema
                apply_schema(c)
                c.execute('PRAGMA user_version=2')
                continue
            c.execute('CREATE TABLE application_release_history(activation_id TEXT PRIMARY KEY,release_id TEXT NOT NULL,manifest_sha256 TEXT NOT NULL,runtime_generation TEXT NOT NULL,config_sha256 TEXT NOT NULL,created_at TEXT NOT NULL)')
            c.execute('INSERT INTO application_release_history VALUES(?,?,?,?,?,?)',
                      (activation['activation_id'], package['release_id'], package['manifest_sha256'], activation['runtime_generation'], _config_digest(runtime), _now()))
            c.execute('PRAGMA user_version=1')


def _next(root, package, old, operation_id, mode):
    generation = old['generation'] + 1 if old else 1
    return {'format_version': 1, 'installation_id': old['installation_id'] if old else 'install_' + uuid.uuid4().hex,
            'activation_id': operation_id, 'generation': generation, 'release_id': package['release_id'],
            'manifest_sha256': package['manifest_sha256'], 'runtime_generation': 'generation_' + uuid.uuid4().hex,
            'fencing_epoch': old['fencing_epoch'] + 1 if old else 1, 'mode': mode}


def _publish(root, operation_id, activation, **details):
    _event(root, operation_id, 'POINTER_PREPARED', activation=activation, **details)
    _immutable(root / 'activations' / (activation['activation_id'] + '.json'), {'activation': activation, **details})
    _write(root / 'activation.json', activation)
    _event(root, operation_id, 'POINTER_COMMITTED', activation=activation)
    return _finish(root, operation_id, {'operation_id': operation_id, 'state': activation['mode'], 'activation': activation, **details})


def initialize_installation(install_root, *, approved_release_id, source_runtime, operation_id, idempotency_key):
    root = _root(install_root); root.mkdir(parents=True, exist_ok=True)
    source = _root(source_runtime)
    request = {'kind': 'INITIALIZE', 'release_id': approved_release_id, 'source_runtime': str(source)}
    with _locks(root):
        prior = _begin(root, operation_id, idempotency_key, request)
        if prior is not None: return prior
        _ensure_no_pending(root, operation_id)
        if (root / 'activation.json').exists(): _fail('ALREADY_INITIALIZED', 'Installation already active')
        _offline(source); _pending(source)
        package = _package(root, approved_release_id); _compatibility(package, source)
        if not (source / 'auth_tokens.json').exists(): _fail('CREDENTIALS_MISSING', 'Existing runtime credentials required')
        _immutable(root / 'controller' / 'auth_tokens.json', _read(source / 'auth_tokens.json'))
        (root / 'controller' / 'auth_tokens.json').chmod(0o600); _tokens(root)
        activation = _next(root, package, None, operation_id, 'ACTIVE_RESEARCH')
        backup = _backup(source); target = _runtime(root, activation)
        _restore(backup, target); _event(root, operation_id, 'BACKUP_VERIFIED', backup=backup)
        _migration(package, target, activation); _compatibility(package, target, target=True)
        health = _candidate(root, package, activation, target)
        return _publish(root, operation_id, activation, backup=backup, candidate_health=health, previous_activation=None)


def _precheck(root, release_id, own_operation=None):
    _ensure_no_pending(root, own_operation)
    old = _active(root)
    if old['mode'] != 'ACTIVE_RESEARCH': _fail('RECOVERY_REQUIRED', 'Current installation is not admitted')
    runtime = _runtime(root, old); _offline(runtime); _pending(runtime); _tokens(root)
    package = _package(root, release_id); _compatibility(package, runtime)
    return {'activation': old, 'release_id': release_id, 'manifest_sha256': package['manifest_sha256'],
            'environment_fingerprint': package['environment_fingerprint'], 'schema': _schema(runtime), 'config_sha256': _config_digest(runtime)}


def precheck(install_root, *, release_id):
    root = _root(install_root)
    with _locks(root):
        snapshot = _precheck(root, release_id)
        identifier = 'precheck_' + uuid.uuid4().hex
        receipt = {'precheck_id': identifier, 'created_at': _now(), 'snapshot': snapshot, 'snapshot_sha256': _sha(snapshot)}
        _immutable(root / 'prechecks' / (identifier + '.json'), receipt)
        return receipt


def activate(install_root, *, release_id, precheck_id, operation_id, idempotency_key, expected_generation):
    root = _root(install_root)
    request = {'kind': 'ACTIVATE', 'release_id': release_id, 'precheck_id': precheck_id, 'expected_generation': expected_generation}
    with _locks(root):
        prior = _begin(root, operation_id, idempotency_key, request)
        if prior is not None: return prior
        check = _read(root / 'prechecks' / (_id(precheck_id) + '.json'))
        current = _precheck(root, release_id, operation_id)
        if current['activation']['generation'] != expected_generation or current != check['snapshot']:
            _fail('STALE_PRECHECK', 'Precheck package/environment/schema/generation changed')
        old = current['activation']; package = _package(root, release_id)
        backup = _backup(_runtime(root, old)); activation = _next(root, package, old, operation_id, 'ACTIVE_RESEARCH')
        target = _runtime(root, activation); _restore(backup, target)
        _event(root, operation_id, 'BACKUP_VERIFIED', backup=backup)
        _migration(package, target, activation); _compatibility(package, target, target=True)
        _event(root, operation_id, 'MIGRATED')
        health = _candidate(root, package, activation, target)
        _event(root, operation_id, 'CANDIDATE_HEALTHY', evidence=health)
        return _publish(root, operation_id, activation, backup=backup, candidate_health=health, previous_activation=old)


def plan_rollback(install_root, *, target_activation_id):
    root = _root(install_root)
    with _locks(root):
        _ensure_no_pending(root)
        current = _active(root); _offline(_runtime(root, current)); _tokens(root)
        # Restore the snapshot taken immediately before the selected upgrade.
        record = _read(root / 'activations' / (_id(target_activation_id) + '.json'))
        target = record.get('previous_activation')
        if not target: _fail('NO_ROLLBACK_TARGET', 'Initial enrollment has no prior activation')
        package = _package(root, target['release_id'])
        backup = record['backup']; _validate_backup(Path(backup['source']))
        snapshot = {'current_activation': current, 'rollback_of': target_activation_id, 'target_activation': target,
                    'target_manifest_sha256': package['manifest_sha256'], 'backup': backup,
                    'branch_inventory': _inventory(_runtime(root, current)), 'mode': 'RECOVERY_REQUIRED',
                    'later_writes': 'RETAINED_BRANCH_NOT_AUTOMATICALLY_MERGED', 'reconciliation': 'UNKNOWN_UNTIL_EXPLICIT_REVIEW'}
        plan = {'plan_id': 'rollback_' + uuid.uuid4().hex, 'created_at': _now(), 'snapshot': snapshot, 'plan_sha256': _sha(snapshot)}
        _immutable(root / 'rollback_plans' / (plan['plan_id'] + '.json'), plan)
        return plan


def _inventory(runtime):
    rows=[]
    for path in sorted(runtime.rglob('*')):
        if path.is_symlink(): _fail('UNSAFE_PATH', 'Generation contains symlink')
        # SQLite's shared-memory WAL index is reconstructible coordination
        # state: read-only connections may change it without changing data.
        # Bind the main database AND WAL bytes as before; never exclude WAL.
        if path.name.endswith('.sqlite-shm') and path.with_name(path.name[:-4]).is_file():
            continue
        if path.is_file() and 'backups' not in path.relative_to(runtime).parts and path.name != 'auth_tokens.json':
            rows.append({'path': path.relative_to(runtime).as_posix(), 'sha256': _sha(path.read_bytes())})
    return {'files': rows, 'sha256': _sha(rows)}


def rollback(install_root, *, plan_id, plan_sha256, operation_id, idempotency_key, expected_generation):
    root = _root(install_root)
    request = {'kind': 'ROLLBACK', 'plan_id': plan_id, 'plan_sha256': plan_sha256, 'expected_generation': expected_generation}
    with _locks(root):
        prior = _begin(root, operation_id, idempotency_key, request)
        if prior is not None: return prior
        _ensure_no_pending(root, operation_id)
        plan = _read(root / 'rollback_plans' / (_id(plan_id) + '.json')); snapshot = plan['snapshot']; current = _active(root)
        _offline(_runtime(root, current)); _tokens(root)
        if plan_sha256 != _sha(snapshot) or plan['plan_sha256'] != plan_sha256 or current != snapshot['current_activation'] or current['generation'] != expected_generation or _inventory(_runtime(root, current)) != snapshot['branch_inventory']:
            _fail('STALE_PLAN', 'Rollback confirmation does not match current branch and recovery plan')
        package = _package(root, snapshot['target_activation']['release_id'])
        if package['manifest_sha256'] != snapshot['target_manifest_sha256']: _fail('STALE_PLAN', 'Target package changed')
        retained_backup = _backup(_runtime(root, current))
        # Prove the later branch backup recoverable too, retaining its restored copy.
        branch = root / 'retained_branches' / operation_id
        _restore(retained_backup, branch)
        activation = _next(root, package, current, operation_id, 'RECOVERY_REQUIRED')
        backup = dict(snapshot['backup']); target = _runtime(root, activation); _restore(backup, target)
        _compatibility(package, target, target=True)
        health = _candidate(root, package, activation, target)
        return _publish(root, operation_id, activation, backup=backup, previous_activation=current, candidate_health=health,
                        retained_branch={'runtime_generation': current['runtime_generation'], 'verified_backup': retained_backup,
                                         'restored_copy': str(branch), 'inventory': snapshot['branch_inventory']},
                        recovery_gate={'status': 'RECOVERY_REQUIRED', 'research_writes_allowed': False, 'paid_work_allowed': False,
                                       'trading_allowed': False, 'generic_resume_allowed': False})


def status(install_root):
    root = _root(install_root)
    return {'activation': _active(root), 'operations': list_operations(root)}


def list_operations(install_root):
    root = _root(install_root); result=[]
    for directory in sorted((root / 'operations').glob('*')):
        if not directory.is_dir(): continue
        result.append({'operation_id': directory.name, 'request': _read(directory / 'request.json'),
                       'events': [_read(p) for p in sorted((directory / 'events').glob('*.json'))],
                       'result': _read(directory / 'result.json') if (directory / 'result.json').exists() else None})
    return result


def recover(install_root):
    """Explicit orphan cleanup and journal closure; never an admission unlock."""
    from scripts.release_processes import cleanup_candidates
    root = _root(install_root)
    with _locks(root):
        cleanup = cleanup_candidates(root)
        path = root / 'activation.json'
        current = _active(root) if path.exists() else None
        if current is not None:
            _offline(_runtime(root, current))
        incomplete = [r['operation_id'] for r in list_operations(root) if r['result'] is None]
        if incomplete and current is not None:
            current = {**current, 'mode': 'RECOVERY_REQUIRED'}
            _write(path, current)
        for operation_id in incomplete:
            _event(root, operation_id, 'RECOVERY_REQUIRED', active_generation=current['runtime_generation'] if current else None)
            _finish(root, operation_id, {'operation_id': operation_id, 'state': 'RECOVERY_REQUIRED',
                    'active_generation': current['runtime_generation'] if current else None,
                    'automatic_resume': False, 'reason': 'Explicit recovery closed an incomplete attempt; inspect retained facts'})
        return {'state': 'RECOVERY_REQUIRED' if current is None else current['mode'], 'activation': current,
                'incomplete_operations': incomplete, 'candidate_cleanup': cleanup, 'automatic_resume': False}


def _record_failure(function):
    from functools import wraps
    @wraps(function)
    def wrapped(install_root, *args, **kwargs):
        try:
            return function(install_root, *args, **kwargs)
        except Exception as exc:
            # Preserve original failure, never disclose exception text (paths may contain secrets).
            root = _root(install_root); operation_id = kwargs.get('operation_id')
            if getattr(exc, 'code', None) not in ('IDEMPOTENCY_CONFLICT', 'OPERATION_EXISTS', 'RECOVERY_REQUIRED') and isinstance(operation_id, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,100}', operation_id):
                directory = root / 'operations' / operation_id
                if (directory / 'request.json').exists() and not (directory / 'result.json').exists():
                    try:
                        with _locks(root):
                            code = getattr(exc, 'code', type(exc).__name__)
                            _event(root, operation_id, 'FAILED', code=code)
                            # A pointer commit may have happened; do not describe it as an intact-old failure.
                            active_path = root / 'activation.json'
                            committed = active_path.exists() and _read(active_path).get('activation_id') == operation_id
                            if committed:
                                active = _read(active_path)
                                _write(active_path, {**active, 'mode': 'RECOVERY_REQUIRED'})
                            _finish(root, operation_id, {'operation_id': operation_id, 'state': 'RECOVERY_REQUIRED' if committed else 'FAILED_OLD_INTACT', 'error_code': code})
                    except Exception:
                        pass  # Incomplete durable request remains visibly recoverable, never auto-retried.
            raise
    return wrapped


initialize_installation = _record_failure(initialize_installation)
activate = _record_failure(activate)
rollback = _record_failure(rollback)
