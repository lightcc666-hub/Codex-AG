"""Controller-owned pre-business receipts. Never claim root exit proves tree exit."""
import hashlib,json,os,subprocess,sys,uuid
from pathlib import Path
import psutil
from apps.api.process_start_gate import canonical,sha
from apps.api.release_runtime import safe_directory
from apps.api.workbench_writer import require_owner


def spawn_bound(command,*,cwd,env,output,evidence_dir,role):
    if sys.platform!='linux':raise RuntimeError('PROCESS_TREE_NATIVE_START_NOT_VALIDATED')
    if role not in ('api','worker'):raise ValueError('unsupported role')
    directory=safe_directory(evidence_dir);require_owner(directory);directory.mkdir(parents=True,exist_ok=True)
    nonce=uuid.uuid4().hex+uuid.uuid4().hex;intent=uuid.uuid4().hex
    child=subprocess.Popen(command,cwd=cwd,env={**env,'ASHARE_PREEXEC_NONCE':nonce},stdin=subprocess.PIPE,stdout=output,stderr=output)
    try:
        created=psutil.Process(child.pid).create_time()
        root=str(Path(env['ASHARE_VAR_DIR']).resolve())
        module=Path(cwd)/('apps/api/main.py' if role=='api' else 'services/worker/main.py')
        receipt={'schema_version':'process-preexecution-binding-v1','id':intent,'role':role,
            'pid':child.pid,'created':created,'runtime_sha256':hashlib.sha256(root.encode()).hexdigest(),
            'worker_id':env.get('ASHARE_WORKER_ID'),'release_launch_id':env.get('ASHARE_RELEASE_LAUNCH_ID'),
            'module_sha256':hashlib.sha256(module.read_bytes()).hexdigest(),'command_sha256':sha(list(command)),
            'status':'BOUND_BEFORE_BUSINESS_RELEASE','tree_containment':'UNPROVEN','recovery_allowed':False}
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
        return child,{'pid':child.pid,'created':created}
    except BaseException:
        if child.stdin and not child.stdin.closed:child.stdin.close()
        if child.poll() is None:child.terminate()
        try:child.wait(timeout=5)
        except subprocess.TimeoutExpired:child.kill();child.wait(timeout=5)
        raise
