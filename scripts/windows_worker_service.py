"""Closed worker supervision integration; platform doubles only, never recovery authority."""
import os
import re
import threading
import time
from apps.api.process_start_gate import canonical
from apps.api.release_runtime import safe_directory
from apps.api.workbench_writer import owner_session
from scripts.windows_job_supervisor import CandidateJournal, JobSupervisorCandidate, SupervisorBlocked, serialized


class WorkerServiceCandidate:
    def __init__(self, runtime, *, _api=None):
        # Reject native backends before creating files or acquiring any resources.
        self.supervisor = JobSupervisorCandidate(persist=self._persist, _api=_api)
        self.pid = os.getpid()
        self.lock = threading.RLock()
        self.runtime = safe_directory(runtime)
        self.owner = owner_session(self.runtime)
        if not self.owner:
            raise SupervisorBlocked('WORKER_SERVICE_OWNER_REQUIRED')
        self.directory = safe_directory(self.runtime / 'windows-worker-candidate')
        self.journal = CandidateJournal(self.directory)
        self.request = None
        self.result = None
        self.failed = False
        self.serving = False

    def _check(self):
        safe_directory(self.runtime)
        safe_directory(self.directory)
        if owner_session(self.runtime) != self.owner:
            raise SupervisorBlocked('WORKER_SERVICE_OWNER_CHANGED')
        self.journal.pins.check()

    def _persist(self, receipt):
        self._check()
        self.journal.append({**receipt, 'owner_session': self.owner,
                             'request_id': self.request[0], 'role': 'worker'})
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
                    'backend': 'TEST_DOUBLE', 'role': 'worker'})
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
            self.result = self.supervisor.start(executable, ['-m', 'services.worker.main'], str(code_root), worker_env)
            self._check()
            return dict(self.result)
        except BaseException:
            self.failed = True
            self.supervisor.abort()
            raise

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
        result = self.supervisor.close()
        self.journal.pins.close()
        return result

    def serve(self, stop_event, *, interval=0.1):
        """Own handles through observation/cleanup; never restart or adopt a worker."""
        if os.getpid() != self.pid:
            raise SupervisorBlocked('JOB_SUPERVISOR_PROCESS_CHANGED')
        if not isinstance(interval, (float, int)) or not 0.01 <= interval <= 5:
            raise SupervisorBlocked('WORKER_POLL_INTERVAL_INVALID')
        with self.lock:
            if self.serving or self.failed or self.supervisor.state != 'RUNNING':
                raise SupervisorBlocked('WORKER_SERVICE_NOT_RUNNABLE')
            self.serving = True
        observation = None
        try:
            cancelling = False
            while True:
                if stop_event.is_set() and not cancelling:
                    observation = self.cancel()
                    cancelling = True
                else:
                    observation = self.poll()
                if observation['state'] == 'JOB_EMPTY_OBSERVED':
                    break
                time.sleep(interval)
        finally:
            cleanup = self.close()
            with self.lock:
                self.serving = False
        return {'observation': observation, 'cleanup': cleanup, 'recovery_allowed': False}
