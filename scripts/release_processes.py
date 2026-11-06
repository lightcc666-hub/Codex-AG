"""Trusted local release process supervision; no package-selected commands."""
from __future__ import annotations
import hashlib, json, os, socket, sqlite3, subprocess, sys, time, uuid
from pathlib import Path
import httpx
import psutil
from apps.api.release_runtime import (BINDING, ReleaseRuntimeError, atomic_json,
                                     operation_lock, read_json, safe_directory, _file_lock)
from scripts.release_packages import verify_registered_release


def _env(root, binding, mode, port):
    env = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'LANG') if k in os.environ}
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1', OPENBLAS_NUM_THREADS='1',
               ASHARE_INSTALLATION_ROOT=str(root), ASHARE_RELEASE_GENERATION=binding['runtime_generation'],
               ASHARE_RELEASE_ID=binding['release_id'], ASHARE_RELEASE_EPOCH=str(binding['fencing_epoch']),
               ASHARE_RELEASE_MODE=mode, ASHARE_VAR_DIR=str(root/'generations'/binding['runtime_generation']),
               ASHARE_API_URL=f'http://127.0.0.1:{port}', ASHARE_PORT=str(port))
    return env


def _port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def _spawn(slot, env, log, module):
    log.parent.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, '-B', '-m', module]
    if module == 'uvicorn':
        runtime=Path(env['ASHARE_VAR_DIR'])
        marked=(runtime/'.workbench-writer.lock').exists() or (runtime/'.workbench-writer.lock').is_symlink()
        if marked:
            if not (slot/'apps/api/guarded_workbench.py').is_file():raise ReleaseRuntimeError('RELEASE_GUARDED_ENTRY_REQUIRED')
            command += ['apps.api.guarded_workbench:create_app','--factory','--workers','1']
        else:command += ['apps.api.main:app']
        command += ['--host', '127.0.0.1', '--port', env['ASHARE_PORT']]
    with log.open('ab') as output:
        if (slot/'apps/api/process_start_gate.py').is_file():
            from scripts.process_lifecycle import spawn_bound
            return spawn_bound(command,cwd=slot,env=env,output=output,
                evidence_dir=Path(env['ASHARE_INSTALLATION_ROOT'])/'lifecycle-evidence',
                role='api' if module=='uvicorn' else 'worker')
        child = subprocess.Popen(command, cwd=slot, env=env, stdout=output, stderr=output)
    try:
        return child, {'pid': child.pid, 'created': psutil.Process(child.pid).create_time()}
    except BaseException:
        child.terminate(); child.wait(timeout=5)
        raise


def _stop(record):
    try:
        process = psutil.Process(record['pid'])
        if process.create_time() != record['created']:
            raise ReleaseRuntimeError('RELEASE_PROCESS_IDENTITY_CHANGED')
        if process.status() == psutil.STATUS_ZOMBIE:
            return
        process.terminate()
        deadline=time.monotonic()+10
        while process.is_running() and process.status()!=psutil.STATUS_ZOMBIE:
            if time.monotonic()>=deadline:
                process.kill()
                deadline=time.monotonic()+5
                while process.is_running() and process.status()!=psutil.STATUS_ZOMBIE:
                    if time.monotonic()>=deadline:raise ReleaseRuntimeError('RELEASE_PROCESS_CLEANUP_REQUIRED')
                    time.sleep(.05)
                break
            time.sleep(.05)
    except psutil.NoSuchProcess:
        pass


def _health(child, port, token, binding, package):
    with httpx.Client(base_url=f'http://127.0.0.1:{port}', headers={'Authorization': 'Bearer '+token}, trust_env=False, timeout=2) as client:
        for _ in range(150):
            if child.poll() is not None:
                raise ReleaseRuntimeError('RELEASE_CANDIDATE_EXITED')
            try:
                response = client.get('/api/v1/release-identity')
                if response.status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(.1)
        else:
            raise ReleaseRuntimeError('RELEASE_HEALTH_TIMEOUT')
        identity = response.json()
        for key in ('release_id', 'runtime_generation', 'manifest_sha256', 'fencing_epoch'):
            if identity.get(key) != binding[key]:
                raise ReleaseRuntimeError('RELEASE_HEALTH_IDENTITY_MISMATCH')
        files = {r['path']:r for r in package['manifest']['file_manifest']}
        if identity['api_module_sha256'] != files['apps/api/main.py']['sha256']:
            raise ReleaseRuntimeError('RELEASE_LOADED_CODE_MISMATCH')
        assets = {}
        for name, row in files.items():
            if not name.startswith('apps/web/dist/'):
                continue
            rel = name.removeprefix('apps/web/dist/')
            url = '/' if rel == 'index.html' else '/'+rel
            result = client.get(url)
            digest = hashlib.sha256(result.content).hexdigest()
            if result.status_code != 200 or digest != row['sha256']:
                raise ReleaseRuntimeError('RELEASE_FRONTEND_MISMATCH')
            assets[rel] = digest
        return {**identity, 'frontend_sha256': assets, 'status':'PASS', 'probe':'ACTUAL_LOCAL_HTTP'}


def probe_candidate(install_root, binding):
    root = safe_directory(install_root)
    package = verify_registered_release(root, binding['release_id'])
    if package['manifest_sha256'] != binding['manifest_sha256']:
        raise ReleaseRuntimeError('RELEASE_PACKAGE_CHANGED')
    if read_json(root/'candidates'/(binding['runtime_generation']+'.json')) != binding:
        raise ReleaseRuntimeError('RELEASE_CANDIDATE_UNREGISTERED')
    var = root/'generations'/binding['runtime_generation']
    before = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in var.glob('*.sqlite')}
    port = _port()
    env = _env(root,binding,'CANDIDATE_READ_ONLY',port)
    receipt = root/'candidate-processes'/(binding['runtime_generation']+'.json')
    intent={'port':port,'runtime_generation':binding['runtime_generation'],'state':'LAUNCHING','launch_id':uuid.uuid4().hex}
    atomic_json(receipt,intent)
    env['ASHARE_RELEASE_LAUNCH_ID']=intent['launch_id']
    child=None;record={}
    try:
        child, record = _spawn(Path(package['slot_path']),env,root/'candidate-logs'/(binding['runtime_generation']+'.log'),'uvicorn')
        atomic_json(receipt, {**intent,**record,'state':'RUNNING'})
        token=read_json(root/'controller/auth_tokens.json')['owner']
        health=_health(child,port,token,binding,package)
        if health['mode']!='CANDIDATE_READ_ONLY' or health['config_sha256']!=binding['config_sha256']:
            raise ReleaseRuntimeError('RELEASE_CANDIDATE_STATE_MISMATCH')
        with httpx.Client(base_url=f'http://127.0.0.1:{port}',headers={'Authorization':'Bearer '+token},trust_env=False) as client:
            for method,path in [('GET','/api/v1/jobs'),('POST','/api/v1/runtime/resume'),('POST','/api/v1/internal/jobs/claim')]:
                result=client.request(method,path,json={} if method=='POST' else None,headers={'Idempotency-Key':'candidate-block-probe'})
                if result.status_code!=503:
                    raise ReleaseRuntimeError('RELEASE_CANDIDATE_WRITE_GATE_FAILED')
        if {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in var.glob('*.sqlite')}!=before:
            raise ReleaseRuntimeError('RELEASE_CANDIDATE_MUTATED_DATABASE')
        return {**health,'candidate_database_bytes_unchanged':True,'worker_started':False,'business_routes_blocked':True}
    finally:
        if child is not None:
            _stop(record)
            child.wait(timeout=5)
        with socket.socket() as sock:
            closed=sock.connect_ex(('127.0.0.1',port))!=0
        atomic_json(receipt,{**record,'port':port,'runtime_generation':binding['runtime_generation'],'state':'STOPPED','port_closed':closed})
        if not closed:
            raise ReleaseRuntimeError('RELEASE_CANDIDATE_CLEANUP_REQUIRED')


def _queue_clock(port, token, package):
    # Capabilities derive from the verified package, not a fallible HTTP response.
    files = {row['path'] for row in package['manifest']['file_manifest']}
    if 'apps/api/queue_clock.py' not in files:
        return {'status': 'UNSUPPORTED_LEGACY'}
    with httpx.Client(base_url=f'http://127.0.0.1:{port}',
                      headers={'Authorization': 'Bearer '+token}, trust_env=False,
                      follow_redirects=False, timeout=2) as client:
        response = client.get('/api/v1/queue-clock')
        if response.status_code != 200:
            raise ReleaseRuntimeError('RELEASE_QUEUE_CLOCK_DIAGNOSTIC_UNAVAILABLE')
        try:
            report = response.json()
        except ValueError:
            raise ReleaseRuntimeError('RELEASE_QUEUE_CLOCK_DIAGNOSTIC_INVALID') from None
        if not isinstance(report, dict) or report.get('status') not in ('HEALTHY', 'RECOVERY_REQUIRED'):
            raise ReleaseRuntimeError('RELEASE_QUEUE_CLOCK_DIAGNOSTIC_INVALID')
        return {key: report.get(key) for key in ('status', 'reason_code', 'clock_epoch')}


def start_active(install_root):
    root=safe_directory(install_root)
    with operation_lock(root):
        for request in (root/'operations').glob('*/request.json'):
            if not (request.parent/'result.json').exists():
                raise ReleaseRuntimeError('RELEASE_OPERATION_RECOVERY_REQUIRED')
        if any(read_json(p).get('state')!='STOPPED' for p in (root/'candidate-processes').glob('*.json')):
            raise ReleaseRuntimeError('RELEASE_CANDIDATE_CLEANUP_REQUIRED')
        active=read_json(root/'activation.json')
        var=root/'generations'/active['runtime_generation']
        binding=read_json(var/BINDING)
        if any(binding.get(k)!=active.get(k) for k in ('installation_id','release_id','manifest_sha256','runtime_generation','fencing_epoch')):
            raise ReleaseRuntimeError('RELEASE_BINDING_CHANGED')
        package=verify_registered_release(root,active['release_id'])
        pidfile=var/'processes.json'
        if pidfile.exists():raise ReleaseRuntimeError('RELEASE_ALREADY_RUNNING')
        if active['mode'] not in ('ACTIVE_RESEARCH','RECOVERY_REQUIRED'):
            raise ReleaseRuntimeError('RELEASE_ADMISSION_UNAVAILABLE')
        port=_port();env=_env(root,binding,active['mode'],port)
        state={'port':port,'status':'STARTING','runtime_generation':active['runtime_generation'],'worker_id':None,'launch_id':uuid.uuid4().hex}
        records=[];children=[]
        from apps.api.release_runtime import write_control_record
        write_control_record(root,var,'processes.json',state)
        env['ASHARE_RELEASE_LAUNCH_ID']=state['launch_id']
        try:
            api,record=_spawn(Path(package['slot_path']),env,var/'logs/release-api.log','uvicorn')
            records.append(record);children.append(api);state['api']=record;write_control_record(root,var,'processes.json',state)
            tokens=read_json(root/'controller/auth_tokens.json')
            health=_health(api,port,tokens['owner'],binding,package)
            clock = (_queue_clock(port, tokens['owner'], package)
                     if active['mode']=='ACTIVE_RESEARCH' else {'status':'RELEASE_RECOVERY_REQUIRED'})
            state['queue_clock'] = clock
            health['queue_clock'] = clock
            clock_blocked = active['mode']=='ACTIVE_RESEARCH' and clock['status'] == 'RECOVERY_REQUIRED'
            if active['mode']=='ACTIVE_RESEARCH' and not clock_blocked:
                worker_id='release-'+uuid.uuid4().hex
                env.update(ASHARE_WORKER_TOKEN=tokens['research_worker'],ASHARE_WORKER_ID=worker_id)
                started=time.time();worker,record=_spawn(Path(package['slot_path']),env,var/'logs/release-worker.log','services.worker.main')
                records.append(record);children.append(worker);state.update(worker=record,worker_id=worker_id);write_control_record(root,var,'processes.json',state)
                ready=False
                for _ in range(150):
                    if worker.poll() is not None:break
                    with sqlite3.connect((var/'business.sqlite').as_uri()+'?mode=ro',uri=True) as conn:
                        ready=bool(conn.execute('SELECT 1 FROM worker_presence WHERE id=? AND last_seen>=?',(worker_id,started)).fetchone())
                    if ready:break
                    time.sleep(.1)
                if not ready:raise ReleaseRuntimeError('RELEASE_WORKER_NOT_READY')
                worker_identity=read_json(var/'release-worker.json')
                files={r['path']:r for r in package['manifest']['file_manifest']}
                if worker_identity['worker_module_sha256']!=files['services/worker/main.py']['sha256'] or worker_identity['runtime_generation']!=binding['runtime_generation'] or worker_identity['fencing_epoch']!=binding['fencing_epoch']:
                    raise ReleaseRuntimeError('RELEASE_WORKER_IDENTITY_MISMATCH')
                health['worker']=worker_identity
            state['status']=('QUEUE_CLOCK_RECOVERY_REQUIRED' if clock_blocked else
                             ('READY' if active['mode']=='ACTIVE_RESEARCH' else 'RECOVERY_REQUIRED'))
            write_control_record(root,var,'processes.json',state)
            return {'status':state['status'],'port':port,'health':health,'live_enabled':False}
        except BaseException:
            for record,child in reversed(list(zip(records,children))):
                _stop(record)
                # A psutil exit observation is not the owning Popen's reaped exit.
                # Do not return from failed startup while our child can still run.
                child.wait(timeout=5)
            atomic_json(root/'activation.json',{**active,'mode':'RECOVERY_REQUIRED','startup_failure':True})
            write_control_record(root,var,'release-stop.json',{'status':'STOPPED','runtime_generation':active['runtime_generation'],'stopped_at':time.time(),'startup_failed':True})
            pidfile.unlink(missing_ok=True)
            raise


def stop_active(install_root):
    from apps.api.release_runtime import write_control_record
    root=safe_directory(install_root)
    with operation_lock(root):
        active=read_json(root/'activation.json');var=root/'generations'/active['runtime_generation'];pidfile=var/'processes.json'
        if not pidfile.exists():return {'status':'NO_PROCESS_RECORD'}
        state=read_json(pidfile)
        binding=read_json(var/BINDING)
        # A controller may have died after spawn but before persisting its PID.
        for record in _owned_processes(root,binding,state['launch_id'],candidate_only=False):_stop(record)
        for name in ('worker','api'):
            if name in state:_stop(state[name])
        # Process exit notification can precede final inherited descriptor teardown.
        # Do not certify stopped while any writer lease is still held.
        deadline=time.monotonic()+5
        while True:
            try:
                writers=_file_lock(root/'writers.lock');writers.close();break
            except ReleaseRuntimeError as exc:
                if exc.code!='RELEASE_RUNNING_OR_BUSY' or time.monotonic()>=deadline:raise
                time.sleep(.05)
        receipt={'status':'STOPPED','runtime_generation':active['runtime_generation'],'stopped_at':time.time(),'processes':{k:state[k] for k in ('api','worker') if k in state}}
        write_control_record(root,var,'release-stop.json',receipt);pidfile.unlink()
        return receipt


def _owned_processes(root,binding,launch_id,candidate_only=True):
    records=[]
    for process in psutil.process_iter(['pid','create_time','name']):
        try:
            if process.pid==os.getpid() or process.status()==psutil.STATUS_ZOMBIE:continue
            if 'python' not in (process.name() or '').lower():continue
            env=process.environ()
            if env.get('ASHARE_RELEASE_LAUNCH_ID')!=launch_id:continue
            if env.get('ASHARE_INSTALLATION_ROOT')!=str(root) or env.get('ASHARE_RELEASE_GENERATION')!=binding['runtime_generation']:continue
            expected_modes=('CANDIDATE_READ_ONLY',) if candidate_only else ('ACTIVE_RESEARCH','RECOVERY_REQUIRED')
            if env.get('ASHARE_RELEASE_MODE') not in expected_modes or env.get('ASHARE_RELEASE_ID')!=binding['release_id'] or env.get('ASHARE_RELEASE_EPOCH')!=str(binding['fencing_epoch']) or Path(process.cwd()).resolve()!=root/'releases'/binding['release_id']:
                raise ReleaseRuntimeError('RELEASE_PROCESS_IDENTITY_CHANGED')
            records.append({'pid':process.pid,'created':process.create_time()})
        except (psutil.NoSuchProcess,psutil.ZombieProcess):pass
        except psutil.AccessDenied:
            # Do not kill unproved processes; preserve the intent for a later retry.
            raise ReleaseRuntimeError('RELEASE_PROCESS_SCAN_DENIED')
    return records


def cleanup_candidates(install_root):
    """Controller must hold its exclusive locks. Stop only proved owned candidates."""
    root=safe_directory(install_root);results=[]
    for path in sorted((root/'candidate-processes').glob('*.json')):
        record=read_json(path)
        if record.get('state')=='STOPPED':continue
        generation=record['runtime_generation']
        binding=read_json(root/'candidates'/(generation+'.json'))
        if record.get('state')=='LAUNCHING':
            for owned in _owned_processes(root,binding,record['launch_id']):_stop(owned)
        try:
            if 'pid' not in record:raise psutil.NoSuchProcess(-1)
            process=psutil.Process(record['pid'])
            if process.create_time()!=record['created']:
                raise ReleaseRuntimeError('RELEASE_CANDIDATE_IDENTITY_CHANGED')
            if process.status()!=psutil.STATUS_ZOMBIE:
                env=process.environ()
                if env.get('ASHARE_RELEASE_MODE')!='CANDIDATE_READ_ONLY' or env.get('ASHARE_RELEASE_GENERATION')!=generation or Path(process.cwd()).resolve()!=root/'releases'/binding['release_id']:
                    raise ReleaseRuntimeError('RELEASE_CANDIDATE_IDENTITY_CHANGED')
                _stop(record)
        except psutil.NoSuchProcess:
            pass
        with socket.socket() as sock:closed=sock.connect_ex(('127.0.0.1',record['port']))!=0
        if not closed:raise ReleaseRuntimeError('RELEASE_CANDIDATE_CLEANUP_REQUIRED')
        result={**record,'state':'STOPPED','port_closed':True,'recovered':True}
        atomic_json(path,result);results.append(result)
    return results
