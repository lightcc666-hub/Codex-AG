"""Closed worker supervision integration; platform doubles only, never recovery authority."""
import os
import re
import threading
import time
import socket
import json
import secrets
from apps.api.process_start_gate import canonical, sha
from apps.api.release_runtime import safe_directory
from apps.api.workbench_writer import owner_session
from scripts.windows_job_supervisor import CandidateJournal, JobSupervisorCandidate, SupervisorBlocked, serialized


class WorkerServiceCandidate:
    def __init__(self, runtime, *, _api=None, role="worker", control_directory=None, handshake_channel=None):
        if role not in ('api','worker'):raise SupervisorBlocked('JOB_ROLE_INVALID')
        if role=='api' and control_directory is None:raise SupervisorBlocked('JOB_CONTROL_DOMAIN_REQUIRED')
        if handshake_channel is not None:
            if (not isinstance(handshake_channel,socket.socket) or handshake_channel.family!=socket.AF_UNIX
                    or handshake_channel.type!=socket.SOCK_STREAM or control_directory is None):
                raise SupervisorBlocked('JOB_HANDSHAKE_CHANNEL_INVALID')
            handshake_channel.set_inheritable(False)
        self.channel=handshake_channel
        self.ready=False
        self.role=role
        # Reject native backends before creating files or acquiring any resources.
        self.supervisor = JobSupervisorCandidate(persist=self._persist, _api=_api)
        self.pid = os.getpid()
        self.lock = threading.RLock()
        self.runtime = safe_directory(runtime)
        self.control = safe_directory(control_directory) if control_directory is not None else self.runtime
        if control_directory is not None and (self.control==self.runtime or self.control.is_relative_to(self.runtime) or self.runtime.is_relative_to(self.control)):
            raise SupervisorBlocked('JOB_CONTROL_DOMAIN_INVALID')
        self.owner = owner_session(self.control)
        if not self.owner:
            raise SupervisorBlocked('WORKER_SERVICE_OWNER_REQUIRED')
        self.directory = safe_directory(self.control / ('windows-'+self.role+'-candidate'))
        self.journal = CandidateJournal(self.directory,handshake=self.channel is not None)
        self.request = None
        self.result = None
        self.failed = False
        self.serving = False

    def _check(self):
        safe_directory(self.runtime)
        safe_directory(self.directory)
        if owner_session(self.control) != self.owner:
            raise SupervisorBlocked('WORKER_SERVICE_OWNER_CHANGED')
        self.journal.pins.check()

    def _persist(self, receipt):
        self._check()
        self.journal.append({**receipt, 'owner_session': self.owner,
                             'request_id': self.request[0], 'role': self.role})
        self._check()

    @serialized
    def start(self, request_id, executable, code_root, env):
        if self.failed and self.journal.pins.fd is None:
            raise SupervisorBlocked('WORKER_START_OUTCOME_UNKNOWN')
        try:
            self._check()
        except BaseException:
            self.failed = True
            self.supervisor.abort()
            raise
        # Invalid or conflicting requests must not terminate an existing worker.
        if not isinstance(request_id, str) or not re.fullmatch('[a-f0-9]{32}', request_id):
            raise SupervisorBlocked('WORKER_REQUEST_INVALID')
        if not isinstance(env, dict) or any(not isinstance(k, str) or k.upper() in
                ('ASHARE_PREEXEC_NONCE', 'ASHARE_JOB_CANDIDATE') for k in env):
            raise SupervisorBlocked('WORKER_ENV_CONFLICT')
        args=['-m','services.worker.main']
        if self.role=='api':
            port=env.get('ASHARE_PORT','8000')
            if not isinstance(port,str) or not port.isdecimal() or not 1<=int(port)<=65535:raise SupervisorBlocked('JOB_API_PORT_INVALID')
            args=['-m','uvicorn','apps.api.guarded_workbench:create_app','--factory','--workers','1','--host','127.0.0.1','--port',str(int(port))]
        request = (request_id, executable, str(code_root), dict(env))
        if self.request is not None:
            if request != self.request:
                raise SupervisorBlocked('WORKER_REQUEST_CONFLICT')
            if self.failed or self.result is None:
                raise SupervisorBlocked('WORKER_START_OUTCOME_UNKNOWN')
            return dict(self.result)
        try:
            self.request = request
            # Never delete/reuse this intent, including after a clean observed exit.
            # Existing intents from another object/process require evidence not yet available.
            target = self.directory / 'service-intent.json'
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
            encoded = canonical({'request_id': request_id, 'owner_session': self.owner,
                    'session': self.supervisor.session, 'recovery_allowed': False,
                    'backend': 'TEST_DOUBLE', 'role': self.role})
            with os.fdopen(fd, 'wb') as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            directory_fd = os.open(self.directory, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
            self.journal.pins.bind(target.name, encoded)
            self._check()
            worker_env = {**env, 'ASHARE_VAR_DIR': str(self.runtime), 'ASHARE_JOB_CANDIDATE': '1'}
            self.result = self.supervisor.start(executable, args, str(code_root), worker_env)
            self._check()
            if self.channel is not None:self._handshake()
            return dict(self.result)
        except BaseException:
            self.failed = True
            if self.channel is not None:self.channel.close()
            self.supervisor.abort()
            raise

    def _handshake(self):
        # Root is resumed into a synthetic business gate, NOT a native admission.
        challenge={'role':self.role,'request_id':self.request[0],
                   'owner_session_sha256':sha(self.owner),'session':self.supervisor.session,
                   'process':self.result['process'],'runtime_sha256':sha(str(self.runtime)),
                   'request_sha256':sha(list(self.request)),
                   'nonce':secrets.token_hex(32),'backend':'TEST_DOUBLE'}
        digest=sha(challenge);deadline=time.monotonic()+2
        try:
            self.channel.settimeout(2)
            self.channel.sendall(canonical({'state':'CHALLENGE','binding':challenge})+b'\n')
            raw=b''
            while not raw.endswith(b'\n'):
                remaining=deadline-time.monotonic()
                if remaining<=0:raise SupervisorBlocked('JOB_HANDSHAKE_TIMEOUT')
                self.channel.settimeout(remaining)
                block=self.channel.recv(min(4096,16385-len(raw)))
                if not block:raise SupervisorBlocked('JOB_HANDSHAKE_EOF')
                raw+=block
                if len(raw)>16384:raise SupervisorBlocked('JOB_HANDSHAKE_LIMIT')
            expected={'state':'READY','binding_sha256':digest,'nonce':challenge['nonce']}
            if json.loads(raw)!=expected:raise SupervisorBlocked('JOB_HANDSHAKE_REJECTED')
            self._check()
            self._persist(self.supervisor.receipt('READY',binding_sha256=digest))
            self._check()
            remaining=deadline-time.monotonic()
            if remaining<=0:raise SupervisorBlocked('JOB_HANDSHAKE_TIMEOUT')
            self.channel.settimeout(remaining)
            self.channel.sendall(canonical({'state':'GO','binding_sha256':digest})+b'\n')
            self.ready=True
        finally:
            self.channel.close()

    @serialized
    def poll(self):
        try:
            self._check()
            result = self.supervisor.poll()
            self._check()
            return result
        except BaseException:
            self.failed = True
            self.supervisor.abort()
            raise

    @serialized
    def cancel(self):
        try:
            self._check()
            result = self.supervisor.cancel()
            self._check()
            return result
        except BaseException:
            self.failed = True
            self.supervisor.abort()
            raise

    @serialized
    def close(self):
        self.failed = True
        if self.channel is not None:self.channel.close()
        result = self.supervisor.close()
        self.journal.pins.close()
        return result

    def serve(self, stop_event, *, interval=0.1):
        # Reuse the persistent supervision path for one or both existing Job roles.
        from scripts.persistent_supervision import supervise_job_candidates
        result=supervise_job_candidates([self],stop_event,interval=interval)
        return {'observation':result['observations'][self.role],
                'cleanup':result['cleanup'][self.role],'recovery_allowed':False}
