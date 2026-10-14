"""Fail-closed diagnosis of one registered catalog business constraint.

Only a missing named index over healthy authoritative rows is repairable. This
module never rebuilds it, repairs physical pages, or authenticates external data.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
from .core import digest

INDEX_NAME = 'library_import_decision_once'
INDEX_SQL = "CREATE UNIQUE INDEX library_import_decision_once ON library_import_decisions(json_extract(data,'$.receipt_id'))"
RECEIPT_TABLE = 'library_index_recovery_receipts'
RECEIPT_SQL = f'CREATE TABLE {RECEIPT_TABLE}(operation_id TEXT PRIMARY KEY,request_sha256 TEXT NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL)'
SCHEMA_STATEMENTS = (RECEIPT_SQL,) + tuple(
    f"CREATE TRIGGER {RECEIPT_TABLE}_{verb.lower()} BEFORE {verb} ON {RECEIPT_TABLE} BEGIN SELECT RAISE(ABORT,'library index recovery receipts immutable'); END"
    for verb in ('UPDATE', 'DELETE'))
TABLE_SQL = {
    'library_import_decisions': 'CREATE TABLE library_import_decisions(id TEXT PRIMARY KEY,item_id TEXT NOT NULL,data TEXT NOT NULL)',
    'library_search_imports': 'CREATE TABLE library_search_imports(id TEXT PRIMARY KEY,search_id TEXT NOT NULL,record_id TEXT NOT NULL,data TEXT NOT NULL,UNIQUE(search_id,record_id))',
    'source_record': 'CREATE TABLE source_record(id TEXT PRIMARY KEY,item_id TEXT NOT NULL REFERENCES research_item(id),created_at TEXT NOT NULL,data TEXT NOT NULL)',
    'research_item': 'CREATE TABLE research_item(id TEXT PRIMARY KEY,identity TEXT UNIQUE NOT NULL,title TEXT NOT NULL,kind TEXT NOT NULL,created_at TEXT NOT NULL,data TEXT NOT NULL)',
}
TRIGGER_SQL = {
    **{f'library_import_decisions_{v.lower()}': f"CREATE TRIGGER library_import_decisions_{v.lower()} BEFORE {v} ON library_import_decisions BEGIN SELECT RAISE(ABORT,'identity decisions immutable'); END" for v in ('UPDATE', 'DELETE')},
    **{f'library_search_imports_{v}': f"CREATE TRIGGER library_search_imports_{v} BEFORE {v} ON library_search_imports BEGIN SELECT RAISE(ABORT,'search import retained'); END" for v in ('UPDATE', 'DELETE')},
}


class LibraryIndexFault(RuntimeError):
    def __init__(self, reason, diagnosis=None):
        super().__init__(reason)
        self.reason = reason
        self.code = reason
        self.diagnosis = diagnosis


def _sql(value):
    # Preserve string-literal case: $.RECEIPT_ID is a different JSON expression.
    if not isinstance(value, str): return None
    parts = re.split(r"('(?:''|[^'])*')", value.strip().rstrip(';'))
    return ''.join(p if i % 2 else re.sub(r'\s+', '', re.sub(r'\bIF\s+NOT\s+EXISTS\b', '', p, flags=re.I)).lower()
                   for i, p in enumerate(parts))


def _objects(conn):
    return {r[0]: {'type':r[1], 'table':r[2], 'sql':r[3]} for r in conn.execute(
        'SELECT name,type,tbl_name,sql FROM sqlite_master')}


def validate_schema(conn):
    objects = _objects(conn)
    for name, sql in zip((RECEIPT_TABLE, RECEIPT_TABLE+'_update', RECEIPT_TABLE+'_delete'), SCHEMA_STATEMENTS):
        if name not in objects or _sql(objects[name]['sql']) != _sql(sql):
            raise LibraryIndexFault('LIBRARY_INDEX_RECEIPT_SCHEMA_INVALID')
    expected = {RECEIPT_TABLE+'_update', RECEIPT_TABLE+'_delete'}
    if {n for n, o in objects.items() if o['type']=='trigger' and o['table']==RECEIPT_TABLE} != expected:
        raise LibraryIndexFault('LIBRARY_INDEX_RECEIPT_SCHEMA_INVALID')
    return {'status':'VALID', 'schema':'library-index-recovery-v1'}


def apply_schema(conn):
    names = {RECEIPT_TABLE, RECEIPT_TABLE+'_update', RECEIPT_TABLE+'_delete'}
    if names.intersection(_objects(conn)):
        return validate_schema(conn)
    for sql in SCHEMA_STATEMENTS: conn.execute(sql)
    return validate_schema(conn)


def _json(raw):
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value: raise ValueError('duplicate JSON member')
            value[key] = item
        return value
    def constant(_): raise ValueError('nonfinite JSON')
    value = json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)
    if not isinstance(value, dict): raise ValueError('object required')
    return value


def _string(value):
    return isinstance(value, str) and bool(value.strip()) and '\x00' not in value


def _hex(value):
    return isinstance(value, str) and bool(re.fullmatch('[a-f0-9]{64}', value))


def _scan(conn, table):
    # Full table scan explicitly forbids use of the target or any secondary index.
    cursor = conn.execute(f'SELECT * FROM {table} NOT INDEXED ORDER BY rowid')
    keys = [d[0] for d in cursor.description]
    return [dict(zip(keys, tuple(row))) for row in cursor]


def _check_rows(rows):
    decoded = {}
    for table, values in rows.items():
        bucket = {}
        for row in values:
            if not _string(row['id']) or row['id'] in bucket: raise ValueError('row identity')
            value = _json(row['data'])
            if table == 'research_item':
                if any(value.get(k) != row[k] for k in ('id','identity','title','kind','created_at')): raise ValueError('item binding')
            elif table == 'library_search_imports':
                if any(value.get(k) != row[k] or not _string(row[k]) for k in ('id','search_id','record_id')): raise ValueError('receipt binding')
                if value.get('status') not in ('IMPORTED','DUPLICATE','CONFLICT_REVIEW'): raise ValueError('receipt status')
            elif table == 'source_record':
                # Old manual imports intentionally have no embedded source id.
                if 'id' in value and value['id'] != row['id']: raise ValueError('source binding')
            bucket[row['id']] = (row, value)
        decoded[table] = bucket
    items = decoded['research_item']; receipts = decoded['library_search_imports']; sources = decoded['source_record']
    for row, value in sources.values():
        if row['item_id'] not in items: raise ValueError('source item missing')
    seen = set(); duplicates = 0
    for row, value in decoded['library_import_decisions'].values():
        if any(value.get(k) != row[k] or not _string(row[k]) for k in ('id','item_id')): raise ValueError('decision binding')
        if value.get('content_sha256') != digest({k:v for k,v in value.items() if k!='content_sha256'}): raise ValueError('decision digest')
        rid = value.get('receipt_id'); sid = value.get('source_record_id')
        if not _string(rid) or not _string(sid): raise ValueError('decision reference')
        if rid in seen: duplicates += 1
        seen.add(rid)
        if rid not in receipts or sid not in sources or row['item_id'] not in items: raise ValueError('reference missing')
        _, receipt = receipts[rid]; source_row, source = sources[sid]
        candidates = receipt.get('candidate_item_ids')
        if (receipt.get('status') != 'CONFLICT_REVIEW' or not isinstance(candidates, list)
                or not candidates or any(not _string(v) or v not in items for v in candidates)
                or len(set(candidates)) != len(candidates) or row['item_id'] not in candidates):
            raise ValueError('conflict target')
        if value.get('receipt_sha256') != digest(receipt) or value.get('source_record_sha256') != digest(source): raise ValueError('reference digest')
        if source_row['item_id'] != row['item_id'] or source.get('id') != sid or source.get('status') != 'MANUALLY_ADJUDICATED': raise ValueError('source provenance')
        provenance = source.get('connector_provenance')
        if not isinstance(provenance, dict): raise ValueError('source provenance')
        for source_key, receipt_key in [('search_id','search_id'),('search_snapshot_sha256','search_snapshot_sha256'),('record_sha256','record_id')]:
            if provenance.get(source_key) != receipt.get(receipt_key): raise ValueError('provenance binding')
        record = source.get('connector_record')
        if not isinstance(record, dict) or digest(record) != receipt.get('record_id'): raise ValueError('connector record digest')
        if not _hex(receipt.get('search_snapshot_sha256')): raise ValueError('search digest')
        if (type(value.get('version')) is not int or value['version'] < 1 or value.get('created_by') != 'owner'
                or not _string(value.get('reason')) or not _string(value.get('created_at'))
                or value.get('alias_ownership_changed') is not False or value.get('original_receipt_preserved') is not True):
            raise ValueError('decision semantics')
    return duplicates


def diagnose_connection(conn):
    result = {'status':'UNTRUSTED', 'reason':'LIBRARY_INDEX_BASE_UNTRUSTED', 'index_name':INDEX_NAME,
              'index_sql_sha256':digest(INDEX_SQL.encode()), 'base_rows_sha256':None, 'row_count':None,
              'duplicate_count':None, 'repair_allowed':False, 'migration_required':True,
              'scope':'REGISTERED_IMPORT_DECISION_CONSTRAINT_NOT_EXTERNAL_SOURCE_AUTHENTICITY'}
    try:
        objects = _objects(conn)
        receipt_names = {RECEIPT_TABLE, RECEIPT_TABLE+'_update', RECEIPT_TABLE+'_delete'}
        if receipt_names.intersection(objects):
            validate_schema(conn); result['migration_required'] = False
        for name, sql in {**TABLE_SQL, **TRIGGER_SQL}.items():
            if name not in objects or _sql(objects[name]['sql']) != _sql(sql):
                result['reason'] = 'LIBRARY_INDEX_BASE_SCHEMA_INVALID'; return result
        actual = {name for name, obj in objects.items() if obj['type']=='trigger' and obj['table'] in TABLE_SQL}
        if actual != set(TRIGGER_SQL):
            result['reason'] = 'LIBRARY_INDEX_BASE_TRIGGER_INVALID'; return result
        target = objects.get(INDEX_NAME)
        if target is not None and (target['type']!='index' or _sql(target['sql']) != _sql(INDEX_SQL)):
            result.update(status='WRONG_DEFINITION', reason='LIBRARY_INDEX_WRONG_DEFINITION'); return result
        if [tuple(r) for r in conn.execute('PRAGMA integrity_check')] != [('ok',)] or conn.execute('PRAGMA foreign_key_check').fetchone() is not None:
            result['reason'] = 'LIBRARY_INDEX_DATABASE_INTEGRITY'; return result
        rows = {table:_scan(conn, table) for table in TABLE_SQL}
        duplicates = _check_rows(rows)
        result.update(base_rows_sha256=digest(rows), row_count=len(rows['library_import_decisions']), duplicate_count=duplicates)
        if duplicates:
            result['reason'] = 'LIBRARY_INDEX_DUPLICATE_REFERENCE'; return result
        result.update(status='HEALTHY' if target else 'MISSING', reason='LIBRARY_INDEX_HEALTHY' if target else 'LIBRARY_INDEX_MISSING', repair_allowed=target is None)
        return result
    except LibraryIndexFault as exc:
        result['reason'] = exc.reason; return result
    except sqlite3.Error:
        result['reason'] = 'LIBRARY_INDEX_STORAGE_UNTRUSTED'; return result
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        result['reason'] = 'LIBRARY_INDEX_CONTENT_UNTRUSTED'; return result


def require_healthy(conn):
    result = diagnose_connection(conn)
    if result['status'] != 'HEALTHY': raise LibraryIndexFault(result['reason'], result)
    return result


def validate_catalog_schema(conn, require_receipts=True):
    """Compare against a checked-in baseline, never a freshly initialized clone.

    Optional groups must be either entirely absent or entirely canonical. This
    checks catalog structure; source row integrity remains a separate check.
    """
    try:
        path = Path(__file__).with_name('library_catalog_schema.json')
        baseline = json.loads(path.read_text(encoding='utf-8'))
        rows = baseline['objects']
        expected = {row['name']: {'type':row['type'], 'table':row['tbl_name'], 'sql':row['sql']} for row in rows}
        if len(rows) != len(expected) or INDEX_NAME not in expected or RECEIPT_TABLE not in expected:
            raise ValueError('invalid approved baseline')
        groups = [set(group) for group in baseline.get('optional_groups', [])]
        if any(not group or not group.issubset(expected) for group in groups):
            raise ValueError('invalid approved optional group')
        actual = _objects(conn)
        permitted_missing = {INDEX_NAME}
        if not require_receipts:
            groups.append({name for name, obj in expected.items() if obj['table']==RECEIPT_TABLE})
        for group in groups:
            present = group.intersection(actual)
            if present and present != group:
                raise LibraryIndexFault('LIBRARY_CATALOG_OPTIONAL_SCHEMA_PARTIAL')
            if not present: permitted_missing.update(group)
        if set(actual)-set(expected) or set(expected)-set(actual)-permitted_missing:
            raise LibraryIndexFault('LIBRARY_CATALOG_SCHEMA_UNTRUSTED')
        for name, obj in actual.items():
            approved = expected[name]
            if (obj['type'] != approved['type'] or obj['table'] != approved['table']
                    or _sql(obj['sql']) != _sql(approved['sql'])):
                raise LibraryIndexFault('LIBRARY_CATALOG_SCHEMA_UNTRUSTED')
        if require_receipts: validate_schema(conn)
        return {'status':'VALID', 'schema':'approved-library-catalog-v2',
                'baseline_sha256':digest(baseline), 'target_index_present':INDEX_NAME in actual}
    except LibraryIndexFault:
        raise
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        raise LibraryIndexFault('LIBRARY_CATALOG_SCHEMA_UNTRUSTED') from exc


def diagnose(var_dir):
    """Read-only; missing storage is not created and diagnostics expose no content."""
    conn = None
    try:
        path = Path(var_dir)/'research_catalog.sqlite'
        if path.is_symlink(): raise OSError('symlink database')
        conn = sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=.2)
        conn.execute('BEGIN')  # One read snapshot across schema, checks and base rows.
        result = diagnose_connection(conn)
        # Keep the target-specific finding even when broader catalog admission fails.
        result.update(index_status=result['status'], index_reason=result['reason'],
                      search_mode='literal_unicode_substring',
                      fts_cache_status=('CACHE_AVAILABLE' if conn.execute(
                          "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_search'").fetchone()
                          else 'UNAVAILABLE'))
        try:
            validate_catalog_schema(conn, require_receipts=False)
        except LibraryIndexFault as exc:
            result.update(status='UNTRUSTED', reason=exc.reason, repair_allowed=False)
        return result
    except (sqlite3.Error, OSError):
        return {'status':'UNTRUSTED', 'reason':'LIBRARY_INDEX_STORAGE_UNTRUSTED', 'index_name':INDEX_NAME, 'repair_allowed':False}
    finally:
        if conn is not None: conn.close()
