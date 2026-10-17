"""Registered catalogue upgrade preserves old data and rolls back on failure."""
import sqlite3

import pytest
from fastapi import HTTPException

from scripts import application_releases as releases
from apps.api import document_checkpoints as checkpoints


def package():
    return {'manifest': {'migrations': [{
        'registered_id': 'offline-document-checkpoints-v1',
        'database': 'research_catalog.sqlite', 'from_version': 0,
        'to_version': 1, 'reversible': True,
    }]}}


def seed(root):
    with sqlite3.connect(root/'research_catalog.sqlite') as conn:
        conn.execute('CREATE TABLE preserved(value TEXT)')
        conn.execute("INSERT INTO preserved VALUES('original paper version')")
    with sqlite3.connect(root/'business.sqlite') as conn:
        conn.execute('CREATE TABLE preserved(value TEXT)')
        conn.execute("INSERT INTO preserved VALUES('STOP and budget unchanged')")


def test_registered_catalogue_upgrade_preserves_originals_and_business(tmp_path):
    seed(tmp_path)
    old_business=(tmp_path/'business.sqlite').read_bytes()
    releases._migration(package(),tmp_path,{})
    releases._migration(package(),tmp_path,{})
    assert (tmp_path/'business.sqlite').read_bytes()==old_business
    with sqlite3.connect(tmp_path/'research_catalog.sqlite') as conn:
        assert conn.execute('PRAGMA user_version').fetchone()==(1,)
        assert conn.execute('SELECT * FROM preserved').fetchall()==[('original paper version',)]
        checkpoints.validate_schema(conn)


def test_catalogue_upgrade_failure_is_transactional(tmp_path,monkeypatch):
    seed(tmp_path)
    original=checkpoints.apply_schema
    def fail(conn):
        original(conn)
        raise OSError('injected disk write failure')
    monkeypatch.setattr(checkpoints,'apply_schema',fail)
    with pytest.raises(OSError):releases._migration(package(),tmp_path,{})
    with sqlite3.connect(tmp_path/'research_catalog.sqlite') as conn:
        assert conn.execute('PRAGMA user_version').fetchone()==(0,)
        assert conn.execute('SELECT * FROM preserved').fetchall()==[('original paper version',)]
        assert conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'document_checkpoint%'").fetchall()==[]


def test_version_stamp_cannot_hide_missing_immutability(tmp_path):
    seed(tmp_path)
    releases._migration(package(),tmp_path,{})
    with sqlite3.connect(tmp_path/'research_catalog.sqlite') as conn:
        conn.execute('DROP TRIGGER document_checkpoints_no_update')
    with pytest.raises(HTTPException) as failure:releases._migration(package(),tmp_path,{})
    assert failure.value.detail['code']=='DOCUMENT_CHECKPOINT_SCHEMA_INVALID'
