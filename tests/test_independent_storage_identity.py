"""Independent storage identity probes: local synthetic SQLite, no service starts."""
import os
import sqlite3
import pytest
from apps.api.workbench_writer import RuntimeWriter, OwnerConnection, WriterUnavailable


def create(path):
    with sqlite3.connect(path) as c:c.execute('CREATE TABLE evidence(value)')

@pytest.mark.parametrize('alias_kind',['dotdot','parent_symlink'])
def test_path_alias_cannot_repin_replaced_database(tmp_path,alias_kind):
    with RuntimeWriter(tmp_path):
        path=tmp_path/'business.sqlite'
        c=sqlite3.connect(path,factory=OwnerConnection);c.execute('CREATE TABLE evidence(value)');c.commit();c.close()
        replacement=tmp_path/'replacement';create(replacement)
        path.rename(tmp_path/'old');replacement.rename(path)
        if alias_kind=='dotdot':
            sub=tmp_path/'sub';sub.mkdir();alias=sub/'..'/'business.sqlite'
        else:
            link=tmp_path/'alias';link.symlink_to(tmp_path,target_is_directory=True);alias=link/'business.sqlite'
        with pytest.raises(WriterUnavailable):
            c=sqlite3.connect(alias,factory=OwnerConnection)
            try:c.execute('INSERT INTO evidence VALUES(1)');c.commit()
            finally:c.close()


def test_parent_owner_change_invalidates_connection_even_if_child_same(tmp_path):
    outer=RuntimeWriter(tmp_path);inner=RuntimeWriter(tmp_path/'child')
    c=sqlite3.connect(tmp_path/'child'/'business.sqlite',factory=OwnerConnection)
    try:
        c.execute('CREATE TABLE evidence(value)');c.commit();outer.close();outer=RuntimeWriter(tmp_path)
        with pytest.raises(WriterUnavailable,match='CONNECTION_OWNER_CHANGED'):c.execute('INSERT INTO evidence VALUES(1)')
    finally:c.close();inner.close();outer.close()


def test_invalid_first_pin_stays_rejected_after_replacement(tmp_path):
    with RuntimeWriter(tmp_path) as owner:
        path=tmp_path/'business.sqlite';create(path);os.link(path,tmp_path/'hardlink')
        with pytest.raises(WriterUnavailable):sqlite3.connect(path,factory=OwnerConnection)
        pin=next(iter(owner.storage_handles.values()))
        replacement=tmp_path/'replacement';create(replacement);path.unlink();replacement.rename(path)
        with pytest.raises(WriterUnavailable):sqlite3.connect(path,factory=OwnerConnection)
        assert next(iter(owner.storage_handles.values()))==pin


def test_dangling_database_symlink_never_creates_target(tmp_path):
    root=tmp_path/'runtime';target=tmp_path/'outside.sqlite'
    with RuntimeWriter(root):
        (root/'business.sqlite').symlink_to(target)
        with pytest.raises((WriterUnavailable,OSError)):
            sqlite3.connect(root/'business.sqlite',factory=OwnerConnection)
        assert not target.exists()
