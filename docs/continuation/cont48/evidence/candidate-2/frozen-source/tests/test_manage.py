"""Independent lifecycle regressions: only dedicated children or fake kernel state.

No managed project process, user PID, provider or trading service is terminated.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time

import psutil
import pytest

from scripts import manage


class KernelProcess:
    """A non-child PID whose completed exit remains observable as ZOMBIE."""
    def __init__(self, pid, created, status=psutil.STATUS_SLEEPING, deny=False, refuses=False):
        self.pid = pid
        self.created = created
        self.phase = status
        self.deny = deny
        self.refuses = refuses
        self.signals = 0

    def create_time(self):
        return self.created

    def status(self):
        return self.phase

    def is_running(self):
        # psutil considers a zombie PID to exist until its parent reaps it.
        return True

    def terminate(self):
        if self.deny:
            raise psutil.AccessDenied(pid=self.pid)
        self.signals += 1
        if not self.refuses:
            self.phase = psutil.STATUS_ZOMBIE

    def wait(self, timeout=None):
        # A non-parent cannot reap this zombie: the old wait-only approach fails.
        raise psutil.TimeoutExpired(timeout, pid=self.pid)


def install_processes(monkeypatch, processes):
    def get_process(pid):
        if pid not in processes:
            raise psutil.NoSuchProcess(pid)
        return processes[pid]
    monkeypatch.setattr(psutil, 'Process', get_process)


def command_state(tmp_path, monkeypatch):
    state = {'worker': {'pid': 73001, 'created': 1000.0},
             'api': {'pid': 73002, 'created': 2000.0}, 'port': 18999}
    path = tmp_path / 'processes.json'
    path.write_text(json.dumps(state))
    monkeypatch.setenv('ASHARE_VAR_DIR', str(tmp_path))
    monkeypatch.setattr(sys, 'argv', ['manage.py', 'stop'])
    return state, path


def test_stops_only_its_real_dedicated_child():
    child = subprocess.Popen([sys.executable, '-c', 'import time; print("ready", flush=True); time.sleep(60)'],
                             stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == 'ready'
        created = psutil.Process(child.pid).create_time()
        manage.stop_managed_process({'pid': child.pid, 'created': created}, timeout=3)
        assert child.wait(timeout=3) is not None
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=3)
        child.stdout.close()


@pytest.mark.parametrize('phase,expected_signals', [(psutil.STATUS_ZOMBIE, 0), (psutil.STATUS_SLEEPING, 1)])
def test_exited_nonchild_does_not_require_parent_reaping(monkeypatch, phase, expected_signals):
    process = KernelProcess(73001, 1000.0, status=phase)
    install_processes(monkeypatch, {process.pid: process})
    manage.stop_managed_process({'pid': process.pid, 'created': 1000.0}, timeout=.1)
    assert process.signals == expected_signals
    assert process.phase == psutil.STATUS_ZOMBIE


def test_reused_pid_with_distinct_creation_identity_receives_no_signal(monkeypatch):
    process = KernelProcess(73001, 1000.05)
    install_processes(monkeypatch, {process.pid: process})
    manage.stop_managed_process({'pid': process.pid, 'created': 1000.0})
    assert process.signals == 0, 'A changed creation timestamp means a different process, even within 100 ms'


def test_stop_continues_other_service_after_access_denied_and_retains_retry_record(tmp_path, monkeypatch):
    state, path = command_state(tmp_path, monkeypatch)
    worker = KernelProcess(73001, 1000.0, deny=True)
    api = KernelProcess(73002, 2000.0)
    install_processes(monkeypatch, {worker.pid: worker, api.pid: api})
    with pytest.raises(SystemExit) as error:
        manage.main()
    assert 'worker' in str(error.value) and api.signals == 1
    assert json.loads(path.read_text()) == state


def test_timeout_is_bounded_continues_api_and_preserves_record(tmp_path, monkeypatch):
    state, path = command_state(tmp_path, monkeypatch)
    worker = KernelProcess(73001, 1000.0, refuses=True)
    api = KernelProcess(73002, 2000.0)
    install_processes(monkeypatch, {worker.pid: worker, api.pid: api})
    ticks = iter([500.0, 520.0])
    monkeypatch.setattr(manage.time, 'monotonic', lambda: next(ticks, 520.0))
    with pytest.raises(SystemExit) as error:
        manage.main()
    assert 'worker' in str(error.value)
    assert worker.signals == 1 and api.signals == 1
    assert json.loads(path.read_text()) == state


def test_stop_removes_record_when_all_services_exited_without_reaping(tmp_path, monkeypatch):
    _, path = command_state(tmp_path, monkeypatch)
    worker = KernelProcess(73001, 1000.0, status=psutil.STATUS_ZOMBIE)
    # API PID is already absent; either exit shape is a successful stop.
    install_processes(monkeypatch, {worker.pid: worker})
    manage.main()
    assert not path.exists() and worker.signals == 0


def test_startup_partial_api_record_can_be_stopped(tmp_path, monkeypatch):
    state, path = command_state(tmp_path, monkeypatch)
    state.pop('worker')
    state['status'] = 'STARTING'
    path.write_text(json.dumps(state))
    api = KernelProcess(73002, 2000.0)
    install_processes(monkeypatch, {api.pid: api})
    manage.main()
    assert api.signals == 1 and not path.exists()


def test_worker_readiness_needs_this_run_identity_and_fresh_heartbeat(tmp_path):
    import sqlite3
    root = tmp_path.resolve()
    assert not manage.worker_has_registered(root, 'new-worker', 2000)
    with sqlite3.connect(root / 'business.sqlite') as connection:
        connection.execute('CREATE TABLE worker_presence(id TEXT PRIMARY KEY,last_seen REAL)')
        connection.executemany('INSERT INTO worker_presence VALUES(?,?)',
                               [('old-worker', 2100), ('new-worker', 1999)])
    assert not manage.worker_has_registered(root, 'new-worker', 2000)
    with sqlite3.connect(root / 'business.sqlite') as connection:
        connection.execute("UPDATE worker_presence SET last_seen=2001 WHERE id='new-worker'")
    assert manage.worker_has_registered(root, 'new-worker', 2000)


def test_lifecycle_lock_excludes_other_process_and_releases(tmp_path):
    child_code = (
        'import sys\nfrom pathlib import Path\nfrom scripts.manage import lifecycle_lock\n'
        'with lifecycle_lock(Path(sys.argv[1])): print("acquired")\n'
    )
    with manage.lifecycle_lock(tmp_path):
        blocked = subprocess.run([sys.executable, '-c', child_code, str(tmp_path)],
                                 capture_output=True, text=True, timeout=10)
    assert blocked.returncode != 0 and '另一个启动或停止操作' in blocked.stderr
    released = subprocess.run([sys.executable, '-c', child_code, str(tmp_path)],
                              capture_output=True, text=True, timeout=10)
    assert released.returncode == 0 and released.stdout.strip() == 'acquired'
