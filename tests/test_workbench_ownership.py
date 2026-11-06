import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import pytest
from apps.api.workbench_writer import RuntimeWriter, require_owner, WriterUnavailable
from apps.api import core


def test_closed_owner_rejects_direct_connect_and_raw_writes(tmp_path):
    with RuntimeWriter(tmp_path):
        with core.database(tmp_path) as c:c.execute('CREATE TABLE proof(x)')
    with pytest.raises(WriterUnavailable):core.connect(tmp_path/'business.sqlite')
    from apps.api.raw_inputs import retain_bytes
    with pytest.raises(WriterUnavailable):retain_bytes(tmp_path,core.digest(b'abc'),b'abc')
    assert not (tmp_path/'raw_inputs').exists()


def test_close_during_transaction_rolls_back(tmp_path):
    writer=RuntimeWriter(tmp_path)
    with core.database(tmp_path) as c:c.execute('CREATE TABLE proof(x)')
    with pytest.raises(WriterUnavailable):
        with core.database(tmp_path) as c:
            c.execute('INSERT INTO proof VALUES(1)');writer.close()
    with sqlite3.connect((tmp_path/'business.sqlite').as_uri()+'?mode=ro',uri=True) as c:
        assert c.execute('SELECT count(*) FROM proof').fetchone()[0]==0


def test_nested_marker_cannot_hide_parent(tmp_path):
    outer=RuntimeWriter(tmp_path);inner=RuntimeWriter(tmp_path/'inner');outer.close()
    try:
        with pytest.raises(WriterUnavailable):require_owner(tmp_path/'inner')
    finally:inner.close()


def test_old_data_cannot_be_silently_adopted(tmp_path):
    (tmp_path/'business.sqlite').write_bytes(b'existing')
    with pytest.raises(WriterUnavailable,match='ADOPTION'):RuntimeWriter(tmp_path)
    assert not (tmp_path/'.workbench-writer.lock').exists()


def test_dangling_marker_rejected(tmp_path):
    (tmp_path/'.workbench-writer.lock').symlink_to(tmp_path/'absent')
    with pytest.raises(WriterUnavailable):require_owner(tmp_path)


def test_legacy_main_import_rejected_before_mutation(tmp_path):
    with RuntimeWriter(tmp_path):pass
    result=subprocess.run([sys.executable,'-c','import apps.api.main'],cwd=Path(__file__).resolve().parents[1],
        env=dict(os.environ,ASHARE_VAR_DIR=str(tmp_path),PYTHONDONTWRITEBYTECODE='1'),capture_output=True,text=True,timeout=20)
    assert result.returncode!=0 and 'WORKBENCH_OWNER_REQUIRED' in result.stderr
    assert sorted(p.name for p in tmp_path.iterdir())==['.workbench-writer.lock']


@pytest.mark.skipif(not hasattr(os,'fork'),reason='Actual POSIX fork only')
def test_fork_closes_inherited_owner(tmp_path):
    writer=RuntimeWriter(tmp_path);pid=os.fork()
    if pid==0:
        try:
            assert writer.fd is None
            try:require_owner(tmp_path)
            except WriterUnavailable:os._exit(0)
            os._exit(2)
        except BaseException:os._exit(3)
    _,status=os.waitpid(pid,0)
    try:assert os.waitstatus_to_exitcode(status)==0;require_owner(tmp_path)
    finally:writer.close()


def test_maintenance_same_owner_excludes_live_api(tmp_path):
    from scripts.queue_clock_recovery import _locked
    with RuntimeWriter(tmp_path):
        with core.database(tmp_path) as c:c.execute('CREATE TABLE proof(x)')
        with pytest.raises(OSError):
            with _locked(tmp_path):pass
    with _locked(tmp_path):
        require_owner(tmp_path)
    with pytest.raises(WriterUnavailable):require_owner(tmp_path)


def test_backup_restore_retains_managed_mode(tmp_path):
    from apps.api.platform import create_backup,restore_backup
    root=tmp_path/'source';target=tmp_path/'restored'
    with RuntimeWriter(root):
        with core.database(root) as c:c.execute('CREATE TABLE proof(x)');c.execute('INSERT INTO proof VALUES(1)')
        result=create_backup(root)
        assert result['workbench_managed'] is True
    restore_backup(root/'backups'/result['id'],target)
    with pytest.raises(WriterUnavailable):core.connect(target/'business.sqlite')
    with RuntimeWriter(target):
        with core.database(target) as c:assert c.execute('SELECT x FROM proof').fetchone()[0]==1


def test_direct_maintenance_writes_fail_closed(tmp_path):
    from scripts.application_releases import _migration_connection
    from scripts.release_training_cost import apply_settlements
    from apps.api.release_runtime import atomic_json
    from apps.api.platform import create_backup
    with RuntimeWriter(tmp_path):pass
    with pytest.raises(WriterUnavailable):
        with _migration_connection(tmp_path/'business.sqlite'):pass
    with pytest.raises(WriterUnavailable):apply_settlements(tmp_path,[])
    with pytest.raises(WriterUnavailable):atomic_json(tmp_path/'metadata.json',{})
    with pytest.raises(WriterUnavailable):create_backup(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir())==['.workbench-writer.lock']


def test_open_connection_and_cursor_cannot_outlive_owner(tmp_path):
    writer=RuntimeWriter(tmp_path);connection=core.connect(tmp_path/'business.sqlite')
    shortcut=connection.execute('CREATE TABLE proof(x)');connection.commit();cursor=connection.cursor()
    writer.close()
    try:
        with pytest.raises(WriterUnavailable):connection.execute('INSERT INTO proof VALUES(1)')
        with pytest.raises(WriterUnavailable):cursor.execute('INSERT INTO proof VALUES(1)')
        with pytest.raises(WriterUnavailable):shortcut.execute('INSERT INTO proof VALUES(1)')
        with pytest.raises(WriterUnavailable):shortcut.execute('COMMIT')
        with pytest.raises(WriterUnavailable):connection.commit()
    finally:connection.close()


def test_report_output_cannot_write_into_closed_managed_runtime(tmp_path):
    import importlib.util
    spec=importlib.util.spec_from_file_location('owner_report_io',Path(__file__).resolve().parents[1]/'scripts/paper-recovery-bundle.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    with RuntimeWriter(tmp_path):pass
    with pytest.raises(WriterUnavailable):module.write_new(tmp_path/'report.json',{'synthetic':True})
    assert not (tmp_path/'report.json').exists()


@pytest.mark.parametrize('script,entry',[('replay-training-bundle.py','replay_training_bundle'),('replay-research-bundle.py','replay_bundle')])
def test_report_symlink_cannot_redirect_into_managed_runtime(tmp_path,monkeypatch,script,entry):
    import importlib.util
    spec=importlib.util.spec_from_file_location('owner_output_boundary',Path(__file__).resolve().parents[1]/'scripts'/script)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    # Isolate publication from bundle computation; real replay tests cover computation.
    monkeypatch.setattr(module,entry,lambda *a,**kw:{'status':'EXACT'})
    monkeypatch.setattr(module,'code_identity',lambda:{})
    monkeypatch.setattr(module,'environment',lambda:{})
    runtime=tmp_path/'managed';target=runtime/'protected.json'
    with RuntimeWriter(runtime):target.write_text('synthetic protected content')
    output=tmp_path/'output.json';output.symlink_to(target)
    bundle=tmp_path/'bundle.json';bundle.write_text('{}')
    monkeypatch.setattr(sys,'argv',[script,str(bundle),'--expected-sha256','0'*64,'--output',str(output)])
    with pytest.raises(FileExistsError):module.main()
    assert target.read_text()=='synthetic protected content'
