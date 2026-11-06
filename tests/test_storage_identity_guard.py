import os
import sqlite3
import pytest
from apps.api.workbench_writer import RuntimeWriter,OwnerConnection,WriterUnavailable


def test_replacement_rejects_existing_and_new_connections(tmp_path):
    with RuntimeWriter(tmp_path):
        path=tmp_path/'business.sqlite'
        conn=sqlite3.connect(path,factory=OwnerConnection)
        conn.execute('CREATE TABLE evidence(value)');conn.commit()
        replacement=tmp_path/'replacement.sqlite'
        with sqlite3.connect(replacement) as other:other.execute('CREATE TABLE evidence(value)')
        old=tmp_path/'retained.sqlite';path.rename(old);replacement.rename(path)
        try:
            with pytest.raises(WriterUnavailable,match='STORAGE_IDENTITY_CHANGED'):conn.execute('INSERT INTO evidence VALUES(1)')
            with pytest.raises(WriterUnavailable,match='STORAGE_IDENTITY_CHANGED'):conn.commit()
            with pytest.raises(WriterUnavailable,match='STORAGE_IDENTITY_CHANGED'):sqlite3.connect(path,factory=OwnerConnection)
        finally:conn.close()
        with sqlite3.connect(old) as check:assert check.execute('SELECT COUNT(*) FROM evidence').fetchone()[0]==0
        with sqlite3.connect(path) as check:assert check.execute('SELECT COUNT(*) FROM evidence').fetchone()[0]==0


def test_old_connection_cannot_cross_owner_handoff(tmp_path):
    first=RuntimeWriter(tmp_path);path=tmp_path/'business.sqlite'
    conn=sqlite3.connect(path,factory=OwnerConnection);conn.execute('CREATE TABLE evidence(value)');conn.commit();first.close()
    try:
        with RuntimeWriter(tmp_path):
            with pytest.raises(WriterUnavailable,match='CONNECTION_OWNER_CHANGED'):conn.execute('SELECT 1')
            with sqlite3.connect(path,factory=OwnerConnection) as new:assert new.execute('SELECT COUNT(*) FROM evidence').fetchone()[0]==0
    finally:conn.close()


def test_normal_transactions_reuse_pin_and_owner_releases_fd(tmp_path):
    writer=RuntimeWriter(tmp_path);path=tmp_path/'business.sqlite'
    with sqlite3.connect(path,factory=OwnerConnection) as c:c.execute('CREATE TABLE evidence(value)')
    c.close()
    fd=writer.storage_handles[str(path)]
    for i in range(3):
        with sqlite3.connect(path,factory=OwnerConnection) as c:c.execute('INSERT INTO evidence VALUES(?)',(i,))
        c.close()
        assert writer.storage_handles[str(path)]==fd
    writer.close()
    with pytest.raises(OSError):os.fstat(fd)


def test_hardlink_is_not_adopted(tmp_path):
    with RuntimeWriter(tmp_path):
        path=tmp_path/'business.sqlite'
        with sqlite3.connect(path) as c:c.execute('CREATE TABLE evidence(value)')
        os.link(path,tmp_path/'alias.sqlite')
        with pytest.raises(WriterUnavailable,match='STORAGE_IDENTITY_CHANGED'):sqlite3.connect(path,factory=OwnerConnection)


def test_in_memory_legacy_connection_remains_in_memory(tmp_path,monkeypatch):
    # This factory also supports SQLite's explicit non-file engineering database.
    monkeypatch.chdir(tmp_path)
    with sqlite3.connect(':memory:',factory=OwnerConnection) as conn:
        assert conn.execute('PRAGMA database_list').fetchone()[2]==''
    assert not (tmp_path/':memory:').exists()
