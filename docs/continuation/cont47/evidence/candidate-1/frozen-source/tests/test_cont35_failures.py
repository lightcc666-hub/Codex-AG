"""Author SQLite/schema and semantic-family goldens; no running services."""
import copy
import json
import sqlite3
import pytest
from fastapi import HTTPException
from apps.api import research_failures as f


def manifest():
    return {'component':'exit','baseline_config':{'name':'first','dataset_id':'one','strategy':'cash','lookback':2,'commission_rate':'0.0003'},
            'candidates':[{'holding_days':3,'stop_loss':'0.05'}],'selection_fraction':.6,
            'evaluation_scope':'EARLY_CHRONOLOGICAL_PREFIX_ONLY','comparison_method':'full_portfolio'}


def test_family_cannot_be_evaded_by_identity_source_or_protocol_changes():
    old=manifest();new=copy.deepcopy(old)
    new['baseline_config'].update(name='renamed',dataset_id='another-source-label')
    assert f._family(old)==f._family(new) and f._protocol(old)==f._protocol(new)
    new['baseline_config']['commission_rate']='0'
    new['candidates']=[{'holding_days':4,'stop_loss':'0.01'}]
    assert f._family(old)==f._family(new) and f._protocol(old)!=f._protocol(new)


def test_schema_is_additive_only_on_empty_and_history_immutable():
    c=sqlite3.connect(':memory:');c.row_factory=sqlite3.Row
    f.apply_schema(c);f.validate_schema(c)
    c.execute("INSERT INTO research_failure_records VALUES('f','b','family','{}',?)",(f.digest({}),))
    for sql in ('UPDATE research_failure_records SET family=\'new\'','DELETE FROM research_failure_records'):
        with pytest.raises(sqlite3.IntegrityError):c.execute(sql)
    c.execute('DROP TRIGGER research_failure_records_delete')
    with pytest.raises(HTTPException):f.apply_schema(c)
    assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='research_failure_records_delete'").fetchone()
    c.close()


def test_decode_rejects_mutated_payload():
    with pytest.raises(HTTPException):f._decode({'payload':'{"new":1}','sha256':f.digest({})})


def test_schema_and_ddl_rollback_with_caller_transaction():
    c=sqlite3.connect(':memory:');c.execute('BEGIN IMMEDIATE');f.apply_schema(c);c.rollback()
    assert not c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'research_failure_%'").fetchall()
    c.close()


def test_source_schema_missing_table_or_trigger_rejected():
    c=sqlite3.connect(':memory:')
    for sql in f.SOURCE_SCHEMA.values():c.execute(sql)
    assert f.validate_source_schema(c)['status']=='VALID'
    c.execute('DROP TABLE research_batch_budgets')
    with pytest.raises(HTTPException):f.validate_source_schema(c)
    c.execute(f.SOURCE_SCHEMA['research_batch_budgets'])
    c.execute('DROP TRIGGER research_batch_result_immutable')
    with pytest.raises(HTTPException):f.validate_source_schema(c)
    c.close()


def test_legacy_marker_rejects_total_history_table_loss(tmp_path):
    from apps.api.core import database
    with database(tmp_path) as c:
        c.execute('CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
    f.init_db(tmp_path)
    with database(tmp_path) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0]==0
        assert c.execute('SELECT value FROM settings WHERE key=?',(f.SCHEMA_MARKER,)).fetchone()[0]==f.SCHEMA_MARKER_VALUE
        for table in f.TABLES:c.execute('DROP TABLE '+table)
    with pytest.raises(HTTPException):f.init_db(tmp_path)
    with database(tmp_path) as c:
        assert not any(c.execute('SELECT name FROM sqlite_master WHERE name=?',(table,)).fetchone() for table in f.TABLES)
