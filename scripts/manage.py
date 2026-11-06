"""Cross-platform local lifecycle; no Docker or external services required."""
from __future__ import annotations
import argparse,json,os,socket,sqlite3,subprocess,sys,time,uuid
from contextlib import contextmanager
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def stop_managed_process(record, timeout=10):
    """Stop only the recorded process, including orphan children under container PID 1."""
    import psutil
    try:
        process=psutil.Process(record['pid'])
        if process.create_time()!=record['created']:return
        if process.status()==psutil.STATUS_ZOMBIE:return
        process.terminate()
        deadline=time.monotonic()+timeout
        while process.is_running() and process.status()!=psutil.STATUS_ZOMBIE:
            if time.monotonic()>=deadline:raise psutil.TimeoutExpired(timeout,pid=process.pid)
            time.sleep(.05)
    except psutil.NoSuchProcess:
        return

@contextmanager
def lifecycle_lock(root):
    """Serialize start/stop; kernel ownership is released even after a crash."""
    with (root / 'lifecycle.lock').open('a+b') as handle:
        if handle.tell() == 0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit('另一个启动或停止操作正在运行，请稍后重试') from None
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == 'nt':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def write_process_record(path, state):
    temporary = path.with_name(path.name + '.tmp')
    try:
        with temporary.open('w', encoding='utf-8') as handle:
            json.dump(state, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        if sys.platform=='linux':
            directory_fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(directory_fd)
            finally:os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


def worker_has_registered(root, worker_id, started_at):
    path = root / 'business.sqlite'
    if not path.exists():
        return False
    try:
        connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=.2)
        try:
            return bool(connection.execute(
                'SELECT 1 FROM worker_presence WHERE id=? AND last_seen>=?',
                (worker_id, started_at)).fetchone())
        finally:
            connection.close()
    except sqlite3.Error:
        return False


def start_services(root, pidfile):
    # Startup coordinator owns control metadata; API alone owns data storage.
    from apps.api.workbench_writer import RuntimeWriter
    control=root.parent/('.'+root.name+'-lifecycle')
    with RuntimeWriter(control):
        return _start_services(root,pidfile)


def _start_services(root, pidfile, *, persistent=False, cancel_requested=None):
    import httpx
    import psutil
    if pidfile.exists():
        raise SystemExit('已有受管理进程记录；请先运行 stop 核对并停止原进程，再启动')
    port = int(os.getenv('ASHARE_PORT', '8000'))
    with socket.socket() as sock:
        if sock.connect_ex(('127.0.0.1', port)) == 0:
            raise SystemExit(f'端口{port}已占用，请先检查服务')
    if not (ROOT / 'apps/web/dist/index.html').exists():
        raise SystemExit('请先运行安装脚本或在 apps/web 执行 npm run build')
    worker_id = 'trusted-' + uuid.uuid4().hex
    env = os.environ.copy()
    env.update(ASHARE_VAR_DIR=str(root), ASHARE_API_URL=f'http://127.0.0.1:{port}')
    logs = root / 'logs'
    logs.mkdir(exist_ok=True)
    children = []
    state = {'port': port, 'status': 'STARTING', 'worker_id': worker_id}
    if persistent:
        state['supervisor']={'pid':os.getpid(),'created':psutil.Process().create_time()}
        state['tree_exit_proven']=False
        write_process_record(pidfile,state)

    def spawn(name, command):
        if cancel_requested is not None and cancel_requested():raise RuntimeError('SUPERVISION_CANCELLED_DURING_START')
        with (logs / (name + '.log')).open('a') as output:
            from scripts.process_lifecycle import spawn_bound
            child, record = spawn_bound(command,cwd=ROOT,env=env,output=output,
                evidence_dir=root.parent/('.'+root.name+'-lifecycle'),role=name,require_control=True,parent_death_required=persistent)
        children.append((name, child))
        state[name] = record
        write_process_record(pidfile, state)
        return child

    try:
        api = spawn('api', [sys.executable, '-m', 'uvicorn', 'apps.api.guarded_workbench:create_app', '--factory', '--workers', '1',
                            '--host', '127.0.0.1', '--port', str(port)])
        ready = False
        with httpx.Client(trust_env=False) as client:
            for _ in range(100):
                if cancel_requested is not None and cancel_requested():raise RuntimeError('SUPERVISION_CANCELLED_DURING_START')
                if api.poll() is not None:
                    break
                try:
                    ready = client.get(f'http://127.0.0.1:{port}/api/v1/health', timeout=1).is_success
                except httpx.HTTPError:
                    pass
                if ready:
                    break
                time.sleep(.1)
        if not ready:
            raise RuntimeError('API未就绪')
        tokens = json.loads((root / 'auth_tokens.json').read_text())
        owner_token = tokens['owner']
        env.pop('ASHARE_OWNER_TOKEN', None)
        env.update(ASHARE_WORKER_TOKEN=tokens['research_worker'], ASHARE_WORKER_ID=worker_id)
        clock = local_queue_clock(root)
        state['queue_clock'] = clock
        if clock['status'] not in ('HEALTHY', 'UNSUPPORTED_LEGACY'):
            state.update(status='QUEUE_CLOCK_RECOVERY_REQUIRED', worker_id=None)
            write_process_record(pidfile, state)
            print(f'诊断API已启动：http://127.0.0.1:{port}；队列时钟需显式恢复，worker未启动')
            if persistent:raise RuntimeError('SUPERVISED_CLOCK_RECOVERY_FORBIDDEN')
            return
        started_at = time.time()
        worker = spawn('worker', [sys.executable, '-m', 'services.worker.main'])
        ready = False
        for _ in range(100):
            if cancel_requested is not None and cancel_requested():raise RuntimeError('SUPERVISION_CANCELLED_DURING_START')
            if api.poll() is not None or worker.poll() is not None:
                break
            if worker_has_registered(root, worker_id, started_at):
                ready = True
                break
            time.sleep(.1)
        if not ready:
            raise RuntimeError('独立worker未就绪')
        state.update(status='READY', worker_id=worker_id)
        write_process_record(pidfile, state)
    except BaseException as error:
        failures = []
        for name, child in reversed(children):
            try:
                if child.poll() is None:
                    child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
            except Exception:
                failures.append(name)
        if failures:
            state['status'] = 'CLEANUP_REQUIRED'
            try:
                write_process_record(pidfile, state)
            except OSError:
                pass
            identities = ', '.join(f'{name} PID={child.pid}' for name, child in children if name in failures)
            raise SystemExit('启动失败，部分子进程未能停止；请检查进程记录后运行 stop：' + identities) from error
        if persistent:
            state['status']='SUPERVISION_STOPPED_TREE_UNPROVEN'
            write_process_record(pidfile,state)
        else:pidfile.unlink(missing_ok=True)
        raise SystemExit('启动失败，已停止本次创建的子进程；请查看 ' + str(logs) +
                         '（' + type(error).__name__ + '）') from None
    print(f'已启动：http://127.0.0.1:{port}\n登录令牌：' + owner_token,flush=True)
    return children,state


def stop_services(pidfile):
    import psutil
    if not pidfile.exists():
        print('无受管理进程记录')
        return
    state = json.loads(pidfile.read_text())
    if 'supervisor' in state:
        stop_managed_process(state['supervisor'],timeout=20)
        for name in ('worker','api'):
            if name in state:stop_managed_process(state[name])
        raise SystemExit('SUPERVISION_TREE_EXIT_UNPROVEN：根进程已请求停止；保留监督记录，禁止自动恢复或删除。')
    failures = []
    for name in ('worker', 'api'):
        if name not in state:
            continue  # Interrupted startup can leave an API-only record.
        try:
            stop_managed_process(state[name])
        except (psutil.TimeoutExpired, psutil.AccessDenied) as exc:
            failures.append(f'{name}: {exc}')
    if failures:
        raise SystemExit('部分进程未停止，已保留记录供重试：' + '; '.join(failures))
    pidfile.unlink()
    print('已停止本地进程；持久业务停止状态未改变')


def inspect_process(record):
    """Report identity without signalling or trusting a recycled PID."""
    import math
    import psutil
    if record is None:
        return {'status': 'MISSING_RECORD'}
    if (not isinstance(record, dict) or type(record.get('pid')) is not int
            or record['pid'] <= 0 or type(record.get('created')) not in (int, float)
            or not math.isfinite(record['created'])):
        return {'status': 'INVALID_RECORD'}
    try:
        process = psutil.Process(record['pid'])
        if process.create_time() != record['created']:
            return {'status': 'PID_REUSED'}
        state = process.status()
        if state == psutil.STATUS_ZOMBIE:
            return {'status': 'ZOMBIE'}
        if state in (psutil.STATUS_STOPPED, psutil.STATUS_TRACING_STOP):
            return {'status': 'STOPPED'}
        if state == psutil.STATUS_DEAD or not process.is_running():
            return {'status': 'DEAD'}
        return {'status': 'RUNNING'}
    except psutil.NoSuchProcess:
        return {'status': 'DEAD'}
    except psutil.AccessDenied:
        return {'status': 'ACCESS_DENIED'}


def inspect_worker(root, worker_id, now=None, max_age=30):
    import math
    if not isinstance(worker_id, str) or not worker_id:
        return {'status': 'MISSING_ID'}
    path = root / 'business.sqlite'
    if not path.is_file():
        return {'status': 'MISSING_DATABASE'}
    try:
        connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=.2)
        try:
            row = connection.execute('SELECT last_seen FROM worker_presence WHERE id=?', (worker_id,)).fetchone()
        finally:
            connection.close()
    except sqlite3.Error:
        return {'status': 'UNREADABLE_DATABASE'}
    if row is None:
        return {'status': 'MISSING_HEARTBEAT'}
    try:
        age = (time.time() if now is None else now) - float(row[0])
    except (TypeError, ValueError):
        return {'status': 'INVALID_HEARTBEAT'}
    if not math.isfinite(age):
        return {'status': 'INVALID_HEARTBEAT'}
    return {'status': 'CLOCK_SKEW' if age < 0 else ('FRESH' if age <= max_age else 'STALE'),
            'age_seconds': round(age, 3), 'max_age_seconds': max_age}


def inspect_api(port):
    import httpx
    if type(port) is not int or not 1 <= port <= 65535:
        return {'status': 'INVALID_PORT'}
    try:
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=1) as client:
            deadline = time.monotonic() + 1
            with client.stream('GET', f'http://127.0.0.1:{port}/api/v1/health') as response:
                if response.status_code != 200:
                    return {'status': 'UNHEALTHY', 'http_status': response.status_code}
                content = bytearray()
                for chunk in response.iter_bytes():
                    content.extend(chunk)
                    if len(content) > 65536 or time.monotonic() > deadline:
                        return {'status': 'INVALID_RESPONSE'}
                body = json.loads(content)
                valid = isinstance(body, dict) and body.get('status') == 'ok' and body.get('scope') == 'process_only'
                return {'status': 'HEALTHY' if valid else 'INVALID_RESPONSE', 'scope': 'process_only'}
    except httpx.HTTPError:
        return {'status': 'UNREACHABLE'}
    except ValueError:
        return {'status': 'INVALID_RESPONSE'}


def local_queue_clock(root):
    # Compatibility applies to old code, never to a missing clock schema.
    if not (ROOT / 'apps/api/queue_clock.py').is_file():
        return {'status': 'UNSUPPORTED_LEGACY'}
    from apps.api.queue_clock import diagnose
    report = diagnose(root)
    return {key: report.get(key) for key in ('status', 'reason_code', 'clock_epoch')}


def diagnose_services(root):
    """Read-only snapshot: process health is not trading/provider readiness."""
    import platform
    pidfile = root / 'processes.json'
    record_status = 'MISSING'
    state = {}
    if pidfile.exists():
        try:
            state = json.loads(pidfile.read_text(encoding='utf-8'))
            if not isinstance(state, dict):
                raise ValueError('record must be an object')
            record_status = 'PRESENT'
        except (OSError, ValueError):
            state = {}
            record_status = 'INVALID'
    processes = {name: inspect_process(state.get(name)) for name in ('api', 'worker')}
    api = inspect_api(state.get('port'))
    worker = inspect_worker(root, state.get('worker_id'))
    lifecycle_status = state.get('status') if state.get('status') in ('READY', 'STARTING', 'CLEANUP_REQUIRED', 'QUEUE_CLOCK_RECOVERY_REQUIRED') else 'UNKNOWN'
    clock = local_queue_clock(root)
    supervisor=inspect_process(state.get('supervisor')) if 'supervisor' in state else {'status':'NOT_CONFIGURED'}
    operational = (supervisor['status'] in ('RUNNING','NOT_CONFIGURED') and clock['status'] in ('HEALTHY', 'UNSUPPORTED_LEGACY') and record_status == 'PRESENT' and lifecycle_status == 'READY' and all(p['status'] == 'RUNNING' for p in processes.values())
                   and api['status'] == 'HEALTHY' and worker['status'] == 'FRESH')
    return {'python': platform.python_version(), 'platform': platform.platform(),
            'supervisor':supervisor,'tree_exit_proven':False,
            'frontend_built': (ROOT / 'apps/web/dist/index.html').is_file(),
            'process_record': record_status, 'lifecycle_status': lifecycle_status, 'processes': processes, 'api_health': api,
            'worker_heartbeat': worker, 'queue_clock': clock, 'status': 'LOCAL_SERVICES_HEALTHY' if operational else 'DEGRADED',
            'scope': 'local process diagnostics only; provider/data/trading readiness unverified',
            'live_enabled': False}


def main():
    parser=argparse.ArgumentParser(description='衡川量化本地服务管理')
    parser.add_argument('action',choices=['check','start','supervise','stop','status','diagnose','backup','restore','token'])
    parser.add_argument('--mode',choices=['workbench','offline-research'],default='workbench')
    parser.add_argument('--source');parser.add_argument('--target');args=parser.parse_args()
    if args.mode!='workbench' and args.action!='check':parser.error('--mode 仅适用于 check')
    if sys.platform=='win32' and args.action in ('start','supervise','backup','restore'):
        raise SystemExit('WINDOWS_WORKBENCH_NOT_VALIDATED：完整工作台、备份迁移入口保持关闭；请用 check --mode offline-research 检查离线候选')
    root=Path(os.getenv('ASHARE_VAR_DIR',ROOT/'var')).resolve()
    if args.action=='check':
        from first_use_readiness import inspect_checkout,display
        report=inspect_checkout(ROOT,mode=args.mode);display(report)
        raise SystemExit(2 if report['status']=='BLOCKED' else 0)
    if args.action not in ('status','diagnose'):root.mkdir(parents=True,exist_ok=True)
    pidfile=root/'processes.json'
    if args.action=='supervise':
        from scripts.persistent_supervision import supervise
        supervise(root,pidfile)
    elif args.action in ('start','stop'):
        with lifecycle_lock(root):
            if args.action=='start':start_services(root,pidfile)
            else:stop_services(pidfile)
    elif args.action=='token':
        print(json.loads((root/'auth_tokens.json').read_text())['owner'])
    elif args.action in ('status','diagnose'):
        report=diagnose_services(root)
        print(json.dumps(report,ensure_ascii=False,indent=2))
        raise SystemExit(0 if report['status']=='LOCAL_SERVICES_HEALTHY' else 1)
    elif args.action=='backup':
        # Online backups go through API write coordinator; offline helper requires stopped processes.
        if pidfile.exists():raise SystemExit('运行中请在设置页创建备份，或停止服务后使用离线命令')
        from apps.api.platform import create_backup
        print(json.dumps(create_backup(root),ensure_ascii=False,indent=2))
    elif args.action=='restore':
        if not args.source or not args.target:raise SystemExit('需要 --source 备份目录 --target 新的空目录')
        from apps.api.platform import restore_backup
        report=restore_backup(args.source,args.target);print('恢复并校验成功：'+report['id'])

if __name__=='__main__':main()
