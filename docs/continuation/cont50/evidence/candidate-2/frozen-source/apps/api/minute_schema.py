"""Allowlisted offline-minute metadata schema; no dynamic SQL from packages."""
STATEMENTS = (
    'CREATE TABLE IF NOT EXISTS minute_snapshots(id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, created_at TEXT NOT NULL, data TEXT NOT NULL)',
    "CREATE TRIGGER IF NOT EXISTS minute_snapshot_identity BEFORE UPDATE OF id,sha256,created_at ON minute_snapshots BEGIN SELECT RAISE(ABORT,'minute snapshot identity immutable'); END",
    "CREATE TRIGGER IF NOT EXISTS minute_snapshot_delete BEFORE DELETE ON minute_snapshots BEGIN SELECT RAISE(ABORT,'minute input retained'); END",
    'CREATE TABLE IF NOT EXISTS minute_runs(manifest_id TEXT NOT NULL, attempt_no INTEGER NOT NULL, job_id TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, PRIMARY KEY(manifest_id,attempt_no))',
    "CREATE TRIGGER IF NOT EXISTS minute_run_update BEFORE UPDATE ON minute_runs BEGIN SELECT RAISE(ABORT,'minute attempt immutable'); END",
    "CREATE TRIGGER IF NOT EXISTS minute_run_delete BEFORE DELETE ON minute_runs BEGIN SELECT RAISE(ABORT,'minute attempt retained'); END",
    'CREATE TABLE IF NOT EXISTS minute_reports(job_id TEXT PRIMARY KEY, manifest_id TEXT NOT NULL, report_id TEXT NOT NULL)',
    "CREATE TRIGGER IF NOT EXISTS minute_report_update BEFORE UPDATE ON minute_reports BEGIN SELECT RAISE(ABORT,'minute report immutable'); END",
    "CREATE TRIGGER IF NOT EXISTS minute_report_delete BEFORE DELETE ON minute_reports BEGIN SELECT RAISE(ABORT,'minute report retained'); END",
)
def validate_schema(connection):
    import sqlite3
    expected=sqlite3.connect(':memory:')
    try:
        for statement in STATEMENTS: expected.execute(statement)
        for name in ('minute_snapshots','minute_runs','minute_reports'):
            actual=[tuple(r) for r in connection.execute('PRAGMA table_info('+name+')')]
            if actual != expected.execute('PRAGMA table_info('+name+')').fetchall(): raise ValueError('MINUTE_SCHEMA_MISMATCH: '+name)
            def objects(c):
                return [(r[0],r[1],r[2]) for r in c.execute("SELECT type,name,sql FROM sqlite_master WHERE tbl_name=? ORDER BY type,name",(name,))]
            if objects(connection)!=objects(expected): raise ValueError('MINUTE_SCHEMA_MISMATCH: constraints '+name)
    finally: expected.close()
def apply_schema(connection):
    for statement in STATEMENTS: connection.execute(statement)
    validate_schema(connection)
