"""Registered ledger 0 -> 1 migration. Caller owns transaction and release admission."""
from __future__ import annotations
import json
import sqlite3
from .core import digest

TABLE_SQL = {
 'ledger_command_attempts': 'account_id TEXT NOT NULL REFERENCES accounts(id),sequence INTEGER NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL,PRIMARY KEY(account_id,sequence)',
 'ledger_account_protocols': 'account_id TEXT PRIMARY KEY REFERENCES accounts(id),payload TEXT NOT NULL,sha256 TEXT NOT NULL',
 'ledger_lot_origins': 'lot_id TEXT PRIMARY KEY REFERENCES lots(id),account_id TEXT NOT NULL REFERENCES accounts(id),source_kind TEXT NOT NULL,source_key TEXT NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL',
 'ledger_reference_adjustments': 'lot_id TEXT PRIMARY KEY REFERENCES lots(id),remaining_cents INTEGER NOT NULL',
 'ledger_lifecycle_requests': 'account_id TEXT NOT NULL REFERENCES accounts(id),business_key TEXT NOT NULL,request_sha256 TEXT NOT NULL,response_json TEXT NOT NULL,PRIMARY KEY(account_id,business_key)',
 'ledger_obligations': 'id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES accounts(id),kind TEXT NOT NULL,source_key TEXT NOT NULL,amount INTEGER NOT NULL CHECK(amount>=0),remaining INTEGER NOT NULL CHECK(remaining>=0 AND remaining<=amount),status TEXT NOT NULL,payload TEXT NOT NULL,UNIQUE(account_id,source_key,kind)',
 'ledger_exit_intents': 'id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES accounts(id),symbol TEXT NOT NULL,payload TEXT NOT NULL,status TEXT NOT NULL,remaining_qty INTEGER NOT NULL CHECK(remaining_qty>=0),first_trigger_time TEXT NOT NULL,last_evaluated_session TEXT NOT NULL',
 'ledger_simulator_orders': 'order_id TEXT PRIMARY KEY REFERENCES orders(id),account_id TEXT NOT NULL REFERENCES accounts(id),remote_status TEXT NOT NULL,dispatch_state TEXT NOT NULL,payload TEXT NOT NULL',
 'ledger_account_restrictions': 'account_id TEXT NOT NULL REFERENCES accounts(id),reason TEXT NOT NULL,source_id TEXT NOT NULL,status TEXT NOT NULL,PRIMARY KEY(account_id,reason,source_id)',
}


def _apply_schema(c):
    if not c.in_transaction: raise ValueError('migration requires caller transaction')
    columns = {r[1]: r for r in c.execute('PRAGMA table_info(lots)')}
    if not columns: raise ValueError('base ledger schema missing')
    if columns['fill_id'][3]:
        reservations = [tuple(r) for r in c.execute('SELECT order_id,lot_id,quantity FROM lot_reservations')]
        lots = [tuple(r) for r in c.execute('SELECT id,account_id,symbol,buy_date,quantity,cost,fill_id,created_at FROM lots')]
        c.execute('DROP TABLE lot_reservations')
        c.execute('DROP INDEX IF EXISTS idx_lots_account')
        c.execute('ALTER TABLE lots RENAME TO lots_legacy_lifecycle')
        c.execute('''CREATE TABLE lots(id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES accounts(id),symbol TEXT NOT NULL,
          buy_date TEXT NOT NULL,quantity INTEGER NOT NULL CHECK(quantity>=0),cost INTEGER NOT NULL CHECK(cost>=0),
          fill_id TEXT UNIQUE REFERENCES fills(id),created_at TEXT NOT NULL)''')
        c.executemany('INSERT INTO lots VALUES(?,?,?,?,?,?,?,?)', lots)
        c.execute('DROP TABLE lots_legacy_lifecycle')
        c.execute('CREATE TABLE lot_reservations(order_id TEXT NOT NULL REFERENCES orders(id),lot_id TEXT NOT NULL REFERENCES lots(id),quantity INTEGER NOT NULL CHECK(quantity>0),PRIMARY KEY(order_id,lot_id))')
        c.executemany('INSERT INTO lot_reservations VALUES(?,?,?)', reservations)
        c.execute('CREATE INDEX idx_lots_account ON lots(account_id,symbol,buy_date)')
    for name, columns_sql in TABLE_SQL.items():
        c.execute('CREATE TABLE IF NOT EXISTS '+name+'('+columns_sql+')')
    for name in ('ledger_account_protocols','ledger_lot_origins','ledger_lifecycle_requests','ledger_command_attempts'):
        for operation in ('UPDATE','DELETE'):
            c.execute(f"CREATE TRIGGER IF NOT EXISTS {name}_{operation.lower()} BEFORE {operation} ON {name} BEGIN SELECT RAISE(ABORT,'retained lifecycle identity'); END")
    for row in c.execute('SELECT * FROM lots WHERE fill_id IS NOT NULL').fetchall():
        payload={'fill_id':row['fill_id'],'cost_authority':'ORIGINAL_SIMULATED_FILL','legacy_adoption':True}
        c.execute('INSERT OR IGNORE INTO ledger_lot_origins VALUES(?,?,?,?,?,?)',
                  (row['id'],row['account_id'],'FILL',row['fill_id'],json.dumps(payload),digest(payload)))
        c.execute('INSERT OR IGNORE INTO ledger_reference_adjustments VALUES(?,0)',(row['id'],))
    from .ledger_monthly_reports import apply_schema as apply_monthly
    apply_monthly(c)
    validate_schema(c)


def validate_schema(c):
    missing=set(TABLE_SQL)-{r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if missing: raise ValueError('ledger lifecycle schema missing: '+','.join(sorted(missing)))
    expected=sqlite3.connect(':memory:')
    try:
        for name, definition in TABLE_SQL.items():
            expected.execute('CREATE TABLE '+name+'('+definition+')')
            observed=[tuple(r)[1:] for r in c.execute('PRAGMA table_info('+name+')')]
            wanted=[tuple(r)[1:] for r in expected.execute('PRAGMA table_info('+name+')')]
            if observed!=wanted: raise ValueError('ledger lifecycle columns mismatch: '+name)
            observed_unique=sorted((r[2], tuple(x[2] for x in c.execute('PRAGMA index_info('+r[1]+')'))) for r in c.execute('PRAGMA index_list('+name+')') if r[2])
            expected_unique=sorted((r[2], tuple(x[2] for x in expected.execute('PRAGMA index_info('+r[1]+')'))) for r in expected.execute('PRAGMA index_list('+name+')') if r[2])
            if observed_unique!=expected_unique: raise ValueError('ledger lifecycle unique constraints mismatch: '+name)
        for name in ('ledger_account_protocols','ledger_lot_origins','ledger_lifecycle_requests','ledger_command_attempts'):
            for operation in ('update','delete'):
                row=c.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?",(name+'_'+operation,)).fetchone()
                if not row or "RAISE(ABORT,'retained lifecycle identity')" not in row[0]: raise ValueError('lifecycle immutable trigger missing')
    finally: expected.close()
    columns={r[1]:r for r in c.execute('PRAGMA table_info(lots)')}
    if columns.get('fill_id', [None]*4)[3]: raise ValueError('lot origin migration missing')
    if c.execute('PRAGMA foreign_key_check').fetchone(): raise ValueError('ledger foreign key failure')
    from .ledger_monthly_reports import validate_schema as validate_monthly
    validate_monthly(c)
    return {'validated':True,'schema_version':1}


def apply_schema(c):
    original=c.row_factory
    c.row_factory=sqlite3.Row
    try: return _apply_schema(c)
    finally: c.row_factory=original
