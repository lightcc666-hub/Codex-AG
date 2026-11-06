"""Shared storage primitives. API process owns writes; workers return results via API."""
from __future__ import annotations
import hashlib, json, os, sqlite3, threading, time, uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from fastapi import HTTPException

_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()
_local = threading.local()

def now():
    return datetime.now(timezone.utc).isoformat()

def uid(prefix='id'):
    return f'{prefix}_{uuid.uuid4().hex}'

def digest(obj):
    raw = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str).encode()
    return hashlib.sha256(raw).hexdigest()

def lock_for(path):
    key = str(Path(path).resolve())
    with _locks_guard:
        return _locks.setdefault(key, threading.RLock())

def storage_coordinator(var_dir):
    """Serialize API-owned writes and cross-database backup in this process.

    SQLite transaction locks remain the cross-process boundary. Research workers
    submit writes to the API; this mutex is not a distributed lock.
    """
    return lock_for(Path(var_dir) / '.storage-coordinator')

@contextmanager
def account_coordinator(var_dir, *, timeout=5.0):
    """Serialize account facts and STOP admission across local API processes.

    Acquire before any database transaction, in the same thread-lock order as
    database(). This is admission serialization, not a cross-database commit.
    Re-entry is scoped to the current thread and PID (including after fork).
    Linux is exercised in acceptance; Windows remains separately unverified.
    """
    from .workbench_writer import require_owner
    require_owner(var_dir)
    directory = Path(var_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    key = (os.getpid(), str(directory))
    with storage_coordinator(directory):
        held = getattr(_local, 'account_locks', None)
        if held is None:
            held = _local.account_locks = set()
        if key in held:
            yield
            return
        active = getattr(_local, 'connections', {})
        if any(Path(path).parent == directory for path in active):
            raise HTTPException(409, {'code': 'ACCOUNT_LOCK_ORDER_INVALID', 'message': '账户协调必须在数据库事务之前取得'})
        path = directory / '.account-write.lock'
        if path.is_symlink():
            raise HTTPException(409, {'code': 'ACCOUNT_LOCK_INVALID', 'message': '账户协调锁不能是符号链接'})
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        acquired = False
        try:
            if os.name == 'nt' and os.fstat(fd).st_size == 0:
                os.write(fd, b'\0')
            deadline = time.monotonic() + timeout
            while True:
                try:
                    if os.name == 'posix':
                        import fcntl
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    elif os.name == 'nt':
                        import msvcrt
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    else:
                        raise HTTPException(503, {'code': 'ACCOUNT_PLATFORM_UNSUPPORTED', 'message': '当前平台缺少已支持的账户协调锁'})
                    acquired = True
                    break
                except (BlockingIOError, PermissionError):
                    if time.monotonic() >= deadline:
                        raise HTTPException(503, {'code': 'ACCOUNT_COORDINATOR_BUSY', 'message': '账户事实正在处理，请查询原请求结果后重试'})
                    time.sleep(0.01)
            held.add(key)
            try:
                yield
            finally:
                held.remove(key)
        finally:
            if acquired:
                if os.name == 'posix':
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_UN)
                elif os.name == 'nt':
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            os.close(fd)

def connect(path):
    from .workbench_writer import require_owner, OwnerConnection
    path = Path(path)
    require_owner(path.parent)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5, check_same_thread=False, factory=OwnerConnection)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    conn.execute('PRAGMA busy_timeout=5000')
    conn.execute('PRAGMA journal_mode=WAL')
    return conn

@contextmanager
def database(var_dir, name='business.sqlite'):
    from .release_runtime import require_transaction
    require_transaction(var_dir)
    path = Path(var_dir) / name
    key = str(path.resolve())
    active = getattr(_local, 'connections', None)
    if active is None:
        active = _local.connections = {}
    callbacks = getattr(_local, 'commit_callbacks', None)
    if callbacks is None:
        callbacks = _local.commit_callbacks = {}
    with storage_coordinator(var_dir), lock_for(path):
        if key in active:
            conn = active[key]
            savepoint = 'nested_' + uuid.uuid4().hex
            callback_mark = len(callbacks[key])
            conn.execute('SAVEPOINT ' + savepoint)
            try:
                yield conn
                require_transaction(var_dir)
                conn.execute('RELEASE SAVEPOINT ' + savepoint)
            except Exception:
                conn.execute('ROLLBACK TO SAVEPOINT ' + savepoint)
                conn.execute('RELEASE SAVEPOINT ' + savepoint)
                del callbacks[key][callback_mark:]
                raise
            return
        conn = connect(path)
        active[key] = conn
        callbacks[key] = []
        committed = False
        try:
            conn.execute('BEGIN IMMEDIATE')
            yield conn
            require_transaction(var_dir)
            conn.commit()
            committed = True
        except Exception:
            conn.rollback()
            raise
        finally:
            active.pop(key, None)
            conn.close()
            pending = callbacks.pop(key, [])
        if committed:
            failure = None
            for callback in pending:
                try:callback()
                except Exception as exc:failure = failure or exc
            if failure is not None:raise failure

def after_commit(var_dir, callback, name='business.sqlite'):
    """Run only after the outermost actual commit; nested rollback discards hooks.

    A hook failure cannot undo committed SQLite facts. It propagates as an
    unknown outcome; publication recovery must reconcile those committed facts.
    """
    key = str((Path(var_dir) / name).resolve())
    callbacks = getattr(_local, 'commit_callbacks', {})
    if key not in getattr(_local, 'connections', {}) or key not in callbacks:
        raise RuntimeError('after_commit requires an active transaction')
    callbacks[key].append(callback)

def db(request, name='business.sqlite'):
    return database(request.app.state.var_dir, name)

def init_core(var_dir):
    with database(var_dir) as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS audit_events(id TEXT PRIMARY KEY,at TEXT NOT NULL,actor TEXT NOT NULL,action TEXT NOT NULL,resource TEXT NOT NULL,detail TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS api_idempotency(scope TEXT PRIMARY KEY,request_hash TEXT NOT NULL,status INTEGER NOT NULL,response TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS runtime_controls(id INTEGER PRIMARY KEY CHECK(id=1),stopped INTEGER NOT NULL,reason TEXT NOT NULL,updated_at TEXT NOT NULL);
        ''')
        c.execute('INSERT OR IGNORE INTO schema_migrations VALUES(1,?)',(now(),))
        c.execute('INSERT OR IGNORE INTO runtime_controls VALUES(1,0,?,?)',('研究/影子初始状态，实盘固定关闭',now()))

def audit(var_dir, actor, action, resource, detail=None):
    with database(var_dir) as c:
        c.execute('INSERT INTO audit_events VALUES(?,?,?,?,?,?)',(uid('audit'),now(),actor,action,resource,json.dumps(detail or {},ensure_ascii=False,default=str)))

def runtime_state(var_dir):
    with database(var_dir) as c:
        row = c.execute('SELECT * FROM runtime_controls WHERE id=1').fetchone()
        return dict(row) if row else {'stopped':0,'reason':'','updated_at':now()}

def is_stopped(var_dir):
    return bool(runtime_state(var_dir)['stopped'])

def require_running(var_dir):
    if is_stopped(var_dir):
        raise HTTPException(409, {'code':'RUNTIME_STOPPED','message':'系统已停止新增风险，请完成恢复检查后再恢复'})
