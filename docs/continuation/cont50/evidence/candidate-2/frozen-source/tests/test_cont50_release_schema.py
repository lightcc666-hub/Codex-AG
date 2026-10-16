"""Registered paging upgrade preserves v5 evidence; no inverse destructive DDL."""
import sqlite3

import pytest

from apps.api import minute_schema, queue_clock, research_failures, research_failure_revisions
from apps.api import data_continuity as paging
from apps.api.release_runtime import ReleaseRuntimeError, schema_versions
from scripts import application_releases as releases


MIGRATION = {'registered_id': 'daily-page-ingestion-v1', 'database': 'business.sqlite',
             'from_version': 5, 'to_version': 6, 'reversible': True}


def package(migration=None):
    return {'manifest': {'migrations': [dict(MIGRATION if migration is None else migration)]}}


def old_database(root):
    path = root / 'business.sqlite'
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
        c.execute("INSERT INTO settings VALUES('retained_stop','true')")
        for sql in research_failures.SOURCE_SCHEMA.values():
            c.execute(sql)
        minute_schema.apply_schema(c)
        queue_clock.apply_schema(c)
        research_failures.apply_schema(c)
        research_failure_revisions.apply_schema(c)
        c.execute("INSERT INTO research_failure_records VALUES('old','batch','family','{}','hash')")
        c.execute('PRAGMA user_version=5')
    return path


def facts(path):
    with sqlite3.connect(path) as c:
        return (c.execute('PRAGMA user_version').fetchone(),
                c.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name').fetchall(),
                c.execute('SELECT * FROM research_failure_records').fetchall(),
                c.execute('SELECT * FROM settings ORDER BY key').fetchall())


def test_upgrade_preserves_history_and_replay_is_read_only(tmp_path):
    path = old_database(tmp_path)
    before = facts(path)
    releases._migration(package(), tmp_path, {})
    after = facts(path)
    assert after[0] == (6,)
    assert after[2] == before[2]
    assert set(before[3]) <= set(after[3])
    assert set(before[1]) <= set(after[1])
    with sqlite3.connect(path) as c:
        paging.validate_schema(c)
    releases._migration(package(), tmp_path, {})
    assert facts(path) == after


def test_upgrade_failure_rolls_back_new_tables_and_version(tmp_path, monkeypatch):
    path = old_database(tmp_path)
    before = facts(path)
    original = paging.create_schema
    def fail(c):
        original(c)
        raise OSError('injected post-DDL failure')
    monkeypatch.setattr(paging, 'create_schema', fail)
    with pytest.raises(OSError):
        releases._migration(package(), tmp_path, {})
    assert facts(path) == before


def test_upgrade_rejects_missing_historical_schema_without_repair(tmp_path):
    path = old_database(tmp_path)
    with sqlite3.connect(path) as c:
        c.execute('DROP TRIGGER research_failure_records_update')
    before = facts(path)
    with pytest.raises(Exception):
        releases._migration(package(), tmp_path, {})
    assert facts(path) == before


def test_version_stamp_cannot_hide_missing_paging_structure(tmp_path):
    path = old_database(tmp_path)
    with sqlite3.connect(path) as c:
        c.execute('PRAGMA user_version=6')
    before = facts(path)
    with pytest.raises(Exception):
        releases._migration(package(), tmp_path, {})
    assert facts(path) == before
    with pytest.raises(ReleaseRuntimeError, match='RELEASE_SCHEMA_INVALID'):
        schema_versions(tmp_path, [{'database': 'business.sqlite', 'read_versions': [6], 'write_version': 6}])
    assert facts(path) == before


@pytest.mark.parametrize('change', [
    {'from_version': 6, 'to_version': 5},
    {'from_version': 4}, {'reversible': False}, {'database': 'other.sqlite'},
])
def test_unregistered_inverse_or_shortcut_cannot_touch_evidence(tmp_path, change):
    path = old_database(tmp_path)
    before = facts(path)
    with pytest.raises(Exception, match='Unregistered daily page migration'):
        releases._migration(package(dict(MIGRATION, **change)), tmp_path, {})
    assert facts(path) == before
    assert not (tmp_path / 'other.sqlite').exists()


def test_managed_runtime_requires_exact_version_without_silent_upgrade(tmp_path):
    path = old_database(tmp_path)
    before = facts(path)
    contract = [{'database': 'business.sqlite', 'read_versions': [5, 6], 'write_version': 6}]
    with pytest.raises(ReleaseRuntimeError, match='RELEASE_SCHEMA_INCOMPATIBLE'):
        schema_versions(tmp_path, contract)
    assert facts(path) == before
    releases._migration(package(), tmp_path, {})
    assert schema_versions(tmp_path, contract) == {'business.sqlite': 6}


def test_manifest_registration_and_target_schema_validation(tmp_path):
    path = old_database(tmp_path)
    declared = package()
    declared['manifest'].update({
        'config_contract': {'required_keys': ['retained_stop'], 'forbidden_keys': []},
        'schema_contract': [{'database': 'business.sqlite', 'read_versions': [5, 6], 'write_version': 6}],
    })
    assert releases._compatibility(declared, tmp_path)['business.sqlite'] == 5
    releases._migration(declared, tmp_path, {})
    assert releases._compatibility(declared, tmp_path, target=True)['business.sqlite'] == 6
    with sqlite3.connect(path) as c:
        c.execute('DROP TRIGGER research_failure_records_update')
    with pytest.raises(Exception):
        releases._compatibility(declared, tmp_path, target=True)
