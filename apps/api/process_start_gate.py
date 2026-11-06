"""Pre-business startup binding. This is NOT OS process-tree containment."""
import hashlib
import json
import os
from pathlib import Path
import re
import select
import socket
import sys
import time

_binding=None

def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def sha(value):return hashlib.sha256(canonical(value)).hexdigest()

def current_binding():
    if _binding is None or _binding['pid']!=os.getpid():return None
    return dict(_binding)


def await_start(role):
    global _binding
    # Candidate supervision never authorizes worker business execution.
    if os.getenv('ASHARE_JOB_CANDIDATE') is not None:
        raise RuntimeError('WINDOWS_JOB_WORKER_NOT_VALIDATED')
    nonce=os.environ.pop('ASHARE_PREEXEC_NONCE',None)
    parent_death=os.environ.pop('ASHARE_PARENT_DEATH_REQUIRED',None)
    ack_fd=os.environ.pop('ASHARE_START_ACK_FD',None)
    control_hash=os.environ.pop('ASHARE_CONTROL_SESSION_SHA256',None)
    if nonce is None and (ack_fd is not None or control_hash is not None or parent_death is not None):raise RuntimeError('PREEXEC_GATE_INVALID')
    if nonce is None and current_binding() is not None and current_binding().get('role')!=role:raise RuntimeError('PREEXEC_GATE_ROLE_CHANGED')
    if nonce is None:return current_binding()  # Existing unbound callers gain no evidence.
    if sys.platform!='linux' or not re.fullmatch('[a-f0-9]{64}',nonce):raise RuntimeError('PREEXEC_GATE_UNSUPPORTED')
    import psutil
    deadline=time.monotonic()+15;line=b''
    while not line.endswith(b'\n'):
        remaining=deadline-time.monotonic()
        if remaining<=0 or not select.select([sys.stdin],[],[],remaining)[0]:raise RuntimeError('PREEXEC_GATE_NOT_RELEASED')
        chunk=os.read(sys.stdin.fileno(),min(4096,16385-len(line)))
        if not chunk:raise RuntimeError('PREEXEC_GATE_INVALID')
        line+=chunk
        if len(line)>16384:raise RuntimeError('PREEXEC_GATE_INVALID')
    try:
        packet=json.loads(line);receipt=packet['receipt']
        root=str(Path(os.getenv('ASHARE_VAR_DIR','var')).resolve())
        module=Path(__file__).resolve().parents[2]/('apps/api/main.py' if role=='api' else 'services/worker/main.py')
        if (packet['nonce']!=nonce or packet['sha256']!=sha(receipt) or type(receipt['pid']) is not int or receipt['pid']!=os.getpid()
                or receipt['created']!=psutil.Process().create_time() or receipt['role']!=role
                or receipt['runtime_sha256']!=hashlib.sha256(root.encode()).hexdigest()
                or receipt['module_sha256']!=hashlib.sha256(module.read_bytes()).hexdigest()
                or receipt['command_sha256']!=sha(sys.orig_argv)
                or receipt['worker_id']!=os.getenv('ASHARE_WORKER_ID')
                or receipt['release_launch_id']!=os.getenv('ASHARE_RELEASE_LAUNCH_ID')
                or not re.fullmatch('[a-f0-9]{32}',receipt['id'])
                or receipt['schema_version']!='process-preexecution-binding-v1'
                or receipt['status']!='BOUND_BEFORE_BUSINESS_RELEASE' or receipt['recovery_allowed'] is not False
                or receipt['tree_containment']!='UNPROVEN'):
            raise ValueError()
    except (ValueError,KeyError,TypeError):raise RuntimeError('PREEXEC_GATE_INVALID') from None
    if ack_fd is not None or control_hash is not None or parent_death is not None or 'control' in receipt:
        channel=None
        try:
            control=receipt['control']
            if (not isinstance(ack_fd,str) or not ack_fd.isdecimal() or int(ack_fd)<3
                    or not isinstance(control_hash,str) or not re.fullmatch('[a-f0-9]{64}',control_hash)
                    or control['session_sha256']!=control_hash or type(control['pid']) is not int
                    or control['pid']!=os.getppid()
                    or psutil.Process(control['pid']).create_time()!=control['created']):raise ValueError()
            if parent_death is not None or 'parent_death' in control:
                if parent_death!='1' or control.get('parent_death')!='SIGKILL_DIRECT_ROOT_ONLY':raise ValueError()
                from .parent_death import arm_parent_death
                arm_parent_death(control['pid'])
            channel=socket.socket(fileno=int(ack_fd));channel.set_inheritable(False)
            if channel.family!=socket.AF_UNIX or channel.type!=socket.SOCK_STREAM:raise ValueError()
            channel.settimeout(max(0.001,deadline-time.monotonic()))
            channel.sendall(canonical({'state':'READY','nonce':nonce,'receipt_sha256':packet['sha256'],'pid':os.getpid()})+b'\n')
            raw=b''
            while not raw.endswith(b'\n'):
                remaining=deadline-time.monotonic()
                if remaining<=0:raise ValueError()
                channel.settimeout(remaining)
                block=channel.recv(min(4096,16385-len(raw)))
                if not block:raise ValueError()
                raw+=block
                if len(raw)>16384:raise ValueError()
            if json.loads(raw)!={'state':'GO','nonce':nonce,'receipt_sha256':packet['sha256']}:
                raise ValueError()
            if control['pid']!=os.getppid() or psutil.Process(control['pid']).create_time()!=control['created']:raise ValueError()
        except (ValueError,KeyError,TypeError,OSError,psutil.Error):
            raise RuntimeError('PREEXEC_HANDSHAKE_REJECTED') from None
        finally:
            if channel is not None:channel.close()
    _binding={'pid':os.getpid(),'role':role,'receipt_id':receipt['id'],'receipt_sha256':packet['sha256'],
              'tree_containment':'UNPROVEN','recovery_allowed':False}
    if 'control' in receipt:
        _binding['control_session_sha256']=receipt['control']['session_sha256']
        _binding['parent_death']=receipt['control'].get('parent_death','NOT_ARMED')
    return current_binding()
