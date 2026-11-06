"""Independent local lifecycle fault probes; fake child handles only."""
from __future__ import annotations
import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from scripts import manage

@pytest.fixture
def start_harness(tmp_path, monkeypatch):
    project = tmp_path / 'project'
    index = project / 'apps/web/dist/index.html'
    index.parent.mkdir(parents=True)
    index.write_text('<html></html>')
    runtime = tmp_path / 'runtime'
    runtime.mkdir()
    (runtime / 'auth_tokens.json').write_text(json.dumps({'owner': 'fake-owner', 'research_worker': 'fake-worker'}))
    monkeypatch.setattr(manage, 'ROOT', project)
    monkeypatch.setenv('ASHARE_VAR_DIR', str(runtime))
    monkeypatch.setenv('ASHARE_PORT', '18767')
    monkeypatch.setattr(sys, 'argv', ['manage.py', 'start'])
    sock = Mock()
    sock.__enter__ = Mock(return_value=sock)
    sock.__exit__ = Mock(return_value=False)
    sock.connect_ex.return_value = 1
    monkeypatch.setattr(manage.socket, 'socket', Mock(return_value=sock))
    client = Mock()
    client.__enter__ = Mock(return_value=client)
    client.__exit__ = Mock(return_value=False)
    client.get.return_value = SimpleNamespace(is_success=True)
    import httpx
    monkeypatch.setattr(httpx, 'Client', Mock(return_value=client))
    api = Mock(pid=73011)
    api.poll.return_value = None
    api.wait.return_value = 0
    worker = Mock(pid=73012)
    worker.poll.return_value = None
    worker.wait.return_value = 0
    processes = {
        73011: Mock(create_time=Mock(return_value=1100.0), is_running=Mock(return_value=True), status=Mock(return_value='sleeping')),
        73012: Mock(create_time=Mock(return_value=1200.0), is_running=Mock(return_value=True), status=Mock(return_value='sleeping')),
    }
    import psutil
    def lookup(pid):
        if pid not in processes:
            raise psutil.NoSuchProcess(pid)
        return processes[pid]
    monkeypatch.setattr(psutil, 'Process', lookup)
    # Test manage's post-handshake ownership/cleanup contract. Real receipt and
    # IPC validation are exercised in test_process_start_binding/control_handshake.
    # Raw fake Popen handles cannot perform the newer restricted handshake.
    from scripts import process_lifecycle
    def bound_child(command, **kwargs):
        assert kwargs['require_control'] is True
        child=manage.subprocess.Popen(command)
        return child, {'pid':child.pid,'created':lookup(child.pid).create_time()}
    monkeypatch.setattr(process_lifecycle,'spawn_bound',bound_child)
    return SimpleNamespace(root=runtime, api=api, worker=worker, processes=processes)


def test_failed_worker_launch_cleans_up_api_before_returning(start_harness, monkeypatch):
    h = start_harness
    monkeypatch.setattr(manage.subprocess, 'Popen', Mock(side_effect=[h.api, OSError('injected worker launch failure')]))
    with pytest.raises((OSError, SystemExit, RuntimeError)):
        manage.main()
    assert h.api.terminate.called or h.processes[h.api.pid].terminate.called, 'API must be stopped when worker launch fails'
    assert not (h.root / 'processes.json').exists(), 'Successful rollback must leave no active managed record'


def test_start_does_not_overwrite_live_record_when_new_port_is_free(start_harness, monkeypatch):
    h = start_harness
    prior = {'api': {'pid': 73011, 'created': 1100.0}, 'worker': {'pid': 73012, 'created': 1200.0}, 'port': 18766}
    record = h.root / 'processes.json'
    record.write_text(json.dumps(prior))
    spawn = Mock(side_effect=[h.api, h.worker])
    monkeypatch.setattr(manage.subprocess, 'Popen', spawn)
    try:
        manage.main()
    except (SystemExit, RuntimeError):
        pass
    assert spawn.call_count == 0, 'Existing live runtime identity must block a second start even on a changed port'
    assert json.loads(record.read_text()) == prior, 'Previous ownership record must remain intact'


def test_missing_tokens_after_api_health_rolls_back_child(start_harness, monkeypatch):
    h = start_harness
    (h.root / 'auth_tokens.json').unlink()
    spawn = Mock(side_effect=[h.api, h.worker])
    monkeypatch.setattr(manage.subprocess, 'Popen', spawn)
    with pytest.raises((FileNotFoundError, SystemExit, RuntimeError)):
        manage.main()
    assert spawn.call_count == 1
    assert h.api.terminate.called or h.processes[h.api.pid].terminate.called, 'Missing startup credentials must not orphan the new API'
    assert not (h.root / 'processes.json').exists()


def test_worker_exit_before_ready_is_reported_and_children_cleaned(start_harness, monkeypatch, capsys):
    h = start_harness
    h.worker.poll.return_value = 1
    monkeypatch.setattr(manage.subprocess, 'Popen', Mock(side_effect=[h.api, h.worker]))
    try:
        manage.main()
    except (SystemExit, RuntimeError):
        pass
    assert '已启动' not in capsys.readouterr().out, 'A worker which already exited must not be announced as started'
    assert h.api.terminate.called or h.processes[h.api.pid].terminate.called, 'Failed readiness must roll back the healthy API too'
    assert not (h.root / 'processes.json').exists()


def test_stale_or_other_worker_presence_cannot_satisfy_new_start(tmp_path):
    import sqlite3
    db = tmp_path / 'business.sqlite'
    with sqlite3.connect(db) as connection:
        connection.execute('CREATE TABLE worker_presence(id TEXT PRIMARY KEY, last_seen REAL NOT NULL)')
        connection.executemany('INSERT INTO worker_presence VALUES(?,?)', [('old-worker', 999.0), ('new-worker', 90.0)])
    assert not manage.worker_has_registered(tmp_path, 'new-worker', 100.0)
    with sqlite3.connect(db) as connection:
        connection.execute('UPDATE worker_presence SET last_seen=101.0 WHERE id=?', ('new-worker',))
    assert manage.worker_has_registered(tmp_path, 'new-worker', 100.0)


def test_record_publication_failure_rolls_back_both_created_children(start_harness, monkeypatch):
    h = start_harness
    monkeypatch.setattr(manage.subprocess, 'Popen', Mock(side_effect=[h.api, h.worker]))
    original = manage.write_process_record
    calls = 0
    def fail_second_write(path, state):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError('injected record persistence failure')
        return original(path, state)
    monkeypatch.setattr(manage, 'write_process_record', fail_second_write)
    with pytest.raises(SystemExit):
        manage.main()
    assert h.api.terminate.called and h.worker.terminate.called
    assert h.api.wait.called and h.worker.wait.called
    assert not (h.root / 'processes.json').exists()


def test_cleanup_failure_retains_exact_api_identity_for_retry(start_harness, monkeypatch):
    h = start_harness
    h.api.terminate.side_effect = PermissionError('injected cleanup denial')
    monkeypatch.setattr(manage.subprocess, 'Popen', Mock(side_effect=[h.api, OSError('injected worker launch failure')]))
    with pytest.raises(SystemExit) as error:
        manage.main()
    state = json.loads((h.root / 'processes.json').read_text())
    assert state['status'] == 'CLEANUP_REQUIRED'
    assert state['api'] == {'pid': 73011, 'created': 1100.0}
    assert '73011' in str(error.value)
