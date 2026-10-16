import json
import sqlite3
from pathlib import Path

import pytest
from fastapi import HTTPException
from apps.api import artifact_publication as artifacts
from apps.api.core import database, init_core


def state(root, identifier):
    with sqlite3.connect(root / artifacts.JOURNAL) as conn:
        return conn.execute('SELECT state FROM artifact_publications WHERE id=?', (identifier,)).fetchone()[0]


@pytest.fixture
def journal(tmp_path):
    init_core(tmp_path)
    artifacts.init_artifacts(tmp_path)
    with database(tmp_path) as conn:
        conn.execute('CREATE TABLE approved_objects(id TEXT PRIMARY KEY,publication_id TEXT)')
    def resolve(root, record):
        with sqlite3.connect(root / 'business.sqlite') as conn:
            row = conn.execute('SELECT publication_id FROM approved_objects WHERE id=?', (record['owner_id'],)).fetchone()
        return 'COMMITTED' if row and row[0] == record['id'] else 'ORPHAN'
    artifacts.register_owner('test-local-artifact', resolve)
    return tmp_path


def stage(root):
    return artifacts.stage_json(root, 'test-local-artifact', 'object1', 'task1', {'value': '合成夹具'})


def publish(root, info):
    with database(root) as conn:
        conn.execute('INSERT INTO approved_objects VALUES(?,?)', ('object1', info['publication_id']))
        artifacts.bind_after_commit(root, info['publication_id'])


def test_valid_files_do_not_imply_published(journal):
    info = stage(journal)
    assert (journal / info['path']).is_file()
    with pytest.raises(HTTPException): artifacts.verify_publication(journal, info)
    assert state(journal, info['publication_id']) == 'VERIFIED'
    publish(journal, info)
    assert artifacts.verify_publication(journal, info)['structure_verified'] is True
    assert not (journal / 'artifact_staging' / info['publication_id']).exists()


def test_outer_rollback_leaves_unpublished_recoverable_orphan(journal):
    info = stage(journal)
    with pytest.raises(RuntimeError):
        with database(journal) as conn:
            conn.execute('INSERT INTO approved_objects VALUES(?,?)', ('object1', info['publication_id']))
            artifacts.bind_after_commit(journal, info['publication_id'])
            raise RuntimeError('transaction fault')
    assert state(journal, info['publication_id']) == 'VERIFIED'
    result = artifacts.recover_publications(journal)
    assert info['publication_id'] in result['quarantined']
    assert not (journal / info['path']).exists()
    assert (journal / 'artifact_quarantine' / info['publication_id'] / 'orphan.bin').is_file()


def test_committed_owner_recovers_after_callback_failure(journal, monkeypatch):
    info = stage(journal)
    def interrupted(*args): raise OSError('injected interruption after commit')
    with monkeypatch.context() as patch:
        patch.setattr(artifacts, '_publish_committed', interrupted)
        with pytest.raises(OSError): publish(journal, info)
    assert state(journal, info['publication_id']) == 'VERIFIED'
    assert info['publication_id'] in artifacts.recover_publications(journal)['published']
    assert artifacts.verify_publication(journal, info)['publication_id'] == info['publication_id']


def test_published_corruption_quarantines_without_modifying_bytes(journal):
    info = stage(journal); publish(journal, info)
    path = journal / info['path'];path.write_bytes(b'damaged')
    result = artifacts.recover_publications(journal)
    assert info['publication_id'] in result['quarantined']
    assert path.read_bytes() == b'damaged'
    with pytest.raises(HTTPException): artifacts.verify_publication(journal, info)


def test_unknown_and_active_owner_are_deferred(journal):
    unknown = artifacts.stage_json(journal, 'not-registered', 'x', 'task', {'value': 1})
    artifacts.register_owner('test-active', lambda *_: 'ACTIVE')
    active = artifacts.stage_json(journal, 'test-active', 'x', 'task', {'value': 1})
    report = artifacts.recover_publications(journal)
    assert set(report['deferred']) == {unknown['publication_id'], active['publication_id']}
    assert all(state(journal, x['publication_id']) == 'VERIFIED' for x in (unknown, active))


def test_invalid_structure_has_no_final_artifact(journal):
    def invalid(obj): raise ValueError('schema failure')
    with pytest.raises(ValueError): artifacts.stage_json(journal, 'test-local-artifact', 'object1', 'task1', {'x': 1}, invalid)
    assert not (journal / 'artifact_objects').exists()
    report = artifacts.recover_publications(journal)
    assert len(report['quarantined']) == 1


def test_journal_schema_failure_rolls_back_in_temp_fixture(tmp_path):
    with sqlite3.connect(tmp_path / artifacts.JOURNAL) as conn:
        conn.execute('CREATE TABLE artifact_schema(version INTEGER PRIMARY KEY)')
        conn.execute('INSERT INTO artifact_schema VALUES(99)')
    with pytest.raises(ValueError): artifacts.init_artifacts(tmp_path)
    with sqlite3.connect(tmp_path / artifacts.JOURNAL) as conn:
        assert conn.execute('SELECT version FROM artifact_schema').fetchall() == [(99,)]
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='artifact_publications'").fetchone() is None


def test_finite_json_required(journal):
    with pytest.raises(ValueError): artifacts.stage_json(journal, 'test-local-artifact', 'object1', 'task1', {'x': float('nan')})


def test_orphan_file_alone_is_not_a_legacy_model(journal):
    orphan = journal / 'models/model_fake.json';orphan.parent.mkdir();orphan.write_text('{}')
    with pytest.raises(HTTPException): artifacts.verify_registered_path(journal, 'models/model_fake.json', artifacts._sha(orphan))


def test_bounded_cursor_eventually_scans_after_active_prefix(journal, monkeypatch):
    artifacts.register_owner('test-cursor', lambda root, record: 'ACTIVE' if record['owner_id'].startswith('active') else 'ORPHAN')
    infos = [artifacts.stage_json(journal, 'test-cursor', name, name, {'name': name})
             for name in ('active1', 'active2', 'orphan1', 'orphan2')]
    monkeypatch.setattr(artifacts, 'ARTIFACT_SCAN_LIMIT', 2)
    first = artifacts.recover_publications(journal)
    assert first['has_more'] and first['truncated'] and first['next_cursor']
    assert first['deferred'] == [x['publication_id'] for x in infos[:2]]
    second = artifacts.recover_publications(journal)
    assert set(second['quarantined']) == {x['publication_id'] for x in infos[2:]}
    assert second['has_more'] is False
