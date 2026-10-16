"""Synthetic catalog classification, authority scans and transactional schema tests."""
import json
import sqlite3
import pytest
from apps.api import library_index_health as health
from apps.api.core import digest


@pytest.fixture
def catalog():
    conn = sqlite3.connect(':memory:')
    for sql in [*health.TABLE_SQL.values(), *health.TRIGGER_SQL.values(), health.INDEX_SQL]: conn.execute(sql)
    item={'id':'item','identity':'doi:fixture','title':'Synthetic','kind':'paper','created_at':'fixture'}
    conn.execute('INSERT INTO research_item VALUES(?,?,?,?,?,?)', (*item.values(), json.dumps(item)))
    record={'kind':'paper','title':'Synthetic record'}
    receipt={'id':'receipt','search_id':'search','record_id':digest(record),'search_snapshot_sha256':'a'*64,
             'status':'CONFLICT_REVIEW','candidate_item_ids':['item']}
    conn.execute('INSERT INTO library_search_imports VALUES(?,?,?,?)', ('receipt','search',digest(record),json.dumps(receipt)))
    source={'id':'source','status':'MANUALLY_ADJUDICATED','connector_record':record,
            'connector_provenance':{'search_id':'search','record_sha256':digest(record),'search_snapshot_sha256':'a'*64}}
    conn.execute('INSERT INTO source_record VALUES(?,?,?,?)', ('source','item','fixture',json.dumps(source)))
    decision={'id':'decision','item_id':'item','receipt_id':'receipt','receipt_sha256':digest(receipt),
              'source_record_id':'source','source_record_sha256':digest(source),'version':1,'reason':'Synthetic review',
              'created_at':'fixture','created_by':'owner','alias_ownership_changed':False,'original_receipt_preserved':True}
    decision['content_sha256']=digest(decision)
    conn.execute('INSERT INTO library_import_decisions VALUES(?,?,?)', ('decision','item',json.dumps(decision)))
    conn.commit()
    yield conn
    conn.close()


def test_healthy_missing_and_restored_constraint(catalog):
    before = health.diagnose_connection(catalog)
    assert before['status']=='HEALTHY' and before['migration_required']
    catalog.execute('DROP INDEX library_import_decision_once')
    missing=health.diagnose_connection(catalog)
    assert missing['status']=='MISSING' and missing['repair_allowed']
    assert missing['base_rows_sha256']==before['base_rows_sha256']
    with pytest.raises(health.LibraryIndexFault): health.require_healthy(catalog)
    catalog.execute(health.INDEX_SQL)
    assert health.require_healthy(catalog)['status']=='HEALTHY'
    with pytest.raises(sqlite3.IntegrityError):
        catalog.execute("INSERT INTO library_import_decisions SELECT 'second',item_id,data FROM library_import_decisions")


@pytest.mark.parametrize('sql',[
    "CREATE INDEX library_import_decision_once ON library_import_decisions(json_extract(data,'$.receipt_id'))",
    "CREATE UNIQUE INDEX library_import_decision_once ON library_import_decisions(json_extract(data,'$.RECEIPT_ID'))",
    "CREATE UNIQUE INDEX library_import_decision_once ON library_import_decisions(id)",
    "CREATE UNIQUE INDEX library_import_decision_once ON library_import_decisions(json_extract(data,'$.receipt_id')) WHERE id != 'x'",
])
def test_wrong_definition_never_repairable(catalog,sql):
    catalog.execute('DROP INDEX library_import_decision_once');catalog.execute(sql)
    result=health.diagnose_connection(catalog)
    assert result['status']=='WRONG_DEFINITION' and not result['repair_allowed']


def test_duplicate_reference_scan_retains_all_rows(catalog):
    catalog.execute('DROP INDEX library_import_decision_once')
    value=json.loads(catalog.execute('SELECT data FROM library_import_decisions').fetchone()[0]);value['id']='other'
    value['content_sha256']=digest({k:v for k,v in value.items() if k!='content_sha256'})
    catalog.execute('INSERT INTO library_import_decisions VALUES(?,?,?)', ('other','item',json.dumps(value)))
    before=list(catalog.execute('SELECT * FROM library_import_decisions'))
    result=health.diagnose_connection(catalog)
    assert result['status']=='UNTRUSTED' and result['duplicate_count']==1
    assert list(catalog.execute('SELECT * FROM library_import_decisions'))==before


@pytest.mark.parametrize('change', ['empty_reference','bad_digest','unknown_source','wrong_target','duplicate_json','malformed'])
def test_corrupt_base_content_blocked(catalog,change):
    catalog.execute('DROP INDEX library_import_decision_once')
    value=json.loads(catalog.execute('SELECT data FROM library_import_decisions').fetchone()[0])
    if change=='empty_reference':value['receipt_id']=''
    if change=='bad_digest':value['reason']='tampered'
    if change=='unknown_source':value['source_record_id']='missing'
    if change=='wrong_target':value['item_id']='other'
    if change!='bad_digest':value['content_sha256']=digest({k:v for k,v in value.items() if k!='content_sha256'})
    raw=json.dumps(value)
    if change=='duplicate_json':raw=raw[:-1]+',"receipt_id":"receipt"}'
    if change=='malformed':raw='['
    # Fixture-only corruption without deleting the real immutable trigger.
    catalog.execute('DROP TRIGGER library_import_decisions_update')
    catalog.execute('UPDATE library_import_decisions SET data=?',(raw,))
    catalog.execute(health.TRIGGER_SQL['library_import_decisions_update'])
    assert health.diagnose_connection(catalog)['status']=='UNTRUSTED'


@pytest.mark.parametrize('sql', ['DROP TRIGGER library_import_decisions_delete',
                               "CREATE TRIGGER unexpected AFTER INSERT ON source_record BEGIN SELECT 1; END"])
def test_schema_or_unknown_trigger_blocks(catalog,sql):
    catalog.execute('DROP INDEX library_import_decision_once');catalog.execute(sql)
    assert health.diagnose_connection(catalog)['status']=='UNTRUSTED'


def test_source_hash_mismatch_is_not_repaired(catalog):
    catalog.execute('DROP INDEX library_import_decision_once')
    catalog.execute("UPDATE source_record SET data='{}'")
    assert health.diagnose_connection(catalog)['status']=='UNTRUSTED'


def test_manual_source_without_embedded_id_is_legal(catalog):
    catalog.execute("INSERT INTO source_record VALUES('manual','item','fixture','{\"title\":\"Manual original\"}')")
    assert health.diagnose_connection(catalog)['status']=='HEALTHY'


def test_base_scans_explicitly_do_not_use_index(catalog):
    statements=[];catalog.set_trace_callback(statements.append)
    assert health.diagnose_connection(catalog)['status']=='HEALTHY'
    for table in health.TABLE_SQL:
        assert f'SELECT * FROM {table} NOT INDEXED ORDER BY rowid' in statements


def test_receipt_schema_is_atomic_immutable_and_never_repairs_target(catalog):
    catalog.execute('DROP INDEX library_import_decision_once');catalog.commit()
    catalog.execute('BEGIN');health.apply_schema(catalog);catalog.rollback()
    with pytest.raises(health.LibraryIndexFault):health.validate_schema(catalog)
    health.apply_schema(catalog)
    assert health.diagnose_connection(catalog)['status']=='MISSING'
    assert not health.diagnose_connection(catalog)['migration_required']
    catalog.execute("INSERT INTO library_index_recovery_receipts VALUES('op','request','{}','digest')")
    with pytest.raises(sqlite3.IntegrityError):catalog.execute('DELETE FROM library_index_recovery_receipts')
    catalog.execute('DROP TRIGGER library_index_recovery_receipts_delete')
    with pytest.raises(health.LibraryIndexFault):health.apply_schema(catalog)
    assert health.diagnose_connection(catalog)['status']=='UNTRUSTED'


def test_diagnosis_never_creates_missing_db_or_returns_contents(tmp_path,catalog):
    assert health.diagnose(tmp_path)['status']=='UNTRUSTED'
    assert not (tmp_path/'research_catalog.sqlite').exists()
    output=json.dumps(health.diagnose_connection(catalog))
    assert 'Synthetic record' not in output and 'Synthetic review' not in output


def test_real_existing_adjudication_contract(client,app,monkeypatch):
    from tests.test_cont26_identity import test_published_multi_identifier_conflict_decision_never_reassigns_aliases
    test_published_multi_identifier_conflict_decision_never_reassigns_aliases(client,app,monkeypatch)
    assert health.diagnose(app.state.var_dir)['status']=='HEALTHY'


def _full_catalog(app):
    conn=sqlite3.connect(app.state.var_dir/'research_catalog.sqlite')
    return conn


def test_full_catalog_matches_fixed_baseline(app):
    with _full_catalog(app) as conn:
        assert health.validate_catalog_schema(conn)['status']=='VALID'
        conn.execute('DROP INDEX library_import_decision_once')
        assert health.validate_catalog_schema(conn)['target_index_present'] is False


@pytest.mark.parametrize('ddl', [
    'CREATE TABLE foreign_object(id TEXT)',
    'CREATE INDEX extra_business_index ON research_item(title)',
    'DROP INDEX library_identity_undo_once',
    'DROP TRIGGER library_identity_undos_delete',
    'DROP TABLE library_imported_source_records',
])
def test_full_catalog_unknown_or_missing_objects_block(app,ddl):
    with _full_catalog(app) as conn:
        conn.execute(ddl)
        with pytest.raises(health.LibraryIndexFault):health.validate_catalog_schema(conn)
    assert health.diagnose(app.state.var_dir)['status']=='UNTRUSTED'


def test_old_receipt_group_absence_only_allowed_in_runtime_diagnosis(app):
    with _full_catalog(app) as conn:
        conn.execute('DROP TABLE library_index_recovery_receipts')
        assert health.validate_catalog_schema(conn, require_receipts=False)['status']=='VALID'
        with pytest.raises(health.LibraryIndexFault):health.validate_catalog_schema(conn)
    assert health.diagnose(app.state.var_dir)['status']=='HEALTHY'


def test_optional_fts_whole_group_and_demand_created_versions(app):
    from apps.api.versioning import current_version
    with _full_catalog(app) as conn:
        conn.execute('DROP TABLE research_search')
        assert health.validate_catalog_schema(conn)['status']=='VALID'
        current_version(conn,'synthetic')
        assert health.validate_catalog_schema(conn)['status']=='VALID'
        conn.execute('DROP TABLE object_versions')
        assert health.validate_catalog_schema(conn)['status']=='VALID'
        conn.execute('CREATE TABLE object_versions(scope TEXT PRIMARY KEY,version INTEGER NOT NULL)')
        with pytest.raises(health.LibraryIndexFault):health.validate_catalog_schema(conn)


def test_partial_optional_fts_group_is_not_treated_as_unavailable(app):
    with _full_catalog(app) as conn:
        conn.execute('DROP TABLE research_search')
        conn.execute('CREATE TABLE research_search_config(k PRIMARY KEY,v) WITHOUT ROWID')
        with pytest.raises(health.LibraryIndexFault):health.validate_catalog_schema(conn)
