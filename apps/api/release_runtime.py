"""Local managed-release admission. Legacy research directories remain unchanged.

The trusted controller supports offline Linux rehearsals. This is not an OS
sandbox against the same account deliberately bypassing the application.
"""
from __future__ import annotations
import atexit, hashlib, json, os, sqlite3, threading
from contextlib import contextmanager
from pathlib import Path

BINDING = '.application-binding.json'
_contexts = {}
_operation_owners = {}


class ReleaseRuntimeError(RuntimeError):
    def __init__(self, code, message=None):
        self.code = code
        super().__init__(message or code)


def canonical_sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()


def safe_directory(path):
    original = Path(path).absolute()
    if any(p.is_symlink() for p in (original, *original.parents)):
        raise ReleaseRuntimeError('RELEASE_SYMLINK_REJECTED')
    return original.resolve()


def read_json(path):
    path = Path(path)
    safe_directory(path.parent)
    if path.is_symlink():
        raise ReleaseRuntimeError('RELEASE_SYMLINK_REJECTED')
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        raise ReleaseRuntimeError('RELEASE_STATE_UNAVAILABLE') from None
    if not isinstance(value, dict):
        raise ReleaseRuntimeError('RELEASE_STATE_INVALID')
    return value


def atomic_json(path, value):
    from .workbench_writer import require_owner
    path = Path(path)
    require_owner(path.parent)
    _atomic_json(path, value)


def _atomic_json(path, value):
    path = Path(path)
    safe_directory(path.parent)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or (path.exists() and path.stat().st_nlink != 1):
        raise ReleaseRuntimeError('RELEASE_SYMLINK_REJECTED')
    temporary = path.with_name(path.name + '.pending')
    if temporary.is_symlink() or (temporary.exists() and temporary.stat().st_nlink != 1):
        raise ReleaseRuntimeError('RELEASE_SYMLINK_REJECTED')
    fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
    os.fchmod(fd,0o600)
    with os.fdopen(fd,'w', encoding='utf-8') as handle:
        json.dump(value, handle, ensure_ascii=False, sort_keys=True, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _file_lock(path, shared=False):
    if os.name != 'posix':
        raise ReleaseRuntimeError('RELEASE_PLATFORM_UNVERIFIED')
    import fcntl
    path = Path(path)
    safe_directory(path.parent)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ReleaseRuntimeError('RELEASE_SYMLINK_REJECTED')
    handle = path.open('a+b')
    try:
        fcntl.flock(handle.fileno(), (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise ReleaseRuntimeError('RELEASE_RUNNING_OR_BUSY') from None
    return handle


@contextmanager
def operation_lock(installation_root):
    root = safe_directory(installation_root)
    operation = _file_lock(root / 'operation.lock')
    key = (os.getpid(), threading.get_ident(), str(root))
    _operation_owners[key] = operation
    try:
        yield
    finally:
        _operation_owners.pop(key, None)
        operation.close()


@contextmanager
def controller_locks(installation_root):
    root = safe_directory(installation_root)
    with operation_lock(root):
        writers = _file_lock(root / 'writers.lock')
        try:
            yield
        finally:
            writers.close()


def runtime_config_sha256(var_dir):
    path = safe_directory(var_dir) / 'business.sqlite'
    if path.is_symlink() or not path.is_file():
        raise ReleaseRuntimeError('RELEASE_CONFIGURATION_UNAVAILABLE')
    try:
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as conn:
            rows = conn.execute('SELECT key,value FROM settings ORDER BY key').fetchall()
        return canonical_sha(dict(rows))
    except sqlite3.Error:
        raise ReleaseRuntimeError('RELEASE_CONFIGURATION_UNAVAILABLE') from None


def schema_versions(var_dir, contract):
    versions = {}
    for item in contract:
        name = item['database']
        if name not in ('business.sqlite', 'research_catalog.sqlite', 'ledger_shadow.sqlite', 'artifact_publication.sqlite'):
            raise ReleaseRuntimeError('RELEASE_SCHEMA_INVALID')
        path = safe_directory(var_dir) / name
        if path.is_symlink() or not path.is_file():
            raise ReleaseRuntimeError('RELEASE_SCHEMA_UNAVAILABLE')
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as conn:
            version = conn.execute('PRAGMA user_version').fetchone()[0]
            if name == 'business.sqlite' and version in (6, 7):
                from .data_continuity import validate_schema
                try:
                    validate_schema(conn)
                    if version == 7:
                        from .comparison_progress_schema import validate_schema as validate_progress
                        validate_progress(conn)
                except Exception as exc:
                    raise ReleaseRuntimeError('RELEASE_SCHEMA_INVALID') from exc
        if version not in item['read_versions'] or version != item['write_version']:
            raise ReleaseRuntimeError('RELEASE_SCHEMA_INCOMPATIBLE')
        versions[name] = version
    return versions


def _credentials(root, var):
    # Kept explicit so admission can run before importing any application module.
    ROLES=('owner','researcher','viewer','library_worker','research_worker','evaluator')
    values = read_json(root / 'controller/auth_tokens.json')
    if set(values) != set(ROLES) or any(not isinstance(v, str) or not v for v in values.values()) or len(set(values.values())) != len(values):
        raise ReleaseRuntimeError('RELEASE_CREDENTIALS_INVALID')
    if read_json(var / 'auth_tokens.json') != values:
        raise ReleaseRuntimeError('RELEASE_CREDENTIALS_MISMATCH')
    if os.getenv('ASHARE_OWNER_TOKEN'):
        raise ReleaseRuntimeError('RELEASE_CREDENTIAL_OVERRIDE')
    worker = os.getenv('ASHARE_WORKER_TOKEN')
    if worker and worker != values['research_worker']:
        raise ReleaseRuntimeError('RELEASE_CREDENTIAL_OVERRIDE')
    return values


class RuntimeContext:
    def __init__(self, root, var, binding, mode, role, code_root, lease, credentials):
        self.root, self.var, self.binding = root, var, binding
        self.mode, self.role, self.code_root = mode, role, code_root
        self.lease, self.credentials = lease, credentials
        self.closed = False
        self.launch_id = os.getenv('ASHARE_RELEASE_LAUNCH_ID')
        self.application_version=(code_root/'VERSION').read_text().strip()
        self.api_module_sha256=hashlib.sha256((code_root/'apps/api/main.py').read_bytes()).hexdigest()

    def check(self, *, writing=False):
        if self.closed:
            raise ReleaseRuntimeError('RELEASE_PROCESS_CLOSED')
        receipt_path=(self.root/'candidate-processes'/(self.binding['runtime_generation']+'.json')
                      if self.mode=='CANDIDATE_READ_ONLY' else self.var/'processes.json')
        receipt=read_json(receipt_path)
        valid_states=('LAUNCHING','RUNNING') if self.mode=='CANDIDATE_READ_ONLY' else ('STARTING','READY','RECOVERY_REQUIRED','QUEUE_CLOCK_RECOVERY_REQUIRED')
        if not self.launch_id or receipt.get('launch_id')!=self.launch_id or receipt.get('state' if self.mode=='CANDIDATE_READ_ONLY' else 'status') not in valid_states:
            raise ReleaseRuntimeError('RELEASE_LAUNCH_REVOKED')
        if read_json(self.var / BINDING) != self.binding:
            raise ReleaseRuntimeError('RELEASE_BINDING_CHANGED')
        if self.mode == 'CANDIDATE_READ_ONLY':
            if read_json(self.root / 'candidates' / (self.binding['runtime_generation'] + '.json')) != self.binding:
                raise ReleaseRuntimeError('RELEASE_CANDIDATE_UNREGISTERED')
        else:
            active = read_json(self.root / 'activation.json')
            for key in ('installation_id', 'runtime_generation', 'release_id', 'manifest_sha256', 'fencing_epoch'):
                if active.get(key) != self.binding.get(key):
                    raise ReleaseRuntimeError('RELEASE_STALE_GENERATION')
            if active.get('mode') != self.mode:
                raise ReleaseRuntimeError('RELEASE_ADMISSION_CHANGED')
        if writing and self.mode != 'ACTIVE_RESEARCH':
            raise ReleaseRuntimeError('RELEASE_RECOVERY_REQUIRED')
        return self

    def identity(self):
        self.check()
        if hashlib.sha256((self.code_root/'apps/api/main.py').read_bytes()).hexdigest()!=self.api_module_sha256:
            raise ReleaseRuntimeError('RELEASE_LOADED_CODE_CHANGED')
        return {'application_version':self.application_version,'release_id': self.binding['release_id'], 'runtime_generation': self.binding['runtime_generation'],
                'manifest_sha256': self.binding['manifest_sha256'], 'fencing_epoch': self.binding['fencing_epoch'],
                'mode': self.mode, 'role': self.role, 'api_module_sha256': self.api_module_sha256,
                'schema_versions': schema_versions(self.var, self.binding['schema_contract']),
                'config_sha256': runtime_config_sha256(self.var), 'live_enabled': False}

    def close(self):
        if not self.closed:
            self.closed = True
            if self.lease:
                self.lease.close()
            if _contexts.get(str(self.var)) is self:
                _contexts.pop(str(self.var), None)


def open_runtime(var_dir, *, role, code_root):
    if role == 'api':
        from .workbench_writer import require_owner
        require_owner(var_dir)
    var = safe_directory(var_dir)
    marked = (var / BINDING).exists() or (var / BINDING).is_symlink()
    supplied = any(os.getenv(k) for k in ('ASHARE_INSTALLATION_ROOT', 'ASHARE_RELEASE_GENERATION', 'ASHARE_RELEASE_ID', 'ASHARE_RELEASE_MODE', 'ASHARE_RELEASE_EPOCH'))
    if not marked and not supplied:
        return None
    if not marked or not supplied:
        raise ReleaseRuntimeError('RELEASE_BOOTSTRAP_REQUIRED')
    binding = read_json(var / BINDING)
    root = safe_directory(binding['installation_root'])
    if str(root) != os.getenv('ASHARE_INSTALLATION_ROOT'):
        raise ReleaseRuntimeError('RELEASE_INSTALLATION_MISMATCH')
    for env, key in (('ASHARE_RELEASE_GENERATION', 'runtime_generation'), ('ASHARE_RELEASE_ID', 'release_id'), ('ASHARE_RELEASE_EPOCH', 'fencing_epoch')):
        if os.getenv(env) != str(binding.get(key)):
            raise ReleaseRuntimeError('RELEASE_BOOTSTRAP_MISMATCH')
    if var != root / 'generations' / binding['runtime_generation']:
        raise ReleaseRuntimeError('RELEASE_GENERATION_PATH_INVALID')
    mode = os.getenv('ASHARE_RELEASE_MODE')
    if mode not in ('ACTIVE_RESEARCH', 'RECOVERY_REQUIRED', 'CANDIDATE_READ_ONLY') or (role == 'worker' and mode != 'ACTIVE_RESEARCH'):
        raise ReleaseRuntimeError('RELEASE_RECOVERY_REQUIRED')
    from scripts.release_packages import verify_registered_release
    release = verify_registered_release(root, binding['release_id'])
    slot = safe_directory(release['slot_path'])
    if safe_directory(code_root) != slot or release['manifest_sha256'] != binding['manifest_sha256']:
        raise ReleaseRuntimeError('RELEASE_CODE_IDENTITY_MISMATCH')
    if release['manifest']['schema_contract'] != binding['schema_contract']:
        raise ReleaseRuntimeError('RELEASE_SCHEMA_CONTRACT_MISMATCH')
    schema_versions(var, binding['schema_contract'])
    # Shared lifetime leases exclude all managed writers from offline switching.
    lease = None if mode == 'CANDIDATE_READ_ONLY' else _file_lock(root / 'writers.lock', shared=True)
    try:
        context = RuntimeContext(root, var, binding, mode, role, slot, lease, _credentials(root, var))
        context.worker_module_sha256 = next(row['sha256'] for row in release['manifest']['file_manifest'] if row['path']=='services/worker/main.py')
        context.check()
        if mode == 'CANDIDATE_READ_ONLY' and runtime_config_sha256(var) != binding['config_sha256']:
            raise ReleaseRuntimeError('RELEASE_CONFIGURATION_MISMATCH')
    except BaseException:
        if lease:
            lease.close()
        raise
    _contexts[str(var)] = context
    atexit.register(context.close)
    return context


def require_transaction(var_dir):
    from .workbench_writer import require_owner
    require_owner(var_dir)
    var = Path(var_dir).resolve()
    if not (var / BINDING).exists():
        return
    context = _contexts.get(str(var))
    if context is None:
        raise ReleaseRuntimeError('RELEASE_BOOTSTRAP_REQUIRED')
    context.check(writing=True)


def request_allowed(context, path):
    if context is None:
        return True
    context.check()
    return context.mode == 'ACTIVE_RESEARCH' or path in ('/api/v1/health', '/api/v1/release-identity') or not path.startswith('/api/')


def write_control_record(installation_root, runtime, name, value):
    """Narrow controller capability, never a generic runtime write exemption."""
    root, var = safe_directory(installation_root), safe_directory(runtime)
    handle = _operation_owners.get((os.getpid(), threading.get_ident(), str(root)))
    if handle is None or handle.closed:
        raise ReleaseRuntimeError('RELEASE_OPERATION_OWNER_REQUIRED')
    opened, named = os.fstat(handle.fileno()), (root/'operation.lock').stat(follow_symlinks=False)
    if (opened.st_dev,opened.st_ino)!=(named.st_dev,named.st_ino) or opened.st_nlink!=1:
        raise ReleaseRuntimeError('RELEASE_OPERATION_OWNER_CHANGED')
    allowed = {'processes.json':{'port','status','runtime_generation','worker_id','launch_id','api','worker','queue_clock'},
               'release-stop.json':{'status','runtime_generation','stopped_at','startup_failed','processes'}}
    if name not in allowed or not isinstance(value,dict) or set(value)-allowed[name]:
        raise ReleaseRuntimeError('RELEASE_CONTROL_RECORD_INVALID')
    scalar_types={'port':int,'status':str,'runtime_generation':str,'worker_id':str,'launch_id':str,'startup_failed':bool}
    if any(value.get(k) is not None and type(value[k]) is not t for k,t in scalar_types.items()):
        raise ReleaseRuntimeError('RELEASE_CONTROL_RECORD_INVALID')
    if 'stopped_at' in value and type(value['stopped_at']) not in (int,float):
        raise ReleaseRuntimeError('RELEASE_CONTROL_RECORD_INVALID')
    binding, active = read_json(var/BINDING), read_json(root/'activation.json')
    if (var != root/'generations'/str(binding.get('runtime_generation'))
            or binding.get('installation_root') != str(root)
            or value.get('runtime_generation') != binding.get('runtime_generation')
            or any(binding.get(k)!=active.get(k) for k in ('installation_id','runtime_generation','release_id','manifest_sha256','fencing_epoch'))):
        raise ReleaseRuntimeError('RELEASE_CONTROL_BINDING_CHANGED')
    # Reject secret-bearing/arbitrary nested payloads at this fixed control boundary.
    process_records = [value.get(k) for k in ('api','worker') if value.get(k) is not None]
    if 'processes' in value:
        if not isinstance(value['processes'],dict) or set(value['processes'])-{'api','worker'}:
            raise ReleaseRuntimeError('RELEASE_CONTROL_RECORD_INVALID')
        process_records += list(value['processes'].values())
    if any(not isinstance(r,dict) or set(r)!={'pid','created'} or type(r['pid']) is not int or r['pid']<=0 or type(r['created']) not in (int,float) for r in process_records):
        raise ReleaseRuntimeError('RELEASE_CONTROL_RECORD_INVALID')
    if 'queue_clock' in value and (not isinstance(value['queue_clock'],dict) or set(value['queue_clock'])-{'status','reason_code','clock_epoch'}):
        raise ReleaseRuntimeError('RELEASE_CONTROL_RECORD_INVALID')
    if any(v is not None and type(v) not in (str,int,float,bool) for v in value.get('queue_clock',{}).values()):
        raise ReleaseRuntimeError('RELEASE_CONTROL_RECORD_INVALID')
    _atomic_json(var/name, value)
