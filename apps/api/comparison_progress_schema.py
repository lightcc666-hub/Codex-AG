"""Allowlisted additive business v7 schema; no destructive inverse migration."""
import re
import sqlite3

TABLE = 'comparison_execution_progress'
SCHEMA_MARKER = 'comparison_progress_schema_initialized'
SCHEMA_MARKER_VALUE = 'comparison-execution-progress-v1'
STATEMENTS = (
    '''CREATE TABLE IF NOT EXISTS comparison_execution_progress(
            job_id TEXT NOT NULL,attempt INTEGER NOT NULL,fence INTEGER NOT NULL,sequence INTEGER NOT NULL,
            comparison_id TEXT NOT NULL,manifest_sha256 TEXT NOT NULL,protocol_sha256 TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,at TEXT NOT NULL,previous_sha256 TEXT,snapshot_sha256 TEXT NOT NULL,
            snapshot BLOB NOT NULL,PRIMARY KEY(job_id,attempt,fence,sequence))''',
    "CREATE TRIGGER IF NOT EXISTS comparison_progress_update BEFORE UPDATE ON comparison_execution_progress BEGIN SELECT RAISE(ABORT,'comparison progress immutable'); END",
    "CREATE TRIGGER IF NOT EXISTS comparison_progress_delete BEFORE DELETE ON comparison_execution_progress BEGIN SELECT RAISE(ABORT,'comparison progress retained'); END",
)
NAMES = (TABLE, 'comparison_progress_update', 'comparison_progress_delete')


def _normalized(sql):
    parts=re.split(r"('(?:''|[^'])*')",sql.strip().rstrip(';'))
    return ''.join(part if i%2 else re.sub(r'\s+','',re.sub(r'\bIF\s+NOT\s+EXISTS\b','',part,flags=re.I)).lower() for i,part in enumerate(parts))


def validate_schema(connection):
    marker=connection.execute('SELECT value FROM settings WHERE key=?',(SCHEMA_MARKER,)).fetchone()
    if marker is None or marker[0]!=SCHEMA_MARKER_VALUE:
        raise ValueError('COMPARISON_PROGRESS_SCHEMA_MARKER_MISMATCH')
    expected=sqlite3.connect(':memory:')
    try:
        for statement in STATEMENTS:expected.execute(statement)
        def objects(c):
            return [(r[0],r[1],_normalized(r[2]) if r[2] else None) for r in c.execute(
                'SELECT type,name,sql FROM sqlite_master WHERE tbl_name=? ORDER BY type,name',(TABLE,))]
        if objects(connection)!=objects(expected):raise ValueError('COMPARISON_PROGRESS_SCHEMA_MISMATCH')
        if [tuple(r) for r in connection.execute('PRAGMA table_info('+TABLE+')')]!=expected.execute('PRAGMA table_info('+TABLE+')').fetchall():
            raise ValueError('COMPARISON_PROGRESS_COLUMNS_MISMATCH')
    finally:expected.close()
    return {'validated':True,'schema_version':7}


def apply_schema(connection):
    """Initialize once; retained marker prevents silent recreation after evidence loss."""
    present={r[0] for r in connection.execute('SELECT name FROM sqlite_master')}
    marker=connection.execute('SELECT value FROM settings WHERE key=?',(SCHEMA_MARKER,)).fetchone()
    if marker is not None or present.intersection(NAMES) or connection.execute('PRAGMA user_version').fetchone()[0]>=7:
        return validate_schema(connection)
    for statement in STATEMENTS:connection.execute(statement)
    connection.execute('INSERT INTO settings(key,value) VALUES(?,?)',(SCHEMA_MARKER,SCHEMA_MARKER_VALUE))
    return validate_schema(connection)
