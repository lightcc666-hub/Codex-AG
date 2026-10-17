"""Registered v6→v7 diagnostic schema migration preserves original evidence."""
import sqlite3

import pytest

from apps.api import comparison_progress_schema as schema
from apps.api.release_runtime import ReleaseRuntimeError, schema_versions
from scripts import application_releases as releases
from test_cont50_release_schema import old_database as v5_database, package as v6_package, facts

MIGRATION={'registered_id':'comparison-execution-progress-v1','database':'business.sqlite',
           'from_version':6,'to_version':7,'reversible':True}
CONTRACT=[{'database':'business.sqlite','read_versions':[6,7],'write_version':7}]


def old_database(root):
    path=v5_database(root)
    releases._migration(v6_package(),root,{})
    return path


def package(migration=None):
    return {'manifest':{'migrations':[dict(MIGRATION if migration is None else migration)],
        'config_contract':{'required_keys':['retained_stop'],'forbidden_keys':[]},'schema_contract':CONTRACT}}


def test_upgrade_preserves_v6_facts_and_idempotent_replay(tmp_path):
    path=old_database(tmp_path);before=facts(path)
    assert releases._compatibility(package(),tmp_path)['business.sqlite']==6
    releases._migration(package(),tmp_path,{})
    after=facts(path)
    assert after[0]==(7,) and after[2]==before[2] and set(before[3])<=set(after[3]) and set(before[1])<=set(after[1])
    with sqlite3.connect(path) as c:
        assert schema.validate_schema(c)=={'validated':True,'schema_version':7}
        c.execute('INSERT INTO comparison_execution_progress VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                  ('job',1,1,1,'comparison','manifest','protocol','payload','time',None,'sha',b'nonempty retained fixture'))
    releases._migration(package(),tmp_path,{})
    assert facts(path)==after
    with sqlite3.connect(path) as c:
        assert c.execute('SELECT snapshot FROM comparison_execution_progress').fetchone()==(b'nonempty retained fixture',)
        with pytest.raises(sqlite3.IntegrityError):c.execute('DELETE FROM comparison_execution_progress')
        with pytest.raises(sqlite3.IntegrityError):c.execute("UPDATE comparison_execution_progress SET snapshot=X'00'")
    assert releases._compatibility(package(),tmp_path,target=True)['business.sqlite']==7
    assert schema_versions(tmp_path,CONTRACT)=={'business.sqlite':7}


def test_failed_upgrade_transaction_preserves_v6_exactly(tmp_path,monkeypatch):
    path=old_database(tmp_path);before=facts(path);original=schema.apply_schema
    def injected(c):
        original(c)
        raise OSError('after new table before version')
    monkeypatch.setattr(schema,'apply_schema',injected)
    with pytest.raises(OSError):releases._migration(package(),tmp_path,{})
    assert facts(path)==before


def test_old_runtime_not_silently_upgraded(tmp_path):
    path=old_database(tmp_path);before=facts(path)
    with pytest.raises(ReleaseRuntimeError,match='RELEASE_SCHEMA_INCOMPATIBLE'):schema_versions(tmp_path,CONTRACT)
    assert facts(path)==before
    assert schema_versions(tmp_path,[{'database':'business.sqlite','read_versions':[6],'write_version':6}])=={'business.sqlite':6}


@pytest.mark.parametrize('broken',['prior_trigger','new_partial','new_stamp_only'])
def test_invalid_historical_or_new_schema_fails_without_repair(tmp_path,broken):
    path=old_database(tmp_path)
    with sqlite3.connect(path) as c:
        if broken=='prior_trigger':c.execute('DROP TRIGGER research_failure_records_update')
        elif broken=='new_partial':c.execute(schema.STATEMENTS[0])
        else:c.execute('PRAGMA user_version=7')
    before=facts(path)
    with pytest.raises(Exception):releases._migration(package(),tmp_path,{})
    assert facts(path)==before
    if broken=='new_stamp_only':
        with pytest.raises(ReleaseRuntimeError,match='RELEASE_SCHEMA_INVALID'):schema_versions(tmp_path,CONTRACT)


@pytest.mark.parametrize('change',[{'from_version':5},{'to_version':6},{'from_version':7,'to_version':6},{'reversible':False},{'database':'other.sqlite'}])
def test_inverse_shortcut_or_unregistered_change_refused_before_open(tmp_path,change):
    path=old_database(tmp_path);before=facts(path)
    with pytest.raises(Exception,match='Unregistered comparison progress migration'):
        releases._migration(package(dict(MIGRATION,**change)),tmp_path,{})
    assert facts(path)==before and not (tmp_path/'other.sqlite').exists()


def test_v7_tampered_trigger_rejected_by_managed_runtime_and_replay(tmp_path):
    path=old_database(tmp_path);releases._migration(package(),tmp_path,{})
    with sqlite3.connect(path) as c:c.execute('DROP TRIGGER comparison_progress_update')
    before=facts(path)
    with pytest.raises(ReleaseRuntimeError,match='RELEASE_SCHEMA_INVALID'):schema_versions(tmp_path,CONTRACT)
    with pytest.raises(ValueError):releases._migration(package(),tmp_path,{})
    assert facts(path)==before


def test_unmanaged_initialized_nonempty_evidence_loss_cannot_recreate(tmp_path):
    path=tmp_path/'business.sqlite'
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
        schema.apply_schema(c)
        c.execute('INSERT INTO comparison_execution_progress VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                  ('retained-job',1,1,1,'comparison','manifest','protocol','payload','time',None,'sha',b'nonempty prior diagnostic'))
        assert c.execute('PRAGMA user_version').fetchone()==(0,)
        assert c.execute('SELECT snapshot FROM comparison_execution_progress').fetchone()==(b'nonempty prior diagnostic',)
        c.execute('DROP TABLE comparison_execution_progress')
    with sqlite3.connect(path) as c:
        before=c.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name').fetchall()
        assert c.execute('SELECT value FROM settings WHERE key=?',(schema.SCHEMA_MARKER,)).fetchone()==(schema.SCHEMA_MARKER_VALUE,)
        with pytest.raises(ValueError,match='COMPARISON_PROGRESS_SCHEMA_MISMATCH'):schema.apply_schema(c)
        assert c.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name').fetchall()==before
        assert c.execute("SELECT name FROM sqlite_master WHERE name='comparison_execution_progress'").fetchall()==[]


@pytest.mark.parametrize('mutation',['changed','missing'])
def test_progress_marker_tamper_rejected_without_repair(tmp_path,mutation):
    path=old_database(tmp_path);releases._migration(package(),tmp_path,{})
    with sqlite3.connect(path) as c:
        if mutation=='changed':c.execute('UPDATE settings SET value=? WHERE key=?',('altered',schema.SCHEMA_MARKER))
        else:c.execute('DELETE FROM settings WHERE key=?',(schema.SCHEMA_MARKER,))
    before=facts(path)
    with sqlite3.connect(path) as c:
        with pytest.raises(ValueError,match='COMPARISON_PROGRESS_SCHEMA_MARKER_MISMATCH'):schema.apply_schema(c)
    with pytest.raises(ReleaseRuntimeError,match='RELEASE_SCHEMA_INVALID'):schema_versions(tmp_path,CONTRACT)
    assert facts(path)==before
