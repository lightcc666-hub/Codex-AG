import os, sqlite3, sys
from pathlib import Path
import pytest
from apps.api.workbench_writer import RuntimeWriter, WriterUnavailable, require_owner, owner_connection
from apps.api import core
from apps.api.windows_primitives import _diagnostic_sample, WindowsPrimitiveUnavailable, read_clock_diagnostic

def test_ancestor_marker_is_not_shadowed(tmp_path):
    outer=RuntimeWriter(tmp_path); inner=RuntimeWriter(tmp_path/'inner'); outer.close()
    try:
        with pytest.raises(WriterUnavailable): require_owner(tmp_path/'inner'/'nested')
    finally:inner.close()

def test_dangling_marker_rejects_before_database_creation(tmp_path):
    (tmp_path/'.workbench-writer.lock').symlink_to(tmp_path/'missing')
    with pytest.raises(WriterUnavailable):core.connect(tmp_path/'business.sqlite')
    assert not (tmp_path/'business.sqlite').exists()

def test_legacy_adoption_rejected_without_marker(tmp_path):
    with sqlite3.connect(tmp_path/'business.sqlite') as c:c.execute('create table a(x)')
    with pytest.raises(WriterUnavailable,match='ADOPTION'):RuntimeWriter(tmp_path)
    assert not (tmp_path/'.workbench-writer.lock').exists()

def test_owner_loss_before_commit_rolls_back(tmp_path):
    w=RuntimeWriter(tmp_path)
    with core.database(tmp_path) as c:c.execute('create table a(x)')
    with pytest.raises(WriterUnavailable):
        with core.database(tmp_path) as c:
            c.execute('insert into a values(1)');w.close()
    with sqlite3.connect(tmp_path/'business.sqlite') as c:assert c.execute('select count(*) from a').fetchone()[0]==0

def test_maintenance_owner_loss_rolls_back(tmp_path):
    w=RuntimeWriter(tmp_path)
    with owner_connection(tmp_path/'business.sqlite') as c:c.execute('create table a(x)')
    with pytest.raises(WriterUnavailable):
        with owner_connection(tmp_path/'business.sqlite') as c:
            c.execute('insert into a values(1)');w.close()
    with sqlite3.connect(tmp_path/'business.sqlite') as c:assert c.execute('select count(*) from a').fetchone()[0]==0

def test_fork_closes_inherited_writer(tmp_path):
    w=RuntimeWriter(tmp_path);r,s=os.pipe();pid=os.fork()
    if pid==0:
        os.close(r)
        try:
            assert w.fd is None
            try:require_owner(tmp_path)
            except WriterUnavailable:os.write(s,b'closed-rejected')
        finally:os._exit(0)
    os.close(s)
    try:
        assert os.read(r,100)==b'closed-rejected';os.waitpid(pid,0);require_owner(tmp_path)
    finally:os.close(r);w.close()

def test_windows_diagnostic_never_queue_sample():
    i=iter([100,102]);out=_diagnostic_sample(lambda:next(i),lambda:123456)
    assert out['queue_usable'] is False and out['domain_status']=='UNVERIFIED'
    assert not any('boot' in k for k in out)
    i=iter([102,100])
    with pytest.raises(WindowsPrimitiveUnavailable):_diagnostic_sample(lambda:next(i),lambda:123456)
    if sys.platform!='win32':
        with pytest.raises(WindowsPrimitiveUnavailable):read_clock_diagnostic()

def test_direct_connection_retained_after_owner_loss(tmp_path):
    w=RuntimeWriter(tmp_path);c=core.connect(tmp_path/'business.sqlite')
    c.execute('create table a(x)');c.commit();w.close()
    try:
        with pytest.raises(WriterUnavailable):
            c.execute('insert into a values(1)');c.commit()
    finally:c.close()

@pytest.mark.parametrize('shortcut',['execute','executemany','executescript'])
def test_shortcut_returns_protected_cursor(tmp_path,shortcut):
    w=RuntimeWriter(tmp_path);c=core.connect(tmp_path/'business.sqlite')
    c.execute('create table a(x)')
    if shortcut=='execute':cur=c.execute('select * from a')
    elif shortcut=='executemany':cur=c.executemany('insert into a values(?)',[(1,)])
    else:cur=c.executescript('select * from a;')
    c.commit();w.close()
    try:
        with pytest.raises(WriterUnavailable):
            cur.execute('insert into a values(2)');cur.execute('COMMIT')
    finally:c.close()
