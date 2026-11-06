"""Clock-blocked startup retains diagnostics and requires explicit offline recovery."""
import json
import contextlib
import io
import socket
import sqlite3
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from apps.api import queue_clock as clock
from apps.api.main import create_app
from scripts import manage, release_processes as processes
from scripts import queue_clock_recovery as recovery


def test_package_without_clock_keeps_old_capability(monkeypatch):
    client = Mock(side_effect=AssertionError('old package needs no new endpoint'))
    monkeypatch.setattr(httpx, 'Client', client)
    assert processes._queue_clock(1, 'fixture', {'manifest': {'file_manifest': []}})['status'] == 'UNSUPPORTED_LEGACY'


@pytest.mark.parametrize('status,body', [(404, {}), (200, {}), (200, {'status':'UNSUPPORTED_LEGACY'})])
def test_clock_capable_package_cannot_bypass_missing_endpoint(monkeypatch, status, body):
    client = Mock(); client.__enter__ = Mock(return_value=client); client.__exit__ = Mock(return_value=False)
    client.get.return_value = Mock(status_code=status, json=Mock(return_value=body))
    monkeypatch.setattr(httpx, 'Client', Mock(return_value=client))
    with pytest.raises(processes.ReleaseRuntimeError):
        processes._queue_clock(1, 'fixture', {'manifest': {'file_manifest':[{'path':'apps/api/queue_clock.py'}]}})


def test_new_local_runtime_missing_schema_is_blocked(tmp_path):
    assert manage.local_queue_clock(tmp_path)['status'] == 'RECOVERY_REQUIRED'


def test_real_fresh_owned_blocked_diagnostics_stop_approve_explicit_restart(tmp_path, monkeypatch):
    from apps.api.workbench_writer import RuntimeWriter
    root = tmp_path/'runtime'
    # Fresh synthetic ownership from first write; never adopt an existing user DB.
    with RuntimeWriter(root):
        create_app(root)
        clock.record_fault(root, clock.ClockFault('QUEUE_CLOCK_WALL_JUMP'))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    monkeypatch.setenv('ASHARE_PORT', str(port))
    pidfile = root/'processes.json'
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            manage.start_services(root, pidfile)
        state = json.loads(pidfile.read_text())
        assert state['status'] == 'QUEUE_CLOCK_RECOVERY_REQUIRED' and 'worker' not in state
        assert manage.diagnose_services(root)['status'] == 'DEGRADED'
        token = json.loads((root/'auth_tokens.json').read_text())['owner']
        with httpx.Client(trust_env=False, headers={'Authorization':'Bearer '+token}) as client:
            response = client.get(f'http://127.0.0.1:{port}/api/v1/queue-clock')
            assert response.status_code == 200 and response.json()['status'] == 'RECOVERY_REQUIRED'
    finally:
        manage.stop_services(pidfile)
    preview = recovery.preview_recovery(root)
    recovery.approve_recovery(root, preview_id=preview['preview_id'], preview_sha256=preview['preview_sha256'],
                             operation_id='lifecycle-recover', actor='synthetic-owner', reason='Isolated lifecycle clock check',
                             confirmation=recovery.CONFIRMATION)
    assert not pidfile.exists()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            manage.start_services(root, pidfile)
        state = json.loads(pidfile.read_text())
        assert state['status'] == 'READY' and 'worker' in state
        assert manage.inspect_worker(root, state['worker_id'])['status'] == 'FRESH'
    finally:
        manage.stop_services(pidfile)


def test_real_managed_blocked_keeps_activation_and_api_only(tmp_path):
    from tests.test_cont28_runtime import make_install
    install, _, initial = make_install(tmp_path)
    active = json.loads((install/'activation.json').read_text())
    root = install/'generations'/active['runtime_generation']
    # Explicit synthetic fault injection into a stopped fixture only; production
    # record_fault correctly requires an admitted managed runtime context.
    with sqlite3.connect(root/'business.sqlite') as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('BEGIN IMMEDIATE')
        clock._persist_fault(conn, clock.ClockFault('QUEUE_CLOCK_WALL_JUMP'))
    before = (install/'activation.json').read_bytes()
    try:
        result = processes.start_active(install)
        assert result['status'] == 'QUEUE_CLOCK_RECOVERY_REQUIRED'
        assert 'worker' not in json.loads((root/'processes.json').read_text())
        assert (install/'activation.json').read_bytes() == before
        token = json.loads((install/'controller/auth_tokens.json').read_text())['owner']
        with httpx.Client(trust_env=False, headers={'Authorization':'Bearer '+token}) as client:
            response = client.get(f"http://127.0.0.1:{result['port']}/api/v1/queue-clock")
            assert response.status_code == 200 and response.json()['status'] == 'RECOVERY_REQUIRED'
    finally:
        processes.stop_active(install)
    assert (install/'activation.json').read_bytes() == before


def test_legacy_unmarked_fixture_cannot_be_silently_adopted(tmp_path):
    from apps.api.workbench_writer import RuntimeWriter,WriterUnavailable
    root=tmp_path/'legacy';create_app(root)
    before=(root/'business.sqlite').read_bytes()
    with pytest.raises(WriterUnavailable,match='ADOPTION_REQUIRES_OFFLINE_MIGRATION'):RuntimeWriter(root)
    assert (root/'business.sqlite').read_bytes()==before
    assert not (root/'.workbench-writer.lock').exists()
