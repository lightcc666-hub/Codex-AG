import json
import os
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import httpx
import psutil
import pytest
from scripts import manage


def test_diagnose_missing_root_creates_nothing(tmp_path):
    root = tmp_path / 'missing'
    result = subprocess.run([sys.executable, str(manage.ROOT / 'scripts/manage.py'), 'diagnose'],
                            env={**os.environ, 'ASHARE_VAR_DIR': str(root)}, capture_output=True, text=True)
    assert result.returncode == 1
    assert json.loads(result.stdout)['process_record'] == 'MISSING'
    assert not root.exists()


@pytest.mark.parametrize('identity,status,running,expected', [
    (2, psutil.STATUS_RUNNING, True, 'PID_REUSED'),
    (1, psutil.STATUS_ZOMBIE, True, 'ZOMBIE'),
    (1, psutil.STATUS_STOPPED, True, 'STOPPED'),
    (1, psutil.STATUS_DEAD, True, 'DEAD'),
    (1, psutil.STATUS_RUNNING, False, 'DEAD'),
    (1, psutil.STATUS_RUNNING, True, 'RUNNING')])
def test_process_identity(monkeypatch, identity, status, running, expected):
    monkeypatch.setattr(psutil, 'Process', lambda pid: SimpleNamespace(
        create_time=lambda: identity, status=lambda: status, is_running=lambda: running))
    assert manage.inspect_process({'pid': 123, 'created': 1})['status'] == expected


@pytest.mark.parametrize('exc,expected', [(psutil.NoSuchProcess(123), 'DEAD'), (psutil.AccessDenied(123), 'ACCESS_DENIED')])
def test_process_missing_denied(monkeypatch, exc, expected):
    def process(pid): raise exc
    monkeypatch.setattr(psutil, 'Process', process)
    assert manage.inspect_process({'pid': 123, 'created': 1})['status'] == expected


@pytest.mark.parametrize('record', [{}, {'pid': True, 'created': 1}, {'pid': -1, 'created': 1}, {'pid': 1, 'created': float('nan')}])
def test_invalid_process_record(record):
    assert manage.inspect_process(record)['status'] == 'INVALID_RECORD'


def heartbeat_db(tmp_path, stamp):
    connection = sqlite3.connect(tmp_path / 'business.sqlite')
    connection.execute('CREATE TABLE worker_presence(id TEXT PRIMARY KEY,last_seen REAL NOT NULL)')
    connection.execute('INSERT INTO worker_presence VALUES(?,?)', ('exact-worker', stamp))
    connection.commit()
    connection.close()


@pytest.mark.parametrize('stamp,expected', [(80, 'FRESH'), (69, 'STALE'), (101, 'CLOCK_SKEW')])
def test_worker_exact_freshness(tmp_path, stamp, expected):
    heartbeat_db(tmp_path, stamp)
    assert manage.inspect_worker(tmp_path, 'exact-worker', now=100)['status'] == expected
    assert manage.inspect_worker(tmp_path, 'another-worker', now=100)['status'] == 'MISSING_HEARTBEAT'


def test_worker_no_database_creation(tmp_path):
    assert manage.inspect_worker(tmp_path, 'exact-worker')['status'] == 'MISSING_DATABASE'
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('status,body,expected', [(200, {'status': 'ok', 'scope': 'process_only'}, 'HEALTHY'),
    (200, {'status': 'ok'}, 'INVALID_RESPONSE'), (200, [], 'INVALID_RESPONSE'), (302, {}, 'UNHEALTHY'), (500, {}, 'UNHEALTHY')])
def test_bounded_loopback_health(monkeypatch, status, body, expected):
    original = httpx.Client
    def transport(request):
        assert str(request.url) == 'http://127.0.0.1:8000/api/v1/health'
        return httpx.Response(status, json=body)
    def client(**kwargs):
        assert kwargs == {'trust_env': False, 'follow_redirects': False, 'timeout': 1}
        return original(**kwargs, transport=httpx.MockTransport(transport))
    monkeypatch.setattr(httpx, 'Client', client)
    assert manage.inspect_api(8000)['status'] == expected


def test_record_does_not_prove_readiness(tmp_path, monkeypatch):
    (tmp_path / 'processes.json').write_text(json.dumps({'status': 'READY', 'port': 8000, 'owner': 'SECRET'}))
    monkeypatch.setattr(manage, 'inspect_api', lambda port: {'status': 'HEALTHY'})
    result = manage.diagnose_services(tmp_path)
    assert result['status'] == 'DEGRADED'
    assert 'SECRET' not in json.dumps(result)
    assert result['live_enabled'] is False


def test_healthy_exact_local_services(tmp_path, monkeypatch):
    process = psutil.Process()
    identity = {'pid': process.pid, 'created': process.create_time()}
    (tmp_path / 'processes.json').write_text(json.dumps({'status': 'READY', 'api': identity, 'worker': identity, 'port': 8000, 'worker_id': 'exact-worker'}))
    heartbeat_db(tmp_path, manage.time.time())
    from apps.api.jobs import init_jobs
    from apps.api.queue_clock import init_db as init_clock
    init_jobs(tmp_path); init_clock(tmp_path)
    monkeypatch.setattr(manage, 'inspect_api', lambda port: {'status': 'HEALTHY'})
    assert manage.diagnose_services(tmp_path)['status'] == 'LOCAL_SERVICES_HEALTHY'


@pytest.mark.parametrize('state', ['STARTING', 'CLEANUP_REQUIRED', None])
def test_unfinished_lifecycle_never_healthy(tmp_path, monkeypatch, state):
    (tmp_path / 'processes.json').write_text(json.dumps({'status': state}))
    monkeypatch.setattr(manage, 'inspect_process', lambda _: {'status': 'RUNNING'})
    monkeypatch.setattr(manage, 'inspect_api', lambda _: {'status': 'HEALTHY'})
    monkeypatch.setattr(manage, 'inspect_worker', lambda *_: {'status': 'FRESH'})
    assert manage.diagnose_services(tmp_path)['status'] == 'DEGRADED'
