"""Root-owned upgrade/startup acceptance; no host clock mutation."""
import json
import sqlite3
from copy import deepcopy
import pytest
from fastapi.testclient import TestClient
from apps.api import queue_clock as clock
from apps.api.core import database
from apps.api.main import create_app
from scripts import application_releases as releases


def package(version=0):
    return {'manifest': {'migrations':[{'registered_id':'linux-queue-clock-v1','database':'business.sqlite','from_version':version,'to_version':3,'reversible':True}]}}


@pytest.mark.parametrize('version',[0,1,2])
def test_migration_preserves_stop_and_unknown_costs_and_is_idempotent(tmp_path, version):
    create_app(tmp_path)
    with database(tmp_path) as c:
        c.execute(f'PRAGMA user_version={version}')
        c.execute("UPDATE runtime_controls SET stopped=1,reason='existing STOP' WHERE id=1")
        c.execute("INSERT INTO budgets(category,limit_cents,spent_cents,reserved_cents) VALUES('translation',100,10,25)")
        before=[tuple(r) for r in c.execute('SELECT * FROM budgets')]
    releases._migration(package(version),tmp_path,{})
    releases._migration(package(version),tmp_path,{})
    with database(tmp_path) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0]==3
        clock.validate_schema(c)
        assert c.execute('SELECT stopped,reason FROM runtime_controls').fetchone()[:]==(1,'existing STOP')
        assert [tuple(r) for r in c.execute('SELECT * FROM budgets')]==before


def test_migration_storage_failure_does_not_stamp_partial_schema(tmp_path,monkeypatch):
    create_app(tmp_path)
    original=clock.apply_schema
    def disk_failure(c):
        original(c)
        c.execute("UPDATE runtime_controls SET reason='must rollback'")
        raise sqlite3.OperationalError('database or disk is full')
    monkeypatch.setattr(clock,'apply_schema',disk_failure)
    with pytest.raises(sqlite3.OperationalError):releases._migration(package(),tmp_path,{})
    with database(tmp_path) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0]==0
        assert c.execute('SELECT reason FROM runtime_controls').fetchone()[0]!='must rollback'


def test_boot_change_prevents_startup_publication_recovery_and_scheduler(tmp_path,monkeypatch):
    from apps.api import main, shadow_runtime
    sampled={'domain_sha256':'a'*64,'clock_kind':'CLOCK_BOOTTIME','wall_ns':1_800_000_000_000_000_000,'mono_ns':100_000_000_000,'sampling_span_ns':0}
    monkeypatch.setattr(clock,'sample',lambda:deepcopy(sampled))
    create_app(tmp_path)
    sampled['domain_sha256']='b'*64
    def forbidden(*a,**kw):pytest.fail('untrusted queue clock must precede recovery and scheduling')
    monkeypatch.setattr(main,'recover_publications',forbidden)
    monkeypatch.setattr(shadow_runtime,'start_scheduler',forbidden)
    app=create_app(tmp_path)
    assert app.state.publication_recovery['status']=='QUEUE_CLOCK_RECOVERY_REQUIRED'
    with TestClient(app) as client:
        response=client.get('/api/v1/queue-clock',headers={'Authorization':'Bearer '+app.state.tokens['owner']})
        assert response.status_code==200 and response.json()['persisted_status']=='RECOVERY_REQUIRED'
    with sqlite3.connect(tmp_path/'business.sqlite') as c:
        assert json.loads(c.execute('SELECT payload FROM queue_clock_state').fetchone()[0])['status']=='RECOVERY_REQUIRED'


def test_missing_clock_trigger_is_not_recreated_by_restart(tmp_path):
    create_app(tmp_path)
    with database(tmp_path) as c:
        c.execute('DROP TRIGGER queue_clock_events_no_update')
    app=create_app(tmp_path)
    assert app.state.queue_clock['status']=='RECOVERY_REQUIRED'
    with sqlite3.connect(tmp_path/'business.sqlite') as c:
        assert c.execute("SELECT 1 FROM sqlite_master WHERE name='queue_clock_events_no_update'").fetchone() is None
