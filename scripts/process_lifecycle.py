"""Controller-owned pre-business receipts. Never claim root exit proves tree exit."""
import hashlib,json,os,socket,subprocess,sys,time,uuid
from pathlib import Path
import psutil
from apps.api.process_start_gate import canonical,sha
from apps.api.release_runtime import safe_directory
from apps.api.workbench_writer import require_owner,owner_session


def spawn_bound(command,*,cwd,env,output,evidence_dir,role,require_control=False,parent_death_required=False):
    if sys.platform!='linux':raise RuntimeError('PROCESS_TREE_NATIVE_START_NOT_VALIDATED')
    if parent_death_required and not require_control:raise RuntimeError('PARENT_CONTROL_REQUIRED')
    if role not in ('api','worker'):raise ValueError('unsupported role')
    directory=safe_directory(evidence_dir);require_owner(directory);directory.mkdir(parents=True,exist_ok=True)
    nonce=uuid.uuid4().hex+uuid.uuid4().hex;intent=uuid.uuid4().hex
    control=owner_session(directory) if require_control else None
    runtime=Path(env['ASHARE_VAR_DIR']).resolve()
    if require_control and (not control or directory.resolve()==runtime or directory.resolve().is_relative_to(runtime) or runtime.is_relative_to(directory.resolve())):
        raise RuntimeError('START_CONTROL_DOMAIN_INVALID')
    parent_channel=child_channel=None;child=None
    child_env={**env,'ASHARE_PREEXEC_NONCE':nonce}
    # Caller cannot smuggle a previous handshake into a new launch.
    for name in ('ASHARE_START_ACK_FD','ASHARE_CONTROL_SESSION_SHA256','ASHARE_PARENT_DEATH_REQUIRED'):
        child_env.pop(name,None)
    kwargs={}
    try:
        if require_control:
            parent_channel,child_channel=socket.socketpair()
            parent_channel.settimeout(15)
            child_env.update(ASHARE_START_ACK_FD=str(child_channel.fileno()),ASHARE_CONTROL_SESSION_SHA256=sha(control))
            kwargs['pass_fds']=(child_channel.fileno(),)
            if parent_death_required:child_env['ASHARE_PARENT_DEATH_REQUIRED']='1'
        child=subprocess.Popen(command,cwd=cwd,env=child_env,stdin=subprocess.PIPE,stdout=output,stderr=output,**kwargs)
        if child_channel is not None:child_channel.close();child_channel=None
        created=psutil.Process(child.pid).create_time()
        root=str(Path(env['ASHARE_VAR_DIR']).resolve())
        module=Path(cwd)/('apps/api/main.py' if role=='api' else 'services/worker/main.py')
        receipt={'schema_version':'process-preexecution-binding-v1','id':intent,'role':role,
            'pid':child.pid,'created':created,'runtime_sha256':hashlib.sha256(root.encode()).hexdigest(),
            'worker_id':env.get('ASHARE_WORKER_ID'),'release_launch_id':env.get('ASHARE_RELEASE_LAUNCH_ID'),
            'module_sha256':hashlib.sha256(module.read_bytes()).hexdigest(),'command_sha256':sha(list(command)),
            'status':'BOUND_BEFORE_BUSINESS_RELEASE','tree_containment':'UNPROVEN','recovery_allowed':False}
        if require_control:
            receipt['control']={'session_sha256':sha(control),'pid':os.getpid(),'created':psutil.Process().create_time()}
        if parent_death_required:receipt['control']['parent_death']='SIGKILL_DIRECT_ROOT_ONLY'
        target=directory/(intent+'.json')
        fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_NOFOLLOW',0),0o600)
        with os.fdopen(fd,'wb') as handle:
            handle.write(canonical(receipt));handle.flush();os.fsync(handle.fileno())
        directory_fd=os.open(directory,os.O_RDONLY|getattr(os,'O_DIRECTORY',0))
        try:os.fsync(directory_fd)
        finally:os.close(directory_fd)
        # Gate release is strictly after durable receipt; a crash before release
        # leaves an unstarted business process, not evidence that it executed.
        child.stdin.write(canonical({'nonce':nonce,'sha256':sha(receipt),'receipt':receipt})+b'\n')
        child.stdin.flush();child.stdin.close()
        if require_control:
            deadline=time.monotonic()+15
            raw=b''
            while not raw.endswith(b'\n'):
                remaining=deadline-time.monotonic()
                if remaining<=0:raise RuntimeError('START_HANDSHAKE_TIMEOUT')
                parent_channel.settimeout(remaining)
                block=parent_channel.recv(min(4096,16385-len(raw)))
                if not block:raise RuntimeError('START_HANDSHAKE_EOF')
                raw+=block
                if len(raw)>16384:raise RuntimeError('START_HANDSHAKE_LIMIT')
            expected={'state':'READY','nonce':nonce,'receipt_sha256':sha(receipt),'pid':child.pid}
            if json.loads(raw)!=expected:raise RuntimeError('START_HANDSHAKE_IDENTITY_INVALID')
            if owner_session(directory)!=control or child.poll() is not None:
                raise RuntimeError('START_CONTROL_SESSION_CHANGED')
            parent_channel.sendall(canonical({'state':'GO','nonce':nonce,'receipt_sha256':sha(receipt)})+b'\n')
        return child,{'pid':child.pid,'created':created}
    except BaseException:
        if child is not None:
            if child.stdin and not child.stdin.closed:child.stdin.close()
            if child.poll() is None:child.terminate()
            try:child.wait(timeout=5)
            except subprocess.TimeoutExpired:child.kill();child.wait(timeout=5)
        raise
    finally:
        for channel in (parent_channel,child_channel):
            if channel is not None:channel.close()
